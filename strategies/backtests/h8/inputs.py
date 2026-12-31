import hashlib
from pathlib import Path

import pandas as pd
import requests

from ichiro.g3_signal import COINS, ORIGIN

SPLIT = pd.Timestamp("2024-01-01", tz="UTC")
END = pd.Timestamp("2025-07-01", tz="UTC")
BASE = "https://data.binance.vision/data/futures/um/"
MANIFEST = Path(__file__).with_name("inputs.sha256")


def archives(coin, kind):
    symbol = coin + "USDT"
    interval = "fundingRate" if kind == "fundingRate" else "1h"
    folder = f"{kind}/{symbol}" if kind == "fundingRate" else f"{kind}/{symbol}/1h"
    for month in pd.date_range(ORIGIN, END, freq="MS", inclusive="left"):
        yield f"monthly/{folder}/{symbol}-{interval}-{month:%Y-%m}.zip"
    if kind == "klines" and coin in ("SOL", "XRP"):
        for day in ("2022-02-26", "2022-02-27", "2022-02-28", "2022-04-01", "2022-04-02"):
            yield f"daily/{folder}/{symbol}-1h-{day}.zip"


def read_series(root, hashes, coin, kind, columns):
    parts = []
    for name in archives(coin, kind):
        path = root / name.split("/", 1)[1].replace("/", "_")
        if not path.exists():
            response = requests.get(BASE + name, timeout=60)
            response.raise_for_status()
            path.write_bytes(response.content)
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f"Changed archive {name}")
        part = pd.read_csv(path, header=None, usecols=list(columns))
        if not str(part.iloc[0, 0]).isdigit():
            part = part.iloc[1:]
        parts.append(part)
    frame = pd.concat(parts).rename(columns=columns)
    frame.index = pd.to_datetime(frame.pop("time").astype("int64"), unit="ms", utc=True).dt.floor("h")
    return frame.astype(float).sort_index()


def load(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    hashes = dict(line.split()[::-1] for line in MANIFEST.read_text().splitlines())
    hours = pd.date_range(ORIGIN, END, freq="h", inclusive="left")
    bars = {}
    for coin in COINS:
        prices = read_series(root, hashes, coin, "klines", {0: "time", 1: "open", 4: "close", 7: "turnover"})
        rates = read_series(root, hashes, coin, "fundingRate", {0: "time", 2: "funding"})
        marks = read_series(root, hashes, coin, "markPriceKlines", {0: "time", 1: "mark"})
        if not prices.index.as_unit(hours.unit).equals(hours) or prices.isna().any().any():
            raise ValueError(f"Incomplete execution hours for {coin}")
        if not hours[::8].isin(rates.index).all() or rates.funding.isna().any():
            raise ValueError(f"Incomplete funding for {coin}")
        for frame in (rates, marks):
            if not frame.index.is_unique or not frame.index.isin(hours).all():
                raise ValueError(f"Unexpected hours for {coin}")
        prices.index = hours
        bars[coin] = prices.join(rates).join(marks)
    return bars
