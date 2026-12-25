import numpy as np
import pandas as pd
import pytest

from strategies.backtests.h4.signals import targets


def sample():
    days = pd.date_range("2025-01-01", periods=62)
    close = pd.DataFrame(
        {symbol: 100.0 + np.arange(len(days)) for symbol in "G F E D C BTCUSDT A".split()},
        index=days,
    )
    return {"close": close, "quote": close * 0 + 60e6, "rate": close * 0}


def test_trend_uses_last_complete_day_and_all_eligible_names():
    data = sample()
    data["quote"]["G"] = 50e6
    data["close"]["F"] = 100.0
    data["close"].iloc[-2, 2] = 130
    data["close"].iloc[-1] = 1
    weights = targets(data, "H4a")
    assert weights.iloc[:-1].eq(0).all().all()
    assert weights.iloc[-1].tolist() == pytest.approx([0, 0, 0, 0.2, 0.2, 0.2, 0.2])


def test_trend_scales_down_volatile_markets():
    data = sample()
    data["close"]["C"] = 100 * np.cumprod([1.1, 0.95] * 31)
    expected_vol = 0.075 * np.sqrt(20 / 19)
    assert targets(data, "H4a")["C"].iloc[-1] == pytest.approx(
        0.4 / (expected_vol * np.sqrt(365)) / 7
    )


def test_rank_ties_carry_veto_and_countertrend_discount():
    data = sample()
    data["rate"].iloc[-2] = [-0.0006, -0.0005, 0, 0, 0.0006, 0.0005, 0]
    weights = targets(data, "H4b")
    assert weights.iloc[-1].tolist() == pytest.approx([0, -1/12, -1/12, 0, 0, 1/6, 1/6])
    data["quote"][["G", "A"]] = 50e6
    assert targets(data, "H4b").eq(0).all().all()
