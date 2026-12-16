# Can public rankings predict perpetual futures returns?

## Source check

[Fomo explains its leaderboards](https://fomo.family/answers/what-are-crypto-trading-leaderboards) and [describes its perpetual futures product](https://fomo.family/perpetual-futures). A general trading ranking can mix spot and derivatives. The public documentation reviewed does not establish a downloadable history of perps-only ranks, constituent changes and publication times.

[pump.fun offers perpetual futures](https://pump.fun/perps). A market page or a public callout does not establish a historical ranking of traders. I could not verify an official point-in-time trader ranking archive for this product.

Neither source currently supports a defensible historical rank signal in this study. No leaderboard performance is claimed. The [Phoenix backtest](../strategies/backtests/v0.1/2026-11-15-phoenix-majors/report.md) remains a separate experiment.

## Prospective paper study

Hypothesis: a change in the direction favored by a ranked cohort predicts the next completed interval better than broad market momentum. Rank by realized performance separately from turnover. Use only platform-published, anonymized group statistics. If a venue only publishes names, rankings or individual positions, leave the directional observation missing.

Record venue, instrument, rank definition, observation window, publication time, first collection time, eligible universe, aggregate direction and missing-data reason. Preserve revisions as new observations. Retain disappearing cohorts and discontinued markets in the evaluation. Reject spot-only records and mixed instruments. Never infer an earlier cohort from a later ranking.

Before collecting outcomes, freeze the observation calendar, market universe, baseline, scoring rules and exclusions. Evaluate only after both publication and collection. Apply the same delay, costs, funding and liquidity assumptions to the signal, a broad momentum baseline and a time-shuffled control. Keep experiments separate by venue. Report coverage, win rate, maximum drawdown and percentage PnL on unseen windows with uncertainty grouped by date. Publish negative results. Do not reopen the Phoenix holdout or connect the study to execution.

## Offline replay audit for issue #39

The [manifest directory](../data/manifests/) contains only the Phoenix study. Neither Fomo nor pump.fun has a verified historical perps cohort series here. Binance open interest measures outstanding contracts, so its changes alone cannot identify a ranked cohort's direction. Even a complete five-minute archive leaves publication and first receipt unknown. No eligible historical rank windows remain for a return estimate.

The [timing test](../tests/test_observations.py) compares three synthetic observations over ten decisions with a maximum event age of four time units. Publication alone gives 9 eligible decisions. Waiting for measured receipt gives 3. One observation expires before its first eligible decision. This demonstrates a possible coverage bias. It estimates neither actual feed latency nor profitability.

Run `.venv/bin/python -m pytest tests/test_observations.py tests/test_archive_quality.py` after verification. For each series, pass event time, publication time, aggregate value and first receipt per revision to `as_received` in that order. Use one UTC time unit throughout. A decision simultaneous with receipt must wait. Older revisions arriving out of order cannot undo newer ones. Leave missing observations unavailable.

The separate [frozen Phoenix results](viability-2026-11.md) have negative net holdout expectancy in all four traded variants, despite beating random entry on point estimates. Two other variants had no trades. These related trials share a window and cannot establish independent replication or validate ranks. No holdout was reopened. A fresh evaluation requires timestamped aggregate cohorts and a separately frozen unseen period under the prospective protocol above.
