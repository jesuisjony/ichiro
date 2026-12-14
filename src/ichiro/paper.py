import argparse
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ichiro import journal, phoenix, trackb
from ichiro.backtest import cost_side
from ichiro.execution import DEFAULT_ASSETS, Fill, OrderRequest, SimulatorAdapter, WhaleAdapter
from ichiro.features import hourly, quarter_hourly
from ichiro.rules import SETUPS, signals, size
from ichiro.whale import WhaleClient

MARKETS = ["SOL", "BTC", "ETH"]
TRACK_A = {"A-S3-H4": ("S3", True), "A-S1-H4": ("S1", True)}
LABEL = "exploratory"
UPBIT = "https://api.upbit.com/v1/market/all"
FRAME_MS = {"15m": 900_000, "1h": 3_600_000}


def now_ms():
    return int(time.time() * 1000)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d %H:%M")


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.state_path = self.root / "state" / "paper.json"
        self.journal_dir = self.root / "journal"
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}

    def save(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(self.state_path)

    def written(self):
        return set(self.state.setdefault("written", []))

    def write(self, rows):
        seen = self.written()
        new = [{"decision_id": r["id"].rsplit(":", 1)[0], **r} for r in rows if r["id"] not in seen]
        journal.append(self.journal_dir, new)
        self.state["written"] += [r["id"] for r in new]
        return len(new)


def init(store):
    s = store.state
    if "start_ms" in s:
        return
    s["start_ms"] = now_ms()
    s["costs"] = {m: cost_side(phoenix.book(m)) for m in MARKETS}
    s["upbit_known"] = sorted(trackb.new_krw_markets(requests.get(UPBIT, timeout=15).json(), [])[1])
    s["trackb_events"] = []
    s["written"] = []
    store.save()


def closed(df, step, t):
    return df[df["time_ms"] + step <= t].reset_index(drop=True)


def market_frames(t, start_ms):
    out = {}
    for m in MARKETS:
        h = closed(phoenix.candles(m, "1h", start_ms=start_ms - 1_000 * 3_600_000), FRAME_MS["1h"], t)
        q = closed(phoenix.candles(m, "15m", start_ms=start_ms - 500 * 900_000), FRAME_MS["15m"], t)
        f = phoenix.funding(m, start_ms - 60 * 86_400_000, t)
        hf = hourly(h, f)
        out[m] = {"1h": hf, "15m": quarter_hourly(q, hf), "funding": f}
    return out


class ForwardPaper:
    def __init__(self, store, client):
        self.adapters = {track: WhaleAdapter(client) for track in TRACK_A}
        seen = store.written()
        for _, row in journal.read(journal.files(store.root)):
            if not row or row.get("mode") != "paper":
                continue
            if row["id"] not in seen:
                store.state["written"].append(row["id"])
                seen.add(row["id"])
            if "paper_fill" in row:
                fill = Fill(**row["paper_fill"])
                ledger = self.adapters[row["track"]].ledger
                ledger.record_fill(fill, row["invalidation"], DEFAULT_ASSETS[fill.market].symbol)


def decision_row(track, name, d):
    row = {"id": f"{track}:{d['market']}:{d['ms']}:{d['action']}", "event": "decision",
           "ts_ms": d["ms"], "ts": iso(d["ms"]), "mode": "paper", "label": LABEL, "track": track,
           "setup": name, "market": d["market"], "action": d["action"],
           "direction": {1: "long", -1: "short"}.get(d.get("side")), "reason": d.get("reason"),
           "invalidation": d.get("stop"), "risk_frac": 0.005, "strategy_version": "v0.1"}
    if "fill" in d:
        row["paper_fill"] = asdict(d["fill"])
    return row


def default_adapter(setup, frames, costs, funding):
    return SimulatorAdapter(setup, frames, costs, funding)


def _execute_track(track, setup, frames, sigs, costs, adapter, start_ms, t, written=None, store=None):
    is_replay = hasattr(adapter, "on_bar")
    events = []
    for m, f in frames.items():
        sig_at = {s.i: s for s in sigs.get(m, [])}
        times = f["time_ms"].to_numpy()
        indices = np.flatnonzero((times >= start_ms) & (times < t)) if is_replay else [len(f) - 1]
        for i in indices:
            events.append((int(times[i]), m, int(i), sig_at.get(int(i))))
    events.sort(key=lambda e: (e[0], e[1]))
    decisions = []
    seen = written or set()
    for bar_t, m, i, sig in events:
        if is_replay:
            adapter.on_bar(bar_t, m, i)
        if sig is None:
            continue
        row = frames[m].iloc[i]
        close_ms = int(row["close_ms"])
        if not is_replay:
            if not start_ms < close_ms <= t:
                continue
            if any(f"{track}:{m}:{close_ms}:{action}" in seen for action in ("enter", "skip", "no_trade")):
                continue
            reason = adapter.paper_skip_reason(m) if isinstance(adapter, WhaleAdapter) else None
            if sig.side == -1:
                reason = "short_requires_derivatives"
            if reason:
                decisions.append({"ms": close_ms, "market": m, "action": "skip", "side": sig.side, "reason": reason})
                continue
        close_px = float(row["close"])
        equity = getattr(adapter, "equity", 10_000.0)
        sz = size(equity, 0.005, close_px, sig.stop, costs[m], setup.leverage_cap)
        if not is_replay and sz is None:
            decisions.append({"ms": close_ms, "market": m, "action": "skip", "reason": "sizing_rejected"})
            continue
        notional = sz["notional"] if sz is not None else 0.0
        order = OrderRequest(
            market=m,
            side=sig.side,
            signal=sig,
            notional_usd=notional,
            price=close_px,
            ts_ms=close_ms,
            setup=setup.name,
            track=track,
            idempotency_key=f"{track}:{m}:{close_ms}:{sig.side}",
        )
        fill = adapter.place_order(order)
        if not hasattr(adapter, "decisions"):
            if fill.status == "skipped":
                decisions.append({"ms": close_ms, "market": m, "action": "no_trade", "reason": fill.reason})
            else:
                decision = {"ms": close_ms, "market": m, "action": "enter", "side": sig.side, "stop": sig.stop}
                if fill.status == "paper_fill":
                    decision["fill"] = fill
                    if store is not None:
                        store.write([decision_row(track, setup.name, decision)])
                decisions.append(decision)
    all_decisions = adapter.decisions if hasattr(adapter, "decisions") else decisions
    trades = adapter.trades if hasattr(adapter, "trades") else []
    return trades, all_decisions


def track_a(store, data, t, adapter_factory=default_adapter, *, forward=None):
    rows, status = [], {}
    for track, (name, h4) in TRACK_A.items():
        setup = SETUPS[name]
        frames = {m: d[setup.timeframe] for m, d in data.items()}
        stale = [m for m, f in frames.items() if int(f["close_ms"].iat[-1]) < t - 2 * FRAME_MS[setup.timeframe]]
        sigs = {m: ([] if m in stale else signals(name, f, h4)) for m, f in frames.items()}
        adapter = forward.adapters[track] if forward else adapter_factory(
            setup, frames, store.state["costs"], {m: d["funding"] for m, d in data.items()}
        )
        trades, decisions = _execute_track(
            track, setup, frames, sigs, store.state["costs"], adapter, store.state["start_ms"], t, store.written(),
            store if forward else None
        )
        for m, f in frames.items():
            fired = {s.i for s in sigs[m]}
            window = f[(f["close_ms"] >= store.state["start_ms"]) & (f["close_ms"] <= t)]
            if forward:
                window = window.tail(1)
            for i, bar in window.iterrows():
                if i in fired:
                    continue
                ms = int(bar["close_ms"])
                regime = "hot" if bar["hot"] else {1: "trend_up", -1: "trend_down"}.get(int(bar["trend"]), "range")
                rows.append({"id": f"{track}:{m}:{ms}:bar", "event": "decision", "ts_ms": ms, "ts": iso(ms),
                             "mode": "paper", "label": LABEL, "track": track, "setup": name, "market": m,
                             "action": "no_trade", "reason": "stale" if m in stale else "no_setup",
                             "regime": regime, "close": float(bar["close"]), "strategy_version": "v0.1"})
        rows.extend(decision_row(track, name, d) for d in decisions)
        for tr in trades:
            rows.append({"id": f"{track}:{tr['market']}:{tr['entry_ms']}:review", "event": "review",
                         "ts_ms": tr["exit_ms"], "ts": iso(tr["exit_ms"]), "mode": "paper", "label": LABEL,
                         "track": track, "market": tr["market"], "exit_reason": tr["exit_reason"],
                         "r_multiple": tr["r"], "cost_r": tr["cost_r"], "pnl": tr["pnl"],
                         "entry": tr["entry"], "entry_ts": iso(tr["entry_ms"]), "strategy_version": "v0.1"})
        open_positions = adapter.positions()
        p = open_positions[0] if open_positions else None
        pending = getattr(adapter, "pending", None)
        pause_until = getattr(adapter, "pause_until", 0)
        block_until = getattr(adapter, "block_until", 0)
        status[track] = {
            "equity": getattr(adapter, "equity", 10_000.0), "trades": len(trades), "stale": stale,
            "open": None if p is None else {"market": p.market, "side": p.side, "entry": p.entry, "stop": p.stop,
                                            "entry_ts": iso(p.entry_ms), "leverage": round(p.leverage, 2)},
            "pending": None if pending is None else pending[0],
            "paused_until": iso(pause_until) if pause_until > t else None,
            "blocked_until": iso(block_until) if block_until > t else None,
            "today_r": sum(x["r"] for x in trades if x["exit_ms"] // 86_400_000 == t // 86_400_000),
        }
    return rows, status


def track_b(store, t, phoenix_markets, *, forward=False):
    s = store.state
    try:
        markets = requests.get(UPBIT, timeout=15).json()
    except requests.RequestException:
        markets = None
    rows = []
    if markets:
        new, krw = trackb.new_krw_markets(markets, s["upbit_known"])
        s["upbit_known"] = sorted(set(s["upbit_known"]) | krw)
        for sym in new:
            ph = trackb.phoenix_symbol(sym, phoenix_markets)
            ev = {"upbit": sym, "phoenix": ph, "open_ms": t, "book": phoenix.book(ph) if ph else None}
            ev["action"] = "skip" if ph is None or not trackb.depth_ok(ev["book"]) else "enter"
            ev["reason"] = "not_on_phoenix" if ph is None else (None if ev["action"] == "enter" else "depth")
            if forward and ev["action"] == "enter":
                ev.update(action="skip", reason="short_requires_derivatives")
            s["trackb_events"].append(ev)
            rows.append({"id": f"B:{sym}:{t}:decision", "event": "decision", "ts_ms": t, "ts": iso(t),
                         "mode": "paper", "label": LABEL, "track": "B-upbit-open-short", "market": ph or sym,
                         "action": ev["action"], "direction": "short", "reason": ev["reason"],
                         "thesis": "Upbit KRW open; frozen ~/coins rule: 24h short, +20% stop"})
    status = []
    for ev in s["trackb_events"]:
        if ev["action"] != "enter":
            continue
        c = phoenix.candles(ev["phoenix"], "1m", start_ms=ev["open_ms"] - 60_000)
        f = phoenix.funding(ev["phoenix"], ev["open_ms"] - 3_600_000, t)
        o = trackb.outcome(ev["open_ms"], c, f, cost_side(ev["book"]), now_ms=t)
        status.append({"market": ev["phoenix"], **o})
        if o["status"] == "closed":
            rows.append({"id": f"B:{ev['upbit']}:{ev['open_ms']}:review", "event": "review", "ts_ms": o["exit_ms"],
                         "ts": iso(o["exit_ms"]), "mode": "paper", "label": LABEL, "track": "B-upbit-open-short",
                         "market": ev["phoenix"], "exit_reason": o["exit_reason"], "r_multiple": o["r"],
                         "cost_r": o["cost_r"], "ret": o["ret"], "entry": o["entry"]})
    return rows, status


def cycle(store, adapter_factory=default_adapter, *, forward=None):
    before = len(store.written())
    t = now_ms()
    data = market_frames(t, store.state["start_ms"])
    rows_a, status_a = track_a(store, data, t, adapter_factory=adapter_factory, forward=forward)
    rows_b, status_b = track_b(store, t, set(phoenix.markets()), forward=bool(forward))
    store.write(rows_a + rows_b)
    n = len(store.written()) - before
    store.state["last_cycle"] = {"ts": iso(t), "ms": t, "track_a": status_a, "track_b": status_b, "new_rows": n}
    store.save()
    return store.state["last_cycle"]


def run(root, interval):
    store = Store(root)
    init(store)
    with WhaleClient() as client:
        forward = ForwardPaper(store, client)
        while True:
            try:
                c = cycle(store, forward=forward)
                print(f"{c['ts']} new_rows={c['new_rows']}", flush=True)
            except Exception as exc:
                print(f"{iso(now_ms())} cycle_error {type(exc).__name__}: {exc}", flush=True)
            time.sleep(interval)


def status(root):
    store = Store(root)
    s = store.state
    if "last_cycle" not in s:
        print("no cycle yet")
        return
    c = s["last_cycle"]
    print(f"paper since {iso(s['start_ms'])} UTC, last cycle {c['ts']} UTC, label {LABEL}")
    for track, st in c["track_a"].items():
        print(f"{track}: equity ${st['equity']:,.2f}, trades {st['trades']}, today {st['today_r']:+.2f}R, "
              f"open {st['open']}, pending {st['pending']}, paused {st['paused_until']}, "
              f"loss-stop {st['blocked_until']}, stale {st['stale'] or 'none'}")
    print(f"B-upbit-open-short: {len(s.get('trackb_events', []))} listings seen, positions {c['track_b'] or 'none'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["run", "status", "once", "report", "readiness"])
    ap.add_argument("--root", default=".")
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--backtest")
    ap.add_argument("--track", choices=[*TRACK_A, "B-upbit-open-short"])
    A = ap.parse_args()
    if A.command == "readiness":
        from ichiro import report
        if not A.track:
            ap.error("readiness requires --track")
        print(report.render_readiness(report.readiness(A.track, report.load_journal(A.root), now_ms())))
    elif A.command == "report":
        from ichiro import report
        found = sorted(Path("strategies/backtests/v0.1").glob("*/summary.json"))
        path = A.backtest or (found[-1] if found else ap.error("no backtest summary found, pass --backtest"))
        reports = report.build(report.load_journal(A.root), report.load_backtest(path), now_ms())
        print(report.render(reports))
    elif A.command == "run":
        run(A.root, A.interval)
    elif A.command == "once":
        store = Store(A.root)
        init(store)
        with WhaleClient() as client:
            print(json.dumps(cycle(store, forward=ForwardPaper(store, client)), indent=1, default=float))
    else:
        status(A.root)


if __name__ == "__main__":
    main()
