# Initial historical freeze

- Training and validation implementation: `10d54c2`
- Frozen model bundle SHA-256: `a3be6473aedeac3addd61efa50f0035cf9db568ec891165cbc5af30c0ab961c8`
- Four expanding validation folds finished and nine final models were fitted
  before calculating any portfolio outcome in the 2025 holdout.
- Freeze output includes one fitted distribution per hypothesis and seed,
  initialization, epoch losses, actual update counts, training data identity,
  latest label timestamp, and volatility-matched passive allocation.
