import hashlib
from pathlib import Path

import pandas as pd
import requests

from ichiro import liquid_download
from ichiro.g3_signal import COINS, ORIGIN


def _klines(symbol, grid):
    candles = []
    for offset in range(0, len(grid), 1000):
        page = grid[offset:offset + 1000]
        params = {
            "symbol": symbol, "interval": "4h", "limit": 1000,
            "startTime": page[0].value // 10**6,
            "endTime": page[-1].value // 10**6 + 4 * liquid_download.HOUR_MS - 1,
        }
        rows = liquid_download._rows(requests.get(
            liquid_download.BINANCE + "klines", params=params, timeout=30
        ))
        candles.extend((r[0], r[4], r[7]) for r in rows)
    bars = liquid_download._frame(candles, ["close", "turnover"], grid)
    if (bars.close <= 0).any() or (bars.turnover < 0).any():
        raise ValueError("Invalid Binance four-hour candle")
    return bars


def _cached(root, venue, coin, start, end, interval):
    aligned = start.floor(interval) == start and end.floor(interval) == end
    if not aligned or not start < end <= pd.Timestamp.now(tz="UTC"):
        raise ValueError("Expected completed UTC bars")
    symbol = coin + "USDT" if venue == "binance" else coin
    directory = Path(root) / "inputs" / f"{venue}-{symbol}-{interval}"
    directory.mkdir(parents=True, exist_ok=True)
    parts = []
    cursor = start
    for path in sorted(directory.glob("*.parquet")):
        if path.stem != f"{cursor:%Y%m%d%H}-{hashlib.sha256(path.read_bytes()).hexdigest()}":
            raise ValueError(f"Changed G3 input or gap at {path}")
        frame = pd.read_parquet(path)
        parts.append(frame)
        cursor = frame.index[-1] + pd.Timedelta(interval)
    if cursor < end:
        grid = pd.date_range(cursor, end, freq=interval, inclusive="left")
        if interval == "4h":
            frame = _klines(symbol, grid)
        else:
            frame = liquid_download.fetch_hours(venue, symbol, grid)
        frame.attrs.update(label="exploratory", evidence="not Phase 3 evidence")
        tmp = directory / "pending.tmp"
        frame.to_parquet(tmp)
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        tmp.replace(directory / f"{cursor:%Y%m%d%H}-{digest}.parquet")
        parts.append(frame)
    bars = pd.concat(parts)
    if not bars.index.equals(pd.date_range(start, end, freq=interval, inclusive="left")):
        raise ValueError("Incomplete or unexpected G3 history")
    return bars


def binance_history(root, end):
    return {coin: _cached(root, "binance", coin, ORIGIN, end, "4h") for coin in COINS}


def load(root, start, end):
    return {
        venue: {coin: _cached(root, venue, coin, start, end, "1h") for coin in COINS}
        for venue in ("binance", "hyperliquid")
    }
