"""Market and synthetic adapters for the frozen Rust replay protocol."""
import csv
from collections import Counter
import gzip
import io
import json
import random
from pathlib import Path
import subprocess
import time
from typing import NamedTuple

from ingest import HOUR, PLAN, ROOT, atomic_write, digest, file_digest, stable_json
from model import target_for

QTY = 100_000_000
BPS = 10_000
RATE = 1_000_000
INPUT_FIELDS = "clock sequence reference volume quote_rate bid ask top second active target".split()
OBSERVED_FIELDS = ("clock sequence reference volume quote_rate bid ask bid_size ask_size active target "
                   "bid_next ask_next bid_next_size ask_next_size").split()
TRACE_FIELDS = ("clock sequence action id side quantity price fee available_quote reserved_quote "
                "available_base reserved_base venue_quote venue_base fee_quote capital_quote "
                "reference quote_rate equity capacity reason").split()
RULE_FIELDS = "mode initial tick lot minimum fee spread impact participation latency exposure drawdown turnover".split()
DEFAULT_BINARY = ROOT / "target/release/spot-foundry"


class Bar(NamedTuple):
    clock: int
    sequence: int
    open: int
    high: int
    low: int
    close: int
    volume: int
    trades: int


def require(value, message):
    if not value:
        raise ValueError(message)


def read_plan():
    return json.loads(PLAN.read_text())


def storage_limit(path, floor=600_000_000):
    import shutil
    usage = shutil.disk_usage(path.resolve())
    require(usage.free > floor and usage.used < 400_000_000_000 - floor,
            "insufficient bounded workspace headroom")


def load_market(directory, plan, stop=None, trusted=True):
    provenance = json.loads((directory / "coverage.json").read_text())
    require(provenance["schema"] == 1 and provenance["market"] == "Binance spot",
            "unexpected archive source")
    result = {}
    for pair in plan["markets"]:
        path = directory / f"{pair}.csv"
        require(path.stat().st_size < 12_000_000, f"{pair} exceeds the normalized file budget")
        if trusted:
            require(file_digest(path) == provenance["data"][pair]["sha256"],
                    f"{pair} provenance hash mismatch")
        with path.open(newline="") as stream:
            reader = csv.reader(stream)
            require(next(reader) == list(Bar._fields), "unexpected normalized bar columns")
            rows = []
            for record in reader:
                if stop is not None and int(record[0]) > stop:
                    break
                row = Bar(*(int(value) for value in record))
                require(not rows or row.clock > rows[-1].clock, "invalid normalized bar order")
                rows.append(row)
        if stop is None:
            require(len(rows) == provenance["data"][pair]["rows"], "market row count mismatch")
        result[pair] = rows
    return result, provenance


def run_rules(plan, pair, mode, profile):
    market = plan["markets"][pair]
    costs = plan["costs"][profile]
    return {
        "mode": mode, "initial": plan["initial_quote_micros"], "tick": market["tick"],
        "lot": market["lot"], "minimum": market["min_notional"], "fee": costs["fee"],
        "spread": costs["spread"], "impact": costs["impact"], "participation": costs["participation"],
        "latency": costs["latency"], "exposure": plan["max_exposure_bps"],
        "drawdown": plan["max_drawdown_bps"], "turnover": plan["turnover_bps"],
    }


def input_csv(rows, fields=INPUT_FIELDS):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    writer.writerows(rows)
    return stream.getvalue().encode("ascii")


def historical_events(rows, windows, start, end, method, model, profile, plan):
    subset = [row for row in rows if start < row.clock <= end]
    costs = plan["costs"][profile]
    outage_start = start + 121 * 24 * HOUR
    for index, row in enumerate(subset):
        active = int(row.trades > 0 and not
                     (costs["outage"] and outage_start <= row.clock < outage_start + costs["outage"] * HOUR))
        decision = (row.sequence + 1) % 24 == 0 or index == 0
        target = target_for(method, model, windows.get(row.clock), index, costs)
        if not decision and method in ("continuation", "reversal", "placebo", "trend", "mean"):
            if index > 0 and row.clock - subset[index - 1].clock != HOUR:
                held_target = 0
            target = held_target
        held_target = target if active else 0
        if end - row.clock < plan["exit_hours"] * HOUR:
            target = 0
        yield (row.clock, row.sequence, row.close, row.volume, RATE, 0, 0, 0, 0, active, target)


def regimes(index):
    if 100 <= index < 164:
        return "Liquidity drought"
    if 164 <= index < 188:
        return "Venue outage"
    if 220 <= index < 250:
        return "Quote depeg"
    if 250 <= index < 290:
        return "Recovery"
    return "Normal liquidity"


def synthetic_events(seed, method, plan, profile, mode, count=336):
    rng = random.Random(seed)
    price = 42_000 * RATE
    rule = run_rules(plan, "BTCUSDT", mode, profile)
    tick = rule["tick"]
    first = 1_735_689_600 // HOUR
    recent = []
    for index in range(count):
        drift = 22 if index < 104 else (-24 if index < 210 else 20)
        price = price * (BPS + drift + rng.randrange(-35, 36)) // BPS
        zone = regimes(index)
        depth = 7_500_000
        spread = rule["spread"] + 3
        if zone == "Liquidity drought":
            depth, spread = rng.randrange(10_000, 155_000), spread * 4
        if zone == "Recovery":
            depth *= 2
        active = int(zone != "Venue outage")
        rate = 940_000 if zone == "Quote depeg" else RATE
        spread_value = max(tick, price * spread // BPS)
        bid = (price - spread_value) // tick * tick
        ask = -(-(price + spread_value) // tick) * tick
        recent.append(price)
        signal = index < 18 or price > recent[max(0, index - 18)] + price // 1_200
        target = 6_500 if method == "matched" or signal else 1_000
        if count - index <= 24:
            target = 0
        if index == 191:
            continue
        market = (bid, ask, depth, depth * 2) if mode == "depth" else (0, 0, 0, 0)
        yield ((first + index + 1) * HOUR, first + index, price, depth * 8_000, rate,
               *market, active, target)


def call_engine(binary, rules, inputs):
    command = [str(binary.resolve()), "replay", *(str(rules[name]) for name in RULE_FIELDS)]
    return subprocess.run(command, input=inputs, capture_output=True, check=False, timeout=30)


def decode_trace(contents):
    lines = contents.decode("ascii").splitlines()
    require(len(lines) > 1 and lines[0].split(",") == TRACE_FIELDS, "invalid replay header/empty trace")
    require(len(lines) <= 1_900_000, "trace exceeds verification budget")
    for line in lines[1:]:
        fields = line.split(",")
        require(len(fields) == len(TRACE_FIELDS), "invalid trace width")
        yield tuple(value if i in (2, 4, 20) else int(value) for i, value in enumerate(fields))


def summarize(contents, initial, keep_hourly=False):
    stats = Counter()
    highest = initial
    lowest = 0
    attempted = 0
    filled_notional = 0
    exposures = 0
    sample = []
    daily = {}
    final = None
    traded = set()
    for row in decode_trace(contents):
        clock, _, action, _, side, quantity, price, fee, *_, ref, rate, equity, cap, reason = row
        stats[action] += 1
        if action == "fill":
            stats["fee_micros"] += fee
            filled_notional += (price * quantity + (QTY - 1 if side == "buy" else 0)) // QTY
            traded.add(clock)
        if action == "submit":
            attempted += quantity
        if action == "mark":
            reference_value = (row[10] + row[11]) * ref // QTY * rate // RATE
            exposure = reference_value * BPS // equity if equity else 0
            exposures += exposure
            highest = max(highest, equity)
            drawdown = (highest - equity) * BPS // highest
            lowest = max(lowest, drawdown)
            final = (clock, equity, row[10] + row[11])
            point = [clock, equity, drawdown, exposure]
            daily[(clock - 1) // 86400] = point
            if keep_hourly:
                sample.append(point)
            if reason != "observed":
                stats[reason] += 1
        elif action in ("close", "cancel") and reason != "filled":
            stats["unfilled_orders"] += 1
            stats[f"unfilled_{reason}"] += 1
    require(final is not None, "missing valuation events")
    result = {
        "counts": dict(stats), "attempted_quantity": attempted, "filled_notional_micros": filled_notional,
        "mean_exposure_bps": exposures // stats["mark"], "max_drawdown_bps": lowest,
        "no_trade_marks": stats["mark"] - len(traded), "end_clock": final[0],
        "end_equity": final[1], "residual_base": final[2], "net_micros": final[1] - initial,
        "daily": list(daily.values()),
    }
    if keep_hourly:
        result["hourly"] = sample
    return result


def retain_run(directory, spec, inputs, binary, keep_hourly=False):
    directory.mkdir(parents=True, exist_ok=False)
    began = time.monotonic()
    atomic_write(directory / "input.csv.gz", gzip.compress(inputs, compresslevel=3, mtime=0))
    completed = call_engine(binary, spec["rules"], inputs)
    atomic_write(directory / "stderr.log", completed.stderr)
    runtime = {"seconds": round(time.monotonic() - began, 6), "exit": completed.returncode}
    atomic_write(directory / "process.json", stable_json(runtime).encode())
    if completed.returncode:
        raise ValueError(f"engine exited {completed.returncode}: {completed.stderr.decode(errors='replace')}")
    trace = completed.stdout
    atomic_write(directory / "trace.csv.gz", gzip.compress(trace, compresslevel=3, mtime=0))
    result = summarize(trace, spec["rules"]["initial"], keep_hourly)
    record = {**spec, "input_sha256": digest(inputs), "trace_sha256": digest(trace), "result": result}
    atomic_write(directory / "run.json", stable_json(record).encode())
    return record
