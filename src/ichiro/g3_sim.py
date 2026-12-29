import numpy as np
import pandas as pd

from ichiro.liquid import trailing_turnover
from ichiro.liquid_gates import bootstrap_bps


LABEL = "exploratory, not Phase 3 evidence"


def simulate(bars, targets, start, lag, cost):
    weights = targets.shift(lag).loc[start:]
    index = weights.index
    if not index.equals(pd.date_range(start, periods=len(index), freq="4h", unit=index.unit)):
        raise ValueError("Expected continuous four-hour targets")
    if set(bars) != set(weights) or not np.isfinite(weights).all().all():
        raise ValueError("Missing G3 weights or instruments")
    result = pd.DataFrame(0.0, index=index, columns=["gross", "funding", "cost"])
    result["active"] = weights.ne(0).any(axis=1)
    fills = [[] for _ in index]
    hours = pd.date_range(start, periods=len(index) * 4, freq="h")
    for coin, frame in bars.items():
        live = frame.loc[start:]
        if not live.index.equals(hours):
            raise ValueError("Expected complete execution hours")
        adv = trailing_turnover(frame.turnover).shift().loc[index]
        if adv.isna().any():
            raise ValueError("Missing previous turnover")
        bps = np.where(adv > 500e6, 7.5, 9.5) * cost
        price = live.open.loc[index]
        units = weights[coin] / price
        prior = units.shift(fill_value=0)
        delta = units - prior
        close = live.close.resample("4h").last()
        gap = (price - close.shift()).fillna(0)
        result["gross"] += prior * gap + units * (close - price)
        cash = live.funding.fillna(0) * live.mark.fillna(live.open)
        held = units.reindex(hours, method="ffill").shift(fill_value=0)
        result["funding"] -= (cash * held).resample("4h").sum()
        result["cost"] += delta.abs() * price * bps / 10_000
        for i in np.flatnonzero(delta):
            fills[i].append({
                "coin": coin, "open": float(price.iloc[i]),
                "delta_units": float(delta.iloc[i]), "cost_bps": float(bps[i]),
            })
    result["fills"] = fills
    result["net"] = result.gross + result.funding - result.cost
    if not np.isfinite(result.net).all():
        raise ValueError("Nonfinite G3 return")
    return result


def _summary(frame):
    equity = frame.net.cumsum()
    drawdown = equity.cummax().clip(lower=0) - equity
    days = frame.active.resample("D")
    complete = days.count() == 6
    return {
        "net": float(frame.net.sum()),
        "max_drawdown": float(drawdown.max()) if len(frame) else 0.0,
        "days": int(complete.sum()),
        "active_days": int(days.max()[complete].sum()),
    }


def scorecard(books):
    summaries = {
        venue: {name: _summary(frame) for name, frame in runs.items()}
        for venue, runs in books.items()
    }
    stress = summaries["binance"]["stress"]
    daily = books["binance"]["stress"].net.resample("D").sum(min_count=6).dropna()
    ci = list(bootstrap_bps(daily)) if len(daily) else None
    criteria = {
        "At least 180 complete prospective days": stress["days"] >= 180,
        "At least 30 active Binance days": stress["active_days"] >= 30,
        "Binance stress net > 0": stress["net"] > 0,
        "Binance stress 95% daily CI lower bound > 0": ci is not None and ci[0] > 0,
        "Binance stress max drawdown <= 13.20%": stress["max_drawdown"] <= 0.132,
        "Hyperliquid stress net > 0": summaries["hyperliquid"]["stress"]["net"] > 0,
    }
    return {
        "label": LABEL,
        "books": summaries,
        "daily_ci_bps": ci,
        "criteria": criteria,
        "eligible_for_jhonny_review": all(criteria.values()),
    }
