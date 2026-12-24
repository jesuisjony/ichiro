import runpy
from pathlib import Path

import pandas as pd
import pytest

from ichiro.liquid_registry import MIN_ADV

study = runpy.run_path(str(Path(__file__).parents[1] / "strategies/backtests/h2/study.py"))


@pytest.fixture
def pair():
    hours = pd.date_range("2026-07-01", periods=800, freq="h", tz="UTC")
    hyperliquid = pd.DataFrame(
        {"funding": 0.0, "turnover": MIN_ADV / 12, "open": 1.0, "close": 1.0}, index=hours
    )
    binance = hyperliquid.copy()
    binance.loc[hours.hour % 8 != 0, "funding"] = float("nan")
    return binance, hyperliquid, hours[720:]


def test_short_high_funding_leg_until_next_review(pair):
    binance, hyperliquid, index = pair
    binance.loc[index[0], "funding"] = 0.001
    hyperliquid.loc[index[1], "funding"] = 0.002
    target = study["binance_target"](binance, hyperliquid, index)
    assert (target.iloc[:48] == -1).all()
    assert (target.iloc[48:] == 1).all()


def test_both_venues_must_be_liquid(pair):
    binance, hyperliquid, index = pair
    binance.loc[index[0], "funding"] = 0.001
    hyperliquid["turnover"] = MIN_ADV / 48
    assert not study["run"]({"BTC": (binance, hyperliquid)}, index).active.any()


def test_delayed_hedge_settles_each_leg_and_pays_round_trip(pair):
    binance, hyperliquid, index = pair
    hyperliquid.loc[index[[0, 2]], "funding"] = 0.001
    binance.loc[index[8], "funding"] = 0.0002
    pairs = {"BTC": (binance, hyperliquid)}
    ledger = study["run"](pairs, index[:10])
    delayed = study["run"](pairs, index[:10], delay=1)
    assert not ledger.active.iloc[0]
    assert ledger.hyperliquid_fund.sum() == pytest.approx(0.0005)
    assert delayed.hyperliquid_fund.sum() == 0
    assert ledger.binance_fund.sum() == pytest.approx(-0.0001)
    assert ledger.net.sum() == pytest.approx(0.0004 - (4.5 + 5 + 4.5 + 6) / 10000)
    assert study["summarize"](ledger)["turnover_x"] == pytest.approx(2)


def test_four_hour_contract_requires_intermediate_settlement(pair):
    binance, hyperliquid, index = pair
    pairs = {"HYPE": (binance, hyperliquid)}
    with pytest.raises(ValueError, match="Missing or unexpected settlement"):
        study["run"](pairs, index)
    binance.loc[binance.index.hour % 4 == 0, "funding"] = 0.001
    ledger = study["run"](pairs, index[:6])
    assert ledger.binance_fund.sum() == pytest.approx(0.0005)
