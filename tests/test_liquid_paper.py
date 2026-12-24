import json

import numpy as np
import pandas as pd
import pytest

from ichiro import journal
from ichiro.liquid_paper import run
from ichiro.liquid_registry import DEEP_ADV

START = pd.Timestamp("2026-12-25", tz="UTC")


def markets(count):
    hours = pd.date_range(START - pd.Timedelta(days=61), periods=61 * 24 + count, freq="h")
    frame = pd.DataFrame({
        "open": 1.0, "close": 1 + np.arange(len(hours)) / 10_000,
        "turnover": DEEP_ADV / 12, "premium": 0.0,
    }, index=hours)
    frame.loc[hours.hour % 8 == 0, "funding"] = 0.001
    frame.loc[START:, "close"] = 1.2
    return {"BTCUSDT": frame, "ETHUSDT": frame.copy()}


def test_forward_costs_and_restart_after_journal_append(tmp_path):
    first = run(tmp_path, markets(1), START)
    assert first["B-filter"]["fills"] == 0
    reports = run(tmp_path, markets(9), START)
    trend = reports["B-filter"]
    assert trend["fills"] == 2
    assert trend["fund_bps"] == pytest.approx(-10)
    assert trend["net_bps"] == pytest.approx(2000 - 10 - 7.5)
    assert reports["C-bounce"]["fills"] == 0
    for rule, report in reports.items():
        assert report["label"] == "exploratory"
        assert json.loads((tmp_path / "reports" / f"{rule}.json").read_text()) == report
    located = journal.read(journal.files(tmp_path))
    assert not journal.check(located)
    fills = [row for _, row in located if row["action"] == "enter"]
    assert len(fills) == 2
    assert all(row["ts"] == "2026-12-25 01:00" for row in fills)
    assert all(row["open_to_signal_close"] == pytest.approx(1 / 1.2) for row in fills)
    (tmp_path / "state" / "paper.json").write_text("{}")
    assert run(tmp_path, markets(9), START) == reports
    assert journal.read(journal.files(tmp_path)) == located


def test_bounce_exit_and_rejections(tmp_path):
    bars = markets(26)
    bars["BTCUSDT"]["turnover"] = 0
    eth = bars["ETHUSDT"]
    eth.loc[START:, ["close", "turnover", "premium"]] = [0.8, DEEP_ADV, -0.001]
    eth.loc[START + pd.Timedelta(hours=8):, ["close", "turnover"]] = [0.5, DEEP_ADV * 2]
    reports = run(tmp_path, bars, START)
    assert reports["C-bounce"]["fills"] == 2
    rows = [row for _, row in journal.read(journal.files(tmp_path))]
    assert {row["reason"] for row in rows if row["action"] == "skip"} == {"liquidity", "holding", "btc_filter"}
    assert [row["ts"] for row in rows if row["action"] == "enter" and row["track"] == "C-bounce"] == [
        "2026-12-25 01:00", "2026-12-26 01:00",
    ]


@pytest.mark.parametrize("missing", ["bar", "funding"])
def test_stop_on_gap_before_posting(tmp_path, missing):
    bars = markets(9)
    if missing == "bar":
        bars["ETHUSDT"] = bars["ETHUSDT"].drop(START)
    else:
        bars["ETHUSDT"].loc[START, "funding"] = np.nan
    with pytest.raises(ValueError):
        run(tmp_path, bars, START)
    assert not journal.files(tmp_path)

def test_ignore_reentries_through_consecutive_holds(tmp_path):
    bars = markets(34)
    eth = bars["ETHUSDT"]
    for hour, close, multiple in [(0, 0.8, 1), (24, 0.4, 2), (32, 0.1, 3)]:
        eth.loc[START + pd.Timedelta(hours=hour):, ["close", "turnover", "premium"]] = [
            close, DEEP_ADV * multiple, -0.001,
        ]
    run(tmp_path, bars, START)
    rows = [row for _, row in journal.read(journal.files(tmp_path))]
    assert [row["ts"] for row in rows if row["reason"] == "holding"] == ["2026-12-26 09:00"]
