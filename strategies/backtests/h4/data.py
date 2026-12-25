import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "data/manifests/liquid-perps-registry.json"
CACHE = ROOT / "data/raw/h4"
MANIFEST = Path(__file__).with_name("manifests.sha256")
START_DATE = pd.Timestamp("2025-12-24")
END_DATE = pd.Timestamp("2026-12-24")
START = START_DATE.value // 10**6
END = END_DATE.value // 10**6
VENUE = json.loads(REGISTRY.read_bytes())["venues"]["binance"]
SYMBOLS = sorted(set(VENUE["instruments"]) - {"PUMPUSDT"})


def fetch(symbol):
    path = CACHE / f"{symbol}.json"
    if path.exists():
        return
    with requests.Session() as session:
        retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))

        def query(route, start, **extra):
            response = session.get(
                f"https://fapi.binance.com/fapi/v1/{route}",
                params=dict(symbol=symbol, startTime=start, endTime=END - 1, limit=1000, **extra),
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

        candles = query("klines", START, interval="1d")
        events = []
        cursor = START
        while cursor < END:
            batch = query("fundingRate", cursor)
            events.extend([[row["fundingTime"], row["fundingRate"], row["markPrice"]] for row in batch])
            if len(batch) < 1000:
                break
            cursor = events[-1][0] + 1
        print(symbol, len(candles), len(events), flush=True)
        path.write_text(json.dumps([candles, events], separators=(",", ":")))


def daily(symbol):
    candles, events = json.loads((CACHE / f"{symbol}.json").read_bytes())
    days = pd.date_range(START_DATE, END_DATE, inclusive="left")
    if not pd.to_datetime([bar[0] for bar in candles], unit="ms").equals(days):
        raise ValueError(f"{symbol} incomplete daily candles")
    prices = pd.DataFrame(candles, index=days)[[1, 4, 7]].astype(float)
    prices.columns = ["open", "close", "quote"]
    interval = VENUE["instruments"][symbol].get("interval_hours", VENUE["interval_hours"])
    expected = pd.date_range(START_DATE, END_DATE, freq=f"{interval}h", inclusive="left")
    expected = expected.drop(pd.Timestamp("2026-06-24 04:00"), errors="ignore")
    times = pd.to_datetime([event[0] for event in events], unit="ms").floor("s")
    if not times.equals(expected):
        raise ValueError(f"{symbol} unexpected funding schedule")
    settlements = pd.DataFrame(events, index=times, columns=["time", "rate", "mark"])
    rates = settlements.rate.astype(float)
    marks = settlements.mark.astype(float)
    if not (marks > 0).all() or rates.isna().any() or not (prices > 0).all().all():
        raise ValueError(f"{symbol} invalid market data")
    funding = rates * marks
    prices["funding"] = funding.resample("D").sum()
    prices["midnight"] = funding.loc[days]
    prices["rate"] = rates.resample("D").last()
    return prices


def load():
    paths = [REGISTRY, *(CACHE / f"{symbol}.json" for symbol in SYMBOLS)]
    hashes = "".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(ROOT)}\n"
        for path in paths
    )
    if hashes != MANIFEST.read_text():
        raise ValueError("H4 market data differs from frozen manifest")
    panel = pd.concat({symbol: daily(symbol) for symbol in SYMBOLS}, axis=1)
    return {key: panel.xs(key, axis=1, level=1) for key in panel.columns.levels[1]}


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, SYMBOLS))
    load()
