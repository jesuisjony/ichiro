import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from ichiro.liquid_download import download

START = 1735689600000
HOUR = 3600000


def response(rows):
    return Mock(json=lambda: rows)


def test_binance_download(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def get(url, params, timeout):
        assert params["symbol"] == "BTCUSDT"
        assert params["startTime"] == START
        assert params["endTime"] == START + 2 * HOUR - 1
        if url.endswith("/fundingRate"):
            return response([{"fundingTime": START + 15, "fundingRate": "-0.001", "markPrice": "1.02"}])
        assert params["interval"] == "1h"
        close = "1.01" if url.endswith("/klines") else "0.002"
        return response([[START + i * HOUR, "1", None, None, close, None, None, "3"] for i in range(2)])

    monkeypatch.setattr(requests, "get", get)
    bars = download("binance", "BTCUSDT", "2025-01-01", "2025-01-01 02:00")
    assert bars.open.tolist() == [1, 1]
    assert bars.close.tolist() == [1.01, 1.01]
    assert bars.turnover.tolist() == [3, 3]
    assert bars.premium.tolist() == [0.002, 0.002]
    assert bars.funding.iloc[0] == -0.001
    assert bars.mark.iloc[0] == 1.02
    assert pd.isna(bars.funding.iloc[1])
    manifest, = Path("data/manifests").glob("*.json")
    info = json.loads(manifest.read_text())
    path = Path(info["path"])
    assert info["rows"] == 2
    assert info["settlements"] == 1
    assert info["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    pd.testing.assert_frame_equal(pd.read_parquet(path), bars, check_freq=False)


@pytest.mark.parametrize("missing", [None, "candleSnapshot", "fundingHistory"])
def test_hourly_hyperliquid(tmp_path, monkeypatch, missing):
    monkeypatch.chdir(tmp_path)

    def post(url, json, timeout):
        params = json.get("req", json)
        assert params["coin"] == "BTC"
        times = range(params["startTime"], params["endTime"], HOUR)
        assert len(times) <= 500
        if json["type"] == missing:
            times = times[1:]
        if json["type"] == "candleSnapshot":
            return response([dict(t=t, o="1", c="1.5", v="2") for t in times])
        assert json["type"] == "fundingHistory"
        return response([dict(time=t + 3, fundingRate="0.001", premium="0.003") for t in times])

    monkeypatch.setattr(requests, "post", post)
    args = ("hyperliquid", "BTC", "2025-01-01", "2025-02-01")
    if missing:
        with pytest.raises(ValueError, match="Missing"):
            download(*args)
        assert not list(tmp_path.rglob("*.parquet"))
    else:
        bars = download(*args)
        assert len(bars) == 31 * 24
        assert (bars.turnover == 3).all()
        assert bars.mark.isna().all()
        assert (bars.funding == 0.001).all()
        assert (bars.premium == 0.003).all()
