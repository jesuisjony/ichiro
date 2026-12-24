# H1 v1 | Hyperliquid hourly funding

Use UTC half-open ranges in 2026. Warm from July 1, train August 1 to October 1,
validate October 1 to November 1 and score November 1 to December 23 once.
Run rolling 42-day training and 14-day test folds on August through October.
Start each split and test flat. Use prior history for features only.
Decide at the first completed bar of each split and every cadence thereafter.
Hold targets between decisions. Require both registry names (BTC and ETH)
above the registry minimum every signal hour using trailing complete 30-day
turnover. Go flat otherwise. The pair has survivor bias.

- H1a. Compare trailing 72-hour funding sums. Long lower and short higher
  with equal weights if the absolute difference exceeds 1 bp. Review every 48 hours.
- H1b. Same rule with a 5 bp dispersion threshold.
- H1c. Every 12 hours compare each current hourly funding rate to the preceding
  168 hours excluding current. Short above its 96th percentile after a positive
  12-hour close return. Long below its 4th after a negative return. Otherwise
  exit. Keep equal fixed shares across names. Price window stays fixed.

Use Sprint 1 simulate with next open fills, outgoing hourly settlements,
open as missing mark proxy, 4.5 bps taker and 4/6 bps deep/thin slippage.
Use additive returns and daily Sharpe annualized with 365 days.
Require positive validation and OOS, positive OOS under each independent
stress (double trading costs, one more bar delay, ±25% each on lookback,
threshold in bps or tail probability, and cadence), positive lower bound
of the Sprint 1 seven-day block 95% daily interval and at least 30 active
OOS days. Report all variants without retuning.
