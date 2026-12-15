# Can public rankings predict perpetual futures returns?

## Source check

[Fomo explains its leaderboards](https://fomo.family/answers/what-are-crypto-trading-leaderboards) and [describes its perpetual futures product](https://fomo.family/perpetual-futures). A general trading ranking can mix spot and derivatives. The public documentation reviewed does not establish a downloadable history of perps-only ranks, constituent changes and publication times.

[pump.fun offers perpetual futures](https://pump.fun/perps). A market page or a public callout does not establish a historical ranking of traders. I could not verify an official point-in-time trader ranking archive for this product.

Neither source currently supports a defensible historical rank signal in this study. No leaderboard performance is claimed. The [Phoenix backtest](../strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md) remains a separate experiment.

## Prospective paper study

Hypothesis: a change in the direction favored by a ranked cohort predicts the next completed interval better than broad market momentum. Rank by realized performance separately from turnover. Use only platform-published, anonymized group statistics. If a venue only publishes names, rankings or individual positions, leave the directional observation missing.

Record venue, instrument, rank definition, observation window, publication time, first collection time, eligible universe, aggregate direction and missing-data reason. Preserve revisions as new observations. Retain disappearing cohorts and discontinued markets in the evaluation. Reject spot-only records and mixed instruments. Never infer an earlier cohort from a later ranking.

Before collecting outcomes, freeze the observation calendar, market universe, baseline, scoring rules and exclusions. Evaluate only after both publication and collection. Apply the same delay, costs, funding and liquidity assumptions to the signal, a broad momentum baseline and a time-shuffled control. Keep experiments separate by venue. Report coverage, win rate, maximum drawdown and percentage PnL on unseen windows with uncertainty grouped by date. Publish negative results. Do not reopen the Phoenix holdout or connect the study to execution.
