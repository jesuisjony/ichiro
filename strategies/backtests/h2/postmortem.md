# H2a failed after trading costs

Reject the frozen cross-venue carry rule. Validation returned -0.3034%
and OOS returned -0.2283%. All three walk-forward folds lost money.
No rule qualifies for paper. Continue to #51.

Hyperliquid funding added 2.54 bps in OOS. Binance funding cost 1.08 bps
and the change in basis cost 0.93 bps. That left about 0.52 bps before
trading costs. Turnover of 2.65x incurred 23.35 bps in fees and slippage.
We assumed 0 bps for moving margin because both venues were prefunded.
Even under that assumption, the realized spread covered little of the cost.

Only activity passed, with 33 active OOS days. Doubling costs returned
-0.4617% and delaying fills by another hour returned -0.2256%. Every
parameter neighbor lost money. The seven-day block bootstrap 95% interval
for daily mean net return was entirely negative at [-0.5967, -0.2817] bps.

## Evidence and reproduction

[Freeze commit](https://github.com/jesuisjony/ichiro/commit/67495e55801a97438101a03eeebbb9d05bcb1928)
records the rules and input hashes before scoring. See [results](results.csv)
for signed contributions and stresses by split and [gates](gates.txt)
for the verdict. The sample covers the [screened pairs](universe.json)
only. Each cleared both liquidity floors at least once. The remaining
registered pairs never qualified. The screen excludes incomplete histories
and depends on the listings visible at collection time.

Run from the repository root after `./scripts/verify.sh`. Use the original
parquet files at the paths in `data/manifests/` and run
`.venv/bin/python strategies/backtests/h2/study.py`. The script verifies
each checksum before scoring. To reconstruct inputs in a separate checkout
while public history remains available, run the following commands.
Compare the new hashes with the frozen manifests before using the files.
Hyperliquid's rolling candle window limits later reconstruction.

```sh
.venv/bin/python strategies/backtests/h2/screen.py
.venv/bin/python - <<'PY'
from ichiro.liquid_download import download
from ichiro.liquid_registry import VENUES

for venue, spec in VENUES.items():
    for symbol in spec.symbols:
        download(venue, symbol, "2026-07-01", "2026-12-23")
PY
```
