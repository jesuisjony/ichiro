from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from strategies.backtests.h6.study import BAR, HOUR, calendar, signals, trade


def test_full_sessions_and_dst():
    sessions = calendar("BTCUSDT")
    assert sessions[0] == pd.Timestamp("2024-01-11 21:00Z")
    assert calendar("ETHUSDT")[0] == pd.Timestamp("2024-07-23 20:00Z")
    assert pd.Timestamp("2024-03-11 20:00Z") in sessions
    assert pd.Timestamp("2024-11-04 21:00Z") in sessions
    assert sessions.intersection(pd.to_datetime(["2025-01-09 21:00Z", "2025-07-03 20:00Z",
                                                  "2026-11-27 21:00Z"])).empty


@pytest.mark.parametrize("offset", [0, 1])
def test_only_sixty_previous_windows_set_scale(offset):
    ends = calendar("ETHUSDT")[:61] - offset * HOUR
    returns = np.arange(61) / 10000
    returns[-1] = .04
    prices = pd.concat([pd.Series(1., index=ends - HOUR - BAR),
                        pd.Series(np.exp(returns), index=ends - BAR)])
    observed = signals(prices.to_frame("close"), ends)
    assert list(observed.index) == [ends[-1]]
    assert observed.z.iloc[0] == pytest.approx(.04 / returns[:-1].std(ddof=1))


def test_long_pays_held_settlement_and_cost_stress_preserves_funding():
    start = pd.Timestamp("2025-02-03 21:00Z")
    index = pd.date_range(start - HOUR, start + 13 * HOUR, freq=BAR)
    bars = pd.DataFrame(dict(open=100., low=100., high=100., quote=3e6), index=index)
    funding = pd.DataFrame(dict(rate=[.01, .001, .01], mark=110.),
                           index=[start, start + 3 * HOUR, start + 7 * HOUR])
    event = SimpleNamespace(Index=start, move=-.01, z=-1.5)
    result = trade(bars, funding, event, multiple=2)
    assert result["funding_bp"] == pytest.approx(-11)
    assert result["net_r"] == pytest.approx(-.41)
    bars.loc[start, ["low", "high"]] = [99, 101]
    assert trade(bars, funding, event)["net_bp"] == pytest.approx(-115)
    assert trade(bars, funding, event, delay=1)["net_bp"] == pytest.approx(-26)
