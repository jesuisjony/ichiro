# H6 v1 | US spot ETF fixing reversal

[Research protocol](https://github.com/jesuisjony/ichiro/issues/65). No fitting, prospective promotion or repeated read.

## Full NYSE sessions

Use weekdays in America/New_York from 2024-01-11 for BTC and 2024-07-23 for ETH through 2026-12-23 UTC. Omit December 23 as an event so even the 12-hour path fits. Exclude these holidays and short sessions per the [NYSE schedule](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) and [January 9 closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx).
- 2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-03 2024-07-04
- 2024-09-02 2024-11-28 2024-11-29 2024-12-24 2024-12-25
- 2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19
- 2025-07-03 2025-07-04 2025-09-01 2025-11-27 2025-11-28 2025-12-24 2025-12-25
- 2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03
- 2026-09-07 2026-11-26 2026-11-27

Sort the 733 distinct dates before filtering signals. Floor the 60% and 80% indices. Validation starts October 17, 2025 and holdout starts May 22, 2026. Both symbols share these dates. Begin each history with 60 warmup sessions.

## Trade and controls

For each symbol and venue take r = ln(close at 16:00 / close at 15:00), using five-minute bars ending exactly then. Divide by sample standard deviation (ddof 1) of that window's previous 60 full-session returns, excluding today. Repeat independently with endpoints 14:00 and 15:00 for the placebo.

At |z| ≥ 1.5 take direction s = −sign(r) at the next bar open (16:00 ET for fixing, 15:00 for placebo). Allow one trade per symbol per session per rule. Distance D = entry × |r|. Exit at entry ± D in the winning or losing direction on first touch, stop first on ties. Otherwise use the open six hours after entry. Change only one parameter per neighbor, to z cutoff 1 or 2, horizon 3 or 12 hours, or entry five minutes later with unchanged signal and six hours from fill.

Hold constant entry notional. Use mean five-minute quote turnover over the preceding 30 days times 288. Skip below the lower issue tier. Deduct twice (4.5 + 3) bp above the upper cutoff or twice (4.5 + 5) bp otherwise. Double both components only for cost stress. Include funding after entry through exit, counting a barrier exit after the opening settlement. Net bp = 10000 × s × (exit − entry − sum of rate × settlement mark) / entry minus trading costs. Net R = net bp × entry / (10000 × D).

## Gates

Pool Binance trades BTC then ETH, chronological within each. Require positive mean net R in validation and holdout, holdout mean ≥ 0.10R with at least 100 trades, and a positive lower bound on the 95% percentile interval for that mean (10000 iid trade resamples, NumPy default_rng(20261228), 2.5 and 97.5 percentiles). Require positive holdout means for double costs and all five neighbors. Draw random sides at base timestamps via default_rng(65).choice([-1, 1]) in pool order. Require at least 0.10R advantage over random as the minimum economically meaningful difference. Require fixing strictly above placebo in mean holdout R or kill as non-structural. Missing evidence cannot pass. Below 100 trades is INCONCLUSIVE. Any miss prevents promotion. Shared dates limit independence. Prior family overlap requires prospective paper confirmation and Jhonny's approval even on a pass.

## Hyperliquid cross-check

Use [Tessera's Hyperliquid archive](https://huggingface.co/datasets/tessera-analytics/hyperliquid-ohlcv-1m) for August through November 2026. Aggregate only complete five-minute buckets. Missing minutes at 08–10 UTC are outside both event paths. Estimate quote turnover from minute VWAP times volume with available complete bars. Apply the same warmup and omit November 30 for incomplete follow-up. This leaves only late holdout sessions. Use the same synthetic cost schedule and hourly funding with opening price as a mark proxy. These estimates cannot gate Binance.

Sample the forward-filled rate at minute 01 for the preceding hour boundary, when the archive first reflects rate changes. Binance uses the actual settlement rate and mark.

## Input hashes

The SHA-256 of `manifests.sha256` is `91fe8ce1e5a6295e0c2642ea93af5fb1ef7e549343ba56f239e7948ff4f9f6ad`. It pins the two venue manifests. From this directory run `shasum -a 256 -c manifests.sha256`. From the repository root run `python -m strategies.backtests.h6.data` and `python -m strategies.backtests.h6.hyperliquid` in the project environment to fetch and verify the external caches. The single scoring command is `python -m strategies.backtests.h6.study`. Use published aggregates for review after scoring.
