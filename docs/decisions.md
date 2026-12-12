# Architecture decision records

## ADR 01 · Stream a bounded protocol

The engine reads CSV on stdin and emits an append-only journal. A small
process boundary allows independent consumers and byte comparison. Bounded
lines and record counts limit malformed input exposure. The launcher
retains stderr and atomically installs successful output files.

## ADR 02 · Balance each asset independently

Use integer quote micros and base atoms and balance each currency across
funding, free, reserved, venue, and fee accounts. This keeps fractional
balance entries and fees auditable independently of benchmark marks.
Quote is the fee asset for the implemented venue assumptions.

## ADR 03 · Use coarse observable market inputs

Hourly bars offer economical coverage across several regimes. An order
submitted at one close can first execute after a later observation. The
archive close anchors an adverse price proxy with participation limits.
The model cannot establish the historical order book or hidden liquidity.

## ADR 04 · Isolate generated book depth

Synthetic touch and second tier are supplied with explicit quantities
and are independently repriced. This exercises partial and immediate
limit protection without supposing an observed maker queue. Historical
replay has a separately chosen cost rule.

## ADR 05 · Use protected IOC execution

Keep one in-flight order and reserve its worst configured execution
price plus fees. On arrival consume available tiers, then release the
unfilled reserve. This limits portfolio races and simplifies audit at
the cost of absent persistence and priority simulation.

## ADR 06 · Suspend trading at gaps

Explicit inactive events and derived missing-clock gaps cancel orders
and prevent new execution. Carry the last visible mark when the feed is
offline and tag the valuation. Using future quotes to fill through the
gap would bias the strategy.

## ADR 07 · Give each pair an isolated sleeve

Allocate equal starting quote balances, removing capital contention from
a portfolio comparison. Combine valuations on matching UTC dates. Shared
exposure and cross-venue transfer settlement require separate venue profiles.

## ADR 08 · Freeze the final time window

Prespecify markets, seeds, comparisons, costs and dates. Finish fit and
write its digest before calculating final outcomes. Rolling development
records model updates and labels. This supports sequential reproducibility.
An externally administered blind freeze remains outside the preview.

## ADR 09 · Use seeded regime location and residual scale

Three volatility states give a compact uncertainty model. Separate features
represent continuation and reversal. Original initial weights and update
counts are recorded. Estimated scale uses shrunk training residuals and
needs independent forecasting calibration before stronger claims.

## ADR 10 · Resample dates in paired blocks

Circular 14-day blocks keep nearby observations and all assets joint.
The primary test and multiple search comparisons have different tail
allocations. With 2,000 draws the most stringent adjusted tails have
limited resolution.

## ADR 11 · Verify economic semantics and exact output

The Python reference checks eligible prices, quantity, reserve movements,
fees, timestamps and marks before exact Rust replay. Mutated evidence can
remain hash-consistent and still fail the semantic check. Names and file
digests are checked as a separate layer.

## ADR 12 · Distribute an offline terminal and native replay

Embed verified synthetic evidence and original frontend code in one HTML
file. Browser inspection needs no accounts, servers or network. Release
runners package tested binaries and compare the trace to the source fixture
after extraction. Historical inputs stay in the local acquisition workflow.
