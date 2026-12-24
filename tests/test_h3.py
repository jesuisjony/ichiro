import numpy as np
import pandas as pd
import pytest

from strategies.backtests.h3.signals import targets


@pytest.fixture
def markets():
    index = pd.date_range("2025-11-01", periods=1024, freq="h", tz="UTC")
    frame = pd.DataFrame(
        {"close": 1 + np.arange(len(index)) / 10000, "turnover": 1.0, "premium": 0.0},
        index=index,
    )
    frame.loc[index.hour % 8 == 0, "funding"] = 0.0
    return {"BTCUSDT": frame, "ETHUSDT": frame.copy()}, index[960:]


def test_trend_weights_before_btc_mask(markets):
    bars, hours = markets
    bars["ETHUSDT"]["close"] = np.exp(-np.arange(1024) * 0.0001 + np.arange(1024) % 2 * 0.001)
    signal = targets(bars, hours[0], "B-filter", "trend")
    assert signal.ETHUSDT.eq(0).all()
    assert 0 < signal.BTCUSDT.iloc[0] < 1
    assert signal.BTCUSDT.iloc[:8].nunique() == 1


def test_bounce_requires_confirmation_and_never_extends_a_hold(markets):
    bars, hours = markets
    eth = bars["ETHUSDT"]
    eth.loc[hours[0]:, "close"] = 0.9
    eth.loc[hours[8]:, "close"] = 0.6
    eth.loc[hours[0]:, "turnover"] = 2.0
    assert not targets(bars, hours[0], "C-bounce", "base").any().any()
    eth.loc[hours[0], "funding"] = -0.001
    eth.loc[hours[8], "premium"] = -0.001
    signal = targets(bars, hours[0], "C-bounce", "quiet")
    assert signal.ETHUSDT.iloc[:24].eq(0.5).all()
    assert signal.ETHUSDT.iloc[24:].eq(0).all()
    restarted = targets(bars, hours[8], "C-bounce", "base")
    assert restarted.ETHUSDT.iloc[0] == 0.5


def test_btc_regime_blocks_a_confirmed_eth_entry(markets):
    bars, hours = markets
    bars["BTCUSDT"]["close"] = 1 + np.arange(1024) % 2 * 0.02
    eth = bars["ETHUSDT"]
    eth.loc[hours[0], ["close", "turnover", "premium"]] = [0.9, 2.0, -0.001]
    assert targets(bars, hours[0], "C-bounce", "base").ETHUSDT.iloc[0] == 0.5
    for regime in ("trend", "quiet"):
        assert targets(bars, hours[0], "C-bounce", regime).ETHUSDT.iloc[0] == 0


def test_selection_uses_only_completed_folds_and_keeps_choices_under_stress(monkeypatch):
    from strategies.backtests.h3 import study

    def scenarios(data, start, end, rule, regime):
        winner = "trend" if start.month == 1 else "quiet"
        net = 0.01 * start.month if regime == winner else 0.0
        return pd.DataFrame(
            {"net": net, "active": True, **{key: -100 * net for key in study.STRESSES}},
            index=pd.date_range(start, end, freq="h", inclusive="left"),
        )

    monkeypatch.setattr(study, "scenarios", scenarios)
    folds, results = study.walk_forward({}, "B-filter")
    assert [fold["choice"] for fold in folds] == [None, "trend", "quiet", "quiet", "quiet", "quiet"]
    selected = next(row for row in results if row["regime"] == "selected")
    expected = sum(fold["quiet_pct"] for fold in folds[2:])
    assert selected["net_pct"] == pytest.approx(expected)
    assert selected["double_cost_pct"] == pytest.approx(-expected)
