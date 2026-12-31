import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ichiro import g3_signal, g3_sim
from ichiro.g3_signal import COINS, ORIGIN


TRIALS = {
    "H8": (0.50, 0.80),
    "scale25": (0.25, 0.80),
    "scale75": (0.75, 0.80),
    "p70": (0.50, 0.70),
    "p90": (0.50, 0.90),
}


def rebalance(weights, eligible):
    held = np.zeros(len(COINS))
    result = np.empty_like(weights)
    for i, (candidate, ok) in enumerate(zip(weights, eligible.to_numpy())):
        if ((held != 0) & ~ok).any() or (i % 12 == 0 and abs(candidate - held).sum() >= 0.10):
            held = candidate
        result[i] = held
    return pd.DataFrame(result, index=eligible.index, columns=COINS)


def high_regime(median, percentile):
    return median > median.rolling(180).quantile(percentile, interpolation="linear")


def portfolios(history):
    baseline = g3_signal.targets(history)
    log_price = np.log(pd.DataFrame({coin: history[coin].close for coin in COINS}))
    turnover = pd.DataFrame({coin: history[coin].turnover for coin in COINS})
    sigma = log_price.diff().rolling(180).std().clip(lower=0.0001)
    eligible = (turnover.rolling(180).sum() / 30 > 50e6) & sigma.notna()
    trend = sum(np.tanh(log_price.diff(h) / (sigma * np.sqrt(h))) for h in (84, 180, 360, 720)) / 4
    scale = 0.35 * (1 / sigma) / np.sqrt(2190)
    raw = (trend * scale).where(eligible).div(eligible.sum(axis=1), axis=0)
    weights = raw.fillna(0).to_numpy()
    weights = weights / np.maximum(1, abs(weights).sum(axis=1, keepdims=True))
    if not baseline.equals(rebalance(weights, eligible)):
        raise ValueError("Unscaled targets differ from frozen G3")

    books = {"G3": baseline}
    median = sigma.where(eligible).median(axis=1)
    for name, (factor, percentile) in TRIALS.items():
        multiplier = np.where(high_regime(median, percentile), factor, 1.0)
        books[name] = rebalance(weights * multiplier[:, None], eligible)
    return books


def metrics(frame):
    equity = frame.net.cumsum()
    return {
        "max_drawdown": float((equity.cummax().clip(lower=0) - equity).max()),
        "net": float(frame.net.sum()),
        "turnover": sum(abs(f["delta_units"]) * f["open"] for fills in frame.fills for f in fills),
    }


def gates(validation):
    base, trial = validation["G3"], validation["H8"]
    return {
        "drawdown": trial["max_drawdown"] <= 0.8 * base["max_drawdown"],
        "net": trial["net"] >= base["net"] - 0.02,
        "turnover": trial["turnover"] <= 1.25 * base["turnover"],
        "neighbors": all(
            validation[name]["max_drawdown"] <= base["max_drawdown"]
            for name in TRIALS if name != "H8"
        ),
    }


def study(bars, split):
    history = {
        coin: frame.resample("4h").agg({"close": "last", "turnover": "sum"})
        for coin, frame in bars.items()
    }
    training, validation = {}, {}
    for name, targets in portfolios(history).items():
        book = g3_sim.simulate(bars, targets, ORIGIN + pd.Timedelta(days=30), lag=2, cost=2)
        training[name] = metrics(book[book.index < split])
        validation[name] = metrics(book[book.index >= split])
    checks = gates(validation)
    return {
        "training": training,
        "validation": validation,
        "gates": checks,
        "verdict": "PASS" if all(checks.values()) else "FAIL",
    }


if __name__ == "__main__":
    from .inputs import SPLIT, load

    print(json.dumps(study(load(Path(sys.argv[1])), SPLIT), indent=2, allow_nan=False))
