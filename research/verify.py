"""Verify existing evidence against the source protocol and bounded replays."""
import argparse
from pathlib import Path
import sys

from audit import check_run
from campaign import analyze, key, read_json, selection, source_identity
from demo import manifest, render_html, specifications, ui_model
from ingest import HOUR, ROOT, PLAN, file_digest
from model import group_samples, prepare, through
from replay import DEFAULT_BINARY, historical_events, input_csv, load_market, read_plan
from replay import require, run_rules, synthetic_events


def verify_demo(directory, binary, same_source=False):
    plan = read_plan()
    specs = dict(specifications(plan))
    require(read_json(directory / "manifest.json") == manifest(directory), "evidence manifest mismatch")
    run_dirs = directory / "runs"
    require({path.name for path in run_dirs.iterdir()} == specs.keys(), "replay set incomplete")
    environment = read_json(directory / "environment.json")
    require(environment["completed"] == environment["attempted"] == len(specs)
            and environment["exit"] == 0, "environment counters disagree")
    if same_source:
        require(environment["source_commit"] == source_identity(), "source commit mismatch")
    require(environment["config_sha256"] == file_digest(PLAN), "campaign config mismatch")
    results = read_json(directory / "results.json")
    require(results.keys() == specs.keys(), "rollup omitted a required scenario")
    for name, spec in specs.items():
        directory_run = run_dirs / name
        inputs = input_csv(synthetic_events(spec["seed"], spec["method"], plan,
                                            spec["profile"], spec["rules"]["mode"]))
        check_run(directory_run, binary, spec, inputs)
        require(results[name] == read_json(directory_run / "run.json"), "rollup differs from verified run")
    golden = ROOT / "config/demo-golden.json"
    if golden.exists():
        identity = {name: {field: outcome[field] for field in ("input_sha256", "trace_sha256")}
                    for name, outcome in results.items()}
        require(identity == read_json(golden), "stored replay identity differs")
    page = directory / "spot-foundry.html"
    if (ROOT / "web/app.js").exists():
        require(page.read_bytes() == render_html(ui_model(directory, specs, results)),
                "dashboard data are out of sync with verification")
    print(f"verified {len(specs)} synthetic replays and their dashboard")


def verify_holdout(directory, market, binary):
    plan = read_plan()
    start = through(plan["holdout_start"]) - 24 * HOUR
    end = through(plan["holdout_end"])
    bars, provenance = load_market(market, plan)
    require(provenance == read_json(directory / "coverage.json"), "market archive identity mismatch")
    frozen = read_json(directory / "frozen.json")
    require(frozen["config_sha256"] == file_digest(PLAN) and
            frozen["trained_through"] == through(plan["final_train_through"]), "wrong holdout freeze")
    details = read_json(directory / "process.json")
    require(details["frozen_sha256"] == file_digest(directory / "frozen.json")
            and details["workload"] == "holdout" and details["exit"] == 0, "holdout process identity")
    features = {pair: prepare(rows) for pair, rows in bars.items()}
    _, identity, latest = group_samples(bars, features, frozen["trained_through"])
    require(identity == frozen["input_identity"] and latest < start, "training input cutoff mismatch")
    outcomes = {}
    for profile in plan["costs"]:
        outcomes[profile] = []
        for method, seed in [*selection(plan), ("hold", None), ("scheduled", None), ("trend", None), ("mean", None)]:
            name = key(method, seed)
            model = frozen["models"].get(name, {})
            groups = []
            for suffix, variant, fit in [("", method, model),
                                         ("-matched", "matched", {"matched_bps": model.get("matched_bps", 6500)})]:
                assets = []
                for pair, rows in bars.items():
                    spec = {"dataset": "historical", "pair": pair, "method": variant, "seed": seed,
                            "profile": profile, "start_exclusive": start, "end_inclusive": end,
                            "rules": run_rules(plan, pair, "conservative", profile)}
                    inputs = input_csv(historical_events(rows, features[pair], start, end,
                                                         variant, fit, profile, plan))
                    run = directory / "runs" / profile / (name + suffix) / pair
                    try:
                        assets.append(check_run(run, binary, spec, inputs))
                    except ValueError as exc:
                        raise ValueError(f"{profile}/{name}{suffix}/{pair}: {exc}") from exc
                groups.append(assets)
            outcomes[profile].append((name, method, seed, *groups))
        print(f"verified historical {profile}: {len(outcomes[profile])} comparisons", flush=True)
    summary = analyze(plan, outcomes)
    require(sum(map(len, outcomes.values())) == details["completed"] == details["attempted"],
            "holdout denominator mismatch")
    require(summary == read_json(directory / "holdout.json"), "historical rollup or inference mismatch")
    print(f"verified {summary['completed']} grouped historical comparisons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="?", type=Path, default=ROOT / "var/demo")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--market", type=Path)
    parser.add_argument("--same-source", action="store_true")
    args = parser.parse_args()
    try:
        if args.market:
            verify_holdout(args.bundle, args.market, args.binary)
        else:
            verify_demo(args.bundle, args.binary, args.same_source)
    except (ValueError, OSError, KeyError, StopIteration) as exc:
        print(f"verification failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
