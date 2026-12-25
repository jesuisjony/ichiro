# Run the prospective collector on Railway

`Dockerfile.collector` builds a background worker that keeps the schedule in
[liquid-paper.md](liquid-paper.md) without a host cron. It uses public
endpoints only and needs no credentials. Collection stays
`RESEARCH_AND_PAPER_ONLY_HUMAN_GATED`.

The worker runs three jobs on a UTC clock:

- `python -m ichiro.liquid_archive snapshots` once per five-minute slot.
- `python -m ichiro.liquid_archive liquidations` continuously, restarted
  10 seconds after it exits.
- `python -m ichiro.liquid_cycle 2026-12-25` once per hour, at or after
  minute 05. Override the start date with `ICHIRO_PAPER_START`.

At startup it logs the HTTP status of one Binance futures request and one
Hyperliquid request. Binance answers HTTP 451 from restricted regions, so
run the service in a region where that probe logs `http=200`.

## Persist collected data

Mount a Railway volume at `/data`. On start, the entrypoint links
`data/raw/prospective`, `data/raw/liquid`, `data/manifests` and `state`
to that volume, copying the tracked manifests onto it first. Collected
files, manifests and paper state then survive redeploys. Set
`ICHIRO_DATA_DIR` to use another mount path.

The service is a worker. It needs no public domain or TCP proxy, and app
sleeping must stay off.

## Build

Set the service Dockerfile path to `Dockerfile.collector`. The default
command starts the scheduler. Logs report each snapshot exit code, row
count and outage count, the liquidation process state with recent
heartbeats, and each paper cycle exit code.
