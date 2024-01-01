# Historical diagnostics

The original frozen 2025 comparison files retain their source and outcomes.
The diagnostics below exercise data fidelity and venue behavior outside that
statistical gate. Raw and reconstructable market evidence stays local.

## Trade-to-bar reconciliation

Eight checksum-verified Binance Vision daily archives cover the four study
pairs on 2023-03-24 and 2025-01-01. All **184** complete hourly bars matched
open, high, low, close, base volume and trade count from **7,799,464** raw
trades. The hourly gaps during the March outage had no printed trades.
The two samples exercise the millisecond and microsecond archive variants.
These are separate provider files from the same venue.
[Binance Vision](https://github.com/binance/binance-public-data/) ·
[Official outage notice](https://www.binance.com/en/support/announcement/detail/813a31506e9f478ea8c1058b425df87a)

```sh
make trade-audit MARKET=var/market
make verify-trade-audit MARKET=var/market
```

## Observed depth

A private sample from CryptoHFTData carries Binance BTC/USDT checkpoint
snapshots and native update IDs. Restore the snapshot, apply ordered updates,
invalidate on a native sequence gap or a crossed book, and wait for a fresh
snapshot. Book observations only use messages received by the sampled clock.
The diagnostic sets explicit expiry, fixed allocation changes, one-second
order latency, and a 0.5% displayed-depth haircut. The verifier independently
checks both tiers per side and replays the resulting orders byte for byte.
The three audited hours yielded 10,800 usable seconds, 107,323 applied
updates and 177 simulated fills, with 57 partially filled orders.

Download one hour at a time. DuckDB 1.5.5 was used to read the Parquet input.
The source archive is for personal or internal use. Keep the downloaded and
reconstructed data local under the provider's terms.
[Archive API](https://www.cryptohftdata.com/docs/rest-orderbook) ·
[Provider terms](https://www.cryptohftdata.com/terms)

```sh
mkdir -p var/book
curl --fail --silent --show-error --location --compressed --max-time 30 --max-filesize 24000000 \
  'https://api.cryptohftdata.com/v1/download?file=binance_spot/2026-11-01/00/BTCUSDT_orderbook.parquet' \
  -o var/book/BTCUSDT-2026-11-01T00.parquet
make replay-observed
make verify-observed
```

Supported diagnostic hours are 00, 01 and 02 UTC on 2026-11-01. For hours 01
and 02, change the source path and pass BOOK_HOUR, BOOK and a fresh OBSERVED
directory. These sampled taker executions establish local depth and clock
invariants conditional on the haircut. They do not establish maker queue
priority, adversarial market impact, or validity across the four-pair
campaign.

## Delisting

ALPACA/USDT ceases trading at 2025-05-02 03:00 UTC. The control holds acquired
inventory, while the other policy submits exits from the next UTC day after
the notice. Both face the same costs. At the cutoff the engine cancels
open orders, preserves residual atoms and writes them down to zero venue
liquidation value. There is no assumed future conversion payout. The
verified hold control retained **576.7 ALPACA** and the exit policy had
zero residual base.
[Binance delisting notice](https://www.binance.com/en/support/announcement/detail/0274f9d47da1437990bc13eb17b0ec99)

```sh
make replay-delisting
make verify-delisting
```

## Inspect a historical comparison

```sh
make export-review COMPARISON=continuation-137 PAIR=BTCUSDT AUDIT_END=2025-05-08
```

Open **Research → Import run review**. Switch among all five cost profiles
and inspect fills, cancellations or stale marks for the strategy or
comparator. The portfolio curves use all four funded sleeves. Each exported
pair of curves is built after repricing and exact replay of the eight
underlying sleeve traces for that profile. The export belongs to the original
holdout, including its predeclared par USDT valuation.

Archive-derived Binance figures are attributed under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
