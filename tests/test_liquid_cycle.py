from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from ichiro import liquid_cycle, liquid_download, liquid_paper

START = pd.Timestamp("2026-12-25", tz="UTC")
HOUR = pd.Timedelta(hours=1)


def test_cycle_pins_inputs_and_fetches_only_new_hours(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    times = []

    class Clock(pd.Timestamp):
        @classmethod
        def now(cls, tz=None):
            return START + 2 * HOUR

    def get(url, params, timeout):
        times.append(params["startTime"])
        hours = range(params["startTime"], params["endTime"], liquid_download.HOUR_MS)
        if url == liquid_download.BINANCE + "fundingRate":
            return Mock(json=lambda: [dict(fundingTime=t, fundingRate="0") for t in hours
                                      if t % (8 * liquid_download.HOUR_MS) == 0])
        assert url in (liquid_download.BINANCE + "klines", liquid_download.BINANCE + "premiumIndexKlines")
        return Mock(json=lambda: [
            [t, "1", None, None, 1 + (t // liquid_download.HOUR_MS) % 7 / 100, None, None, "1"]
            for t in hours
        ])

    monkeypatch.setattr(pd, "Timestamp", Clock)
    monkeypatch.setattr(requests, "get", get)
    run = liquid_paper.run

    def replay_bars(root, bars, start):
        reports = run(root, bars, start)
        assert set(reports) == {"B-filter", "C-bounce"}
        return bars

    monkeypatch.setattr(liquid_paper, "run", replay_bars)
    first = liquid_cycle.cycle(START, START + HOUR)
    times.clear()
    second = liquid_cycle.cycle(START, START + 2 * HOUR)
    assert set(times) == {(START + HOUR).value // 10**6}
    times.clear()
    replay = liquid_cycle.cycle(START, START + 2 * HOUR)
    for symbol in ("BTCUSDT", "ETHUSDT"):
        assert first[symbol].index[0] == START - pd.Timedelta(days=61)
        assert second[symbol].index[-1] == START + HOUR
        pd.testing.assert_frame_equal(first[symbol], second[symbol].iloc[:-1], check_freq=False)
        pd.testing.assert_frame_equal(second[symbol], replay[symbol], check_freq=False)

    with pytest.raises(ValueError):
        liquid_cycle.cycle(START + 24 * HOUR, START + 25 * HOUR)
    next(Path("data/raw").rglob("*.parquet")).write_bytes(b"changed")
    with pytest.raises(ValueError):
        liquid_cycle.cycle(START, START + 2 * HOUR)
    assert not times
