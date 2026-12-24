# H3 v1 postmortem

**No promotion.** Keep the two base reconstructions as exploratory paper
benchmarks for #52. No filter has fresh OOS evidence. The July to December
window was spent before registration. Its replay below checks the bases only.

## Replication limits

[Issue 51](https://github.com/jesuisjony/ichiro/issues/51) supplies the
original summaries. The repository lacks the original portfolio and code.
The [freeze](freeze.md) at 19c9a96 uses the harness's BTC and ETH sample,
so BTC always agrees with itself and only ETH faces a cross-market veto.
We chose eight-hour decisions, normalized before the veto, and defined
high volume by prior mean quote turnover. These assumptions change exposure
and event timing. We cannot attribute the differences to any one choice.
In particular, B's validation sign reverses. Do not pool the studies.

| Base | Dec 20 validation | Replay validation | Dec 20 spent net / Sharpe | Replay spent net / Sharpe |
|---|---:|---:|---:|---:|
| B-filter | -8.60% | +29.24% | +45.30% / 1.77 | +56.15% / 2.33 |
| C-bounce | -24.48% | -22.05% | +11.94% / 2.13 | +1.62% / 0.25 |

## Why selection failed

[Monthly choices](folds.csv) use only earlier flat-start folds. January
seeds selection. [Results](results.csv) compare the February through June
stitch with each fixed regime over identical months. Validation includes
January and carries across months. Drawdown measures the largest hourly
decline from the running peak, including the initial zero.

- B selected trend after January's base loss. It earned 2.07% against
  16.06% for base in February and missed April's 10.03% gain. Selection
  returned 15.00% against 39.03% for base and lost 9.60% with longer
  lookback. Trend also reversed under threshold and cadence changes.
  Quiet returned 39.91%, but its daily mean interval spans -7.02 to
  63.85 bp. Even this strongest fixed result remains inconclusive.
- Every C variant failed positive validation, doubled cost and delay.
  Selection stayed with trend. Its only active months, February and June,
  both lost money. It returned -8.18% over 12 active days. The spent
  base replay also turned negative at double cost.

Every stitched interval includes zero. These diagnostics cannot establish
the OOS interval, activity or return gates. Only future paper observations
can test those gates.

## Reproduce from the repository root

Use the committed [manifest checksums](manifests.sha256) before fetching.
The downloader refreshes fetch timestamps, so compare the raw SHA-256
fields with the originals after download. The study checks file hashes
and UTC coverage. Both series had complete hours and settlements.

```sh
./scripts/verify.sh
sha256sum -c strategies/h3.sha256
sha256sum -c strategies/backtests/h3/manifests.sha256
for symbol in BTCUSDT ETHUSDT; do
    .venv/bin/python -m ichiro.liquid_download binance "$symbol" 2025-11-01 2026-07-01
    .venv/bin/python -m ichiro.liquid_download binance "$symbol" 2026-07-01 2026-12-23
done
.venv/bin/python -m strategies.backtests.h3.study
git diff -- strategies/backtests/h3/*.csv
```
