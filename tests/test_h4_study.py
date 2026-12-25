import numpy as np
import pandas as pd

from strategies.backtests.h4.study import study, verdict


def test_walk_forward_and_holdout_are_disjoint_and_random_preserves_fills():
    days = pd.date_range("2025-12-24", "2026-12-23")
    prices = pd.DataFrame({"BTCUSDT": 100 + np.arange(len(days))}, index=days)
    data = dict(open=prices, close=prices + 0.5, quote=prices * 1e6,
                midnight=prices * 0, funding=prices * 0)
    fills = []
    results = study(data, "H4a", fills)
    assert results.loc[("validation", "base"), "active"] == 164
    assert results.loc[("holdout", "base"), "active"] == 73
    assert results.loc[("holdout", "late"), "active"] == 72
    assert results.loc[("holdout", "random"), "trades"] == results.loc[("holdout", "base"), "trades"]
    assert verdict(results)[-1] == "FAIL overall"
