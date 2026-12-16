# data

Raw and derived market data are not committed. Only manifests are.

- `manifests/<dataset>.json`: source, markets, date range, row count, schema version, and sha256 of each file.
- `raw/` and `derived/`: local or external storage, ignored by git. See the layout in [data-infrastructure.md](../docs/data-infrastructure.md).

Anything over about 1 MB goes to external storage, with its manifest committed here.

`python -m ichiro.data_status` prints, for each candle dataset in the manifests, its first and last bar, missing bars, gap percentage and the age of the last bar. Its last line says whether the Phase 1 data criteria in [roadmap.md](../docs/roadmap.md) are met. It exits 1 when `data/` is missing.

For public Binance USD-M daily metrics, check the archive checksum before parsing. Pass its UTC date, expected symbol and CSV dictionary rows to `ichiro.archive_quality.coverage`. Missing slots are zero-based five-minute intervals from midnight. Review incomplete days and quarantine rejected files. Never interpolate gaps into a backtest. An archive timestamp describes observation time only. Use `as_known` for publication-only sensitivity analysis. For paper decisions retain both publication and first receipt and use [`as_received`](../research/perps-ranking-sources.md).
