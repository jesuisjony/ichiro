# Round 2 H4 v1 • FAIL

Neither rule qualifies for a frozen paper benchmark. Trials 19–28 cover
the bases and their parameter neighbors. We committed the [freeze](freeze.md)
and [input hashes](manifests.sha256) at 718beea before scoring the last
73 days once for H4. The dates overlap earlier research, including H3.
They cannot establish prospective performance.

| Rule | Validation net | Holdout net | Holdout daily mean 95% interval (bp) | Holdout max drawdown |
|---|---:|---:|---:|---:|
| H4a trend | +27.85% | +10.64% | −11.70 to +44.20 | 5.50% |
| H4b relative strength | +25.21% | −3.00% | −24.43 to +19.00 | 8.22% |

H4a survived all cost, delay and parameter checks. Both validation and
holdout intervals include zero. The next useful test would collect more
independent trend regimes under unchanged rules. Retuning the deadband
on this sample cannot resolve that uncertainty.

H4b lost 1.69% gross before trading costs took another 1.29 percentage
points. A one-day delay or a 75-day ranking window reversed the net sign.
Both intervals include zero. Retire this ranking rule. A future study
could test rank persistence across decision dates before adding exposure.

## Reproduction

From the repository root run `./scripts/verify.sh`, then
`.venv/bin/python -m strategies.backtests.h4.data` to fetch public inputs
and verify hashes. Replaying `.venv/bin/python -m strategies.backtests.h4.study`
reproduces the spent sample. It cannot create another unseen test.

[Results](results.csv) report fractions of fixed unit equity and daily
statistics. These portfolios have no stop-defined R. Mean, win rate and
losing streak use all calendar days. Trades count symbol fills, including
partial adjustments. [Base fills](fills.csv) record normalized changes.
The random control preserves timing by flipping whole symbol histories.
[Gate checks](gates.txt) use the stitched validation and separate holdout.
