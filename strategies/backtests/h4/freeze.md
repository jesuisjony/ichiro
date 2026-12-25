# Round 2 H4 v1, issue 59

RESEARCH_AND_PAPER_ONLY_HUMAN_GATED

The [manifest](manifests.sha256) has SHA-256
`79dbc500e778d80162ce46a10de344a441e8fb7f23df9b6357dbb388763ccc66`.
It pins the dated registry and each public Binance USDⓈ-M daily kline and
fundingRate history (including marks). Use all registry contracts except
PUMP. Start on 2025-12-24 UTC, the first full day after LIT listed.
This retrospective universe has survivor bias.

## Calendar

Dates are inclusive UTC. Warm up through March 14, 2026. Develop March 15
through April 30. Walk forward May–June, July–August and September 1–October 11.
Use all prior history for rolling features, restart flat each fold and
concatenate validation days. No fitting or selection. Score October 12 through
December 23 (last 20%) in one batch for both rules and all diagnostics.
This is the first H4 read. Earlier studies used overlapping history, so
a historical pass would still need prospective confirmation and human approval.

## Daily targets

At close require mean quote turnover over 30 complete days strictly above
50 million, available L-day simple close return and positive finite sample
standard deviation s of 20 daily simple returns. L = 60. Set scale to
min(1, 0.40 / (s × sqrt(365))). All unspecified weights are zero.

* H4a uses the sign of the L-day return when the 20-day sign agrees.
  Multiply by scale and divide by the eligible count.
* H4b requires six eligible contracts. Rank L-day return divided by s
  descending, breaking ties alphabetically. Buy the first three and sell
  the last three with signed scale divided by six. Drop positions whose
  sign times last settled rate exceeds 0.0005. Halve positions opposite
  BTC's L-day direction. Leave unused capacity idle.

## Accounting and decision

Use fixed unit equity. At next open retain units for same-sign exposure
within 25% of absolute target, otherwise trade the difference to target
divided by open. Mark through gaps and liquidate at each fold's final close.
Count each nonzero symbol delta once. Charge 4.5 bp plus 3 bp for signal
ADV strictly above 500 million, else 5 bp, on absolute turnover including
terminal fills at the final scheduled tier. Debit signed units times each
settlement mark times rate, midnight before trades and later events after.
Use eight-hour events and the actual four-hour schedule for ENA, HYPE,
LIT and TAO. Binance reports no June 24 04 UTC event for these four.
Do not interpolate.

Require both stitched validation and holdout to have positive additive
net for base, doubled trading costs, one extra daily fill lag, L in {45,75}
and deadband in {18.75%,31.25%}, changing one input at a time. Each base
also needs 30 days exposed after open, 100 fills and a strictly positive
lower 95% daily mean bound (10,000 circular seven-day block samples,
seed 20261220, percentile interval). Kill on any miss. Random control
multiplies each alphabetical symbol's targets by one fixed independent
sign from NumPy default_rng(59), preserving fill timing and count.
