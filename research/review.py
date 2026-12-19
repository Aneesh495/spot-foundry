"""Export exact, bounded historical comparisons for local browser inspection."""
import argparse
import sys
from datetime import date
from pathlib import Path

from audit import check_run, read_bounded_gzip
from campaign import key, read_json, selection, write_json
from ingest import HOUR, PLAN, ROOT, TERMS, file_digest
from model import prepare, through
from replay import DEFAULT_BINARY, decode_trace, historical_events, input_csv, load_market
from replay import read_plan, require, run_rules

POLICIES = ("hold", "scheduled", "trend", "mean")
AUDIT_DAYS = 7


def portfolio(assets):
    components = [{(clock - 1) // 86400: value for clock, value, _, _ in
                   sleeve["daily"]} for sleeve in assets]
    days = sorted(components[0])
    require(days and all(sorted(series) == days for series in components), "unpaired portfolio days")
    return [[(day + 1) * 86400, sum(series[day] for series in components)] for day in days]


def make_review(directory, market, name, pair, audit_day, output, binary):
    plan = read_plan()
    eligible = {key(method, seed): (method, seed) for method, seed in
                [*selection(plan), *((method, None) for method in POLICIES)]}
    require(name in eligible and pair in plan["markets"], "invalid comparison or pair")
    first = through(plan["holdout_start"]) - 24 * HOUR
    last = through(plan["holdout_end"])
    audit_end = through(audit_day.isoformat())
    audit_start = audit_end - AUDIT_DAYS * 24 * HOUR
    require(first <= audit_start < audit_end <= last, "audit date outside the fixed holdout")
    bars, coverage = load_market(market, plan)
    require(coverage == read_json(directory / "coverage.json"), "market archive identity differs")
    frozen = read_json(directory / "frozen.json")
    process = read_json(directory / "process.json")
    require(process["frozen_sha256"] == file_digest(directory / "frozen.json")
            and frozen["config_sha256"] == file_digest(PLAN) and process["exit"] == 0
            and process["workload"] == "holdout", "freeze or holdout process differs")
    method, seed = eligible[name]
    trained = frozen["models"].get(name, {})
    variants = [(name, method, trained),
                (name + "-matched", "matched", {"matched_bps": trained.get("matched_bps", 6500)})]
    features = {symbol: prepare(rows) for symbol, rows in bars.items()}
    profiles = {}
    for profile in plan["costs"]:
        reviewed = []
        for folder, variant, model in variants:
            sleeve_runs, ledger, identity = [], [], []
            for symbol, rows in bars.items():
                rules = run_rules(plan, symbol, "conservative", profile)
                spec = {"dataset": "historical", "pair": symbol, "method": variant, "seed": seed,
                        "profile": profile, "start_exclusive": first, "end_inclusive": last,
                        "rules": rules}
                inputs = input_csv(historical_events(rows, features[symbol], first, last, variant,
                                                     model, profile, plan))
                source = directory / "runs" / profile / folder / symbol
                sleeve_runs.append(check_run(source, binary, spec, inputs))
                record = read_json(source / "run.json")
                identity.append([symbol, record["input_sha256"], record["trace_sha256"]])
                if pair == symbol:
                    trace = read_bounded_gzip(source / "trace.csv.gz")
                    for row in decode_trace(trace):
                        if audit_start < row[0] <= audit_end and (row[2] != "mark" or row[-1] != "observed"):
                            ledger.append([row[0], *row[2:12], row[18], row[20]])
            reviewed.append({"daily": portfolio(sleeve_runs), "audit": ledger, "identity": identity})
        profiles[profile] = reviewed
        print(f"verified historical review {name}/{profile}: eight sleeve traces", flush=True)
    data = {"schema": 1, "kind": "holdout-review", "name": name, "pair": pair,
            "audit_start": audit_start, "audit_end": audit_end, "profiles": profiles,
            "source": {"venue": "Binance Vision", "terms": TERMS, "license": "CC-BY-NC-SA-4.0",
                       "report_sha256": file_digest(directory / "holdout.json"),
                       "coverage_sha256": file_digest(directory / "coverage.json"),
                       "market_file_sha256": coverage["data"][pair]["sha256"],
                       "frozen_sha256": process["frozen_sha256"],
                       "source_commit": process["source_commit"]}}
    write_json(output, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdout", type=Path, default=ROOT / "var/holdout")
    parser.add_argument("--market", type=Path, default=ROOT / "var/market")
    parser.add_argument("--output", type=Path, default=ROOT / "var/holdout-review.json")
    parser.add_argument("--comparison", default="continuation-137")
    parser.add_argument("--pair", default="BTCUSDT")
    parser.add_argument("--audit-end", type=date.fromisoformat, default=date(2025, 5, 8))
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    args = parser.parse_args()
    try:
        make_review(args.holdout, args.market, args.comparison, args.pair, args.audit_end,
                    args.output, args.binary)
    except FileExistsError as error:
        # Output directories are created exclusively so earlier evidence is kept.
        print(f"review: output path already exists: {error.filename}; "
              "choose a new --output to preserve the existing run", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError as error:
        print(f"review: required file not found: {error.filename}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        print(f"review: {error}", file=sys.stderr)
        sys.exit(1)
