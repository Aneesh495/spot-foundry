# Dependency, data and original-work registry

| Item | Version | Role and license |
| --- | --- | --- |
| Rust and Cargo | 1.88.0 in CI | Native simulator, Rust standard library only, Apache-2.0 or MIT |
| Python | 3.11+, original experiment 3.14.2 | Research, verifier, and packaging, standard library, PSF license |
| Chrome | Local 159.0.8154.58 | Browser evidence and canvas, separate installation |
| Playwright | 1.63.0 | Browser test driver, Apache-2.0 |
| Graphviz | Run dot -V | DOT renderer, EPL-1.0 for original renderer components |
| GitHub Actions adapters | Workflow-pinned SHAs | Source checkout and artifact transfer, MIT |
| Binance Vision | 2022-01 to 2025-12 | Hourly spot archive, CC BY-NC-SA 4.0 subject to [dataset terms](https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md) |
| Synthetic fixtures | Seed 2417, drought-2417-v1 | Original depth, outages, missing hour and quote depeg |
| Bailey et al. | Probability of Backtest Overfitting | Research on trial selection. [Paper](https://escholarship.org/uc/item/4w1110bb) |

Original project code implements the ledger, execution engine, synthetic
market, archive adapter, strategy and training code, inference, audit,
research terminal and command-line orchestration. The package has no
downloaded data, third-party charts, fonts, model weights, or runtime
packages apart from the compiled Rust standard library.
