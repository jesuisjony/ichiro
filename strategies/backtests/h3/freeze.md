# H3 v1 preregistration

Use the [paper spec](../../h3.md) and its costs. November and December
2025 supply history. Validate January through June 2026 continuously.
Separately replay July 1 through December 19 inclusive for the bases
only. This spent period cannot qualify a strategy.

For each rule compare base with two independent BTC filters at decision
time. Apply them to B targets and C entries. Trend requires absolute
720-hour price change divided by the sum of absolute hourly price changes
of at least 0.10. Quiet requires 720-hour hourly return volatility times
sqrt(8760) at most 60%.

Restart flat each calendar month from January through June. For each
month after January select the highest cumulative net return across all
earlier months per rule. Break ties in order base, trend, quiet. Stitch
February through June for each fixed rule and the prior-month selector.
Use the same choices under stress. Close at each split's last close.

Double fees and slippage together or delay fills one hour. Independently
scale lookback windows, numeric signal thresholds or decision cadence by
0.75 and 1.25, rounding counts to nearest even on ties. Keep the eight-hour
event and hold duration fixed. Scale the C drop multiple and regime cutoffs
together for threshold tests. B base has no tunable threshold.

Require positive validation and fresh OOS net, positive stressed and
neighbor returns, at least 30 active OOS days and a strictly positive
lower daily mean bound from the harness's seven-day block bootstrap
at 95% confidence. Report diagnostic intervals and annualize daily
Sharpe with sqrt(365). No retrospective result can clear fresh OOS.
