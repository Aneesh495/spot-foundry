# Research protocol

Freeze this protocol in Git before computing final-window returns. The target is a
positive simulated net result with positive risk-adjusted excess and a strictly
positive simultaneous grouped lower confidence bound. An open or negative gate
remains an outcome.

- **Markets.** BTC, ETH, SOL and XRP against USDT, Binance spot, hourly, 2022 to
  2025. Fix the universe ex ante within this project. Selection from surviving
  liquid assets does not support an inference about listings or future universes.
- **H1 continuation.** Directional 24-hour and seven-day returns can persist.
  Condition the forecast on realized volatility and volume expansion.
- **H2 reversal.** Large intraday moves relative to recent dispersion can mean
  revert. Condition the forecast on volume and distance from a trailing mean.
- **Placebo.** Shuffle training labels within each asset and calendar month.
  Never shuffle holdout outcomes. Use the three same independent initializations.
- **Comparisons.** Three seeds for each hypothesis crossed with five execution
  stresses give 30 price-tested comparisons. Run 15 placebo comparisons and
  trend, reversal, hold, and scheduled controls. Retain all outcomes.
- **Temporal controls.** Train only inside each expanding past fold. Purge any
  forward label crossing a training boundary. Gap the validation and frozen
  holdout windows by 72 hours or more. Signals see only closed bars. Freeze
  volatility matching from development data. Run the untouched final calendar
  year once with the recorded freeze. Do not choose a test winner for a claim.
- **Primary claim.** Test the equally weighted H1 seed ensemble under normal
  costs. Fixed 14-day circular block bootstrap draws resample shared daily
  indices across assets and comparison rows. Prespecify 95% lower bounds for
  net return and annualized daily Sharpe difference versus volatility-matched
  passive. Apply simultaneous correction to the 30 exploratory comparisons.
  Keep absolute exposure, drawdown, cancellation and fill-capacity metrics.
- **Conservative replay.** Queue priority and maker fills require observable
  evidence. Historical bars use a closed trade-price proxy plus directionally
  adverse spread/impact, explicit latency, participation limits and taker fees.
  Simulated fills are conditional on the model and do not establish actual
  executable historical prices. Synthetic depth is a separate experiment.
