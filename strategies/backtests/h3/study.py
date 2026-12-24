import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ichiro.liquid import simulate
from ichiro.liquid_gates import NEIGHBORS, bootstrap_bps
from strategies.backtests.h3.signals import targets

HERE = Path(__file__).resolve().parent
MONTHS = pd.date_range("2026-01-01", "2026-07-01", freq="MS", tz="UTC")
REGIMES = ("base", "trend", "quiet")
STRESSES = {
    "double_cost_pct": {"cost": 2},
    "extra_delay_pct": {"delay": 1},
    **{f"{name}_{factor}x_pct": {name: factor} for name, factor in NEIGHBORS},
}


def load(symbol, start, end):
    hours = pd.date_range(start, end, freq="h", inclusive="left", tz="UTC")
    stem = f"binance-{symbol}-{hours[0]:%Y%m%d%H}-{pd.Timestamp(end):%Y%m%d%H}"
    manifest = json.loads(Path(f"data/manifests/{stem}.json").read_text())
    path = Path(manifest["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError(f"Checksum mismatch for {stem}")
    bars = pd.read_parquet(path)
    due = hours.hour % 8 == 0
    if not bars.index.equals(hours) or not np.array_equal(bars.funding.notna(), due):
        raise ValueError(f"Incomplete hourly bars or funding for {stem}")
    if not np.isfinite(bars.premium).all() or not np.isfinite(bars.funding[due]).all():
        raise ValueError(f"Invalid premium or funding for {stem}")
    return bars


def run(bars, start, rule, regime, *, cost=1, delay=0, **factors):
    weights = targets(bars, start, rule, regime, **factors)
    legs = [
        simulate(
            frame.loc[start:], weights[symbol], "binance", symbol=symbol,
            history=frame.loc[frame.index < start], cost=cost, delay=delay,
        )
        for symbol, frame in bars.items()
    ]
    return pd.DataFrame({
        "net": sum(leg.net for leg in legs),
        "active": pd.concat([leg.active for leg in legs], axis=1).any(axis=1),
    })


def scenarios(data, start, end, rule, regime):
    bars = {symbol: frame.loc[frame.index < end] for symbol, frame in data.items()}
    ledger = run(bars, start, rule, regime)
    for name, options in STRESSES.items():
        ledger[name] = run(bars, start, rule, regime, **options).net * 100
    return ledger


def summarize(rule, regime, split, ledger):
    daily = ledger.net.resample("D").sum()
    lower, upper = bootstrap_bps(daily)
    cumulative = ledger.net.cumsum()
    return {
        "rule": rule,
        "regime": regime,
        "split": split,
        "net_pct": ledger.net.sum() * 100,
        "sharpe": daily.mean() / daily.std() * np.sqrt(365) if daily.std() else np.nan,
        "max_drawdown_pct": (cumulative.cummax().clip(lower=0) - cumulative).max() * 100,
        "ci_low_bps": lower,
        "ci_high_bps": upper,
        "active_days": ledger.active.resample("D").max().sum(),
        **{name: ledger[name].sum() for name in STRESSES},
    }


def walk_forward(data, rule):
    prior = dict.fromkeys(REGIMES, 0.0)
    stitched = {name: [] for name in (*REGIMES, "selected")}
    folds = []
    for start, end in zip(MONTHS, MONTHS[1:]):
        choice = max(prior, key=prior.get) if folds else None
        row = {"rule": rule, "month": start.strftime("%Y-%m"), "choice": choice}
        for regime in REGIMES:
            ledger = scenarios(data, start, end, rule, regime)
            row[f"{regime}_pct"] = ledger.net.sum() * 100
            prior[regime] += row[f"{regime}_pct"]
            if choice:
                stitched[regime].append(ledger)
                if regime == choice:
                    stitched["selected"].append(ledger)
        folds.append(row)
    return folds, [
        summarize(rule, name, "walk_forward", pd.concat(parts))
        for name, parts in stitched.items()
    ]


def main():
    data = {
        symbol: pd.concat([
            load(symbol, "2025-11-01", "2026-07-01"),
            load(symbol, "2026-07-01", "2026-12-23"),
        ])
        for symbol in ("BTCUSDT", "ETHUSDT")
    }
    results, folds = [], []
    for rule in ("B-filter", "C-bounce"):
        for regime in REGIMES:
            validation = scenarios(data, MONTHS[0], MONTHS[-1], rule, regime)
            results.append(summarize(rule, regime, "validation", validation))
        monthly, stitched = walk_forward(data, rule)
        folds.extend(monthly)
        results.extend(stitched)
        spent = scenarios(data, MONTHS[-1], pd.Timestamp("2026-12-20", tz="UTC"), rule, "base")
        results.append(summarize(rule, "base", "spent", spent))
    pd.DataFrame(results).to_csv(HERE / "results.csv", index=False, float_format="%.6f")
    pd.DataFrame(folds).to_csv(HERE / "folds.csv", index=False, float_format="%.6f")


if __name__ == "__main__":
    main()
