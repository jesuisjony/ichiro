"""Check historical public metrics without inferring their publication time."""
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
