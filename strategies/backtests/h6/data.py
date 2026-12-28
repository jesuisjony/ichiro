import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

CACHE = Path.home() / ".cache" / "ichiro" / "h6" / "binance"
MANIFEST = Path(__file__).with_name("binance.sha256")
START = {
    "BTCUSDT": pd.Timestamp("2024-01-11", tz="UTC"),
    "ETHUSDT": pd.Timestamp("2024-07-23", tz="UTC"),
}
END = pd.Timestamp("2026-12-24", tz="UTC")
DECEMBER = pd.Timestamp("2026-12-01", tz="UTC")


def archives(symbol):
    months = pd.date_range(START[symbol].replace(day=1), DECEMBER, freq="MS", inclusive="left")
    days = pd.date_range(DECEMBER, END, inclusive="left")
    for month in months:
        yield "monthly", f"{symbol}-5m-{month:%Y-%m}.zip"
    for day in days:
        yield "daily", f"{symbol}-5m-{day:%Y-%m-%d}.zip"


def fetch(symbol):
    with requests.Session() as session:
        retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        for period, name in archives(symbol):
            path = CACHE / name
            if path.exists():
                continue
            url = f"https://data.binance.vision/data/futures/um/{period}/klines/{symbol}/5m/{name}"
            response = session.get(url, timeout=30)
            response.raise_for_status()
            path.write_bytes(response.content)

        path = CACHE / f"{symbol}-fundingRate.json"
        if path.exists():
            return
        cursor = START[symbol].value // 10**6
        end = END.value // 10**6 - 1
        events = []
        while cursor <= end:
            response = session.get(
                "https://fapi.binance.com/fapi/v1/fundingRate",
                params=dict(symbol=symbol, startTime=cursor, endTime=end, limit=1000),
                timeout=30,
            )
            response.raise_for_status()
            batch = response.json()
            events.extend(batch)
            if len(batch) < 1000:
                break
            cursor = batch[-1]["fundingTime"] + 1
        path.write_text(json.dumps(events, sort_keys=True, separators=(",", ":")))


def load(symbol):
    hashes = {name: digest for digest, name in (line.split() for line in MANIFEST.read_text().splitlines())}

    def read(name):
        raw = (CACHE / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != hashes[name]:
            raise ValueError(f"{name} differs from frozen manifest")
        return raw

    bars = pd.concat(
        pd.read_csv(BytesIO(read(name)), compression="zip", usecols=[0, 1, 2, 3, 4, 7])
        for _, name in archives(symbol)
    )
    bars.index = pd.to_datetime(bars.pop("open_time"), unit="ms", utc=True)
    bars = bars.rename(columns={"quote_volume": "quote"}).loc[START[symbol]:]
    expected = pd.date_range(START[symbol], END, freq="5min", inclusive="left")
    if not bars.index.equals(expected):
        raise ValueError(f"{symbol} incomplete five-minute bars")
    if not (bars[["open", "high", "low", "close"]] > 0).all().all() or not (bars.quote >= 0).all():
        raise ValueError(f"{symbol} invalid bars")

    events = json.loads(read(f"{symbol}-fundingRate.json"))
    times = pd.to_datetime([e["fundingTime"] for e in events], unit="ms", utc=True).floor("s")
    if not times.equals(pd.date_range(START[symbol], END, freq="8h", inclusive="left")):
        raise ValueError(f"{symbol} incomplete funding schedule")
    funding = pd.DataFrame({
        "rate": [float(e["fundingRate"]) for e in events],
        "mark": [float(e["markPrice"]) for e in events],
    }, index=times)
    if not (funding.mark > 0).all() or funding.rate.isna().any():
        raise ValueError(f"{symbol} invalid settlements")
    return bars, funding


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(fetch, START))
    for symbol in START:
        load(symbol)
