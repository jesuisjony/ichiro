# Backtest reports

One folder per run: `strategies/backtests/<strategy-version>/<YYYY-MM-DD>-<hypothesis>/`. A report is committed whether it passes or fails.

## A report must contain

1. Strategy version and the git commit or tag it was frozen at.
2. Hypothesis id and the trial number from the ledger in [hypotheses.md](../../research/hypotheses.md).
3. Data: markets, date range, source, and the manifest hash from `data/`.
4. The split: development, walk-forward folds, holdout. State whether the holdout was touched in this run.
5. The cost model used, with each value.
6. Results on each fold and on the holdout: trade count, win rate, expectancy in R, total R, cost in R, max drawdown, return over max drawdown, longest losing streak, exposure time.
7. A bootstrap 95% interval for expectancy.
8. A baseline: the same exits on random entries with matched timing and count.
9. A verdict against the pre-stated pass bar and kill criterion: `PASS`, `FAIL`, or `INCONCLUSIVE`. No reinterpretation after the fact.
10. The trade list as a file, or a pointer to external storage if it is over 1 MB.

## Not allowed

- Picking the best variant out of many without counting each variant as a trial.
- Tuning on the holdout.
- Reporting gross results without costs.

## Run a liquid perpetual study

Run `./scripts/verify.sh` from the repository root. Use the editable install and the
[dated registry](../../data/manifests/liquid-perps-registry.json). The initial BTC
and ETH sample covers established contracts and has survivor bias. Freeze the
universe, parameters, splits and costs before scoring. Use training data for
design and validation for selection. Score OOS once per frozen version.

Fetch completed hours with public read-only requests. The end is exclusive.
For Hyperliquid, use `hyperliquid BTC` and dates within the latest 5,000 hourly
candles. Check the source, UTC range, counts and SHA-256 in `data/manifests/`.
Commit the manifest only. Stop on gaps and fetch complete data before proceeding.

```sh
.venv/bin/python -m ichiro.liquid_download binance BTCUSDT 2026-01-01 2026-05-01
```

Save this example as a study script and run it with `.venv/bin/python`.
Replace the example signal with the frozen rule. For rolling diagnostics,
pass the development bars to `walk_forward(bars, train_days, test_days)` from
`ichiro.liquid_gates` and simulate each test fold separately.

```python
from functools import partial

import pandas as pd

from ichiro.liquid import example_signal, simulate
from ichiro.liquid_gates import evaluate

bars = pd.read_parquet("data/raw/liquid/binance-BTCUSDT-2026010100-2026050100.parquet")


def run(split, *, cost=1, delay=0, lookback=1, threshold=1, cadence=1):
    history = bars.loc[bars.index < split.index[0]]
    targets = example_signal(
        pd.concat([history, split]), round(24 * lookback), 0.005 * threshold, round(4 * cadence)
    )
    return simulate(
        split, targets.loc[split.index], "binance", history=history, cost=cost, delay=delay
    )


validation = run(bars.loc["2026-03"])
print(evaluate(validation, partial(run, bars.loc["2026-04"])).report())
```

Each split starts flat. History warms the signal and trailing turnover.
The example holds targets between decisions and resets exposure to the target
at each open. The simulator charges turnover on those changes and closes at the
final close before the next settlement. It credits price changes and funding
to the outgoing bar. Positive funding costs longs. The opening price substitutes
for a missing funding mark. Hyperliquid turnover uses volume times close.
Fees and slippage are study assumptions. Returns add on a fixed base.

Keep every gate in the report. The stresses double fees and slippage, delay
fills by one bar, and vary each parameter independently by ±25%.
The 95% interval estimates mean daily net return with circular seven-day blocks.
Require a positive lower bound, positive returns in every scenario and at least
30 active OOS days. Record failures in the trial ledger and postmortem.

### Check the Dec 20 verdict

Run `.venv/bin/python -m pytest -s tests/test_liquid_gates.py -k b_filter`.
This replays the gate inputs from the Dec 20 four-hour study's `results/all.csv`.
B-filter earned 45.30% OOS but lost 8.60% in validation. The daily interval
was [-16.85, 68.96] bps. Both validation and the lower bound fail.
To recompute the interval from the original external ledger, run this with
the study's `results/` as the working directory and the editable install active.

```python
import pandas as pd
from ichiro.liquid_gates import bootstrap_bps

ledger = pd.read_csv("B-filter.csv", index_col=0, parse_dates=True)
print(bootstrap_bps(ledger.net.resample("D").sum()))
```
