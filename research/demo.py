"""Produce the deterministic drought demonstration and its offline browser UI."""
import argparse
import sys
from pathlib import Path
import tempfile
import time

from audit import read_bounded_gzip
from campaign import environment, write_json
from ingest import ROOT, atomic_write, file_digest, stable_json
from replay import DEFAULT_BINARY, decode_trace, input_csv, read_plan, regimes
from replay import require, retain_run, run_rules, storage_limit, synthetic_events

SEED = 2417
METHODS = ("strategy", "matched")
MODES = ("depth", "conservative")
PROFILES = ("normal", "fees")
INITIAL_CLOCK = 1_735_689_600


def specifications(plan):
    for mode in MODES:
        for profile in PROFILES:
            for method in METHODS:
                name = f"{mode}-{profile}-{method}"
                yield name, {
                    "dataset": "synthetic", "seed": SEED, "pair": "BTCUSDT", "method": method,
                    "profile": profile, "rules": run_rules(plan, "BTCUSDT", mode, profile),
                }


def ui_model(directory, specs, outcomes):
    runs = {}
    for name, spec in specs.items():
        source = read_bounded_gzip(directory / "runs" / name / "trace.csv.gz")
        ledger, liquidity = [], {}
        for row in decode_trace(source):
            clock, seq, action, oid, side, qty, price, fee, cash, rq, base, rb, *_, cap, reason = row
            if action != "mark" or reason != "observed":
                ledger.append([clock, action, oid, side, qty, price, fee, cash, rq, base, rb, reason])
            if action == "close":
                liquidity[str(clock)] = cap
        runs[name] = {
            "method": spec["method"], "profile": spec["profile"], "mode": spec["rules"]["mode"],
            "result": outcomes[name]["result"], "ledger": ledger, "liquidity": liquidity,
            "input_sha256": outcomes[name]["input_sha256"], "trace_sha256": outcomes[name]["trace_sha256"],
            "rules": spec["rules"],
        }
    schedule = [{"start": INITIAL_CLOCK + start * 3600, "end": INITIAL_CLOCK + end * 3600,
                 "title": regimes(start)}
                for start, end in [(100, 164), (164, 188), (220, 250), (250, 290)]]
    return {"schema": 1, "dataset": "synthetic", "seed": SEED, "runs": runs, "schedule": schedule}


def render_html(model):
    def asset(file):
        return (ROOT / "web" / file).read_text()
    def embed(payload):
        return stable_json(payload).replace("<", "\\u003c")
    return (asset("index.html").replace("/* CSS */", asset("style.css"))
            .replace("/* PAYLOAD */", embed(model)).replace("/* JS */", asset("app.js"))).encode()


def manifest(directory):
    files = sorted(path for path in directory.rglob("*") if path.is_file()
                   and path != directory / "manifest.json")
    return {"schema": 1, "files": {str(path.relative_to(directory)): file_digest(path)
                                   for path in files}}


def generate(directory, binary):
    plan = read_plan()
    directory.mkdir(parents=True, exist_ok=False)
    storage_limit(directory, 100_000_000)
    started = time.monotonic()
    specs = dict(specifications(plan))
    outcomes = {}
    for name, spec in specs.items():
        inputs = input_csv(synthetic_events(spec["seed"], spec["method"], plan,
                                            spec["profile"], spec["rules"]["mode"]))
        outcome = retain_run(directory / "runs" / name, spec, inputs, binary, keep_hourly=True)
        outcomes[name] = outcome
    write_json(directory / "results.json", outcomes)
    write_json(directory / "environment.json", {**environment(), "id": "drought-2417-v1",
               "attempted": len(specs), "completed": len(outcomes), "exit": 0,
               "seconds": round(time.monotonic() - started, 6)})
    if (ROOT / "web/app.js").exists():
        atomic_write(directory / "spot-foundry.html", render_html(ui_model(directory, specs, outcomes)))
    write_json(directory / "manifest.json", manifest(directory))
    print(f"wrote {len(outcomes)} synthetic replays to {directory}")


def bench(binary, repetitions):
    require(1 <= repetitions <= 20, "bench repetitions must be in [1, 20]")
    with tempfile.TemporaryDirectory(prefix="bench-", dir=ROOT / "var") as temp:
        directory = Path(temp)
        samples = []
        for index in range(repetitions):
            run = directory / str(index)
            started = time.perf_counter()
            generate(run, binary)
            samples.append(round(time.perf_counter() - started, 6))
        print(stable_json({**environment(), "runs_per_repeat": 8, "samples_seconds": samples}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var/demo")
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--bench", type=int)
    args = parser.parse_args()
    try:
        if args.bench:
            (ROOT / "var").mkdir(exist_ok=True)
            bench(args.binary, args.bench)
        else:
            generate(args.output, args.binary)
    except FileExistsError as error:
        # Existing output is kept on purpose; say how to continue instead of a traceback.
        print(f"demo: output path already exists: {error.filename}; "
              "choose a new --output directory to preserve the existing run", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        print(f"demo: {error}", file=sys.stderr)
        sys.exit(1)
