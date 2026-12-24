import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ichiro.liquid import simulate, trailing_turnover
from ichiro.liquid_gates import NEIGHBORS, bootstrap_bps, evaluate, walk_forward
from ichiro.liquid_registry import MIN_ADV, VENUES, settlement_hours

HERE = Path(__file__).resolve().parent
HOURS = pd.date_range("2026-07-01", "2026-12-23", freq="h", inclusive="left", tz="UTC")


def load(venue, symbol):
    stem = f"{venue}-{symbol}-2026070100-2026122300"
    manifest = json.loads(Path(f"data/manifests/{stem}.json").read_text())
    path = Path(manifest["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError(f"Checksum mismatch for {symbol}")
    frame = pd.read_parquet(path)
    due = HOURS.hour % settlement_hours(venue, symbol) == 0
    if not frame.index.equals(HOURS) or not np.array_equal(frame.funding.notna(), due):
        raise ValueError(f"Incomplete history for {symbol}")
    if not np.isfinite(frame.funding[due]).all() or not np.isfinite(frame.premium).all():
        raise ValueError(f"Invalid funding or premium for {symbol}")
    return frame


def binance_target(binance, hyperliquid, index, *, lookback=1, threshold=1, cadence=1):
    eligible = (trailing_turnover(binance.turnover) > MIN_ADV) & (
        trailing_turnover(hyperliquid.turnover) > MIN_ADV
    )
    hourly = hyperliquid.funding - binance.funding.fillna(0)
    spread = hourly.rolling(int(72 * lookback)).sum()
    decisions = spread.loc[index[::int(48 * cadence)]]
    target = np.sign(decisions).where(decisions.abs() > 5 * threshold / 10000, 0)
    return target.where(eligible, 0).reindex(index, method="ffill").where(eligible, 0)


def run(pairs, index, *, cost=1, delay=0, **factors):
    legs = {}
    for coin, (binance, hyperliquid) in pairs.items():
        weight = binance_target(binance, hyperliquid, index, **factors) / (2 * len(pairs))
        for venue, frame, target in (
            ("binance", binance, weight),
            ("hyperliquid", hyperliquid, -weight),
        ):
            leg = simulate(
                frame.loc[index], target, venue, cost=cost, delay=delay,
                symbol=coin + "USDT" if venue == "binance" else coin,
                history=frame.loc[frame.index < index[0]],
            )
            legs[venue] = leg if venue not in legs else legs[venue] + leg
    ledger = legs["binance"] + legs["hyperliquid"]
    for venue, leg in legs.items():
        for column in ("fee", "slip", "fund"):
            ledger[f"{venue}_{column}"] = leg[column]
    return ledger


def summarize(ledger):
    daily = ledger.net.resample("D").sum()
    lower, upper = bootstrap_bps(daily)
    cumulative = ledger.net.cumsum()
    metrics = {
        "net_pct": ledger.net.sum() * 100,
        "sharpe": daily.mean() / daily.std() * np.sqrt(365) if daily.std() else np.nan,
        "max_drawdown_pct": (cumulative.cummax().clip(lower=0) - cumulative).max() * 100,
        "basis_pct": ledger.gross.sum() * 100,
        "ci_low_bps": lower,
        "ci_high_bps": upper,
        "active_days": ledger.active.resample("D").max().sum(),
        "turnover_x": 0.0,
    }
    for venue in ("binance", "hyperliquid"):
        fees = ledger[f"{venue}_fee"].sum()
        metrics[f"{venue}_fee_pct"] = -fees * 100
        metrics[f"{venue}_slippage_pct"] = -ledger[f"{venue}_slip"].sum() * 100
        metrics[f"{venue}_funding_pct"] = ledger[f"{venue}_fund"].sum() * 100
        metrics["turnover_x"] += fees * 10000 / VENUES[venue].fee_bps
    return metrics


def splits():
    grid = pd.DataFrame(index=HOURS)
    yield "train", grid.loc["2026-08":"2026-09"].index
    yield "validation", grid.loc["2026-10"].index
    for n, (_, test) in enumerate(walk_forward(grid.loc["2026-08":"2026-10"], 42, 14), 1):
        yield f"fold_{n}", test.index
    yield "oos", grid.loc["2026-11":].index


def study(pairs):
    rows = []
    for split, index in splits():
        base = run(pairs, index)
        if split == "validation":
            validation = base
        stresses = {
            (key, factor): run(pairs, index, **{key: factor})
            for key, factor in [("cost", 2), ("delay", 1), *NEIGHBORS]
        }
        rows.append({
            "variant": "H2a", "split": split,
            "start": index[0].date(), "end_exclusive": (index[-1] + pd.Timedelta(hours=1)).date(),
            **summarize(base),
            **{f"{key}_{factor}_pct": ledger.net.sum() * 100
               for (key, factor), ledger in stresses.items()},
        })
        if split == "oos":
            gates = evaluate(validation, lambda **kw: stresses[next(iter(kw.items()))] if kw else base)
    return pd.DataFrame(rows), f"H2a\n{gates.report()}\n"


if __name__ == "__main__":
    coins = json.loads((HERE / "universe.json").read_text())
    results, report = study({
        coin: (load("binance", coin + "USDT"), load("hyperliquid", coin)) for coin in coins
    })
    results.to_csv(HERE / "results.csv", index=False, float_format="%.8f")
    (HERE / "gates.txt").write_text(report)
    print(report)
