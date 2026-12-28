from pathlib import Path

import numpy as np
import pandas as pd

from ..h5.study import account, interval

HERE = Path(__file__).parent
BAR = pd.Timedelta(minutes=5)
HOUR = pd.Timedelta(hours=1)
START = {"BTCUSDT": "2024-01-11", "ETHUSDT": "2024-07-23"}
SKIP = """
2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-03 2024-07-04
2024-09-02 2024-11-28 2024-11-29 2024-12-24 2024-12-25
2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19
2025-07-03 2025-07-04 2025-09-01 2025-11-27 2025-11-28 2025-12-24 2025-12-25
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03
2026-09-07 2026-11-26 2026-11-27
""".split()
CASES = {
    "base": {}, "z1": {"threshold": 1}, "z2": {"threshold": 2},
    "3h": {"hours": 3}, "12h": {"hours": 12}, "delay": {"delay": 1},
    "double": {"multiple": 2}, "random": {}, "placebo": {},
}


def calendar(symbol):
    days = pd.bdate_range(START[symbol], "2026-12-23").difference(pd.to_datetime(SKIP))
    return (days + 16 * HOUR).tz_localize("America/New_York").tz_convert("UTC")


def signals(bars, ends):
    last = bars.close.reindex(ends - BAR).to_numpy()
    first = bars.close.reindex(ends - HOUR - BAR).to_numpy()
    move = pd.Series(np.log(last / first), index=ends)
    sigma = move.shift().rolling(60).std()
    return pd.DataFrame({"move": move, "z": move / sigma}).dropna()


def trade(bars, funding, event, threshold=1.5, delay=0, hours=6, multiple=1, rng=None):
    if abs(event.z) < threshold:
        return
    start = event.Index + delay * BAR
    if start + 12 * HOUR > bars.index[-1]:
        return
    adv = bars.quote.loc[start - 720 * HOUR:start - BAR].mean() * 288
    if adv < 50e6:
        return
    entry = bars.at[start, "open"]
    risk = abs(event.move) * entry
    side = -np.sign(event.move) if rng is None else rng.choice([-1, 1])
    end = start + hours * HOUR
    price = bars.at[end, "open"]
    for bar in bars.loc[start:end - BAR].itertuples():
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


def report(rows, cases, root):
    summaries = []
    for scope in ("primary", "Hyperliquid"):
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
        "fixing beats placebo": base.net_r > hold.loc["placebo", "net_r"],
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
    from . import data, hyperliquid

    days = calendar("BTCUSDT")[:-1]
    cuts = days[int(.6 * len(days))], days[int(.8 * len(days))]
    rows = {}
    for scope, source in [("primary", data), ("Hyperliquid", hyperliquid)]:
        rng = np.random.default_rng(65)
        for symbol in START:
            bars, funding = source.load(symbol)
            ends = calendar(symbol)[:-1]
            for offset in (0, 1):
                for event in signals(bars, ends - offset * HOUR).itertuples():
                    day = event.Index + offset * HOUR
                    split = ("development" if day < cuts[0] else
                             "validation" if day < cuts[1] else "holdout")
                    for case, params in CASES.items():
                        if (case == "placebo") != bool(offset):
                            continue
                        result = trade(bars, funding, event,
                                       rng=rng if case == "random" else None, **params)
                        if result:
                            rows.setdefault((scope, split, case), []).append(result)
    report(rows, CASES, HERE)


if __name__ == "__main__":
    main()
