"""Private-research replay of one historical Binance depth hour."""
import argparse
import sys
from collections import Counter
import csv
from dataclasses import dataclass
import heapq
from itertools import groupby
from pathlib import Path
import subprocess
import tempfile

from audit import check_run
from campaign import read_json, write_json
from ingest import HOUR, ROOT, file_digest
from replay import DEFAULT_BINARY, OBSERVED_FIELDS, RATE, input_csv, read_plan
from replay import require, retain_run, run_rules
from trade_audit import fixed

PAIR = "BTCUSDT"
START = 1_793_491_200
SOURCE = "https://api.cryptohftdata.com/v1/download?file=binance_spot/2026-11-01/"
TERMS = "https://www.cryptohftdata.com/terms"
SOURCE_LIMIT = 32_000_000
ROW_LIMIT = 800_000
CLOCK_NS = 1_000_000_000
STALE_NS = 350_000_000


@dataclass(frozen=True)
class Message:
    receipt: int
    event_time: int
    kind: str
    first: int | None
    last: int
    levels: tuple


def load_messages(path, duckdb):
    require(0 < path.stat().st_size <= SOURCE_LIMIT, "observed Parquet exceeds source byte budget")
    quoted_filename = str(path.resolve()).replace("'", "''")
    sql = f"""SET threads=1;
    SET preserve_insertion_order=true;
    SELECT received_time, event_time, symbol, event_type, first_update_id, final_update_id,
           last_update_id, side, left(price, 40), left(quantity, 40)
    FROM read_parquet('{quoted_filename}') LIMIT {ROW_LIMIT + 1};"""
    with tempfile.TemporaryFile(mode="w+t", dir=path.parent) as decoded:
        subprocess.run([duckdb, "-batch", "-csv", "-noheader", ":memory:", "-c", sql],
                       stdout=decoded, stderr=subprocess.PIPE, check=True, timeout=40)
        decoded.seek(0)
        count = 0
        for key, group in groupby(csv.reader(decoded), key=lambda row: tuple(row[:7])):
            received, event_time, pair, kind, first, final, snapshot = key
            final_id = int(snapshot if kind == "snapshot" else final)
            require(pair == PAIR and kind in ("snapshot", "update") and final_id > 0,
                    "unrecognized depth message")
            levels = {}
            for row in group:
                count += 1
                require(count <= ROW_LIMIT and len(row) == 10, "observed CSV exceeds row limit or schema")
                side, price, quantity = row[7:]
                price, quantity = fixed(price.encode(), 6), fixed(quantity.encode(), 8)
                require(side in ("bid", "ask") and price > 0, "invalid observed price level")
                level = side, price
                require(level not in levels or levels[level] == quantity,
                        "conflicting levels in one depth message")
                levels[level] = quantity
            yield Message(int(received), int(event_time), kind, int(first) if kind == "update" else None,
                          final_id, tuple((side, price, size) for (side, price), size in levels.items()))


class SideBook:
    def __init__(self, direction):
        self.direction = direction
        self.prices = []
        self.depth = {}

    def set(self, price, quantity):
        if quantity > 0:
            if price not in self.depth:
                heapq.heappush(self.prices, price * self.direction)
            self.depth[price] = quantity
        else:
            self.depth.pop(price, None)

    def best(self):
        if len(self.prices) > len(self.depth) * 2 + 1024:
            self.prices = [price * self.direction for price in self.depth]
            heapq.heapify(self.prices)
        while self.prices and self.prices[0] * self.direction not in self.depth:
            heapq.heappop(self.prices)
        return self.prices[0] * self.direction if self.prices else None

    def top_two(self):
        first = self.best()
        if first is None:
            return None
        token = first * self.direction
        while self.prices and self.prices[0] == token:
            heapq.heappop(self.prices)
        second = self.best()
        heapq.heappush(self.prices, token)
        return (first, self.depth[first], second, self.depth[second]) if second is not None else None


class Book:
    def __init__(self):
        self.counters = Counter()
        self.last_id = None
        self.last_receipt = None
        self.sides = {"bid": SideBook(-1), "ask": SideBook(1)}

    def apply(self, message):
        self.counters["messages"] += 1
        self.counters["level_rows"] += len(message.levels)
        if message.kind == "snapshot":
            self.sides = {"bid": SideBook(-1), "ask": SideBook(1)}
            self.counters["snapshots"] += 1
        else:
            require(message.first is not None and 0 < message.first <= message.last,
                    "bad native update sequence range")
            if self.last_id is None:
                self.counters["updates_without_snapshot"] += 1
                return
            if message.last <= self.last_id:
                self.counters["already_applied"] += 1
                return
            if message.first > self.last_id + 1:
                self.counters["sequence_gaps"] += 1
                self.last_id = None
                return
            self.counters["applied_updates"] += 1
        for side, price, quantity in message.levels:
            self.sides[side].set(price, quantity)
        require(sum(len(side.depth) for side in self.sides.values()) <= 100_000, "book exceeds level limit")
        bid, ask = self.sides["bid"].best(), self.sides["ask"].best()
        if bid is None or ask is None or bid >= ask:
            self.counters["invalid_book"] += 1
            self.last_id = None
            return
        self.last_id = message.last
        self.last_receipt = message.receipt

    def sample(self, clock):
        if self.last_id is None or clock * CLOCK_NS - self.last_receipt > STALE_NS:
            self.counters["unavailable_samples"] += 1
            return None
        bid, ask = (self.sides[side].top_two() for side in ("bid", "ask"))
        if not bid or not ask:
            self.counters["unavailable_samples"] += 1
            return None
        self.counters["usable_samples"] += 1
        return bid, ask


def sample_events(messages, counts, start):
    book = Book()
    next_message = next(messages, None)
    previous_receipt = start * CLOCK_NS - 1
    skews = []
    for clock in range(start + 1, start + HOUR + 1):
        while next_message is not None and next_message.receipt <= clock * CLOCK_NS:
            require(next_message.receipt >= previous_receipt, "nonmonotonic capture receive time")
            previous_receipt = next_message.receipt
            skews.append(next_message.receipt // 1_000_000 - next_message.event_time)
            book.apply(next_message)
            next_message = next(messages, None)
        sample = book.sample(clock)
        slot = (clock - start - 1) % 900
        target = 7_000 if slot < 420 and clock < start + HOUR - 60 else 0
        if sample:
            (bid, bid_size, bid_next, bid_next_size), (ask, ask_size, ask_next, ask_next_size) = sample
            yield (clock, clock - 1, (bid + ask) // 2, 0, RATE, bid, ask, bid_size, ask_size, 1,
                   target, bid_next, ask_next, bid_next_size, ask_next_size)
        else:
            yield (clock, clock - 1, 0, 0, RATE, 0, 0, 0, 0, 0, target, 0, 0, 0, 0)
    require(next_message is None and skews, "archive does not match the pinned UTC hour")
    counts.update(book.counters, min_receipt_minus_exchange_ms=min(skews),
                  max_receipt_minus_exchange_ms=max(skews))


def run(path, directory, binary, duckdb, verify, hour):
    identity = file_digest(path)
    source = {"url": f"{SOURCE}{hour:02d}/{PAIR}_orderbook.parquet", "terms": TERMS, "sha256": identity, "bytes": path.stat().st_size}
    plan = read_plan()
    rules = run_rules(plan, PAIR, "observed", "normal")
    rules["participation"] = 50
    rules["spread"], rules["impact"] = 1, 0
    spec = {"dataset": "historical-depth-pilot", "method": "fixed-schedule", "pair": PAIR,
            "rules": rules, "source": source}
    counts = {}
    inputs = input_csv(sample_events(load_messages(path, duckdb), counts, START + hour * HOUR), OBSERVED_FIELDS)
    require(counts.get("snapshots", 0) > 0 and counts.get("usable_samples", 0) >= 1_000,
            "source did not yield sufficient sequence-verified depth")
    if not verify:
        directory.mkdir(parents=True, exist_ok=False)
    trace = directory / "replay"
    outcome = (check_run(trace, binary, spec, inputs) if verify else
               retain_run(trace, spec, inputs, binary)["result"])
    require(outcome["counts"].get("fill", 0) > 0, "no executed observed fills")
    report = {"schema": 1, "scope": "post-freeze personal research", "raw_source": source,
              "quality": counts, "execution_counts": outcome["counts"]}
    destination = directory / "observed.json"
    if verify:
        require(report == read_json(destination), "observed diagnostic metadata or result differs")
    else:
        write_json(destination, report)
    print(f"{counts['usable_samples']}/{HOUR} usable seconds, {counts['applied_updates']} applied updates, "
          f"{outcome['counts']['fill']} fills")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "var/observed")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--duckdb", default="duckdb")
    parser.add_argument("--hour", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        run(args.parquet, args.output, args.binary, args.duckdb, args.verify, args.hour)
    except (OSError, ValueError) as error:
        print(f"observed replay failed: {error}", file=sys.stderr)
        sys.exit(1)
