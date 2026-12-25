"""Bounded Binance Vision hourly archive acquisition for local research."""
import argparse
import calendar
import concurrent.futures
import csv
import hashlib
import io
import json
import os
import ssl
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "config/campaign.json"
SOURCE = "https://data.binance.vision/data/spot/monthly/klines"
TERMS = "https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md"
OUTPUT_HEADER = ("clock", "sequence", "open", "high", "low", "close", "volume", "trades")
HOUR = 3600


def trust_store():
    system_bundle = Path("/etc/ssl/cert.pem")
    cafile = None
    if ssl.get_default_verify_paths().cafile is None and system_bundle.is_file():
        cafile = str(system_bundle)
    return ssl.create_default_context(cafile=cafile)


TLS_CONTEXT = trust_store()


def stable_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def fetch(url, limit):
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "SpotFoundryArchiveResearch/0.1"})
            with urlopen(request, timeout=15, context=TLS_CONTEXT) as response:
                if response.geturl() != url:
                    raise ValueError(f"unexpected archive redirect: {response.geturl()}")
                payload = response.read(limit + 1)
            if len(payload) > limit:
                raise ValueError(f"download limit exceeded: {url}")
            return payload
        except (URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def months(first, last):
    current = date.fromisoformat(first + "-01")
    end = date.fromisoformat(last + "-01")
    while current <= end:
        yield current
        year, offset = divmod(current.year * 12 + current.month, 12)
        current = date(year, offset + 1, 1)


def scaled(value, scale, exact=True):
    if type(scale) is not int or scale <= 0:
        raise ValueError("scale must be a positive integer")
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("invalid nonnegative decimal") from exc
    if not number.is_finite() or number < 0:
        raise ValueError("invalid nonnegative decimal")
    # Avoid ambient Decimal precision changing archive values before the
    # integer conversion. All operations after parsing are exact integers.
    numerator, denominator = number.as_integer_ratio()
    integer, remainder = divmod(numerator * scale, denominator)
    if exact and remainder:
        raise ValueError("unexpected precision")
    return integer


def load_archive(cache, pair, month, pinned=None, offline=False):
    name = f"{pair}-1h-{month:%Y-%m}"
    url = f"{SOURCE}/{pair}/1h/{name}.zip"
    path = cache / f"{name}.zip"
    if path.exists() and path.stat().st_size > 160_000:
        raise ValueError(f"{name}: oversized cache entry")
    if offline and not pinned:
        raise ValueError("offline verification needs a pinned checksum")
    checksum = [pinned, path.name] if offline else fetch(url + ".CHECKSUM", 512).decode("ascii").split()
    if (len(checksum) != 2 or checksum[1].lstrip("*") != path.name
            or len(checksum[0]) != 64 or (pinned and pinned != checksum[0])):
        raise ValueError(f"{name}: checksum record does not match the archive pin")
    data = path.read_bytes() if path.exists() else b""
    if digest(data) != checksum[0] and not offline:
        data = fetch(url, 160_000)
    if digest(data) != checksum[0]:
        raise ValueError(f"{name}: provider checksum mismatch")
    if not offline:
        atomic_write(path, data)
    unit = 1_000_000 if month.year >= 2025 else 1_000
    start = calendar.timegm(month.timetuple())
    expected = calendar.monthrange(month.year, month.month)[1] * 24
    end = start + expected * HOUR
    rows, truncated = [], []
    previous_clock = start
    with ZipFile(io.BytesIO(data)) as archive:
        if archive.namelist() != [f"{name}.csv"]:
            raise ValueError(f"{name}: unexpected archive members")
        if archive.infolist()[0].file_size > 300_000:
            raise ValueError(f"{name}: expanded size exceeds bound")
        with archive.open(archive.infolist()[0]) as payload:
            for line in csv.reader(io.TextIOWrapper(payload, encoding="ascii")):
                if len(line) != 12:
                    raise ValueError(f"{name}: expected twelve archive fields")
                raw_open, raw_close = int(line[0]), int(line[6])
                if raw_open % (HOUR * unit) or not raw_open <= raw_close < raw_open + HOUR * unit:
                    raise ValueError(f"{name}: bad time unit or interval")
                sequence = raw_open // unit // HOUR
                clock = (sequence + 1) * HOUR
                if clock <= previous_clock or clock > end:
                    raise ValueError(f"{name}: timestamp out of order or month")
                previous_clock = clock
                trades = int(line[8])
                if trades < 0:
                    raise ValueError(f"{name}: invalid trade activity")
                o, h, low, c = (scaled(field, 1_000_000, False) for field in line[1:5])
                volume = scaled(line[5], 100_000_000)
                if not (0 < low <= min(o, c) <= max(o, c) <= h and trades >= 0):
                    raise ValueError(f"{name}: invalid OHLC or activity")
                if raw_close != raw_open + HOUR * unit - 1:
                    truncated.append({"clock": clock, "raw_close": raw_close, "trades": trades})
                    continue
                rows.append((clock, sequence, o, h, low, c, volume, trades))
    seen = {row[0] for row in rows}
    uncovered = [clock for clock in range(start + HOUR, end + 1, HOUR) if clock not in seen]
    report = {
        "pair": pair, "month": month.isoformat()[:7], "url": url, "bytes": len(data),
        "sha256": checksum[0], "source_time_unit": "us" if unit == 1_000_000 else "ms",
        "expected": expected, "observed": len(rows), "missing_close_utc_seconds": uncovered,
        "truncated_source_intervals": truncated,
        "zero_activity": sum(row[6] == 0 or row[7] == 0 for row in rows),
    }
    return rows, report


def acquire(output, cache, limits, pair_names):
    pairs = {pair: [] for pair in pair_names}
    archive = []
    started = time.monotonic()
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    tasks = [(pair, month) for pair in pairs for month in months(limits["first"], limits["last"])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(load_archive, cache, pair, month) for pair, month in tasks]
        for future in futures:
            rows, info = future.result()
            pairs[info["pair"]].extend(rows)
            archive.append(info)
    if sum(item["bytes"] for item in archive) > limits["total_budget_bytes"]:
        raise ValueError("archive exceeds campaign byte budget")
    for pair, rows in pairs.items():
        if sum(item["bytes"] for item in archive if item["pair"] == pair) > limits["pair_budget_bytes"]:
            raise ValueError(f"{pair}: exceeds pair byte budget")
        contents = io.StringIO()
        writer = csv.writer(contents, lineterminator="\n")
        writer.writerow(OUTPUT_HEADER)
        writer.writerows(rows)
        atomic_write(output / f"{pair}.csv", contents.getvalue().encode("ascii"))
    provenance = {
        "schema": 1, "market": "Binance spot", "quote": "USDT", "interval": "1h",
        "terms": TERMS, "license": "CC-BY-NC-SA-4.0", "archives": archive,
        "data": {pair: {"rows": len(rows), "sha256": file_digest(output / f"{pair}.csv")}
                 for pair, rows in pairs.items()},
    }
    atomic_write(output / "coverage.json", stable_json(provenance).encode())
    print(f"{len(archive)}/{len(tasks)} archives, {sum(len(r) for r in pairs.values())} rows, "
          f"{sum(a['bytes'] for a in archive)} compressed bytes, {time.monotonic() - started:.1f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var/market")
    parser.add_argument("--cache", type=Path, default=ROOT / "var/archive")
    args = parser.parse_args()
    plan = json.loads(PLAN.read_text())
    acquire(args.output, args.cache, plan["archive"], plan["markets"])
