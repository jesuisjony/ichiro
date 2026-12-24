import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ichiro.liquid import simulate, trailing_turnover
from ichiro.liquid_gates import NEIGHBORS, bootstrap_bps, evaluate, walk_forward
from ichiro.liquid_registry import MIN_ADV, VENUES

HERE = Path(__file__).resolve().parent


def summarize(ledger):
    daily = ledger.net.resample("D").sum()
    lower, upper = bootstrap_bps(daily)
    cumulative = ledger.net.cumsum()
    return {
        "net_pct": ledger.net.sum() * 100,
        "sharpe": daily.mean() / daily.std() * np.sqrt(365) if daily.std() else np.nan,
        "max_drawdown_pct": (cumulative.cummax().clip(lower=0) - cumulative).max() * 100,
        "gross_pct": ledger.gross.sum() * 100,
        "fee_pct": -ledger.fee.sum() * 100,
        "slippage_pct": -ledger.slip.sum() * 100,
        "funding_pct": ledger.fund.sum() * 100,
        "turnover_x": ledger.fee.sum() * 10000 / VENUES["hyperliquid"].fee_bps,
        "ci_low_bps": lower,
        "ci_high_bps": upper,
        "active_days": ledger.active.resample("D").max().sum(),
    }


PARAMETERS = {"H1a": (72, 1, 48), "H1b": (72, 5, 48), "H1c": (168, 4, 12)}
HOURS = pd.date_range("2026-07-01", "2026-12-23", freq="h", inclusive="left", tz="UTC")


def load(symbol):
    stem = f"hyperliquid-{symbol}-2026070100-2026122300"
    manifest = json.loads(Path(f"data/manifests/{stem}.json").read_text())
    path = Path(manifest["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError(f"Checksum mismatch for {symbol}")
    frame = pd.read_parquet(path)
    if not frame.index.equals(HOURS) or not np.isfinite(frame.funding).all():
        raise ValueError(f"Incomplete hourly history for {symbol}")
    return frame


def targets(bars, index, variant, *, lookback=1, threshold=1, cadence=1):
    window, cutoff, step = PARAMETERS[variant]
    window = int(window * lookback)
    step = int(step * cadence)
    rates = pd.DataFrame({s: b.funding for s, b in bars.items()})
    turnover = pd.DataFrame({s: b.turnover for s, b in bars.items()})
    eligible = (trailing_turnover(turnover) > MIN_ADV).all(axis=1).loc[index]
    if variant == "H1c":
        tail = cutoff * threshold / 100
        history = rates.shift().rolling(window)
        moves = pd.DataFrame({s: b.close.pct_change(12) for s, b in bars.items()})
        longs = (rates < history.quantile(tail)) & (moves < 0)
        shorts = (rates > history.quantile(1 - tail)) & (moves > 0)
        weights = (longs.astype(float) - shorts.astype(float)) / 2
    else:
        sums = rates.rolling(window).sum()
        spread = sums.ETH - sums.BTC
        btc = np.sign(spread).where(spread.abs() > cutoff * threshold / 10000, 0) / 2
        weights = pd.DataFrame({"BTC": btc, "ETH": -btc})
    decisions = weights.loc[index[::step]].where(eligible, 0)
    return decisions.reindex(index, method="ffill").where(eligible, 0)


def run(bars, index, variant, *, cost=1, delay=0, **factors):
    weights = targets(bars, index, variant, **factors)
    legs = [
        simulate(frame.loc[index], weights[symbol], "hyperliquid", cost=cost,
                 delay=delay, history=frame.loc[frame.index < index[0]])
        for symbol, frame in bars.items()
    ]
    return legs[0] + legs[1]


def splits(frame):
    yield "train", frame.loc["2026-08":"2026-09"].index
    yield "validation", frame.loc["2026-10"].index
    for n, (_, test) in enumerate(walk_forward(frame.loc["2026-08":"2026-10"], 42, 14), 1):
        yield f"fold_{n}", test.index
    yield "oos", frame.loc["2026-11":].index


def study(bars):
    rows = []
    reports = []
    for variant in PARAMETERS:
        for split, index in splits(bars["BTC"]):
            base = run(bars, index, variant)
            if split == "validation":
                validation = base
            stresses = {
                (key, factor): run(bars, index, variant, **{key: factor})
                for key, factor in [("cost", 2), ("delay", 1), *NEIGHBORS]
            }
            rows.append({
                "variant": variant, "split": split,
                "start": index[0].date(), "end_exclusive": (index[-1] + pd.Timedelta(hours=1)).date(),
                **summarize(base),
                **{f"{key}_{factor}_pct": ledger.net.sum() * 100
                   for (key, factor), ledger in stresses.items()},
            })
            if split == "oos":
                gates = evaluate(validation, lambda **kw: stresses[next(iter(kw.items()))] if kw else base)
                reports.append(f"{variant}\n{gates.report()}\n")
    return pd.DataFrame(rows), "\n".join(reports)


if __name__ == "__main__":
    results, report = study({s: load(s) for s in ("BTC", "ETH")})
    results.to_csv(HERE / "results.csv", index=False, float_format="%.8f")
    (HERE / "gates.txt").write_text(report)
    print(report)
