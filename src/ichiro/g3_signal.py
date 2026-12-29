import numpy as np
import pandas as pd


COINS = ("BTC", "ETH", "SOL", "BNB", "XRP")
ORIGIN = pd.Timestamp("2021-01-01", tz="UTC")


def targets(history: dict[str, pd.DataFrame]) -> pd.DataFrame:
    if set(history) != set(COINS):
        raise ValueError("Expected the five frozen G3 majors")
    index = history["BTC"].index
    grid = pd.date_range(ORIGIN, periods=len(index), freq="4h", unit=index.unit)
    if index.empty or any(not frame.index.equals(grid) for frame in history.values()):
        raise ValueError("Expected complete four-hour UTC history from the G3 origin")

    close = pd.DataFrame({coin: history[coin].close for coin in COINS})
    turnover = pd.DataFrame({coin: history[coin].turnover for coin in COINS})
    log_price = np.log(close)
    sigma = log_price.diff().rolling(180).std().clip(lower=0.0001)
    eligible = (turnover.rolling(180).sum() / 30 > 50e6) & sigma.notna()
    trend = sum(np.tanh(log_price.diff(h) / (sigma * np.sqrt(h))) for h in (84, 180, 360, 720)) / 4
    scale = 0.35 * (1 / sigma) / np.sqrt(2190)
    raw = (trend * scale).where(eligible).div(eligible.sum(axis=1), axis=0)
    weights = raw.fillna(0).to_numpy()
    weights = weights / np.maximum(1, abs(weights).sum(axis=1, keepdims=True))

    held = np.zeros(len(COINS))
    result = np.empty_like(weights)
    for i, (candidate, ok) in enumerate(zip(weights, eligible.to_numpy())):
        if ((held != 0) & ~ok).any() or (i % 12 == 0 and abs(candidate - held).sum() >= 0.10):
            held = candidate
        result[i] = held
    return pd.DataFrame(result, index=grid.rename(index.name), columns=COINS)
