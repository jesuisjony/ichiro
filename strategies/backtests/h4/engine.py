import numpy as np
import pandas as pd

from ichiro.liquid_registry import DEEP_ADV, VENUES


def positions(opening, weights, band):
    quantities = np.zeros(weights.shape)
    previous = np.zeros(len(weights.columns))
    for i, (prices, desired) in enumerate(zip(opening.to_numpy(), weights.to_numpy())):
        held = previous * prices
        keep = (held * desired > 0) & (abs(desired - held) <= band * abs(desired))
        quantities[i] = np.where(keep, previous, desired / prices)
        previous = quantities[i]
    return pd.DataFrame(quantities, index=weights.index, columns=weights.columns)


def simulate(data, targets, delay=0, cost=1, band=0.25):
    venue = VENUES["binance"]
    days = targets.index
    opening = data["open"].loc[days, targets.columns]
    closing = data["close"].loc[days]
    units = positions(opening, targets.shift(delay, fill_value=0), band)
    incoming = units.shift(fill_value=0)
    gap = opening - closing.shift(fill_value=0)
    gross = (incoming * gap + units * (closing - opening)).sum(axis=1)

    midnight = data["midnight"].loc[days]
    later = data["funding"].loc[days] - midnight
    funding = -(incoming * midnight + units * later).sum(axis=1)

    deltas = units - incoming
    turnover = deltas.abs() * opening
    trades = turnover.gt(0).sum(axis=1)
    liquidation = units.iloc[-1].abs() * closing.iloc[-1]
    turnover.iloc[-1] += liquidation
    trades.iloc[-1] += liquidation.gt(0).sum()
    adv = data["quote"].rolling(30).mean().shift(1 + delay).loc[days]
    slip = venue.thin_bps + adv.gt(DEEP_ADV) * (venue.deep_bps - venue.thin_bps)
    charges = (turnover * (venue.fee_bps + slip)).sum(axis=1) * cost / 10_000

    daily = pd.DataFrame({
        "gross": gross,
        "funding": funding,
        "cost": charges,
        "net": gross + funding - charges,
        "turnover": turnover.sum(axis=1),
        "trades": trades,
        "active": units.ne(0).any(axis=1),
    })
    daily.attrs["fills"] = [
        (days[i], "open", deltas.columns[j], deltas.iat[i, j])
        for i, j in zip(*np.nonzero(deltas.to_numpy()))
    ] + [
        (days[-1], "close", symbol, -quantity)
        for symbol, quantity in units.iloc[-1].items() if quantity
    ]
    return daily
