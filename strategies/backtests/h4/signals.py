import numpy as np

from ichiro.liquid_registry import MIN_ADV


def targets(data, rule, lookback=60):
    close = data["close"]
    vol = close.pct_change().rolling(20).std()
    momentum = close.pct_change(lookback)
    liquid = data["quote"].rolling(30).mean() > MIN_ADV
    eligible = liquid & vol.gt(0) & np.isfinite(vol) & momentum.notna()
    count = eligible.sum(axis=1)
    scale = (0.4 / (vol * np.sqrt(365))).clip(upper=1).where(eligible, 0)

    if rule == "H4a":
        direction = np.sign(momentum)
        agree = direction == np.sign(close.pct_change(20))
        weights = (direction * scale).div(count, axis=0).where(eligible & agree, 0)
    elif rule == "H4b":
        score = (momentum / vol).where(eligible).sort_index(axis=1)
        rank = score.rank(axis=1, method="first", ascending=False)
        long = rank.le(3)
        short = rank.gt(count - 3, axis=0)
        direction = (long.astype(int) - short.astype(int)).where(count >= 6, 0)
        adverse = direction * data["rate"] > 0.0005
        counter = direction.mul(momentum["BTCUSDT"], axis=0) < 0
        weights = (direction * scale / 6).mask(adverse, 0)
        weights = weights.mask(counter, weights / 2)
    else:
        raise ValueError(rule)
    return weights.reindex(columns=close.columns).shift(1, fill_value=0)
