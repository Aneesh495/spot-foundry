"""Replay an actual venue removal with an explicit conservative terminal valuation."""
import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from audit import check_run
from campaign import read_json, write_json
from ingest import HOUR, ROOT, file_digest, load_archive
from replay import Bar, DEFAULT_BINARY, RATE, input_csv, read_plan, require, retain_run, run_rules

CONFIG = ROOT / "config/delisting.json"
POLICIES = ("hold-inventory", "exit-after-notice")


def utc(value):
    return int(datetime.fromisoformat(value).timestamp())


def events(rows, start, exit_after, cutoff, target):
    for index, row in enumerate(row for row in rows if start < row.clock < cutoff):
        allocation = target if index == 0 else 0 if row.clock >= exit_after else -1
        yield (row.clock, row.sequence, row.close, row.volume, RATE, 0, 0, 0, 0,
               int(row.trades > 0), allocation)
    yield (cutoff, cutoff // HOUR - 1, 0, 0, RATE, 0, 0, 0, 0, 2, 0)


def exercise(directory, cache, binary, verify):
    config = read_json(CONFIG)
    require(config["schema"] == 1, "unknown delisting plan")
    start, notice, cutoff = (utc(config[field]) for field in ("start", "exit_after", "cutoff"))
    pair = config["pair"]
    market = read_plan()
    market["markets"][pair] = {
        "tick": config["assumed_tick_micros"], "lot": config["assumed_lot_atoms"],
        "min_notional": config["assumed_minimum_quote_micros"],
    }
    rows, coverage = [], []
    for month, checksum in sorted(config["archives"].items()):
        bars, receipt = load_archive(cache, pair, date.fromisoformat(month), checksum, verify)
        rows.extend(Bar(*bar) for bar in bars)
        coverage.append(receipt)
    if not verify:
        directory.mkdir(parents=True, exist_ok=False)
    outcomes = {}
    for policy in POLICIES:
        spec = {"dataset": "historical-delisting-diagnostic", "pair": pair, "method": policy,
                "rules": run_rules(market, pair, "conservative", "normal")}
        spec["rules"]["drawdown"] = 10_000
        inputs = input_csv(events(rows, start, cutoff if policy == "hold-inventory" else notice,
                                  cutoff, config["initial_target_bps"]))
        run_path = directory / policy
        result = (check_run(run_path, binary, spec, inputs) if verify else
                  retain_run(run_path, spec, inputs, binary)["result"])
        require(result["end_clock"] == cutoff and result["counts"].get("delisted") == 1,
                "missing announced terminal mark")
        require(result["residual_base"] > 0 and result["counts"].get("fill", 0) > 0
                if policy == "hold-inventory" else result["counts"].get("fill", 0) > 1,
                "expected control trades missing")
        outcomes[policy] = {key: result[key] for key in ("counts", "end_equity", "net_micros", "residual_base")}
    report = {"schema": 1, "plan_sha256": file_digest(CONFIG), "source_notice": config["notice"],
              "terminal_utc_seconds": cutoff, "terminal_price_assumption": "zero venue liquidation value",
              "coverage": coverage, "policies": outcomes}
    if verify:
        require(report == read_json(directory / "result.json"), "delisting result differs")
    else:
        write_json(directory / "result.json", report)
    for policy, result in outcomes.items():
        print(f"{policy}: {result['counts']['fill']} fills, "
              f"{result['residual_base']} residual base atoms, {result['end_equity']} micro-USD terminal equity")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var/delisting")
    parser.add_argument("--cache", type=Path, default=ROOT / "var/delisting-archives")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        exercise(args.output, args.cache, args.binary, args.verify)
    except FileExistsError as error:
        # Output directories are created exclusively so earlier evidence is kept.
        print(f"delisting replay: output path already exists: {error.filename}; "
              "choose a new --output to preserve the existing run", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError as error:
        print(f"delisting replay: required file not found: {error.filename}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        print(f"delisting replay: {error}", file=sys.stderr)
        sys.exit(1)
