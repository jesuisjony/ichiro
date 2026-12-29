# Run the G3 paper benchmark

G3 is exploratory, not Phase 3 evidence. Read the [frozen rules](../strategies/g3.md)
before registering. Use a persistent Linux checkout with public Binance USDⓈ-M
and Hyperliquid access. The runner needs no credentials.

1. From the repository root, run `./scripts/verify.sh` and `sha256sum -c strategies/g3.sha256`.
2. If the original research files are local, run the overlap check below before registration.
3. Run `.venv/bin/python -m ichiro.g3_paper`. This registers the next UTC midnight
   and writes an empty scorecard. No earlier returns count.
4. Schedule the same command in that checkout. For example, use this entry
   in a UTC crontab after replacing the checkout path.

```cron
10 4 * * * cd /path/to/ichiro && .venv/bin/python -m ichiro.g3_paper
```

The daily check processes completed 48-hour cadence bars only. The first such
bar opened at 00:00 UTC on 2021-01-01 and closed at 04:00 UTC. The runner
includes intervening four-hour bars for execution, funding and forced exits.
It downloads the full Binance signal history on first use and retains verified
chunks for both venues. Retry missed runs promptly while public history is available.

Keep `data/derived/g3/` together across runs. Read `reports/scorecard.md` or
`reports/scorecard.json` there. The monthly journal records each bar by open
time, its close target, each book's result and its simulated fills. The target
bar on a fill identifies the lagged signal. State lives in `state/paper.json`.
If a checksum or journal comparison fails, preserve the directory and investigate.
Restarting with a new directory would register a different prospective period.

## Compare with the research code

Use the trusted H7 research directory containing `src/stage1b_signals.py`,
`src/engine.py` and `src/download.py`. Place the stage1b enriched parquet
files in its `data/binance_4h_enriched/` directory outside the checkout.
Run the following from the checkout. It compares every target exactly across
the supplied history. The research code and data stay outside the paper process.

```sh
G3_RESEARCH=/path/to/research .venv/bin/python -m pytest tests/test_g3_signal.py -k local_research_parity
```
