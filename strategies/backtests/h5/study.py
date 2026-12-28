import math
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
HOUR = timedelta(hours=1)
PRIMARY = ("BTCUSDT", "ETHUSDT")
CASES = {
    "base": {},
    "20bp": {"threshold": .002},
    "45bp": {"threshold": .0045},
    "24h": {"hours": 24},
    "72h": {"hours": 72},
    "delay": {"delay": 1},
    "double": {"multiple": 2},
    "random": {},
}


def account(entry, exit_price, side, risk, adv, settlements, multiple=1):
    gross = side * (exit_price / entry - 1) * 10000
    cost = 2 * multiple * (4.5 + (3 if adv > 500e6 else 5))
    funding = -side * (settlements.rate * settlements.mark).sum() / entry * 10000
    net = gross - cost + funding
    return dict(gross_bp=gross, cost_bp=cost, funding_bp=funding, net_bp=net,
                net_r=net * entry / (risk * 10000))


def trade(bars, funding, friday, reopen, threshold=.003, hours=48, delay=0,
          multiple=1, rng=None):
    target = bars.at[friday - HOUR, "close"]
    gap = math.log(bars.at[reopen - HOUR, "close"] / target)
    if abs(gap) < threshold:
        return
    start = reopen + delay * HOUR
    volume = bars.quote.loc[start - 720 * HOUR:start - HOUR]
    adv = volume.mean() * 24
    if adv < 50e6:
        return
    entry = bars.at[start, "open"]
    side = -np.sign(gap)
    risk = side * (target - entry)
    if risk <= 0:
        return
    if rng is not None:
        side = rng.choice([-1, 1])
    end = start + hours * HOUR
    price = bars.at[end, "open"]
    for bar in bars.loc[start:end - HOUR].itertuples():
        worst, best = (bar.low, bar.high) if side == 1 else (bar.high, bar.low)
        if side * (entry - worst) >= risk:
            price = entry - side * risk
        elif side * (best - entry) >= risk:
            price = entry + side * risk
        else:
            continue
        end = bar.Index
        break
    held = funding.loc[(funding.index > start) & (funding.index <= end)]
    return account(entry, price, side, risk, adv, held, multiple)


def interval(values):
    if not len(values):
        return np.nan, np.nan
    rng = np.random.default_rng(20261228)
    means = rng.choice(values, (10000, len(values))).mean(axis=1)
    return np.percentile(means, [2.5, 97.5])


def report(rows, cases, root):
    summaries = []
    for scope in ("primary", "SOLUSDT", "XRPUSDT"):
        for split in ("development", "validation", "holdout"):
            for case in cases:
                trades = pd.DataFrame(rows.get((scope, split, case), []),
                                      columns=["gross_bp", "cost_bp", "funding_bp", "net_bp", "net_r"])
                summaries.append(dict(scope=scope, split=split, case=case, n=len(trades),
                                      **trades.mean().to_dict()))
    results = pd.DataFrame(summaries)
    results.to_csv(root / "results.csv", index=False, float_format="%.8f")
    primary = results[results.scope == "primary"]
    hold = primary[primary.split == "holdout"].set_index("case")
    base = hold.loc["base"]
    validation = primary[(primary.split == "validation") & (primary.case == "base")].iloc[0]
    samples = rows.get(("primary", "holdout", "base"), [])
    low, high = interval([t["net_r"] for t in samples])
    gates = {
        "positive validation": validation.net_r > 0,
        "positive holdout": base.net_r > 0,
        "holdout >= 0.10R": base.net_r >= .10,
        "at least 100 trades": base.n >= 100,
        "positive lower bound": low > 0,
        "random worse by >= 0.10R": base.net_r - hold.loc["random", "net_r"] >= .10,
    }
    for case in cases:
        if case not in ("base", "random", "placebo"):
            gates[f"positive {case}"] = hold.loc[case, "net_r"] > 0
    verdict = "INCONCLUSIVE" if base.n < 100 else "PASS" if all(gates.values()) else "FAIL"
    lines = [verdict, f"Holdout n={int(base.n)}, mean {base.net_r:.6f}R, 95% CI [{low:.6f}, {high:.6f}]"]
    lines.extend(f"{'PASS' if ok else 'FAIL'} {name}" for name, ok in gates.items())
    (root / "gates.txt").write_text("\n".join(lines) + "\n")


def main():
    from .data import load
    from .events import events

    rng = np.random.default_rng(64)
    rows = {}
    calendar = list(events(PRIMARY[0]))
    for symbol in (*PRIMARY, "SOLUSDT", "XRPUSDT"):
        bars, funding = load(symbol)
        scope = "primary" if symbol in PRIMARY else symbol
        for friday, reopen in events(symbol):
            i = calendar.index((friday, reopen))
            split = ("development" if i < int(.6 * len(calendar)) else
                     "validation" if i < int(.8 * len(calendar)) else "holdout")
            for case, params in CASES.items():
                result = trade(bars, funding, friday, reopen,
                               rng=rng if case == "random" else None, **params)
                if result:
                    rows.setdefault((scope, split, case), []).append(result)
    report(rows, CASES, HERE)


if __name__ == "__main__":
    main()
