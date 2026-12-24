import numpy as np
import pandas as pd

from ichiro.liquid_registry import DEEP_ADV, MIN_ADV, VENUES, settlement_hours


def trailing_turnover(turnover):
    return turnover.rolling(30 * 24).sum() / 30


def example_signal(bars, lookback=24, threshold=0.0, cadence=1):
    if lookback < 1 or cadence < 1:
        raise ValueError("Expected a positive lookback and cadence")
    momentum = bars.close.pct_change(lookback)
    carry = bars.funding.fillna(0).rolling(lookback).sum()
    score = momentum - bars.premium - carry
    eligible = trailing_turnover(bars.turnover) > MIN_ADV
    target = np.sign(score).where(eligible & (score.abs() > threshold), 0.0)
    return target.iloc[::cadence].reindex(bars.index, method="ffill")


def simulate(bars, signal, venue, *, delay=0, cost=1, history=None, symbol=None, flatten=True):
    model = VENUES[venue]
    if delay not in (0, 1) or not np.isfinite(cost) or cost < 0:
        raise ValueError("Invalid delay or cost multiplier")
    if bars.empty or not signal.index.equals(bars.index) or not signal.between(-1, 1).all():
        raise ValueError("Expected one target weight per bar")
    turnover = bars.turnover
    if history is not None:
        turnover = pd.concat([history.turnover, turnover])
    index = turnover.index
    if (
        str(index.tz) != "UTC"
        or index[0] != index[0].floor("h")
        or not index.equals(pd.date_range(index[0], periods=len(index), freq="h"))
    ):
        raise ValueError("Expected contiguous hourly UTC bars")
    prices = bars[["open", "close"]]
    if not np.isfinite(prices).all().all() or (prices <= 0).any().any():
        raise ValueError("Invalid price")
    if not np.isfinite(turnover).all() or (turnover < 0).any():
        raise ValueError("Invalid turnover")
    due = bars.index.hour % settlement_hours(venue, symbol) == 0
    rates = bars.funding
    if not np.array_equal(rates.notna(), due) or not np.isfinite(rates[due]).all():
        raise ValueError("Missing or unexpected settlement")
    mark = bars.get("mark", bars.open).fillna(bars.open)[due]
    if not np.isfinite(mark).all() or (mark <= 0).any():
        raise ValueError("Invalid funding mark")

    daily = trailing_turnover(turnover)
    adv = daily.shift().loc[bars.index]
    eligible = daily.loc[bars.index] > MIN_ADV
    target = signal.where(eligible, 0).shift(1 + delay, fill_value=0)
    units = target / bars.open
    end = bars.open.shift(-1, fill_value=bars.close.iloc[-1])
    traded = (units - units.shift(fill_value=0)).abs() * bars.open
    if flatten:
        traded.iloc[-1] += abs(units.iloc[-1]) * end.iloc[-1]
    slip = np.where(adv > DEEP_ADV, model.deep_bps, model.thin_bps)
    cash = (rates[due] * mark).reindex(bars.index, fill_value=0)
    result = pd.DataFrame(index=bars.index)
    result["gross"] = units * (end - bars.open)
    result["fund"] = -units * cash.shift(-1, fill_value=0)
    result["fee"] = traded * cost * model.fee_bps / 10_000
    result["slip"] = traded * cost * slip / 10_000
    result["net"] = result.gross + result.fund - result.fee - result.slip
    result["active"] = units != 0
    return result
