#!/bin/bash
set -uo pipefail
APP=${ICHIRO_APP_DIR:-/app}
STORE=${ICHIRO_DATA_DIR:-/data}
PAPER_START=${ICHIRO_PAPER_START:-2026-12-25}
export TZ=UTC PYTHONUNBUFFERED=1
cd "$APP" || exit 1

log() { echo "$(date -u '+%F %T UTC') [collector] $*"; }

mkdir -p "$STORE/data/raw/prospective" "$STORE/data/raw/liquid" "$STORE/data/manifests/prospective" "$STORE/state" "$STORE/logs" || exit 1
mkdir -p data
for name in "$APP"/data/manifests/*; do
  [[ -f "$name" && ! -L "$name" ]] && cp "$name" "$STORE/data/manifests/"
done
link() {
  local path=$1 target=$2
  if [[ -e "$path" && ! -L "$path" ]]; then rm -rf "$path"; fi
  ln -sfn "$target" "$path"
}
mkdir -p data/raw
link data/raw/prospective "$STORE/data/raw/prospective"
link data/raw/liquid "$STORE/data/raw/liquid"
link data/manifests "$STORE/data/manifests"
link state "$STORE/state"

probe() {
  python - <<'PY'
import requests
for url, kwargs in (
    ("https://fapi.binance.com/fapi/v1/openInterest", {"params": {"symbol": "BTCUSDT"}}),
    ("https://api.hyperliquid.xyz/info", {"json": {"type": "metaAndAssetCtxs"}}),
):
    try:
        r = requests.request("GET" if "params" in kwargs else "POST", url, timeout=15, allow_redirects=False, **kwargs)
        print(f"probe {url} http={r.status_code}", flush=True)
    except requests.RequestException as error:
        print(f"probe {url} error={type(error).__name__}", flush=True)
PY
}
log "starting; store=$STORE paper_start=$PAPER_START"
probe 2>&1 | while read -r line; do log "$line"; done

LIQ_LOG="$STORE/logs/liquidations.log"
touch "$LIQ_LOG"
tail -n 0 -F "$LIQ_LOG" 2>/dev/null | sed -u 's/^/[liquidations] /' &
TAIL_PID=$!

LIQ_PID=""
start_liquidations() {
  python -u -m ichiro.liquid_archive liquidations >> "$LIQ_LOG" 2>&1 < /dev/null &
  LIQ_PID=$!
  log "liquidations started pid=$LIQ_PID"
}
LIQ_RESTART_AT=0
cleanup() {
  log "stopping"
  [[ -n "$LIQ_PID" ]] && kill "$LIQ_PID" 2>/dev/null
  kill "$TAIL_PID" 2>/dev/null
  pkill -P $$ 2>/dev/null
  exit 0
}
trap cleanup TERM INT

liquidation_status() {
  local files heartbeats outages
  files=$(find -L data/raw/prospective -name 'liquidations-*.jsonl' | wc -l)
  heartbeats=$(find -L data/raw/prospective -name 'liquidations-*.jsonl' -mmin -3 -print0 | xargs -0 -r grep -h -c '"heartbeat"' | awk '{s+=$1} END {print s+0}')
  outages=$(find -L data/raw/prospective -name 'liquidations-*.jsonl' -mmin -3 -print0 | xargs -0 -r grep -h -c '"outage"' | awk '{s+=$1} END {print s+0}')
  if [[ -n "$LIQ_PID" ]] && kill -0 "$LIQ_PID" 2>/dev/null; then state=running; else state=down; fi
  log "liquidations process=$state files=$files recent_heartbeats=$heartbeats recent_outages=$outages"
}

last_slot=""
last_paper_hour=""
while true; do
  now=$(date -u +%s)
  if [[ -z "$LIQ_PID" ]]; then
    if (( now >= LIQ_RESTART_AT )); then start_liquidations; fi
  elif ! kill -0 "$LIQ_PID" 2>/dev/null; then
    log "liquidations pid=$LIQ_PID exited; restarting in 10 s"
    LIQ_PID=""; LIQ_RESTART_AT=$(( now + 10 ))
  fi

  slot=$(( now / 300 ))
  if [[ "$slot" != "$last_slot" ]]; then
    last_slot=$slot
    log "snapshots start"
    timeout 240 python -m ichiro.liquid_archive snapshots
    rc=$?
    latest=$(find -L data/raw/prospective -name 'snapshots-*.jsonl' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)
    rows=0; outages=0
    if [[ -n "$latest" ]]; then
      rows=$(wc -l < "$latest")
      outages=$(grep -c '"outage"' "$latest" || true)
    fi
    log "snapshots exit=$rc rows=$rows outages=$outages latest=${latest:-none}"
    liquidation_status
  fi

  hour=$(date -u +%Y%m%d%H)
  if (( 10#$(date -u +%M) >= 5 )) && [[ "$hour" != "$last_paper_hour" ]]; then
    last_paper_hour=$hour
    log "paper start $PAPER_START"
    flock -n "$STORE/paper.lock" timeout 3000 python -m ichiro.liquid_cycle "$PAPER_START"
    rc=$?
    log "paper exit=$rc"
  fi

  sleep $(( 60 - 10#$(date -u +%S) + 1 )) &
  wait $!
done
