"""Package the native replay binary and verified, redistributable demo evidence."""
import argparse
import sys
import gzip
import io
import platform
from pathlib import Path
import re
import subprocess
import tarfile

from audit import read_bounded_gzip
from campaign import read_json, source_identity
from ingest import ROOT, atomic_write
from replay import DEFAULT_BINARY, RULE_FIELDS, require


def add_entry(archive, path, payload, mode=0o644):
    info = tarfile.TarInfo(path)
    info.size, info.mode = len(payload), mode
    archive.addfile(info, io.BytesIO(payload))


def archive_bytes(callback):
    result = io.BytesIO()
    with gzip.GzipFile(fileobj=result, mode="wb", mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w|", format=tarfile.USTAR_FORMAT) as archive:
            callback(archive)
    return result.getvalue()


def publish_assets(tag, demo, output, extra):
    require(re.fullmatch(r"v0\.1\.0-preview\.\d+", tag), "supported release tag must be a preview tag")
    source = source_identity()
    tag_source = subprocess.check_output(["git", "rev-parse", tag + "^{commit}"], cwd=ROOT, text=True).strip()
    require(tag_source == source, "release tag does not point at the checked source")
    require(read_json(demo / "environment.json")["source_commit"] == source, "demo belongs to a different source")
    system, machine = platform.system(), platform.machine()
    platforms = {("Darwin", "arm64"): "macos-arm64", ("Linux", "x86_64"): "linux-x86_64"}
    require((system, machine) in platforms, "unsupported native packaging platform")
    package = "spot-foundry-" + platforms[(system, machine)]
    output.mkdir(parents=True, exist_ok=True)
    run = demo / "runs" / "depth-normal-strategy"
    rule = read_json(run / "run.json")["rules"]
    arguments = " ".join(str(rule[field]) for field in RULE_FIELDS)
    shell = ('#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\n'
             f'exec ./spot-foundry replay {arguments} < sample-input.csv\n').encode()

    def native(archive):
        add_entry(archive, package + "/spot-foundry", DEFAULT_BINARY.read_bytes(), 0o755)
        add_entry(archive, package + "/sample-input.csv", read_bounded_gzip(run / "input.csv.gz"))
        add_entry(archive, package + "/run-demo.sh", shell, 0o755)
        add_entry(archive, package + "/spot-foundry.html", (demo / "spot-foundry.html").read_bytes())
        add_entry(archive, package + "/SOURCE.txt", f"{tag}\n{source}\n".encode())
        add_entry(archive, package + "/README.md", (ROOT / "README.md").read_bytes())

    def evidence(archive):
        for path in sorted(demo.rglob("*")):
            if path.is_file():
                add_entry(archive, str(Path("demo") / path.relative_to(demo)), path.read_bytes())
        for path in extra:
            require(path.is_file(), f"missing required verification record: {path.name}")
            add_entry(archive, "checks/" + path.name, path.read_bytes())
        add_entry(archive, "SOURCE.txt", f"{tag}\n{source}\n".encode())

    atomic_write(output / f"{package}.tar.gz", archive_bytes(native))
    atomic_write(output / f"{package}-evidence.tar.gz", archive_bytes(evidence))
    if system == "Linux":
        atomic_write(output / "spot-foundry.html", (demo / "spot-foundry.html").read_bytes())
    print(f"packaged {package} for {source}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("demo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--include", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        publish_assets(args.tag, args.demo, args.output, args.include)
    except (OSError, ValueError) as error:
        print(f"packaging failed: {error}", file=sys.stderr)
        sys.exit(1)
