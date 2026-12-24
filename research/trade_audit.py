"""Cross-check the hourly archive against independent raw-trade aggregates."""
import argparse
import sys
import calendar
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from zipfile import ZipFile

from ingest import HOUR, ROOT, TERMS, atomic_write, digest, fetch, file_digest, stable_json
from replay import load_market, read_plan, require

ROOT_URL = "https://data.binance.vision/data/spot/daily/trades"
DAYS = ("2023-03-24", "2025-01-01")
ZIP_LIMIT = 24_000_000
CSV_LIMIT = 180_000_000


def sidecar_hash(checksum, name):
    fields = checksum.decode("ascii").split()
    require(len(fields) == 2 and fields[1].lstrip("*") == name
            and re.fullmatch(r"[a-f0-9]{64}", fields[0]), f"{name}: bad checksum sidecar")
    return fields[0]


def acquire(cache, pair, day, offline):
    name = f"{pair}-trades-{day}.zip"
    path = cache / name
    sidecar = cache / (name + ".CHECKSUM")
    source = f"{ROOT_URL}/{pair}/{name}"
    checksum = sidecar.read_bytes() if offline else fetch(source + ".CHECKSUM", 512)
    want = sidecar_hash(checksum, name)
    valid = path.is_file() and path.stat().st_size <= ZIP_LIMIT and file_digest(path) == want
    if not valid:
        require(not offline, f"{name}: local ZIP missing or mismatched")
        payload = fetch(source, ZIP_LIMIT)
        require(digest(payload) == want, f"{name}: ZIP SHA-256 mismatch")
        atomic_write(path, payload)
    if not offline:
        atomic_write(sidecar, checksum)
    return path, {"url": source, "bytes": path.stat().st_size, "sha256": want}


def fixed(field, digits, exact=True):
    whole, separator, fraction = field.partition(b".")
    if not whole.isdigit() or (separator and not fraction.isdigit()) or len(fraction) > 8:
        raise ValueError("invalid decimal in trades")
    if exact and fraction[digits:].strip(b"0"):
        raise ValueError("unexpected trade precision")
    return int(whole) * 10 ** digits + int(fraction[:digits].ljust(digits, b"0"))


@dataclass
class Bucket:
    open: int
    high: int
    low: int
    close: int
    volume: int
    trades: int

    def record(self, price, quantity):
        self.high = max(self.high, price)
        self.low = min(self.low, price)
        self.close = price
        self.volume += quantity
        self.trades += 1

    def values(self):
        return self.open, self.high, self.low, self.close, self.volume, self.trades


def aggregate(path, day):
    vintage = date.fromisoformat(day)
    unit = 1_000_000 if vintage.year >= 2025 else 1_000
    start = calendar.timegm(vintage.timetuple())
    buckets = {}
    previous_id = None
    previous_ts = None
    skipped_ids = 0
    largest_gap = (0, None, None)
    time_reorders = 0
    with ZipFile(path) as stream:
        require(stream.namelist() == [path.stem + ".csv"], "unexpected trade ZIP member")
        member = stream.infolist()[0]
        require(0 < member.file_size <= CSV_LIMIT, "expanded trade CSV exceeds bound")
        with stream.open(member) as payload:
            while line := payload.readline(161):
                fields = line.rstrip(b"\r\n").split(b",")
                require(len(line) <= 160 and len(fields) == 7, "malformed trade row")
                require(fields[0].isdigit() and fields[4].isdigit(), "invalid trade ID or timestamp")
                tid, timestamp = int(fields[0]), int(fields[4])
                quote_clock = timestamp // unit
                require(start <= quote_clock < start + 24 * HOUR, "trade outside UTC day")
                require(previous_id is None or tid > previous_id, "duplicate or reversed trade ID")
                if previous_id is not None:
                    skipped_ids += tid - previous_id - 1
                    time_reorders += int(timestamp < previous_ts)
                    if timestamp - previous_ts > largest_gap[0]:
                        largest_gap = (timestamp - previous_ts, previous_ts, timestamp)
                previous_id, previous_ts = tid, timestamp
                require(fields[5] in (b"True", b"False") and fields[6] in (b"True", b"False"),
                        "invalid trade flags")
                price = fixed(fields[1], 8)
                quantity = fixed(fields[2], 8)
                require(price > 0 and quantity > 0, "nonpositive trade price or size")
                end_clock = (quote_clock // HOUR + 1) * HOUR
                if end_clock not in buckets:
                    buckets[end_clock] = Bucket(price, price, price, price, 0, 0)
                buckets[end_clock].record(price, quantity)
    return buckets, {"source_time_unit": "us" if unit == 1_000_000 else "ms",
                     "missing_trade_ids": skipped_ids, "reversed_time_rows": time_reorders,
                     "largest_intertrade_gap_ms": largest_gap[0] * 1000 // unit,
                     "gap_start_utc_us": largest_gap[1] * 1_000_000 // unit if largest_gap[1] else None,
                     "gap_end_utc_us": largest_gap[2] * 1_000_000 // unit if largest_gap[2] else None,
                     "trade_count": sum(bucket.trades for bucket in buckets.values())}


def compare(day, candles, trades):
    start = calendar.timegm(date.fromisoformat(day).timetuple())
    expected = {row.clock: row for row in candles if start < row.clock <= start + 24 * HOUR}
    mismatches, no_full_bar, no_trades = [], [], []
    matched = 0
    for end in range(start + HOUR, start + 25 * HOUR, HOUR):
        bar, sample = expected.get(end), trades.get(end)
        if bar is None:
            no_full_bar.append({"clock": end, "trade_prints": sample.trades if sample else 0})
        elif sample is None:
            no_trades.append(end)
        else:
            computed = (*[value // 100 for value in sample.values()[:4]], sample.volume, sample.trades)
            if computed != tuple(bar[2:]):
                mismatches.append({"clock": end, "from_trades": computed, "archive_bar": bar[2:]})
            else:
                matched += 1
    return {"full_bars": len(expected), "matched": matched, "hours_without_full_bar": no_full_bar,
            "bar_without_trade_rows": no_trades, "mismatches": mismatches}


def run(market, cache, output, offline):
    candles, coverage = load_market(market, read_plan())
    cases = []
    for day in DAYS:
        for pair, bars in candles.items():
            path, receipt = acquire(cache, pair, day, offline)
            rows, trade_stats = aggregate(path, day)
            check = compare(day, bars, rows)
            case = {"pair": pair, "day": day, **receipt, **trade_stats, **check}
            cases.append(case)
            print(f"{pair} {day}: {case['matched']}/{case['full_bars']} full bars, "
                  f"{case['trade_count']} prints", flush=True)
    report = {"schema": 1, "scope": "post-freeze archive audit", "source": "Binance Vision",
              "terms": TERMS, "license": "CC-BY-NC-SA-4.0",
              "coverage_sha256": file_digest(market / "coverage.json"),
              "market_files": coverage["data"], "attempted": len(candles) * len(DAYS), "cases": cases}
    data = stable_json(report).encode()
    if offline:
        require(output.read_bytes() == data, "trade audit differs from stored outcome")
    else:
        atomic_write(output, data)
    require(all(c["matched"] == c["full_bars"] and not c["missing_trade_ids"] and
                not any(x["trade_prints"] for x in c["hours_without_full_bar"]) for c in cases),
            "one or more trade archives do not reconcile, see the report")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", type=Path, default=ROOT / "var/market")
    parser.add_argument("--cache", type=Path, default=ROOT / "var/trades")
    parser.add_argument("--output", type=Path, default=ROOT / "var/trade-audit.json")
    parser.add_argument("--verify", action="store_true", help="use only local hashed inputs and compare the report")
    args = parser.parse_args()
    try:
        run(args.market, args.cache, args.output, args.verify)
    except FileExistsError as error:
        # Output directories are created exclusively so earlier evidence is kept.
        print(f"trade audit: output path already exists: {error.filename}; "
              "choose a new --output to preserve the existing run", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError as error:
        print(f"trade audit: required file not found: {error.filename}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        print(f"trade audit: {error}", file=sys.stderr)
        sys.exit(1)
