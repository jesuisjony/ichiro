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

## Railway region and data access

Binance USDⓈ-M futures returned HTTP 451 for public candle requests from the
US region (`us-west2`) because of regional restrictions. Before deploying,
confirm that the operator and region are eligible under applicable law and
each provider’s terms. Verify access from that region to the required public
data or a permitted equivalent that preserves the frozen G3 rules.

The [December 31 handoff](https://github.com/jesuisjony/ichiro/issues/77#issuecomment-8255070137)
reports that the move to `europe-west4` on volume `g3-paper-data-eu` is complete
and catch-up scored through `2026-12-31T04:00:00+00:00`. Keep the existing volume
and backups, the registered start `2026-12-30T00:00:00+00:00`, and the frozen
rules. Do not repeat the migration or reset `/data/g3`. Continue the daily
04:10 UTC checks for a successful exit, an unchanged start and spec digest,
and a scorecard that advances through the expected bar.

## Initial Railway migration (already completed)

1. In the production environment of `ichiro-collector`, create a separate
   `g3-paper` service from this repository's `main` branch. Leave the collector
   unchanged. Set these variables only on the new service.

   ```text
   RAILWAY_DOCKERFILE_PATH=Dockerfile.g3-paper
   G3_STATE_DIR=/data/g3
   G3_REQUIRE_STATE=1
   ```

2. Mount a new persistent volume at `/data/g3`. Keep cron disabled during migration.
   Temporarily set the start command to `sleep infinity` so you can transfer files.
3. Stop the box scheduler and wait for any running pass to exit. From the box,
   use [Railway's volume transfer options](https://docs.railway.com/volumes/reference)
   to copy the contents of `data/derived/g3/` into `/data/g3/`. Include the journal,
   reports, and cached inputs. Keep the box copy as a backup.
4. Compare the copied files with the source. Check that `/data/g3/state/paper.json`
   contains the start `2026-12-30T00:00:00+00:00`. Keep the guard enabled.
   If state is missing, the runner exits with an error. Restore the copy before retrying.
5. Clear the temporary start command and set the restart policy to Never.
   Set [Railway cron](https://docs.railway.com/cron-jobs) to `10 4 * * *`
   (daily at 04:10 UTC). The image runs `python -m ichiro.g3_paper` once.
   Verify a successful exit and the same start in `/data/g3/reports/scorecard.json`.

## Compare with the research code

Use the trusted H7 research directory containing `src/stage1b_signals.py`,
`src/engine.py` and `src/download.py`. Place the stage1b enriched parquet
files in its `data/binance_4h_enriched/` directory outside the checkout.
Run the following from the checkout. It compares every target exactly across
the supplied history. The research code and data stay outside the paper process.

```sh
G3_RESEARCH=/path/to/research .venv/bin/python -m pytest tests/test_g3_signal.py -k local_research_parity
```

## Run the interim review

After the [interim rules](../strategies/g3-interim-review.md) and checksum merge,
run `.venv/bin/python -m ichiro.g3_interim --cutoff 2027-01-19` against the
registered directory. The command writes `reports/interim-2027-01-19.json`
and `.md` under `G3_STATE_DIR` (default `data/derived/g3`). The cutoff is
exclusive UTC. After an integrity failure, investigate the inputs and advance
the cutoff to the next complete trailing 20-day window.

The review checks both freezes, the ordered journal IDs against state, and
stressed summaries against the saved scorecard. It requires matching complete
days across venues. Only days with all six four-hour results count. The
runner backfills gaps and stores no run log, so P5 counts missing days after
recovery. The review cannot detect failed attempts absent from saved files.

D4 estimates daily stressed costs from the frozen research record. Subtract
double-cost net from base net to isolate one copy of costs, double it for
stress and divide by 545 days. The trigger is twice that rate times the
number of complete days. The published returns are rounded.

## Read-only cost diagnostic

Run `python -m ichiro.g3_costs --history data/raw/liquid --output data/derived/g3-costs`.
The command writes `reports/g3-cost-diagnostic.md` and `.json` under the output
directory. It reads the paper journal, state and scorecard under `G3_STATE_DIR`
(default `data/derived/g3`). Omit `--history` for a prospective-only report.

Supply one hourly Binance file per frozen major using the liquid downloader's
naming convention, for example `binance-BTCUSDT-2021010100-2025070100.parquet`.
The reader rejects files whose timestamp statistics cannot establish that every
bar precedes July 1, 2025 UTC. The first 120 days warm the longest trend
lookback. Both books start flat on May 1, 2021.

Turnover sums absolute unit changes times the execution open. Each four-hour
open with any fills counts as one rebalance, including unit adjustments at
unchanged weights. Totals include partial days. The daily comparison uses only
UTC days with six results in every book. It subtracts the research rate from
Binance stressed trading cost per complete day. Funding is signed and separate.
