# Reproduction and recovery

## Main commands

```sh
make doctor
make acceptance DEMO=var/replay-1
make verify-ledger BUNDLE=var/replay-1
make bench REPEATS=3
make ingest MARKET=var/data ARCHIVE=var/zip-cache
make replay-market MARKET=var/data
make train MARKET=var/data TRAIN=var/dev-1
make holdout MARKET=var/data TRAIN=var/dev-1 HOLDOUT=var/oos-1
make verify-holdout MARKET=var/data HOLDOUT=var/oos-1
make stress MARKET=var/data TRAIN=var/dev-1
```

Open the HTML in the demo directory. Install Playwright 1.63.0 and Chrome to
execute `make browser DEMO=var/replay-1 REPORT=var/oos-1/holdout.json`, with
`NODE_PATH` resolving Playwright. Omit REPORT for an offline synthetic check.

Acquisition uses four workers, file size limits, provider checksums, an 8 MB
per-pair compressed budget and 32 MB total. Keep at least 600 MB of filesystem
headroom. Historical evidence and inputs used about 210 MB in the original run.
Use bounded workspace output paths and account for unrelated project copies
when checking local storage. No special hardware is needed.

## Recovery

1. Preserve a failed or interrupted run directory. Start a retry at a fresh
   output path and retain the original exit status or stderr. A directory
   missing its rollup has incomplete evidence.
2. Run acquisition again after a network failure. Cache entries are reused
   only if they match the current provider checksum. A changed archive
   revision can invalidate the input identity. Truncated intervals remain
   explicit gaps rather than being filled.
3. If the verifier rejects evidence, compare its source and input hashes
   before rebuilding. Its failure includes the rejected invariant or replay
   mismatch. Run the source at the release tag before comparing binaries.
4. Compare downloaded release asset bytes to `SHA256SUMS`. Run
   `make release TAG=...` locally only to package the checked tag. The hosted
   tag workflow performs publication.

The packages target Ubuntu 24.04 x86-64 and macOS Apple Silicon. The offline
terminal uses canvas, a file picker and HTML form controls.
