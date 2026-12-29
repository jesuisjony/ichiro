import json

import numpy as np
import pandas as pd
import pytest

from ichiro import g3_data, g3_paper, journal
from ichiro.g3_signal import COINS, ORIGIN


def test_prospective_replay(tmp_path, monkeypatch):
    def history(root, end):
        grid = pd.date_range(ORIGIN, end, inclusive="left", freq="4h")
        bars = pd.DataFrame({"close": np.exp(np.arange(len(grid)) * 0.0001),
                             "turnover": 1e8}, index=grid)
        return dict.fromkeys(COINS, bars)

    def load(root, start, end):
        hours = pd.date_range(start, end, inclusive="left", freq="h")
        return {
            venue: dict.fromkeys(COINS, pd.DataFrame({
                "open": price, "close": price, "turnover": 1e8, "funding": 0., "mark": price,
            }, index=hours))
            for venue, price in [("binance", 2.), ("hyperliquid", 3.)]
        }

    monkeypatch.setattr(g3_data, "binance_history", history)
    monkeypatch.setattr(g3_data, "load", load)
    now = pd.Timestamp("2026-12-29 14:00", tz="UTC")
    state = g3_paper.run(tmp_path, now)
    assert state["start"] == "2026-12-30T00:00:00+00:00"
    assert not journal.files(tmp_path)
    later = now + pd.Timedelta(days=3)
    card = g3_paper.run(tmp_path, later)
    assert pd.Timestamp(card["end_exclusive"]).hour == 4
    assert not card["eligible_for_jhonny_review"]
    reports = tmp_path / "reports"
    assert json.loads((reports / "scorecard.json").read_text()) == card
    assert card["label"] in (reports / "scorecard.md").read_text()
    rows = journal.read(journal.files(tmp_path))
    assert not journal.check(rows)
    assert all(row["label"] == g3_paper.LABEL for _, row in rows)
    assert {row["fill"]["open"] for _, row in rows if "fill" in row} == {2., 3.}
    assert {row["fill"]["cost_bps"] for _, row in rows if "fill" in row} == {7.5, 15.}
    assert g3_paper.run(tmp_path, later + pd.Timedelta(hours=4)) == card
    assert journal.read(journal.files(tmp_path)) == rows
    g3_paper.run(tmp_path, later + pd.Timedelta(days=2))
    extended = journal.read(journal.files(tmp_path))
    assert len(extended) > len(rows) and extended[:len(rows)] == rows
    path = journal.files(tmp_path)[0]
    changed = path.read_text().replace('"open": 2.0', '"open": 4.0')
    path.write_text(changed)
    with pytest.raises(ValueError, match="journal history changed"):
        g3_paper.run(tmp_path, later + pd.Timedelta(days=2))
    assert path.read_text() == changed


def test_migrated_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("G3_STATE_DIR", raising=False)
    monkeypatch.delenv("G3_REQUIRE_STATE", raising=False)
    now = pd.Timestamp("2026-12-29 14:00", tz="UTC")
    g3_paper.run_configured(now)
    box = tmp_path / "data/derived/g3"
    volume = tmp_path / "volume"
    box.rename(volume)
    original = (volume / "state/paper.json").read_bytes()
    monkeypatch.setenv("G3_STATE_DIR", str(volume))
    monkeypatch.setenv("G3_REQUIRE_STATE", "1")
    card = g3_paper.run_configured(now.normalize() + pd.Timedelta(days=1))
    assert card["start"] == "2026-12-30T00:00:00+00:00"
    assert (volume / "state/paper.json").read_bytes() == original
    assert not box.exists()


def test_required_state_blocks_registration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("G3_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("G3_REQUIRE_STATE", "1")
    with pytest.raises(ValueError, match="Missing G3 state"):
        g3_paper.run_configured(pd.Timestamp("2026-12-29", tz="UTC"))
    assert not (tmp_path / "state/paper.json").exists()
