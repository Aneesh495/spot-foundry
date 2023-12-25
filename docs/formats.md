# Market and replay formats

## Market clock

The archive timestamp unit is milliseconds through 2024 and microseconds from
2025. An engine timestamp is the exclusive UTC end of a full hour, expressed
as integer seconds. Sequence is the derived hour index, clock / 3600 − 1. It
does not carry an exchange-feed sequence identity. The truncated March 24,
2023 source interval is excluded from complete bars and annotated in coverage.
An identical immediate duplicate is logged and ignored. A conflict, reordered
event or malformed time fails replay.

## Native input

```text
clock,sequence,reference,volume,quote_rate,bid,ask,top,second,active,target
```

| Field | Unit |
| --- | --- |
| clock, sequence | UTC seconds at hourly boundary, derived hour index |
| reference, bid, ask | Micro USDT per base unit |
| volume, top, second | Atoms, 100 million per base unit |
| quote_rate | Micro USD per USDT |
| active | 0 stale, 1 trading, 2 terminal delisting |
| target | Desired allocation in basis points, or −1 to hold current inventory |

A terminal close has zero price, volume, liquidity and target. It permanently
ends execution, cancels any reserve and retains base atoms at zero venue
liquidation value. Inventory hold suppresses new targets while retaining the
existing drawdown rule.

Conservative mode requires zero book fields. Synthetic depth uses aligned
best prices and a second tier three ticks worse. Both sides use the supplied
quantities. The conservative mode adds directional spread and impact before
tick rounding. A stream may contain up to one million events. Oversized and
incomplete lines are rejected.

## Journal and schema

The journal contains submit, fill, close, cancel, halt, mark and duplicate
events. Close quantity is the unfilled remainder. Cancel quantity is the
original order size. Balances are post-event. Available and reserved balances,
venue flows, fees and funding sum to zero independently for base and quote.
Each fee debits USDT. An inactive clock carries the last observed mark and
quote currency rate.

Schema 1 binds compressed files with a top-level SHA-256 manifest and raw
inputs and traces with per-run hashes. The verifier checks invariants and
exact Rust replay. A partial bundle lacks its completion metadata and fails
verification. Changes to the wire format require versioned readers.

## Observed depth wire profile

The observed profile samples at whole UTC seconds. Sequence is clock − 1 and
latency is measured in seconds. Native event sequencing and receipt-time
filtering occur in the historical input adapter. The additional tier fields
are explicit prices and displayed size by side.

```text
clock,sequence,reference,volume,quote_rate,bid,ask,bid_size,ask_size,active,target,bid_next,ask_next,bid_next_size,ask_next_size
```

A stale observed row has no reference or book. A fresh observation contains
two strictly ordered tick-aligned levels per side. The midpoint marks equity.
A fill uses the appropriate resting offer or bid with a displayed-size
haircut and protected side, on an eligible later clock.
