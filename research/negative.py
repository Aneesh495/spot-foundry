"""Exercise the published verifier on independently resealed semantic mutations."""
import argparse
import csv
import gzip
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from campaign import read_json, write_json
from demo import manifest
from ingest import ROOT, atomic_write, digest
from replay import DEFAULT_BINARY, require

RUN = "depth-normal-strategy"


def mutate_trace(directory, action, field, transform, predicate=lambda row: True):
    target = directory / "runs" / RUN
    path = target / "trace.csv.gz"
    with gzip.open(path, "rt", newline="") as source:
        csv_rows = csv.DictReader(source)
        rows = list(csv_rows)
        fields = csv_rows.fieldnames
    chosen = next(row for row in rows if row["action"] == action and predicate(row))
    chosen[field] = transform(chosen[field])
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    payload = stream.getvalue().encode()
    atomic_write(path, gzip.compress(payload, mtime=0))
    result = read_json(target / "run.json")
    result["trace_sha256"] = digest(payload)
    write_json(target / "run.json", result)
    rollup = read_json(directory / "results.json")
    rollup[RUN] = result
    write_json(directory / "results.json", rollup)


def bad_input(directory):
    target = directory / "runs" / RUN
    path = target / "input.csv.gz"
    with gzip.open(path, "rt") as source:
        lines = source.read().splitlines()
    fields = lines[1].split(",")
    fields[-1] = "8500"
    lines[1] = ",".join(fields)
    data = ("\n".join(lines) + "\n").encode()
    atomic_write(path, gzip.compress(data, mtime=0))
    result = read_json(target / "run.json")
    result["input_sha256"] = digest(data)
    write_json(target / "run.json", result)
    rollup = read_json(directory / "results.json")
    rollup[RUN] = result
    write_json(directory / "results.json", rollup)


def omit_rollup(directory):
    path = directory / "results.json"
    data = read_json(path)
    del data[RUN]
    write_json(path, data)


def wrong_source(directory):
    path = directory / "environment.json"
    data = read_json(path)
    data["source_commit"] = "f" * 40
    write_json(path, data)


def controls(bundle, binary, output):
    with tempfile.TemporaryDirectory(prefix="controls-", dir=output.parent) as temp:
        root = Path(temp)
        invalid_engine = root / "reject-replay"
        invalid_engine.write_text("#!/bin/sh\nexit 23\n")
        invalid_engine.chmod(0o700)
        probes = [
            ("fee-omitted", lambda d: mutate_trace(d, "fill", "fee", lambda _: "0"),
             "fill fee mismatch", True, binary),
            ("perfect-queue", lambda d: mutate_trace(d, "fill", "quantity", lambda _: "900000000"),
             "exceeded independently priced capacity", True, binary),
            ("fake-equity", lambda d: mutate_trace(d, "mark", "equity", lambda x: str(int(x)+1)),
             "mark-to-market equity mismatch", True, binary),
            ("stale-reference", lambda d: mutate_trace(d, "mark", "reference", lambda x: str(int(x)+1),
                                                        lambda row: row["reason"] == "stale"),
             "stale or unavailable reference", True, binary),
            ("missing-result", omit_rollup, "rollup omitted", True, binary),
            ("wrong-source", wrong_source, "source commit mismatch", True, binary),
            ("input-substitution", bad_input, "input differs from trusted source", True, binary),
            ("missing-entry", lambda d: (d/"runs"/RUN/"trace.csv.gz").unlink(), "trace.csv.gz", True, binary),
            ("corruption", lambda d: (d/"runs"/RUN/"trace.csv.gz").write_bytes(b"bad"),
             "evidence manifest mismatch", False, binary),
            ("failed-replay", lambda _: None, "bounded replay failed", True, invalid_engine),
        ]
        observed = []
        for name, mutation, rejection, reseal, executable in probes:
            directory = root / name
            shutil.copytree(bundle, directory)
            mutation(directory)
            if reseal:
                write_json(directory / "manifest.json", manifest(directory))
            cmd = [sys.executable, str(ROOT / "research/verify.py"), str(directory),
                   "--binary", str(executable.resolve()), "--same-source"]
            reply = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            matches = reply.returncode == 1 and rejection in reply.stderr
            observed.append({"name": name, "expected": rejection, "exit": reply.returncode,
                             "matched": matches, "stdout": reply.stdout, "stderr": reply.stderr})
            write_json(output, {"attempted": len(probes), "completed": len(observed), "cases": observed})
            require(matches, f"{name}: wrong rejection: {reply.stderr}")
            print(f"rejected {name}: {rejection}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--output", type=Path, default=ROOT / "var/negative-results.json")
    args = parser.parse_args()
    try:
        if not args.bundle.is_dir():
            raise NotADirectoryError(f"bundle directory not found: {args.bundle}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        controls(args.bundle, args.binary, args.output)
    except (OSError, ValueError) as error:
        print(f"negative controls failed: {error}", file=sys.stderr)
        sys.exit(1)
