import json
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ichiro.scanners.privacy import assert_no_wallet_leaks


def now_ms():
    return int(time.time() * 1000)


def utc_day(ts_ms):
    return datetime.fromtimestamp(int(ts_ms) / 1000, UTC).strftime("%Y-%m-%d")


def _validate_timestamps(rows):
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError("each row must be a dict")
        if "event_ts" not in r or "recv_ts" not in r:
            raise ValueError("every scanner row requires event_ts and recv_ts")
        if not isinstance(r["event_ts"], int) or isinstance(r["event_ts"], bool):
            raise ValueError("event_ts must be an integer millisecond timestamp")
        if not isinstance(r["recv_ts"], int) or isinstance(r["recv_ts"], bool):
            raise ValueError("recv_ts must be an integer millisecond timestamp")


def write_parquet(root, source, channel, rows, *, known_addresses=()):
    if not rows:
        return []
    _validate_timestamps(rows)
    assert_no_wallet_leaks(rows, known_addresses=known_addresses)
    by_day = defaultdict(list)
    for row in rows:
        by_day[utc_day(row["recv_ts"])].append(row)
    written = []
    base = Path(root) / "data" / "raw" / "scanners" / source
    for day, day_rows in sorted(by_day.items()):
        df = pd.DataFrame(day_rows)
        df["event_ts"] = df["event_ts"].astype("int64")
        df["recv_ts"] = df["recv_ts"].astype("int64")
        assert_no_wallet_leaks(df, known_addresses=known_addresses)
        part_dir = base / f"date={day}"
        part_dir.mkdir(parents=True, exist_ok=True)
        stamp = int(df["recv_ts"].max())
        uid = uuid.uuid4().hex[:8]
        out = part_dir / f"{channel}-{stamp}-{uid}.parquet"
        tmp = out.with_suffix(".parquet.tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(out)
        written.append(out)
    return written


def append_jsonl(path, rows, *, known_addresses=()):
    if not rows:
        return 0
    _validate_timestamps(rows)
    assert_no_wallet_leaks(rows, known_addresses=known_addresses)
    lines = []
    for row in rows:
        encoded = json.dumps(row, sort_keys=True)
        assert_no_wallet_leaks(encoded, known_addresses=known_addresses)
        lines.append(encoded)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return len(lines)
