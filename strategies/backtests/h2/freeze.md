# H2a v1 | Cross-venue funding carry

Test whether a trailing settlement gap persists long enough to cover two
round trips. Register one rule. No selection or retuning after validation.

## Universe

Match same-name Binance USDⓈ-M USDT perpetuals onboarded by July 1 to
Hyperliquid native perpetuals. Exclude meme assets including DOGE and
non-crypto exposure. PUMP denotes the platform token. The registry also
covers comparison majors that never clear the liquidity filter.

Use the sorted candidate list in `universe.json`. The public API screen
in `screen.py` keeps only complete hourly Hyperliquid series that exceed
the registry minimum at least once from August onward. See `screen.txt`
for each exclusion. Incomplete means the returned timestamps do not match
the full grid. Never fill missing bars or settlements. This screen and
current listing metadata introduce survivor bias. Future liquidity can
affect the fixed normalization but cannot trigger an earlier trade.

Require both venues above the registry minimum at each signal close.
Compute trailing average daily turnover over 720 complete hours, using
volume times close on Hyperliquid. Use the same history for slippage tiers.

## Rule and execution

At the first completed bar in each split and every 48 hours thereafter,
compare the sums of actual funding over the last 72 hours including the
current bar's opening settlement. Short the higher rate and buy the lower
if the absolute gap exceeds 5 bps. Otherwise exit. Hold targets between
reviews, with zero exposure whenever either venue fails liquidity.
Give each pair equal fixed weight and split it equally across legs.
Leave inactive shares idle.

Use Sprint 1 hourly target rebalancing at the next open and close out at
the final close. Outgoing positions settle first. Hyperliquid settles
hourly. Binance settles every eight hours except ENA, HYPE, LIT and PUMP
in this universe, which settle every four. Use settlement marks where
available and the open otherwise. Treat quote currencies at parity.
Charge 4.5 bps taker on each venue per fill plus deep/thin slippage of
3/5 bps on Binance and 4/6 on Hyperliquid. Assume 0 bps margin transfer
with both venues prefunded. Basis PnL sums both legs' price returns.

## Evaluation

Use half-open UTC ranges in 2026. Warm from July 1, train August 1 to
October 1, validate October 1 to November 1 and score November 1 to
December 23 once. Roll 42 training days and 14 test days through August
to October. Start each split and fold flat with prior feature history.

Require positive validation and OOS net returns, positive OOS separately
with doubled fees and slippage, an extra hour of delay and each ±25%
change to lookback, threshold or cadence. Require at least 30 active OOS
days and a positive lower bound on the Sprint 1 seven-day block bootstrap
95% interval for daily mean net return. Use additive returns and daily
Sharpe annualized over 365 days.
