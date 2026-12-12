# Frozen holdout findings

The primary 2025 continuation ensemble failed the profitability criteria.
Its equally weighted daily seed returns compounded to **−3.70%** over
365 paired UTC days. Excess annualized Sharpe was **−1.15**. The lower
bounds were **−11.44%** net return and **−2.90** excess Sharpe. The passive
allocation was chosen on development data. Its realized daily volatility
was 0.38%, versus 0.18% for the strategy. The volatility match did not
carry forward.

| Method | Variants | Positive net | Cleared gate | Net range |
| --- | ---: | ---: | ---: | ---: |
| Continuation | 15 | 5 | 0 | −7.11% to +0.36% |
| Reversal | 15 | 3 | 0 | −0.12% to +0.48% |
| Shuffled labels | 15 | 0 | 0 | −9.75% to 0.00% |
| Hold | 5 | 0 | 0 | −6.13% to −4.70% |
| Scheduled exposure | 5 | 0 | 0 | −12.97% to −12.04% |
| Trend | 5 | 0 | 0 | −16.21% to −13.10% |
| Mean reversion | 5 | 0 | 0 | −20.58% to −18.40% |

Independent replay checked 520 sleeve traces underlying 65 portfolio
comparisons. All five scenarios remain in the report. The output retains
fees, filled notional, no-trade and unfilled proportions, drawdown and
mean exposure. Filled notional describes activity under the declared
participation cap. The profile lacks an empirically calibrated capacity
frontier, actual historical spreads, and historical USDT/USD variation.

The archive included 192 valid provider checksums and 140,248 full
observations. Each pair had 35,062 bars and two missing full intervals,
including one truncated source interval on March 24, 2023. The fixed
surviving market universe leaves listings risk outside the study.

The initial run used an Apple M2 and 16 GB RAM, with Rust 1.88.0 and Python
3.14.2. Acquisition took 19.5 seconds with the local ZIP cache. Training
took 16.6 seconds for 45 real fits, including four expanding folds and
a final freeze. Holdout production took 51.8 seconds. Independent
verification and browser checks ran separately. See the [freeze record](freeze.md).

The archive-derived figures in this document are attributed to
[Binance Vision](https://data.binance.vision/) under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
