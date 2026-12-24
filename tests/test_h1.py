import runpy
from pathlib import Path

import pandas as pd
import pytest

from ichiro.liquid_registry import MIN_ADV


targets = runpy.run_path(str(Path(__file__).parents[1] / "strategies/backtests/h1/study.py"))["targets"]


@pytest.fixture
def pair():
    hours = pd.date_range("2026-07-01", periods=800, freq="h", tz="UTC")
    bars = pd.DataFrame(
        {"funding": 0.0, "turnover": MIN_ADV / 12, "close": 1.0}, index=hours
    )
    return {"BTC": bars, "ETH": bars.copy()}, hours[720:]


def test_carry_spread_and_review_time(pair):
    bars, hours = pair
    bars["ETH"].loc[hours[0], "funding"] = 0.0003
    bars["BTC"].loc[hours[1], "funding"] = 0.001
    carry = targets(bars, hours, "H1a")
    dispersion = targets(bars, hours, "H1b")
    assert (carry.BTC.iloc[:48] > 0).all()
    assert (carry.BTC == -carry.ETH).all()
    assert (dispersion.iloc[:48] == 0).all().all()
    assert carry.BTC.iloc[48] < 0
    assert dispersion.BTC.iloc[48] < 0


def test_fade_requires_matching_price_move_and_exits_on_normalization(pair):
    bars, hours = pair
    for frame in bars.values():
        frame.loc[hours[0], "funding"] = 0.001
    bars["BTC"].loc[hours[0], "close"] = 1.01
    fade = targets(bars, hours, "H1c")
    assert (fade.BTC.iloc[:12] < 0).all()
    assert fade.BTC.iloc[12] == 0
    assert (fade.ETH == 0).all()


def test_both_names_need_complete_liquidity_history(pair):
    bars, hours = pair
    bars["BTC"]["funding"] = 0.001
    bars["ETH"]["turnover"] = MIN_ADV / 48
    assert (targets(bars, hours, "H1a") == 0).all().all()
