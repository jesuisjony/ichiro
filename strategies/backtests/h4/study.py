from pathlib import Path

import numpy as np
import pandas as pd

from ichiro.liquid_gates import bootstrap_bps
from .data import load
from .engine import simulate
from .signals import targets

HERE = Path(__file__).parent
FOLDS = {
    "development": ("2026-03-15", "2026-04-30"),
    "may-jun": ("2026-05-01", "2026-06-30"),
    "jul-aug": ("2026-07-01", "2026-08-31"),
    "sep-oct": ("2026-09-01", "2026-10-11"),
    "holdout": ("2026-10-12", "2026-12-23"),
}
CASES = {
    "base": {},
    "short": {"lookback": 45},
    "long": {"lookback": 75},
    "tight": {"band": 0.1875},
    "wide": {"band": 0.3125},
    "double": {"cost": 2},
    "late": {"delay": 1},
    "random": {},
}


def summarize(daily):
    curve = daily.net.cumsum()
    drawdown = (curve.cummax().clip(lower=0) - curve).max()
    losses = daily.net.lt(0)
    low, high = bootstrap_bps(daily.net)
    return dict(
        **daily.sum().to_dict(), low_bps=low, high_bps=high,
        drawdown=drawdown, return_over_drawdown=curve.iloc[-1] / drawdown if drawdown else None,
        win_days=daily.net.gt(0).mean(), mean_daily=daily.net.mean(),
        losing_streak=losses.groupby((~losses).cumsum()).sum().max(),
        exposure=daily.active.mean(),
    )


def verdict(results):
    checks = []
    for split in ("validation", "holdout"):
        rows = results.loc[split]
        base = rows.loc["base"]
        for case in CASES:
            if case != "random":
                checks.append((f"{split} {case} net", rows.loc[case, "net"], 0))
        checks.append((f"{split} lower CI bps", base.low_bps, 0))
        checks.append((f"{split} active days", base.active, 29))
        checks.append((f"{split} fills", base.trades, 99))
    lines = [f"{'PASS' if value > limit else 'FAIL'} {label} {value:.8f}"
             for label, value, limit in checks]
    lines.append("FAIL overall" if any(line.startswith("FAIL") for line in lines) else "PASS historical gates")
    return lines


def study(data, rule, fills):
    rows = {}
    for case, params in CASES.items():
        weights = targets(data, rule, params.get("lookback", 60))
        if case == "random":
            weights *= np.random.default_rng(59).choice([-1, 1], size=weights.shape[1])
        validation = []
        options = {k: v for k, v in params.items() if k != "lookback"}
        for fold, (start, end) in FOLDS.items():
            daily = simulate(data, weights.loc[start:end], **options)
            rows[fold, case] = summarize(daily)
            if case == "base":
                fills.extend((rule, fold, *fill) for fill in daily.attrs["fills"])
            if fold not in ("development", "holdout"):
                daily.attrs.clear()
                validation.append(daily)
        rows["validation", case] = summarize(pd.concat(validation))
    return pd.DataFrame.from_dict(rows, orient="index")


if __name__ == "__main__":
    data = load()
    fills = []
    results = {rule: study(data, rule, fills) for rule in ("H4a", "H4b")}
    pd.DataFrame(fills, columns=["rule", "fold", "day", "bar", "symbol", "unit_delta"]).to_csv(
        HERE / "fills.csv", index=False, float_format="%.10g"
    )
    pd.concat(results, names=["rule", "split", "case"]).to_csv(
        HERE / "results.csv", float_format="%.10g"
    )
    (HERE / "gates.txt").write_text("".join(
        "\n".join([rule, *verdict(frame)]) + "\n" for rule, frame in results.items()
    ))
