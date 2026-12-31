import numpy as np
import pandas as pd
import pytest

from ichiro import g3_costs, liquid_download
from ichiro.g3_signal import COINS, ORIGIN
from ichiro.liquid_registry import settlement_hours


def test_rejects_mixed_parquet_before_reading_bars(tmp_path):
    cutoff = pd.Timestamp("2025-07-01", tz="UTC")
    path, _ = liquid_download.paths("binance", "BTCUSDT", ORIGIN, cutoff)
    index = pd.date_range(end=cutoff, periods=2, freq="h")
    pd.DataFrame({"open": 1}, index=index).to_parquet(tmp_path / path.name, row_group_size=1)
    with pytest.raises(ValueError, match="strictly pre-cutoff"):
        g3_costs.historical(tmp_path)


def test_training_validation_books(tmp_path):
    cutoff = pd.Timestamp("2025-07-01", tz="UTC")
    hours = pd.date_range(ORIGIN, cutoff, freq="h", inclusive="left")
    price = 1 + np.arange(len(hours)) * 0.0001
    bars = pd.DataFrame(dict(open=price, close=price, turnover=4e6, mark=np.nan), index=hours)
    for coin in COINS:
        symbol = coin + "USDT"
        path, _ = liquid_download.paths("binance", symbol, ORIGIN, cutoff)
        due = hours.hour % settlement_hours("binance", symbol) == 0
        bars["funding"] = np.where(due, 0.0001, np.nan)
        bars.to_parquet(tmp_path / path.name)
    books = g3_costs.historical(tmp_path)["binance"]
    for name in ("base", "stress"):
        assert books[name].index[-1] == cutoff - pd.Timedelta(hours=4)
        assert books[name].cost.sum() > 0
        assert books[name].funding.sum() < 0
    base = books["base"].cost
    stress = books["stress"].cost
    entry = base.gt(0).idxmax()
    assert stress.gt(0).idxmax() == entry + pd.Timedelta(hours=4)
    assert stress.loc[entry + pd.Timedelta(hours=4)] == pytest.approx(2 * base.loc[entry])
