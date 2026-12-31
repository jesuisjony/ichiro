import numpy as np
import pandas as pd
import pytest

from ichiro.g3_signal import COINS, ORIGIN
from strategies.backtests.h8.study import gates, high_regime, metrics, portfolios


def test_regime_requires_full_window_and_strict_exceedance():
    median = pd.Series([1.0] * 178 + [2.0, 1.0, 3.0, 1.0])
    assert high_regime(median, 0.8).loc[178:].tolist() == [False, False, True, False]


def test_overlay_scales_before_rebalance_and_preserves_past():
    index = pd.date_range(ORIGIN, periods=745, freq="4h")
    i = np.arange(len(index))
    returns = 0.001 + (-1.0) ** i * (0.001 + i * 0.000001)
    bars = pd.DataFrame({"close": np.exp(returns.cumsum()), "turnover": 1e8}, index=index)
    books = portfolios(dict.fromkeys(COINS, bars))
    assert books["G3"].iloc[720].sum() == pytest.approx(1)
    for name, factor in {"H8": 0.5, "scale25": 0.25, "scale75": 0.75, "p70": 0.5, "p90": 0.5}.items():
        assert books[name].iloc[720].sum() == pytest.approx(factor)
    bars.loc[index[721]:, "close"] *= 2
    for name, changed in portfolios(dict.fromkeys(COINS, bars)).items():
        pd.testing.assert_frame_equal(changed.iloc[:721], books[name].iloc[:721])


def test_metrics_count_initial_loss_and_absolute_trades():
    frame = pd.DataFrame({
        "net": [-0.06, 0.02],
        "fills": [[{"delta_units": -0.2, "open": 5}], [{"delta_units": 0.1, "open": 6}]],
    })
    assert metrics(frame) == pytest.approx({"max_drawdown": 0.06, "net": -0.04, "turnover": 1.6})


def test_validation_accepts_thresholds_and_rejects_a_neighbor_flip():
    base = {"max_drawdown": 0.125, "net": 0.02, "turnover": 4}
    validation = dict.fromkeys(["G3", "scale25", "scale75", "p70", "p90"], base)
    validation["H8"] = {"max_drawdown": 0.10, "net": 0, "turnover": 5}
    assert all(gates(validation).values())
    validation["p90"] = {**base, "max_drawdown": 0.126}
    assert not gates(validation)["neighbors"]


def test_frozen_requests_end_before_july_2025():
    from strategies.backtests.h8.inputs import MANIFEST, archives

    requested = {
        name for coin in COINS for kind in ("klines", "markPriceKlines", "fundingRate")
        for name in archives(coin, kind)
    }
    assert requested == {line.split()[1] for line in MANIFEST.read_text().splitlines()}
    months = [name.split("-")[-2:] for name in requested if name.startswith("monthly")]
    assert max(months) == ["2025", "06.zip"]
    assert all("-2022-" in name for name in requested if name.startswith("daily"))
