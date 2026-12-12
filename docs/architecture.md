# Architecture

![Architecture](diagrams/01-system.svg)

The Rust engine reads hourly events and allocation targets and emits an
append-only paper journal. Python handles verified acquisition, causal
features, fit and inference. The browser reads verified synthetic output
and can display a local historical rollup. The three trust boundaries are
historical archives, generated fixtures, and simulated balances. The observed
depth adapter can separately reconstruct checkpointed real depth and keep
native market sequence continuity distinct from the simulator clock.

An order reserves quote for a buy or base for a sell. One protected order
can remain in flight for the configured latency. At arrival the simulator
attempts top and second tier, subject to price protection, size, lot,
participation and buy-side exposure. Gaps and outages cancel existing
orders. An inactive mark uses the last observed reference. A drawdown latch
switches to exit-only targets. Exposure can drift after entry. Recovery
and liquidation always pass through the same cost model.

Each asset has one funded sleeve. Portfolio inference aligns their
valuations by UTC date. Labels and each development window have bounds
before final training. Independent Python verification checks interpreted
economics. A Rust replay must also reproduce the exact trace.

## Editable models

Run `make docs` to regenerate all SVG renders.

| View | Editable source |
| --- | --- |
| [System](diagrams/01-system.svg) | [DOT](diagrams/01-system.dot) |
| [Acquisition](diagrams/02-archive.svg) | [DOT](diagrams/02-archive.dot) |
| [Historical timing](diagrams/03-clock.svg) | [DOT](diagrams/03-clock.dot) |
| [Order lifecycle](diagrams/04-order.svg) | [DOT](diagrams/04-order.dot) |
| [Double entry](diagrams/05-ledger.svg) | [DOT](diagrams/05-ledger.dot) |
| [Execution modes](diagrams/06-execution.svg) | [DOT](diagrams/06-execution.dot) |
| [Risk latch](diagrams/07-risk.svg) | [DOT](diagrams/07-risk.dot) |
| [Training](diagrams/08-training.svg) | [DOT](diagrams/08-training.dot) |
| [Inference](diagrams/09-inference.svg) | [DOT](diagrams/09-inference.dot) |
| [Browser](diagrams/10-browser.svg) | [DOT](diagrams/10-browser.dot) |
| [Verification](diagrams/11-verification.svg) | [DOT](diagrams/11-verification.dot) |
| [Release](diagrams/12-release.svg) | [DOT](diagrams/12-release.dot) |
