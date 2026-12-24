# Hyperliquid H1 v1 failed all three trials

We scored the holdout once after freezing [the rules](freeze.md) in
`ddb967f`. No rule qualifies for paper. Continue with #50.

| Trial | Validation | OOS | OOS daily 95% interval, bps | Active OOS days |
|---|---:|---:|---:|---:|
| 7 H1a carry | -0.35% | -4.475% | [-26.08, 6.07] | 44 |
| 8 H1b dispersion | -0.01% | -0.86% | [-7.47, 3.14] | 14 |
| 9 H1c extremes | +2.56% | -0.14% | [-10.64, 11.03] | 12 |

H1a earned 0.14% in funding. Price moves lost 3.40% before trading costs
of 1.22%. H1b reduced turnover but earned only 0.02% in funding against
0.75% in costs. Both lost in validation and with an extra bar of delay.

H1c gained 0.65% on price before fees and slippage consumed 0.79%.
A delayed fill turned the result positive, but the frozen execution lost.
Both H1b and H1c missed the activity minimum. Every rule failed double
costs, at least one neighbor and the interval gate. See [all gates](gates.txt)
and [split and fold results](results.csv). Stress columns give net returns
in percent. Drawdown measures the drop from the cumulative return peak
in percentage points. Blank Sharpe means zero daily variance.

## Reproduce the study

Run from the repository root within the venue's rolling candle window.
Preserve the original Parquet files for later replication.

```sh
./scripts/verify.sh
for coin in BTC ETH; do
    .venv/bin/python -m ichiro.liquid_download hyperliquid "$coin" 2026-07-01 2026-12-23
done
sha256sum data/manifests/hyperliquid-*-2026070100-2026122300.json
.venv/bin/python strategies/backtests/h1/study.py
```

The public candle and funding endpoints returned 4,200 hourly bars and
settlements per contract without gaps. Funding history supplied premium
but no historical mark or oracle price. The opening price proxy can affect
settlement estimates. The registry covers only two surviving contracts.

Original manifest SHA-256 values include fetch times. Compare the raw file
checksums inside the manifests after downloading again.

```
3e7bba7717f2345035ddf5f8abf204ca07fa26ff7357991e926907358be13a90  data/manifests/hyperliquid-BTC-2026070100-2026122300.json
461a06860e82d8ff8aad4974a1ffbaad98950c60758493740c54e7321e54f3e8  data/manifests/hyperliquid-ETH-2026070100-2026122300.json
```
