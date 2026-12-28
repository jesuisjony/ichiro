import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

CACHE = Path.home() / ".cache" / "ichiro" / "h5"
MANIFEST = Path(__file__).with_name("manifests.sha256")
START = {
    "BTCUSDT": "2020-01-01",
    "ETHUSDT": "2020-01-01",
    "SOLUSDT": "2025-02-01",
    "XRPUSDT": "2025-04-01",
}
END = pd.Timestamp("2026-12-24", tz="UTC")


def fetch(symbol):
    start = pd.Timestamp(START[symbol], tz="UTC").value // 10**6
    end = END.value // 10**6 - 1
    with requests.Session() as session:
        retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))

        def history(route, until, **extra):
            path = CACHE / f"{symbol}-{route}.json"
            if path.exists():
                return json.loads(path.read_bytes())
            cursor = start
            rows = []
            while cursor <= until:
                response = session.get(
                    f"https://fapi.binance.com/fapi/v1/{route}",
                    params=dict(symbol=symbol, startTime=cursor, endTime=until, limit=1000, **extra),
                    timeout=30,
                )
                response.raise_for_status()
                batch = response.json()
                rows.extend(batch)
                if len(batch) < 1000:
                    break
                cursor = (batch[-1]["fundingTime"] if route == "fundingRate" else batch[-1][0]) + 1
            path.write_text(json.dumps(rows, sort_keys=True, separators=(",", ":")))
            print(symbol, route, len(rows), flush=True)
            return rows

        events = history("fundingRate", end)
        missing = [e["fundingTime"] for e in events if not e.get("markPrice")]
        if missing:
            history("markPriceKlines", max(missing) + 3599999, interval="1h")
        history("klines", end, interval="1h")


def load(symbol):
    hashes = {name: digest for digest, name in (line.split() for line in MANIFEST.read_text().splitlines())}

    def read(route):
        name = f"{symbol}-{route}.json"
        raw = (CACHE / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != hashes[name]:
            raise ValueError(f"{name} differs from frozen manifest")
        return json.loads(raw)

    start = pd.Timestamp(START[symbol], tz="UTC")
    rows = read("klines")
    times = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    if not times.equals(pd.date_range(start, END, freq="h", inclusive="left")):
        raise ValueError(f"{symbol} incomplete hourly bars")
    bars = pd.DataFrame(rows, index=times)[[1, 2, 3, 4, 7]].astype(float)
    bars.columns = ["open", "high", "low", "close", "quote"]
    events = read("fundingRate")
    times = pd.to_datetime([e["fundingTime"] for e in events], unit="ms", utc=True).floor("s")
    if not times.equals(pd.date_range(start, END, freq="8h", inclusive="left")):
        raise ValueError(f"{symbol} incomplete funding schedule")
    funding = pd.DataFrame({
        "rate": [float(e["fundingRate"]) for e in events],
        "mark": [float(e["markPrice"]) if e.get("markPrice") else None for e in events],
    }, index=times)
    if funding.mark.isna().any():
        marks = read("markPriceKlines")
        hours = pd.to_datetime([r[0] for r in marks], unit="ms", utc=True)
        funding["mark"] = funding.mark.fillna(pd.Series([float(r[1]) for r in marks], index=hours))
    if not (bars.iloc[:, :4] > 0).all().all() or not (bars.quote >= 0).all():
        raise ValueError(f"{symbol} invalid hourly bars")
    if not (funding.mark > 0).all() or funding.rate.isna().any():
        raise ValueError(f"{symbol} invalid settlements")
    return bars, funding


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, START))
    for symbol in START:
        load(symbol)
