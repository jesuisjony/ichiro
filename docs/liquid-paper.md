# Schedule public collection and paper replay

Run `./scripts/verify.sh` from the checkout to install and test the tools.
Run all jobs there with a UTC clock and no credentials. Use one writer per job.

## Collect BTC and ETH perpetual data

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

Inspect `data/raw/prospective/` and the matching checksums under
`data/manifests/prospective/`. Each snapshot records open interest, funding,
mark premium or the spread in basis points. Use `received_ms` for availability.
A null `published_ms` means the source supplied no publication time.
Keep gaps intact. Check coverage after an outage.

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
