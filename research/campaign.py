"""Train, freeze and evaluate the prespecified historical spot campaign."""
import argparse
import sys
from collections import defaultdict
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time

from ingest import HOUR, PLAN, ROOT, atomic_write, file_digest, stable_json
from model import fit, group_samples, prepare, through
from replay import DEFAULT_BINARY, historical_events, input_csv, load_market, read_plan, require
from replay import retain_run, run_rules, storage_limit
from statistics import fmean

from inference import bootstrap, deviation, portfolio_returns


def write_json(path, obj):
    atomic_write(path, stable_json(obj).encode())


def read_json(path):
    require(path.stat().st_size < 20_000_000, "JSON exceeds the evidence budget")
    return json.loads(path.read_text())


def source_identity():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def environment():
    rust = subprocess.check_output(["rustc", "--version"], text=True).strip()
    return {"python": platform.python_version(), "rust": rust, "os": platform.platform(),
            "architecture": platform.machine(), "logical_cores": os.cpu_count(),
            "source_commit": source_identity(), "config_sha256": file_digest(PLAN)}


def key(method, seed):
    return f"{method}-{seed}" if seed is not None else method


def selection(plan):
    for hypothesis in plan["hypotheses"]:
        for seed in plan["seeds"]:
            yield hypothesis, seed


def simulate(location, plan, bars, features, start, end, profile, method, seed, model, binary):
    group = []
    for pair, rows in bars.items():
        spec = {
            "dataset": "historical", "pair": pair, "method": method, "seed": seed,
            "profile": profile, "start_exclusive": start, "end_inclusive": end,
            "rules": run_rules(plan, pair, "conservative", profile),
        }
        inputs = input_csv(historical_events(rows, features[pair], start, end, method, model,
                                             profile, plan))
        outcome = retain_run(location / pair, spec, inputs, binary)
        group.append(outcome["result"])
    return group


def training(directory, market, binary):
    plan = read_plan()
    directory.mkdir(parents=True, exist_ok=False)
    storage_limit(directory)
    started = time.monotonic()
    cutoff = through(plan["final_train_through"])
    bars, _ = load_market(market, plan, stop=cutoff)
    windows = {pair: prepare(rows) for pair, rows in bars.items()}
    vol = defaultdict(list)
    diagnostics = []
    initial = plan["initial_quote_micros"]
    for index, fold in enumerate(plan["folds"], 1):
        training_end = through(fold["train_through"])
        start = through(fold["validate_start"]) - HOUR * 24
        end = through(fold["validate_end"])
        require(start - training_end >= 72 * HOUR, "validation has no temporal purge")
        samples, signature, latest = group_samples(bars, windows, training_end)
        directory_fold = directory / "validation" / str(index)
        passive = simulate(directory_fold / "hold", plan, bars, windows, start, end,
                           "normal", "hold", None, {}, binary)
        _, returns = portfolio_returns(passive, initial)
        vol["hold"].extend(returns)
        diagnostic = {"fold": index, "passive_daily_vol": deviation(returns), "models": {}}
        for hypothesis, seed in selection(plan):
            name = key(hypothesis, seed)
            model = fit(samples, hypothesis, seed, signature, latest)
            assets = simulate(directory_fold / name, plan, bars, windows, start, end,
                              "normal", hypothesis, seed, model, binary)
            _, returns = portfolio_returns(assets, initial)
            vol[name].extend(returns)
            diagnostic["models"][name] = {"annualized_vol": deviation(returns) * math.sqrt(365),
                                          "net": math.prod(1 + r for r in returns) - 1}
            write_json(directory_fold / name / "model.json", model)
        diagnostics.append(diagnostic)
        print(f"development fold {index}/{len(plan['folds'])} complete", flush=True)
    samples, signature, latest = group_samples(bars, windows, cutoff)
    models = {}
    for hypothesis, seed in selection(plan):
        name = key(hypothesis, seed)
        model = fit(samples, hypothesis, seed, signature, latest)
        passive_vol = deviation(vol["hold"])
        target_vol = deviation(vol[name])
        model["matched_bps"] = min(9_000, round(9_000 * target_vol / passive_vol)) if passive_vol else 0
        model["development_daily_vol"] = target_vol
        models[name] = model
    frozen = {
        "schema": 1, "config_sha256": file_digest(PLAN), "trained_through": cutoff,
        "input_identity": signature, "windows": diagnostics, "models": models,
        "authoring_source": source_identity(),
    }
    write_json(directory / "frozen.json", frozen)
    write_json(directory / "training-process.json", {**environment(),
               "seconds": round(time.monotonic() - started, 3), "exit": 0,
               "fit_count": len(models) * (len(plan["folds"]) + 1)})
    print(f"frozen {len(models)} models at {file_digest(directory / 'frozen.json')}", flush=True)


def analyze(plan, outcomes):
    initial = plan["initial_quote_micros"]
    config = plan["bootstrap"]
    search_count = len(plan["seeds"]) * 2 * len(plan["costs"])
    comparisons, by_profile = [], {}
    for profile in plan["costs"]:
        for name, method, seed, assets, benchmark in outcomes[profile]:
            days, returns = portfolio_returns(assets, initial)
            other_days, passive = portfolio_returns(benchmark, initial)
            require(days == other_days, "unpaired dates")
            metrics = bootstrap(returns, passive, config, search_count)
            comparisons.append({
                "name": name, "method": method, "seed": seed, "profile": profile,
                "passes_positive_criteria": metrics["positive_criteria"], **metrics,
                "fills": sum(asset["counts"].get("fill", 0) for asset in assets),
                "fees_micros": sum(asset["counts"].get("fee_micros", 0) for asset in assets),
                "orders": sum(asset["counts"].get("submit", 0) for asset in assets),
                "unfilled_orders": sum(asset["counts"].get("unfilled_orders", 0) for asset in assets),
                "cancellations": sum(asset["counts"].get("cancel", 0) for asset in assets),
                "no_trade_fraction": (sum(asset["no_trade_marks"] for asset in assets)
                                      / sum(asset["counts"]["mark"] for asset in assets)),
                "filled_notional_micros": sum(asset["filled_notional_micros"] for asset in assets),
                "mean_exposure_bps": fmean(asset["mean_exposure_bps"] for asset in assets),
                "worst_asset_drawdown_bps": max(asset["max_drawdown_bps"] for asset in assets),
                "net_micros": sum(asset["net_micros"] for asset in assets),
            })
            if method == "continuation":
                by_profile.setdefault(profile, []).append((returns, passive))
    constituent = by_profile["normal"]
    primary = bootstrap([fmean(tick) for tick in zip(*(item[0] for item in constituent))],
                        [fmean(tick) for tick in zip(*(item[1] for item in constituent))], config, 1)
    return {"schema": 1, "decision": "positive" if primary["positive_criteria"] else "failed",
            "primary": primary, "comparisons": comparisons, "prespecified_alpha": search_count,
            "attempted": len(comparisons), "completed": len(comparisons)}


def evaluate(directory, market, frozen_path, binary, stress_only=False):
    plan = read_plan()
    frozen = read_json(frozen_path)
    require(frozen["schema"] == 1 and frozen["config_sha256"] == file_digest(PLAN), "wrong frozen protocol")
    start = through(plan["holdout_start"]) - 24 * HOUR
    end = through(plan["holdout_end"])
    require(start - frozen["trained_through"] >= 72 * HOUR, "frozen holdout gap violated")
    directory.mkdir(parents=True, exist_ok=False)
    storage_limit(directory)
    began = time.monotonic()
    bars, provenance = load_market(market, plan)
    windows = {pair: prepare(rows) for pair, rows in bars.items()}
    _, train_identity, latest = group_samples(bars, windows, frozen["trained_through"])
    require(frozen["input_identity"] == train_identity and latest <= frozen["trained_through"],
            "evaluation archive differs from frozen training input")
    shutil.copyfile(frozen_path, directory / "frozen.json")
    write_json(directory / "coverage.json", provenance)
    outcomes = {}
    for profile in plan["costs"]:
        if stress_only and profile == "normal":
            continue
        location = directory / "runs" / profile
        outcomes[profile] = []
        for method, seed in [*selection(plan), ("hold", None), ("scheduled", None), ("trend", None), ("mean", None)]:
            name = key(method, seed)
            model = frozen["models"].get(name, {})
            require(not model or model["latest_label_clock"] < start, "model includes future labels")
            assets = simulate(location / name, plan, bars, windows, start, end, profile, method, seed, model, binary)
            passive = simulate(location / (name + "-matched"), plan, bars, windows, start, end, profile,
                               "matched", seed, {"matched_bps": model.get("matched_bps", 6_500)}, binary)
            outcomes[profile].append((name, method, seed, assets, passive))
        print(f"held-out {profile}: {len(outcomes[profile])} comparisons executed", flush=True)
    if not stress_only:
        result = analyze(plan, outcomes)
        write_json(directory / "holdout.json", result)
        print(f"primary decision {result['decision']}, net {result['primary']['net']:.3%}, "
              f"excess Sharpe {result['primary']['excess_sharpe']:.3f}", flush=True)
    write_json(directory / "process.json", {**environment(), "seconds": round(time.monotonic() - began, 3),
               "exit": 0, "workload": "stress" if stress_only else "holdout",
               "attempted": 52 if stress_only else 65, "completed": sum(map(len, outcomes.values())),
               "frozen_sha256": file_digest(frozen_path)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["train", "holdout", "stress", "replay-market"])
    parser.add_argument("--market", type=Path, default=ROOT / "var/market")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--frozen", type=Path, default=ROOT / "var/train/frozen.json")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    args = parser.parse_args()
    try:
        output = args.output or ROOT / "var" / args.stage
        if args.stage == "train":
            training(output, args.market, args.binary)
        elif args.stage == "replay-market":
            plan = read_plan()
            start, end = through("2024-01-01"), through("2024-02-01")
            bars, provenance = load_market(args.market, plan, stop=end)
            windows = {pair: prepare(rows) for pair, rows in bars.items()}
            simulate(output, plan, bars, windows, start, end, "normal", "trend", None, {}, args.binary)
            write_json(output / "coverage.json", provenance)
        else:
            evaluate(output, args.market, args.frozen, args.binary, args.stage == "stress")
    except FileExistsError as error:
        # Output directories are created exclusively so earlier evidence is kept.
        print(f"campaign: output path already exists: {error.filename}; "
              "choose a new --output to preserve the existing run", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError as error:
        print(f"campaign: required file not found: {error.filename}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        print(f"campaign: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
