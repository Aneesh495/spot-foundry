# Spot Foundry

Simulation-only spot strategy research with a deterministic Rust execution engine,
Python research workflows, and an offline browser terminal. Replay historical bars
with conservative costs or a synthetic market with controlled depth. Audit the
paper ledger independently.

## Demo

Use Rust 1.88+, Python 3.11+, Git and Make on macOS or Linux.

```sh
make bootstrap
make acceptance
open var/demo/spot-foundry.html  # macOS
```

On Linux, open the same file in a browser. No server, account or network request
is required. Jump to the liquidity drought, change the fee profile, scrub with
the arrow keys and open the execution log. The native packages include
`run-demo.sh` to reproduce the packaged trace directly.

## Historical campaign

This uses Binance Vision hourly spot archives for BTC, ETH, SOL and XRP against
USDT, 2022–2025. Review the [dataset terms](https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md)
before acquisition. The data are separately licensed under CC BY-NC-SA 4.0.
Normalized data, models and detailed market traces stay local.

```sh
make ingest
make replay-market
make train
make holdout
make verify-holdout
```

Open `var/holdout/holdout.json` through **Research → Import holdout report**.
`make stress` repeats the four perturbations against the saved freeze.
Run `make export-review` to produce a selected historical comparison with
full-year equity, a seven-day sleeve audit, and source hashes. Import
`var/holdout-review.json` on the same tab.
`make bench` times eight synthetic run variants per repetition. Use a fresh
output directory to preserve an existing run.

## Preview status

The primary profitability gate failed. Historical execution uses a closed
trade-price proxy with costs and latency. A separate historical depth pilot
replays native Binance update IDs and displayed liquidity. A real ALPACA
delisting has a verified terminal valuation. Multiyear depth, historical
maker queues, USD depegs and multi-venue transfers remain open.

[Historical diagnostics and reproduction](docs/follow-up.md)

- [Research protocol](docs/research-plan.md) and [holdout findings](docs/findings.md)
- [Architecture](docs/architecture.md), [formats](docs/formats.md) and [decisions](docs/decisions.md)
- [Evidence index](docs/evidence-index.json) and [dependency and data registry](docs/registry.md)
- [Walkthroughs](docs/walkthroughs.md), [runbook](docs/runbook.md) and [release notes](docs/release-notes.md)
