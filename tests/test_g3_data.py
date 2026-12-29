from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from ichiro.g3_data import binance_history, load
from ichiro.g3_signal import COINS, ORIGIN
from ichiro.liquid_download import BINANCE, HOUR_MS, HYPERLIQUID

BAR = pd.Timedelta("4h")


def test_history_pages_from_origin_and_rejects_changed_input(tmp_path, monkeypatch):
    def get(url, params, timeout):
        assert url == BINANCE + "klines"
        assert params["interval"] == "4h"
        times = range(params["startTime"], params["endTime"], 4 * HOUR_MS)
        assert len(times) <= params["limit"] <= 1500
        return Mock(json=lambda: [[t, None, None, None, "2", None, None, "9"] for t in times])

    monkeypatch.setattr(requests, "get", get)
    end = ORIGIN + 1501 * BAR
    history = binance_history(tmp_path, end)
    assert set(history) == set(COINS)
    assert history["BTC"].index[0] == ORIGIN
    assert history["SOL"].index[-1] == end - BAR
    assert history["XRP"].close.iloc[-1] == 2
    assert history["BNB"].turnover.iloc[0] == 9
    next(tmp_path.rglob("*.parquet")).write_bytes(b"changed")
    with pytest.raises(ValueError):
        binance_history(tmp_path, end)


def test_missing_history_fails_before_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **kw: Mock(json=lambda: []))
    with pytest.raises(ValueError):
        binance_history(tmp_path, ORIGIN + BAR)
    assert not list(tmp_path.rglob("*.parquet"))


def test_public_books_only_fetch_new_hours(tmp_path, monkeypatch):
    starts = []

    def hours(params):
        starts.append(params["startTime"])
        return range(params["startTime"], params["endTime"], HOUR_MS)

    def get(url, params, timeout):
        assert params["symbol"] in {coin + "USDT" for coin in COINS}
        times = hours(params)
        if url == BINANCE + "fundingRate":
            return Mock(json=lambda: [dict(fundingTime=t, fundingRate="0") for t in times if t % (8 * HOUR_MS) == 0])
        return Mock(json=lambda: [[t, "1", None, None, "2", None, None, "9"] for t in times])

    def post(url, json, timeout):
        assert url == HYPERLIQUID
        params = json.get("req", json)
        assert params["coin"] in COINS
        times = hours(params)
        if json["type"] == "candleSnapshot":
            return Mock(json=lambda: [dict(t=t, o="1", c="2", v="3") for t in times])
        return Mock(json=lambda: [dict(time=t, fundingRate="0", premium="0") for t in times])

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    load(tmp_path, ORIGIN, ORIGIN + BAR)
    starts.clear()
    end = ORIGIN + 2 * BAR
    books = load(tmp_path, ORIGIN, end)
    assert set(starts) == {(ORIGIN + BAR).value // 10**6}
    assert books["binance"]["BTC"].turnover.tolist() == [9] * 8
    assert books["hyperliquid"]["ETH"].turnover.tolist() == [6] * 8
    starts.clear()
    replay = load(tmp_path, ORIGIN, end)
    assert not starts
    for venue, frames in books.items():
        for coin in COINS:
            pd.testing.assert_frame_equal(frames[coin], replay[venue][coin], check_freq=False)
            assert replay[venue][coin].attrs["label"] == "exploratory"
