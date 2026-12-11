import argparse
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ichiro import phoenix
from ichiro.backtest import TAKER, cost_side
from ichiro.paper import FRAME_MS, iso, market_frames, now_ms
from ichiro.rules import SETUPS, signals, size, targets
from ichiro.sim import Limits

SIDE = {1: "long", -1: "short"}
DEFAULT_EQUITY = 10_000.0
STRATEGY_VERSION = "v0.1"


def is_true(val):
    return False if pd.isna(val) else bool(val)


def finite_float(val):
    if pd.isna(val):
        return None
    x = float(val)
    return x if math.isfinite(x) else None


def is_stale(f, tf, t):
    return f is None or f.empty or int(f["close_ms"].iat[-1]) < t - 2 * FRAME_MS[tf]


def regime_of(f, i):
    if "hot" in f.columns and is_true(f["hot"].iat[i]):
        return "hot"
    trend = f["trend"].iat[i] if "trend" in f.columns else 0
    if pd.isna(trend):
        return "range"
    return {1: "trend_up", -1: "trend_down"}.get(int(trend), "range")


def lookback_indices(f, cursor_ms):
    if f is None or f.empty:
        return []
    if cursor_ms is None:
        return [len(f) - 1]
    close_ms = f["close_ms"].to_numpy()
    return [int(i) for i in range(len(f)) if int(close_ms[i]) > cursor_ms]


def load_cursor(root):
    path = Path(root) / "state" / "alerts.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {str(k): int(v) for k, v in data.get("last_alerted_ms", {}).items()}


def save_cursor(root, cursor):
    path = Path(root) / "state" / "alerts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"last_alerted_ms": cursor}, indent=1) + "\n")
    tmp.replace(path)


def next_cursor(data, cursor, t=None):
    out = dict(cursor)
    for market, frames in data.items():
        for tf, f in frames.items():
            if tf not in FRAME_MS or f is None or f.empty:
                continue
            if t is not None and is_stale(f, tf, t):
                continue
            key = f"{market}:{tf}"
            last_ms = int(f["close_ms"].iat[-1])
            out[key] = max(out[key], last_ms) if key in out else last_ms
    return out


def market_costs(markets):
    out = {}
    for m in markets:
        try:
            out[m] = cost_side(phoenix.book(m))
        except Exception:
            out[m] = TAKER
    return out


def setup_alerts(data, t, cursor, costs, equity, risk_frac):
    out = []
    for name, setup in SETUPS.items():
        tf = setup.timeframe
        for market, frames in data.items():
            f = frames.get(tf)
            if is_stale(f, tf, t):
                continue
            window = set(lookback_indices(f, cursor.get(f"{market}:{tf}")))
            if not window:
                continue
            merged = {(s.i, s.side): (s, False) for s in signals(name, f, False)}
            for s in signals(name, f, True):
                merged[(s.i, s.side)] = (s, True)
            cost = float(costs.get(market, TAKER))
            for (i, _), (sig, h4_ok) in sorted(merged.items()):
                if i not in window:
                    continue
                ms = int(f["close_ms"].iat[i])
                close = float(f["close"].iat[i])
                sz = size(equity, risk_frac, close, sig.stop, cost, setup.leverage_cap)
                tg = targets(setup, sig, close)
                out.append({
                    "id": f"setup:{market}:{name}:{ms}",
                    "kind": "setup",
                    "market": market,
                    "setup": name,
                    "track": setup.track,
                    "h4_pass": h4_ok,
                    "timeframe": tf,
                    "side": SIDE[sig.side],
                    "ts_ms": ms,
                    "ts": iso(ms),
                    "close": close,
                    "invalidation": sig.stop,
                    "tp": [float(price) for price, _ in tg] if tg else [],
                    "risk_frac": float(risk_frac),
                    "notional": float(sz["notional"]) if sz else None,
                    "leverage": float(sz["leverage"]) if sz else None,
                    "regime": regime_of(f, i),
                    "cost_r": float((2 * cost * sz["notional"]) / sz["risk_usd"]) if sz and sz["risk_usd"] > 0 else None,
                    "strategy_version": STRATEGY_VERSION,
                })
    return out


def hot_market_alerts(data, t, cursor):
    out = []
    for market, frames in data.items():
        f = frames.get("1h")
        if is_stale(f, "1h", t) or "hot" not in f.columns:
            continue
        for i in lookback_indices(f, cursor.get(f"{market}:1h")):
            is_hot = is_true(f["hot"].iat[i])
            prev_hot = False if i == 0 else is_true(f["hot"].iat[i - 1])
            if not (is_hot and not prev_hot):
                continue
            ms = int(f["close_ms"].iat[i])
            row = {
                "id": f"hot_market:{market}:{ms}",
                "kind": "hot_market",
                "market": market,
                "timeframe": "1h",
                "ts_ms": ms,
                "ts": iso(ms),
                "close": float(f["close"].iat[i]),
            }
            for col in ("vol_z", "rv_pct"):
                if col in f.columns:
                    val = finite_float(f[col].iat[i])
                    if val is not None:
                        row[col] = val
            out.append(row)
    return out


def funding_extreme_alerts(data, t, cursor):
    out = []
    cols = ("funding_8h", "funding_p90", "funding_p10")
    for market, frames in data.items():
        f = frames.get("1h")
        if is_stale(f, "1h", t) or not all(c in f.columns for c in cols):
            continue
        for i in lookback_indices(f, cursor.get(f"{market}:1h")):
            fr = finite_float(f["funding_8h"].iat[i])
            p90 = finite_float(f["funding_p90"].iat[i])
            p10 = finite_float(f["funding_p10"].iat[i])
            if fr is None or p90 is None or p10 is None:
                continue
            if fr > p90:
                extreme = "high"
            elif fr < p10:
                extreme = "low"
            else:
                continue
            ms = int(f["close_ms"].iat[i])
            out.append({
                "id": f"funding_extreme:{market}:{ms}",
                "kind": "funding_extreme",
                "market": market,
                "timeframe": "1h",
                "extreme": extreme,
                "funding_8h": fr,
                "funding_p90": p90,
                "funding_p10": p10,
                "ts_ms": ms,
                "ts": iso(ms),
            })
    return out


def data_stale_alerts(data, t, cursor):
    out = []
    for market, frames in data.items():
        for tf in ("15m", "1h"):
            if tf not in frames:
                continue
            step = FRAME_MS[tf]
            f = frames[tf]
            if f is None or f.empty:
                out.append({
                    "id": f"data_stale:{market}:{tf}:empty:{(t // step) * step}",
                    "kind": "data_stale",
                    "market": market,
                    "timeframe": tf,
                    "reason": "empty",
                    "ts_ms": t,
                    "ts": iso(t),
                })
                continue
            last_close_ms = int(f["close_ms"].iat[-1])
            if last_close_ms < t - 2 * step:
                out.append({
                    "id": f"data_stale:{market}:{tf}:stale:{last_close_ms}",
                    "kind": "data_stale",
                    "market": market,
                    "timeframe": tf,
                    "reason": "stale",
                    "last_close_ms": last_close_ms,
                    "age_ms": t - last_close_ms,
                    "ts_ms": t,
                    "ts": iso(t),
                })
            for i in lookback_indices(f, cursor.get(f"{market}:{tf}")):
                if i == 0:
                    continue
                prev_time_ms = int(f["time_ms"].iat[i - 1])
                time_ms = int(f["time_ms"].iat[i])
                dt = time_ms - prev_time_ms
                if dt > step:
                    ms = int(f["close_ms"].iat[i])
                    out.append({
                        "id": f"data_stale:{market}:{tf}:gap:{ms}",
                        "kind": "data_stale",
                        "market": market,
                        "timeframe": tf,
                        "reason": "gap",
                        "missing_bars": int(dt // step - 1),
                        "prev_time_ms": prev_time_ms,
                        "time_ms": time_ms,
                        "ts_ms": ms,
                        "ts": iso(ms),
                    })
    return out


def fired(data, t=None, cursor=None, costs=None, equity=DEFAULT_EQUITY, risk_frac=None):
    t = now_ms() if t is None else t
    cursor = {} if cursor is None else cursor
    costs = {} if costs is None else costs
    risk_frac = Limits().risk_frac if risk_frac is None else risk_frac
    return (
        setup_alerts(data, t, cursor, costs, equity, risk_frac)
        + hot_market_alerts(data, t, cursor)
        + funding_extreme_alerts(data, t, cursor)
        + data_stale_alerts(data, t, cursor)
    )


def month_path(root, ms):
    return Path(root) / "alerts" / f"{datetime.fromtimestamp(ms / 1000, UTC):%Y-%m}.jsonl"


def append(root, rows):
    new = []
    for r in rows:
        path = month_path(root, r["ts_ms"])
        check_paths = [path]
        if "last_close_ms" in r:
            origin = month_path(root, r["last_close_ms"])
            if origin != path:
                check_paths.append(origin)
        if any(json.loads(line)["id"] == r["id"]
               for p in check_paths if p.exists()
               for line in p.read_text().splitlines() if line.strip()):
            continue
        lines = path.read_text().splitlines() if path.exists() else []
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(lines + [json.dumps(r)]) + "\n")
        tmp.replace(path)
        new.append(r)
    return new


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ichiro.alerts")
    ap.add_argument("--root", default=".")
    ap.add_argument("--equity", type=float, default=DEFAULT_EQUITY)
    A = ap.parse_args(argv)
    t = now_ms()
    cursor = load_cursor(A.root)
    start_ms = min(min(cursor.values(), default=t), t)
    data = market_frames(t, start_ms)
    costs = market_costs(data)
    rows = fired(data, t=t, cursor=cursor, costs=costs, equity=A.equity)
    new = append(A.root, rows)
    save_cursor(A.root, next_cursor(data, cursor, t))
    print("\n".join(r["id"] for r in new) or "no new alerts")


if __name__ == "__main__":
    main()
