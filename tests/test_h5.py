import pandas as pd
import pytest

from strategies.backtests.h5.study import HOUR, account, trade


def test_short_receives_funding_and_double_cost_leaves_it_unchanged():
    settlements = pd.DataFrame({"rate": [.001], "mark": [110.]})
    result = account(100, 99, -1, 1, 500e6, settlements, 2)
    assert result == pytest.approx(dict(gross_bp=100, funding_bp=11, cost_bp=38,
                                        net_bp=73, net_r=.73))


def test_boundary_funding_and_stop_wins_tie():
    start = pd.Timestamp("2024-03-10 22:00Z")
    index = pd.date_range(start - 720 * HOUR, periods=800, freq="h")
    bars = pd.DataFrame(dict(open=100., high=100., low=100., close=100., quote=30e6), index=index)
    friday = start - 48 * HOUR
    bars.loc[friday - HOUR, "close"] = 101
    bars.loc[start + 2 * HOUR, ["low", "high"]] = [99, 101]
    funding = pd.DataFrame({"rate": [.01, .001, .01], "mark": 100.},
                           index=pd.date_range(start, periods=3, freq="2h"))
    result = trade(bars, funding, friday, start)
    assert result["funding_bp"] == pytest.approx(-10)
    assert result["net_r"] == pytest.approx(-1.25)
    assert trade(bars, funding, friday, start, hours=1)["net_bp"] == -15
