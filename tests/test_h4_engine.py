import pandas as pd
import pytest

from strategies.backtests.h4.engine import simulate


def market():
    days = pd.date_range("2026-01-01", periods=32)
    data = {
        key: pd.DataFrame({"BTCUSDT": value}, index=days)
        for key, value in {
            "open": 100.0, "close": 100.0, "quote": 500e6,
            "funding": 0.3, "midnight": 0.1,
        }.items()
    }
    targets = pd.DataFrame({"BTCUSDT": [1.0, -1.0]}, index=days[-2:])
    return data, targets


def test_reversal_settles_midnight_before_fill_and_closes_at_split_end():
    data, targets = market()
    data["close"].iloc[-2:, 0] = [110, 108]
    data["open"].iloc[-1, 0] = 120
    data["quote"].iloc[-2, 0] = 600e6
    daily = simulate(data, targets)
    assert daily.gross.tolist() == pytest.approx([0.1, 0.2])
    assert daily.funding.tolist() == pytest.approx([-0.002, -0.001 + 0.2 / 120])
    assert daily.turnover.tolist() == pytest.approx([1, 3.1])
    assert daily.trades.tolist() == [1, 2]
    assert daily.cost.tolist() == pytest.approx([0.00095, 3.1 * 0.00075])


def test_delayed_entry_keeps_signal_day_cost_tier_and_doubles_only_costs():
    data, targets = market()
    data["quote"].iloc[-2, 0] = 600e6
    daily = simulate(data, targets, delay=1, cost=2)
    assert daily.active.tolist() == [False, True]
    assert daily.trades.tolist() == [0, 2]
    assert daily.net.tolist() == pytest.approx([0, -0.002 - 4 * 0.00095])


def test_deadband_keeps_units_at_boundary_and_resizes_beyond_it():
    data, targets = market()
    targets.iloc[-1, 0] = 1
    data["open"].iloc[-1, 0] = 125
    daily = simulate(data, targets)
    assert daily.trades.tolist() == [1, 1]
    assert daily.attrs["fills"] == [
        (targets.index[0], "open", "BTCUSDT", 0.01),
        (targets.index[1], "close", "BTCUSDT", -0.01),
    ]
    assert simulate(data, targets, band=0.2).trades.tolist() == [1, 2]
