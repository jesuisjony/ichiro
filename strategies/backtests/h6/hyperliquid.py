import hashlib
from pathlib import Path

import pandas as pd
import requests

CACHE = Path.home() / ".cache" / "ichiro" / "h6-hl"
MANIFEST = Path(__file__).with_name("hl.sha256")
SOURCE = (
    "https://huggingface.co/datasets/tessera-analytics/hyperliquid-ohlcv-1m/"
    "resolve/720695946c69e27381bf751fa06f0c07bba65ffd"
)


def load(symbol):
    coin = symbol.removesuffix("USDT")
    hashes = {name: digest for digest, name in (line.split() for line in MANIFEST.read_text().splitlines())}
    CACHE.mkdir(parents=True, exist_ok=True)
    months = []
    for month in range(8, 12):
        name = f"ohlcv_1m_{coin}_2026-{month:02d}.csv.gz"
        path = CACHE / name
        if not path.exists():
            response = requests.get(f"{SOURCE}/{name}", timeout=90)
            response.raise_for_status()
            path.write_bytes(response.content)
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f"{name} differs from frozen manifest")
        months.append(pd.read_csv(path, usecols=[
            "time", "open", "high", "low", "close", "vwap", "volume", "funding_rate",
        ]))
    minutes = pd.concat(months)
    minutes.index = pd.to_datetime(minutes.pop("time"), utc=True)
    expected = pd.date_range("2026-08-01", "2026-12-01", inclusive="left", freq="min", tz="UTC")
    missing = expected.difference(minutes.index)
    if not minutes.index.equals(expected.difference(missing)) or not missing.hour.isin([8, 9, 10]).all():
        raise ValueError(f"{symbol} invalid coverage")
    if minutes.isna().any().any() or not (minutes[["open", "high", "low", "close", "vwap"]] > 0).all().all():
        raise ValueError(f"{symbol} invalid minute data")
    minutes["quote"] = minutes.volume * minutes.vwap
    groups = minutes.resample("5min")
    bars = groups.agg(dict(open="first", high="max", low="min", close="last", quote="sum"))
    funding = pd.DataFrame({
        "rate": minutes.funding_rate.shift(-1, freq="min"),
        "mark": minutes.open,
    })
    return bars[groups.size() == 5], funding.reindex(expected[::60]).dropna()


if __name__ == "__main__":
    for symbol in ("BTCUSDT", "ETHUSDT"):
        load(symbol)
