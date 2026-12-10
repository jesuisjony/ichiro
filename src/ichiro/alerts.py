import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from ichiro.paper import iso, market_frames, now_ms
from ichiro.rules import SETUPS, signals

SIDE = {1: "long", -1: "short"}


def fired(data):
    out = []
    for name, setup in SETUPS.items():
        for h4 in (False, True):
            for market, frames in data.items():
                f = frames[setup.timeframe]
                last = len(f) - 1
                for s in signals(name, f, h4):
                    if s.i != last:
                        continue
                    ms = int(f["close_ms"].iat[last])
                    out.append({"id": f"{market}:{name}:{'h4' if h4 else 'base'}:{ms}", "market": market,
                                "setup": name, "h4": h4, "timeframe": setup.timeframe, "side": SIDE[s.side],
                                "ts_ms": ms, "ts": iso(ms), "close": float(f["close"].iat[last]),
                                "invalidation": s.stop, "strategy_version": "v0.1"})
    return out


def append(root, rows):
    new = []
    for r in rows:
        path = Path(root) / "alerts" / f"{datetime.fromtimestamp(r['ts_ms'] / 1000, UTC):%Y-%m}.jsonl"
        lines = path.read_text().splitlines() if path.exists() else []
        if any(json.loads(line)["id"] == r["id"] for line in lines if line.strip()):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(lines + [json.dumps(r)]) + "\n")
        tmp.replace(path)
        new.append(r)
    return new


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ichiro.alerts")
    ap.add_argument("--root", default=".")
    A = ap.parse_args(argv)
    t = now_ms()
    new = append(A.root, fired(market_frames(t, t)))
    print("\n".join(r["id"] for r in new) or "no new alerts")


if __name__ == "__main__":
    main()
