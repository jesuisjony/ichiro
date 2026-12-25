import argparse
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ichiro.archive_quality import prospective_coverage
from ichiro.phoenix import FRAME_MS

DAY_MS = 86_400_000
CRITERIA = re.compile(r"Exit: (\d+) days of continuous collection with under (\d+(?:\.\d+)?)% gaps")


def now_ms():
    return int(time.time() * 1000)


def coverage(times, step, now):
    t = pd.Series(times).drop_duplicates().sort_values()
    first, last = int(t.iat[0]), int(t.iat[-1])
    expected = (last - first) // step + 1
    missing = expected - len(t)
    return {"first_ms": first, "last_ms": last, "missing": missing, "gap_pct": 100 * missing / expected,
            "age_ms": now - last}


def criteria(roadmap):
    m = CRITERIA.search(roadmap.read_text()) if roadmap.exists() else None
    return (int(m[1]), float(m[2])) if m else None


def datasets(root, now):
    out = []
    for manifest in sorted((root / "data" / "manifests").glob("*.json")):
        for f in json.loads(manifest.read_text()).get("files", []):
            tf = f["kind"].removeprefix("candles_")
            if tf not in FRAME_MS:
                continue
            path = root / f["path"]
            row = {"symbol": f["symbol"], "tf": tf, "path": f["path"]}
            if path.exists():
                row |= coverage(pd.read_parquet(path, columns=["time_ms"]).time_ms, FRAME_MS[tf], now)
            out.append(row)
    return out


def iso(ms):
    return f"{datetime.fromtimestamp(ms / 1000, UTC):%Y-%m-%dT%H:%MZ}"


def line(r):
    if "last_ms" not in r:
        return f"{r['symbol']} {r['tf']} missing file {r['path']}"
    return (f"{r['symbol']} {r['tf']} first {iso(r['first_ms'])} last {iso(r['last_ms'])} "
            f"missing {r['missing']} gaps {r['gap_pct']:.2f}% age {r['age_ms'] / 3_600_000:.1f}h")


def verdict(rows, crit):
    if crit is None:
        return "Phase 1 data criteria: cannot read them from docs/roadmap.md"
    days, pct = crit
    failures = [] if rows else ["no candle datasets in data/manifests"]
    failures += [f"{r['symbol']} {r['tf']} has no local file" for r in rows if "last_ms" not in r]
    failures += [f"{r['symbol']} {r['tf']} spans {(r['last_ms'] - r['first_ms']) / DAY_MS:.1f} days"
                 for r in rows if "last_ms" in r and r["last_ms"] - r["first_ms"] < days * DAY_MS]
    failures += [f"{r['symbol']} {r['tf']} has {r['gap_pct']:.2f}% gaps"
                 for r in rows if "last_ms" in r and r["gap_pct"] >= pct]
    head = f"Phase 1 data criteria ({days} days, under {pct:g}% gaps):"
    return f"{head} not met: {'; '.join(failures)}" if failures else f"{head} met"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ichiro.data_status")
    ap.add_argument("--root", default=".", type=Path)
    A = ap.parse_args(argv)
    if not (A.root / "data").is_dir():
        print(f"no data directory at {A.root / 'data'}", file=sys.stderr)
        raise SystemExit(1)
    now = now_ms()
    for feed, missing, outages, observed, latest in prospective_coverage(A.root, now):
        print(f"{feed} 5m missing {missing} outages {outages} "
              f"observed {observed} received_ms {latest if latest is not None else 'none'}")
    rows = datasets(A.root, now)
    for r in rows:
        print(line(r))
    print(verdict(rows, criteria(A.root / "docs" / "roadmap.md")))


if __name__ == "__main__":
    main()
