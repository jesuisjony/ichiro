# Schedule public collection and paper replay

Run `./scripts/verify.sh` from the checkout to install and test the tools.
Run all jobs there with a UTC clock and no credentials. Use one writer per job.

## Collect liquid perpetual data

Both commands default to BTC, ETH, SOL, XRP, BNB, SUI, AVAX, LINK, ADA,
LTC, BCH, AAVE, UNI, ARB, OP, NEAR, HYPE, TAO, ENA, and ZEC. Both venues
list these symbols in `data/manifests/liquid-perps-registry.json`.
The allowlist excludes PUMP as a memecoin and LIT and XMR for short history.
Append `--symbols BTC ETH` to either command for the original scope.
Restart the liquidation process after changing the selection.

Keep collection public and credential-free under
`RESEARCH_AND_PAPER_ONLY_HUMAN_GATED`.

Keep this process running under a supervisor that restarts it on failure.

```sh
.venv/bin/python -m ichiro.liquid_archive liquidations
```

Binance [publishes liquidation snapshots](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/ws-streams/market).
Several liquidations can share a sampling window. Treat the stream as sampled.
The collector does not query individual Hyperliquid accounts.

Run the snapshots command every five minutes. For example, replace
`/srv/ichiro` with your checkout in this crontab entry.

```cron
*/5 * * * * cd /srv/ichiro && .venv/bin/python -m ichiro.liquid_archive snapshots
```

Each full run sends 60 Binance requests and 21 Hyperliquid requests.
Hyperliquid shares one asset context response across all symbols and
returns one book per symbol. The collector stops starting requests after
270 seconds. It records failures and skipped feeds as outages.
Allow extra time for an in-flight request and the file write.

Plan for 28,800 snapshot rows per day at five-minute intervals.
At 250 bytes per row, that is about 7.2 MB before manifests.
One combined Binance stream adds a heartbeat each minute plus sampled
events. Storage varies with activity and the subscription URL in each row.

Inspect `data/raw/prospective/` and the matching checksums under
`data/manifests/prospective/`. Each snapshot records open interest, funding,
mark premium or the spread in basis points. Use `received_ms` for availability.
A null `published_ms` means the source supplied no publication time.
Keep gaps intact. Check coverage after an outage. Each snapshot feed shows
observed five-minute slots, missing completed slots, outages, and the last
successful `received_ms`. The combined liquidation feed tracks connection
coverage. A quiet symbol can have no liquidation events.

```sh
.venv/bin/python -m ichiro.data_status
```

## Replay the frozen paper rules

Choose the first full UTC day of collection after the freeze. Replace the
example date once and keep it fixed. Start after the first hour closes.
This cron entry runs just after each UTC hour on a UTC host.

```cron
5 * * * * cd /srv/ichiro && flock -n . .venv/bin/python -m ichiro.liquid_cycle 2026-12-25
```

The first run loads 61 days of warmup. Subsequent runs fetch only missing
completed hours. The [frozen benchmarks](../strategies/h3.md) use Binance
hourly candles, premium and actual funding settlements. The prospective
snapshots remain separate research data. A signal fills at the next open
once that bar has closed. Open positions carry over between runs.

Keep `state/liquid-paper/inputs.json`, the corresponding `data/raw/liquid/`
files and their manifests together. If a checksum changes, restore the original
file before retrying. If a bar or settlement is missing, retry after the venue
publishes it. Run the same command after an interruption.

```sh
.venv/bin/python -m ichiro.journal validate --root state/liquid-paper
cat state/liquid-paper/reports/{B-filter,C-bounce}.json
```

Read the monthly journal under `state/liquid-paper/journal/` for fills and
rejected signals. Both reports remain exploratory. [No sprint hypothesis
passed every gate](../research/hypotheses.md).
