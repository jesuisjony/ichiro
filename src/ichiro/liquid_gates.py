from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import pandas as pd


NEIGHBORS = [
    (parameter, factor)
    for parameter in ("lookback", "threshold", "cadence")
    for factor in (0.75, 1.25)
]


def bootstrap_bps(daily: pd.Series) -> tuple[float, float]:
    values = daily.to_numpy()
    n = len(values)
    if not n or not np.isfinite(values).all():
        raise ValueError("Expected finite daily returns")
    starts = np.random.default_rng(20261220).integers(n, size=(10000, (n + 6) // 7, 1))
    indices = ((starts + np.arange(7)) % n).reshape(len(starts), -1)[:, :n]
    means = values[indices].mean(axis=1) * 10000
    lower, upper = np.percentile(means, [2.5, 97.5])
    return float(lower), float(upper)


def _check_hours(index: pd.DatetimeIndex) -> None:
    if index.empty or str(index.tz) != "UTC" or not index.equals(
        pd.date_range(index[0].floor("h"), periods=len(index), freq="h")
    ):
        raise ValueError("Expected uninterrupted hourly UTC bars")


def walk_forward(
    frame: pd.DataFrame, train_days: int, test_days: int
) -> Iterator[tuple[pd.DataFrame, pd.DataFrame]]:
    _check_hours(frame.index)
    if min(train_days, test_days) < 1:
        raise ValueError("Fold lengths must be positive")
    train, test = train_days * 24, test_days * 24
    for cut in range(train, len(frame) - test + 1, test):
        yield frame.iloc[cut - train : cut], frame.iloc[cut : cut + test]


@dataclass(frozen=True)
class Gates:
    validation: float
    oos: float
    double_cost: float
    delayed: float
    interval_bps: tuple[float, float]
    neighbors: dict[tuple[str, float], float]
    active_days: int

    def report(self) -> str:
        returns = {
            "validation": self.validation,
            "OOS": self.oos,
            "2x costs": self.double_cost,
            "extra bar": self.delayed,
            **{f"{p} {k}x": self.neighbors[p, k] for p, k in NEIGHBORS},
        }
        checks = [(f"{name} {r:+.4%}", 0 < r < np.inf) for name, r in returns.items()]
        lo, hi = self.interval_bps
        checks.append((f"95% daily CI [{lo:.4f}, {hi:.4f}] bps", 0 < lo <= hi < np.inf))
        checks.append((f"active OOS days {self.active_days}", self.active_days >= 30))
        checks.append(("overall", all(ok for _, ok in checks)))
        return "\n".join(f"{'PASS' if ok else 'FAIL'} {label}" for label, ok in checks)


def evaluate(validation: pd.DataFrame, run: Callable[..., pd.DataFrame]) -> Gates:
    oos = run()
    _check_hours(validation.index)
    _check_hours(oos.index)
    if validation.index[-1] >= oos.index[0]:
        raise ValueError("Validation must precede OOS")
    if oos.active.isna().any() or not pd.api.types.is_bool_dtype(oos.active):
        raise ValueError("Expected boolean activity")

    def total(frame: pd.DataFrame) -> float:
        if not np.isfinite(frame.net.to_numpy()).all():
            raise ValueError("Expected finite net returns")
        return float(frame.net.sum())

    def stress(**kwargs) -> float:
        frame = run(**kwargs)
        if not frame.index.equals(oos.index):
            raise ValueError("Stress must cover the same OOS bars")
        return total(frame)

    return Gates(
        validation=total(validation),
        oos=total(oos),
        double_cost=stress(cost=2),
        delayed=stress(delay=1),
        interval_bps=bootstrap_bps(oos.net.resample("D").sum()),
        neighbors={(p, k): stress(**{p: k}) for p, k in NEIGHBORS},
        active_days=int(oos.active.resample("D").max().sum()),
    )
