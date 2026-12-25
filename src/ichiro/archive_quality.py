"""Check historical public metrics without inferring their publication time."""
import json
from datetime import datetime, timedelta
from math import isfinite


def coverage(day, symbol, rows):
    """Summarize a UTC day of five-minute open-interest observations."""
    start = datetime.combine(day, datetime.min.time())
    seen = set()
    for row in rows:
        stamp = datetime.strptime(row["create_time"], "%Y-%m-%d %H:%M:%S")
        if stamp.date() != day or row["symbol"] != symbol or not symbol:
            raise ValueError("Wrong archive identity")
        if stamp in seen or stamp.second or stamp.minute % 5:
            raise ValueError("Duplicate or off-grid observation")
        value = float(row["sum_open_interest"])
        if not isfinite(value) or value < 0:
            raise ValueError("Invalid open interest")
        seen.add(stamp)
    missing = [i for i in range(288) if start + timedelta(minutes=i * 5) not in seen]
    return {"observed": len(seen), "missing": missing}


def window_coverage(start, end, symbol, archives):
    """Keep absent UTC days and measure the longest continuous data outage."""
    if start > end or not symbol.strip() or any(not start <= day <= end for day in archives):
        raise ValueError("Invalid archive window")
    observed = absent = partial = gap = longest = 0
    days = (end - start).days + 1
    for offset in range(days):
        day = start + timedelta(days=offset)
        result = coverage(day, symbol, archives.get(day, ()))
        observed += result["observed"]
        absent += day not in archives
        partial += day in archives and bool(result["missing"])
        missing = set(result["missing"])
        for index in range(288):
            gap = gap + 1 if index in missing else 0
            longest = max(longest, gap)
    return {"days": days, "absent_days": absent, "incomplete_files": partial,
            "observed": observed, "missing": days * 288 - observed,
            "longest_gap_minutes": longest * 5}


def prospective_coverage(root, now):
    step = 300_000
    observed = {}
    outages = {}
    first = {}
    latest = {}
    for path in sorted((root / "data/manifests/prospective").glob("*/*.json"), reverse=True):
        record = json.loads(path.read_text())
        slot = record["start_ms"] // step
        raw = root / record["path"]
        present = raw.is_file()
        if present and any(feed not in latest for feed in record["feeds"]):
            for line in reversed(raw.read_bytes().splitlines()):
                row = json.loads(line)
                if "outage" not in row:
                    latest.setdefault(row["feed"], row["received_ms"])
        for feed in set(record["feeds"] + record["outages"]):
            first[feed] = min(first.get(feed, slot), slot)
            observed.setdefault(feed, set())
            if present and feed in record["feeds"]:
                observed[feed].add(slot)
            if not present or feed in record["outages"]:
                outages[feed] = outages.get(feed, 0) + 1
    for feed, slots in sorted(observed.items()):
        end = now // step
        missing = end - first[feed] - sum(slot < end for slot in slots)
        yield feed, max(0, missing), outages.get(feed, 0), len(slots), latest.get(feed)
