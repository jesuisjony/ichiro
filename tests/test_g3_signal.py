import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ichiro.g3_signal import COINS, targets


def history():
    t = np.arange(757)
    index = pd.date_range("2021-01-01", periods=len(t), freq="4h", tz="UTC")
    return {
        coin: pd.DataFrame({
            "close": np.exp(i * 0.0006 * t + 0.012 * (-1.0) ** t),
            "turnover": 1e7,
        }, index=index)
        for i, coin in enumerate(COINS, -2)
    }


def test_research_weights_and_forced_replacement_at_liquidity_floor():
    bars = history()
    bars["BTC"].iloc[721:, 1] = 0
    weights = targets(bars)
    assert (weights.iloc[:720] == 0).all().all()
    np.testing.assert_allclose(weights.iloc[720], [-0.04072617147, -0.02442672431, 0, 0.02442672431, 0.04072617147])
    assert weights.iloc[720:750].eq(weights.iloc[720]).all().all()
    np.testing.assert_allclose(weights.iloc[750], [0, -0.03053340539, 0, 0.03053340539, 0.05090771434])


def test_cadence_cap_and_deadband():
    bars = history()
    for frame in bars.values():
        frame["close"] = 1.0
        frame.iloc[721:, 0] = 1.01
    bars["BTC"].iloc[733:, 0] = 1.0101
    weights = targets(bars)
    assert (weights.iloc[:732] == 0).all().all()
    np.testing.assert_allclose(weights.iloc[732], 0.2)
    assert weights.iloc[732:].eq(weights.iloc[732]).all().all()


def test_truncated_grid_cannot_reset_cadence():
    with pytest.raises(ValueError):
        targets({coin: frame.iloc[1:] for coin, frame in history().items()})


if "G3_RESEARCH" in os.environ:
    def test_local_research_parity(monkeypatch):
        root = Path(os.environ["G3_RESEARCH"])
        monkeypatch.syspath_prepend(str(root / "src"))
        from download import END, SYMS
        from stage1b_signals import Features, MAJORS

        frames = {
            symbol: pd.read_parquet(root / "data" / "binance_4h_enriched" / f"{symbol}.parquet")
            for symbol in SYMS
        }
        panel = {
            field: pd.DataFrame({symbol: frame[field] for symbol, frame in frames.items()})
            for field in ("close", "turnover", "taker_buy_turnover")
        }
        reference = Features(panel, limit=END).signal("G3_majors_tsmom")[MAJORS]
        reference.columns = COINS
        actual = targets({coin: frames[coin + "USDT"] for coin in COINS})
        pd.testing.assert_frame_equal(actual, reference, check_exact=True)
