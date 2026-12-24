import numpy as np
import pandas as pd


def bounce_entries(frame, periods, threshold):
    change = frame.close.pct_change(8)
    volume = frame.turnover.rolling(8).sum()
    phase = frame.index.hour % 8
    sigma = change.shift(8).groupby(phase).transform(lambda s: s.rolling(periods).std())
    normal = volume.shift(8).groupby(phase).transform(lambda s: s.rolling(periods).mean())
    falling = frame.funding.dropna().diff().lt(0).reindex(frame.index, method="ffill")
    return (
        (change < -2 * threshold * sigma)
        & (volume > normal)
        & ((frame.premium < 0) | falling)
    )


def targets(bars, start, rule, regime, lookback=1, threshold=1, cadence=1):
    close = pd.DataFrame({symbol: frame.close for symbol, frame in bars.items()})
    hours = close.loc[start:].index
    decisions = hours[::round(8 * cadence)]
    window = round(720 * lookback)
    btc = close["BTCUSDT"]
    if regime == "trend":
        path = btc.diff().abs().rolling(window).sum()
        eligible = btc.diff(window).abs() / path >= 0.1 * threshold
    elif regime == "quiet":
        eligible = btc.pct_change().rolling(window).std() * np.sqrt(8760) <= 0.6 * threshold
    elif regime == "base":
        eligible = pd.Series(True, index=close.index)
    else:
        raise ValueError(regime)

    if rule == "B-filter":
        direction = np.sign(close.pct_change(window))
        inverse = 1 / close.pct_change().rolling(window).std()
        weights = inverse.div(inverse.sum(axis=1), axis=0)
        aligned = direction.eq(direction["BTCUSDT"], axis=0)
        signal = (direction * weights).where(aligned, 0).where(eligible, 0)
        return signal.loc[decisions].reindex(hours, method="ffill")

    if rule != "C-bounce":
        raise ValueError(rule)
    signal = pd.DataFrame(0.0, index=hours, columns=close.columns)
    for j, frame in enumerate(bars.values()):
        entries = bounce_entries(frame, round(90 * lookback), threshold) & eligible
        available = 0
        for i in np.flatnonzero(entries.loc[hours] & hours.isin(decisions)):
            if i >= available:
                available = i + 24
                signal.iloc[i:available, j] = 0.5
    return signal
