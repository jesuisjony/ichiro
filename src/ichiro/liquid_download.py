import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ichiro.liquid_registry import VENUES, settlement_hours

BINANCE = "https://fapi.binance.com/fapi/v1/"
HYPERLIQUID = "https://api.hyperliquid.xyz/info"
HOUR_MS = 3_600_000


def _rows(response):
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("Expected an array of public market data")
    return rows


def _binance(symbol, times):
    def get(kind, **params):
        return _rows(requests.get(
            BINANCE + kind, params=dict(symbol=symbol, limit=500, **times, **params), timeout=30
        ))

    candles = [(r[0], r[1], r[4], r[7]) for r in get("klines", interval="1h")]
    premium = [(r[0], r[4]) for r in get("premiumIndexKlines", interval="1h")]
    funding = [(r["fundingTime"], r["fundingRate"], r.get("markPrice") or None)
               for r in get("fundingRate")]
    return candles, premium, funding


def _hyperliquid(symbol, times):
    def post(body):
        return _rows(requests.post(HYPERLIQUID, json=body, timeout=30))

    params = dict(coin=symbol, **times)
    rows = post({"type": "candleSnapshot", "req": dict(interval="1h", **params)})
    candles = [(r["t"], r["o"], r["c"], float(r["v"]) * float(r["c"])) for r in rows]
    history = post({"type": "fundingHistory", **params})
    funding = [(r["time"], r["fundingRate"], None) for r in history]
    premium = [(r["time"] // HOUR_MS * HOUR_MS, r["premium"]) for r in history]
    return candles, premium, funding


def _frame(rows, columns, expected):
    frame = pd.DataFrame(rows, columns=["time", *columns]).set_index("time").astype(float)
    if "funding" in columns:
        if (frame.index % HOUR_MS >= 60_000).any():
            raise ValueError("Funding outside the settlement minute")
        frame.index = frame.index // HOUR_MS * HOUR_MS
    frame.index = pd.to_datetime(frame.index, unit="ms", utc=True)
    if not frame.index.is_unique:
        raise ValueError(f"Duplicate {columns} timestamp")
    missing = expected.difference(frame.index)
    if len(missing):
        raise ValueError(f"Missing {columns} at {missing[0]}")
    extra = frame.index.difference(expected)
    if len(extra):
        raise ValueError(f"Unexpected {columns} at {extra[0]}")
    for column in columns:
        values = frame[column].dropna() if column == "mark" else frame[column]
        if not np.isfinite(values).all():
            raise ValueError(f"Invalid {column}")
    return frame.loc[expected]


def paths(venue, symbol, start, end):
    stem = f"{venue}-{symbol}-{start:%Y%m%d%H}-{end:%Y%m%d%H}"
    path = Path("data/raw/liquid") / f"{stem}.parquet"
    manifest = Path("data/manifests") / f"{stem}.json"
    return path, manifest


def fetch_hours(venue, symbol, hours):
    pages = []
    for offset in range(0, len(hours), 480):
        page = hours[offset:offset + 480]
        times = dict(startTime=page[0].value // 10**6, endTime=page[-1].value // 10**6 + HOUR_MS - 1)
        fetch = _binance if venue == "binance" else _hyperliquid
        candles, premium, funding = fetch(symbol, times)
        bars = _frame(candles, ["open", "close", "turnover"], page)
        if (bars[["open", "close"]] <= 0).any().any() or (bars.turnover < 0).any():
            raise ValueError("Invalid candle")
        settlements = page[page.hour % settlement_hours(venue, symbol) == 0]
        rates = _frame(funding, ["funding", "mark"], settlements)
        if (rates.mark <= 0).any():
            raise ValueError("Invalid funding mark")
        bars["premium"] = _frame(premium, ["premium"], page).premium
        pages.append(bars.join(rates))

    return pd.concat(pages)


def download(venue, symbol, start, end):
    spec = VENUES[venue]
    if symbol not in spec.symbols:
        raise ValueError("Unknown instrument")
    start, end = pd.to_datetime(start, utc=True), pd.to_datetime(end, utc=True)
    now = pd.Timestamp.now(tz="UTC")
    if not start < end <= now or start.floor("h") != start or end.floor("h") != end:
        raise ValueError("Use a nonempty range of completed UTC hours")
    hours = pd.date_range(start, end, freq="h", inclusive="left")
    result = fetch_hours(venue, symbol, hours)
    path, manifest = paths(venue, symbol, start, end)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(path)
    sources = ([BINANCE + kind for kind in ("klines", "premiumIndexKlines", "fundingRate")]
               if venue == "binance" else [HYPERLIQUID + " " + kind for kind in ("candleSnapshot", "fundingHistory")])
    metadata = {
        "source": sources, "symbol": symbol, "venue": venue, "interval": "1h",
        "start": start.isoformat(), "end_exclusive": end.isoformat(), "fetched_at": now.isoformat(),
        "path": str(path), "rows": len(result), "settlements": int(result.funding.count()),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    manifest.write_text(json.dumps(metadata, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download completed UTC hours in [start, end)")
    parser.add_argument("venue", choices=VENUES)
    parser.add_argument("symbol")
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    download(args.venue, args.symbol, args.start, args.end)
