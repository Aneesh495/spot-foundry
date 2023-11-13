# Source walkthroughs

## 1. Verify an archive bar

Run `make ingest`. Follow the [archive checker](../research/ingest.py) through
the ZIP checksum and revision-dependent timestamp normalization. Follow the
[replay adapter](../research/replay.py) to convert an hourly close and its
volume into an event. Check coverage.json for interval gaps.

## 2. Follow a partial fill

Run `make acceptance DEMO=var/drought-example`. Jump to the liquidity drought
and open Execution. Compare the fill price and order ID against
[the tier sizing logic](../src/engine.rs), [the balanced ledger](../src/ledger.rs)
and [the independent reducer](../research/audit.py). A partial fill is
followed by an order close with an unfilled quantity.

## 3. Inspect the research freeze

Follow [the holdout commands](runbook.md). Read the [causal feature
builder](../research/model.py) and [campaign driver](../research/campaign.py).
Match the reported model's latest label clock to the training cutoff. In
the browser, import the held-out summary under Research and select a cost
profile. [Inference](../research/inference.py) pairs portfolio dates.

## 4. Recover after a rejected replay

Run `make acceptance` to exercise [semantic mutations](../research/negative.py)
against [the verifier](../research/verify.py). If production stopped before the
rollup was written, preserve the failed directory and rerun to a fresh path.
Compare inputs and source before verifying. [Detailed recovery](runbook.md)
