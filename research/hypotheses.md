# Hypotheses

Each hypothesis is stated so that it can fail. A test is a trial. Every trial, including a failed one or a parameter variant, gets a row in the ledger below. Thresholds are `PROPOSED` and are frozen before the first test of that hypothesis.

Shared defaults for every test unless the hypothesis says otherwise:

- Universe: Phoenix perps with at least 90 days of history and a median spread at or under 5 bp.
- Costs: the charter's cost model.
- Split: the earliest 70% of history for development, then walk-forward. The last 20% is a holdout, used once per strategy version.
- Pass bar: expectancy at or above +0.10R per trade after costs on the holdout, at least 100 trades, and a bootstrap 95% interval that excludes zero.

## H1: Wick rejection on hot markets

- Statement: on 15m bars in a hot market, a candle whose rejecting wick is at least 2x its body and whose close is back inside the prior 20-bar range, entered on the next bar against the wick, has positive expectancy.
- Data: 15m candles, hot-market flag.
- Test: event study, stop beyond the wick extreme plus 0.25 ATR, TP1 at 1R and TP2 at 2R.
- Kill: holdout expectancy below 0, or the pass bar missed on two of three walk-forward folds.
- Source: Galileo Wilson's wick scalping, `UNVERIFIED`.

## H2: Fading the top tail of pumps beats chasing them

- Statement: after a 1h return in the top 1% of the trailing 30-day distribution, a short entered on the first lower high has better expectancy in R than a long continuation entry on the same events.
- Data: 1m and 1h candles, funding.
- Test: paired comparison on the same event set.
- Kill: fade expectancy is not higher than continuation, or fade expectancy is negative.
- Source: selective pump shorting, `UNVERIFIED`.

## H3: Funding extremes as a filter

- Statement: adding "skip longs when the funding rate is above its 90th percentile, and skip shorts when it is below its 10th" improves the expectancy of H1 and H2 without cutting the trade count by more than half.
- Data: Phoenix funding history.
- Kill: no improvement on the holdout.

## H4: A no-trade filter reduces drawdown

- Statement: skipping all entries when realized volatility is below its 20th percentile, or when spread is above 2x its median, lowers maximum drawdown by at least 20% and keeps at least 80% of expectancy.
- Kill: either condition fails.
- Source: "sometimes the best trade is no trade," `UNVERIFIED`.

## H5: A consecutive-loss cooldown improves the equity curve

- Statement: pausing 24h after 3 consecutive losses improves the ratio of return to max drawdown compared with no pause.
- Test: apply to the H1 and H2 trade lists. Compare against random pauses of the same total length.
- Kill: not better than random pauses.

## H6: A trade budget prevents overtrading

- Statement: capping entries at 4 per 24h per market keeps at least 90% of net PnL and cuts costs by at least 25%.
- Kill: either condition fails.

## H7: Hot-market detection leads volatility

- Statement: the data-defined hot flag (`volume_zscore_24h >= 2` and `realized_vol_pct_30d >= 70`) predicts above-median realized volatility over the next 4h, with a hit rate at or above 60%.
- Kill: hit rate below 55% on the holdout.

## H8: Liquidation cascades continue

- Statement: after liquidations exceeding the 95th percentile of 5m notional, price continues in the cascade direction for 15 to 60 minutes often enough to give positive expectancy for a momentum entry with a 1 ATR stop.
- Data: Phoenix liquidation history.
- Kill: holdout expectancy below 0.

## H9: Session timing

- Statement: H1 entries during the 13:00 to 17:00 UTC overlap have higher expectancy than entries outside it.
- Kill: no difference in the bootstrap interval.

## Trial ledger

Append rows. Do not edit earlier rows.

| Date | Hypothesis | Strategy version | Data range | Trials used | Result | Report |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-11-15 | H1 (S1, H4 off) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 1 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | H1+H4 (S1, H4 on) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 2 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | S3 (H4 off) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 3 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | S3+H4 (H4 on) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 4 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | S4 (H4 off) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 5 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | S4+H4 (H4 on) | v0.1 | Phoenix SOL/BTC/ETH 2026-02-01 to 2026-11-15, holdout last 20% | 6 | pending | strategies/backtests/v0.1/ |
| 2026-11-15 | H1 (S1, H4 off) | v0.1 | result for trial 1 | 1 | FAIL: holdout n=73, -0.279R, CI [-0.452, -0.096] | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-11-15 | H1+H4 (S1, H4 on) | v0.1 | result for trial 2 | 2 | FAIL: holdout n=58, -0.268R, CI [-0.475, -0.054] | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-11-15 | S3 (H4 off) | v0.1 | result for trial 3 | 3 | FAIL: holdout n=36, -0.115R, CI [-0.487, +0.282] | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-11-15 | S3+H4 (H4 on) | v0.1 | result for trial 4 | 4 | FAIL: holdout n=32, -0.044R, CI [-0.453, +0.387] | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-11-15 | S4 (H4 off) | v0.1 | result for trial 5 | 5 | INCONCLUSIVE: 1 signal, 0 trades | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-11-15 | S4+H4 (H4 on) | v0.1 | result for trial 6 | 6 | INCONCLUSIVE: 1 signal, 0 trades | strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md |
| 2026-12-23 | Hyperliquid H1a carry | v1 | BTC/ETH hourly, OOS Nov 1 to Dec 23 exclusive | 7 | FAIL, OOS -4.4750% | strategies/backtests/h1/postmortem.md |
| 2026-12-23 | Hyperliquid H1b dispersion | v1 | BTC/ETH hourly, OOS Nov 1 to Dec 23 exclusive | 8 | FAIL, OOS -0.8647% | strategies/backtests/h1/postmortem.md |
| 2026-12-23 | Hyperliquid H1c extremes | v1 | BTC/ETH hourly, OOS Nov 1 to Dec 23 exclusive | 9 | FAIL, OOS -0.1392% | strategies/backtests/h1/postmortem.md |
| 2026-12-23 | H2a cross-venue carry | v1 | Binance and Hyperliquid hourly, OOS Nov 1 to Dec 23 exclusive | 10 | FAIL, OOS -0.2283% | strategies/backtests/h2/postmortem.md |
| 2026-12-24 | H3 B-filter base | v1 | Feb to Jun walk-forward +39.0272% | 11 | INCONCLUSIVE, no fresh OOS | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 B-filter trend | v1 | Feb to Jun walk-forward +1.4591% | 12 | FAIL, neighbor reversal | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 B-filter quiet | v1 | Feb to Jun walk-forward +39.9068% | 13 | INCONCLUSIVE, no fresh OOS | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 B-filter selected | v1 | Feb to Jun walk-forward +15.0035% | 14 | FAIL, neighbor reversal | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 C-bounce base | v1 | Feb to Jun walk-forward -11.1608% | 15 | FAIL, validation loss | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 C-bounce trend | v1 | Feb to Jun walk-forward -8.1788% | 16 | FAIL, validation loss | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 C-bounce quiet | v1 | Feb to Jun walk-forward -10.5511% | 17 | FAIL, validation loss | strategies/backtests/h3/postmortem.md |
| 2026-12-24 | H3 C-bounce selected | v1 | Feb to Jun walk-forward -8.1788% | 18 | FAIL, validation loss | strategies/backtests/h3/postmortem.md |
| 2026-12-25 | Round 2 H4a base | v1 | Oct 12 to Dec 23 holdout | 19 | FAIL, interval includes zero, +10.6400% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4a 45d | v1 | Oct 12 to Dec 23 holdout | 20 | Neighbor diagnostic, +15.9300% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4a 75d | v1 | Oct 12 to Dec 23 holdout | 21 | Neighbor diagnostic, +9.8351% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4a 18.75% band | v1 | Oct 12 to Dec 23 holdout | 22 | Neighbor diagnostic, +10.3495% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4a 31.25% band | v1 | Oct 12 to Dec 23 holdout | 23 | Neighbor diagnostic, +10.9585% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4b base | v1 | Oct 12 to Dec 23 holdout | 24 | FAIL, interval includes zero, -3.0016% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4b 45d | v1 | Oct 12 to Dec 23 holdout | 25 | Neighbor diagnostic, -2.0907% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4b 75d | v1 | Oct 12 to Dec 23 holdout | 26 | Neighbor diagnostic, +3.6196% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4b 18.75% band | v1 | Oct 12 to Dec 23 holdout | 27 | Neighbor diagnostic, -2.8103% net | strategies/backtests/h4/postmortem.md |
| 2026-12-25 | Round 2 H4b 31.25% band | v1 | Oct 12 to Dec 23 holdout | 28 | Neighbor diagnostic, -2.8213% net | strategies/backtests/h4/postmortem.md |
| 2026-12-28 | Round 3 H5 base | v1 | Final 20% of events | 29 | FAIL, 109 trades, -0.27428R, +19.4408 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 20bp | v1 | Final 20% of events | 30 | Diagnostic, 117 trades, -0.33082R, +16.2570 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 45bp | v1 | Final 20% of events | 31 | Diagnostic, 101 trades, -0.22570R, +23.7295 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 24h | v1 | Final 20% of events | 32 | Diagnostic, 109 trades, -0.28135R, +27.1074 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 72h | v1 | Final 20% of events | 33 | Diagnostic, 109 trades, -0.24973R, +39.1278 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 delay | v1 | Final 20% of events | 34 | Diagnostic, 102 trades, -0.12945R, +53.4732 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 double | v1 | Final 20% of events | 35 | Diagnostic, 109 trades, -0.40717R, +4.4408 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H5 random | v1 | Final 20% of events | 36 | Diagnostic, 109 trades, +0.00607R, -10.4412 bp | strategies/backtests/h5/postmortem.md |
| 2026-12-28 | Round 3 H6 base | v1 | Final 20% of events | 37 | INCONCLUSIVE, non-structural KILL, 35 trades, -0.57585R, -67.3358 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 z1 | v1 | Final 20% of events | 38 | Diagnostic, 63 trades, -0.50832R, -47.5480 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 z2 | v1 | Final 20% of events | 39 | Diagnostic, 21 trades, -0.39998R, -75.0280 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 3h | v1 | Final 20% of events | 40 | Diagnostic, 35 trades, -0.53230R, -66.4126 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 12h | v1 | Final 20% of events | 41 | Diagnostic, 35 trades, -0.52662R, -64.8660 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 delay | v1 | Final 20% of events | 42 | Diagnostic, 35 trades, -0.43290R, -59.0417 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 double | v1 | Final 20% of events | 43 | Diagnostic, 35 trades, -0.75319R, -82.3358 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 random | v1 | Final 20% of events | 44 | Diagnostic, 35 trades, -0.29640R, -10.0666 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-28 | Round 3 H6 placebo | v1 | Final 20% of events | 45 | Diagnostic, 34 trades, -0.20790R, -16.7519 bp | strategies/backtests/h6/postmortem.md |
| 2026-12-31 | Round 4 H8 base | v1 | Jan 2024 to Jun 2025 validation | 46 | FAIL, net 13.7909%, drawdown 14.0676% | strategies/backtests/h8/postmortem.md |
| 2026-12-31 | Round 4 H8 scale25 | v1 | Jan 2024 to Jun 2025 validation | 47 | Diagnostic, net 11.4512%, drawdown 10.9208% | strategies/backtests/h8/postmortem.md |
| 2026-12-31 | Round 4 H8 scale75 | v1 | Jan 2024 to Jun 2025 validation | 48 | Diagnostic, net 13.9779%, drawdown 14.8745% | strategies/backtests/h8/postmortem.md |
| 2026-12-31 | Round 4 H8 p70 | v1 | Jan 2024 to Jun 2025 validation | 49 | Diagnostic, net 15.1866%, drawdown 11.8361% | strategies/backtests/h8/postmortem.md |
| 2026-12-31 | Round 4 H8 p90 | v1 | Jan 2024 to Jun 2025 validation | 50 | Diagnostic, net 11.2681%, drawdown 14.4796% | strategies/backtests/h8/postmortem.md |
