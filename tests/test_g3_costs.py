import json
import sys

import pandas as pd
import pytest

from ichiro import g3_costs, g3_data, g3_paper
from ichiro.g3_signal import COINS


def diagnose(root, output, monkeypatch):
    monkeypatch.setenv("G3_STATE_DIR", str(root))
    monkeypatch.setattr(sys, "argv", ["g3_costs", "--output", str(output)])

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}

    before = snapshot()
    try:
        g3_costs.main()
    finally:
        assert snapshot() == before
    path = output / "reports/g3-cost-diagnostic.json"
    markdown = path.with_suffix(".md").read_text()
    assert "exploratory" in markdown
    return json.loads(path.read_text())["exploratory"], markdown


def test_read_only_costs(tmp_path, monkeypatch):
    root = tmp_path / "paper"
    output = tmp_path / "diagnostics"
    now = pd.Timestamp("2026-12-29 14:00", tz="UTC")
    g3_paper.run(root, now)
    empty, markdown = diagnose(root, output, monkeypatch)
    assert empty["complete_days"] == 0
    assert "no complete" in markdown.lower()

    def history(root, end):
        grid = pd.date_range(now.normalize(), end, inclusive="left", freq="4h")
        return pd.DataFrame(0.1, columns=COINS, index=grid)

    def load(root, start, end):
        hours = pd.date_range(start, end, inclusive="left", freq="h")
        price = [2.] * (len(hours) - 4) + [4.] * 4
        bars = pd.DataFrame(dict(open=price, close=price, turnover=1e8,
                                 funding=0.001, mark=price), index=hours)
        return {venue: dict.fromkeys(COINS, bars) for venue in ("binance", "hyperliquid")}

    monkeypatch.setattr(g3_data, "binance_history", history)
    monkeypatch.setattr(g3_paper, "targets", lambda frame: frame)
    monkeypatch.setattr(g3_data, "load", load)
    g3_paper.run(root, now + pd.Timedelta(days=2))
    report, markdown = diagnose(root, output, monkeypatch)
    assert report["complete_days"] == 1
    assert report["incomplete_days"] == ["2026-12-31"]
    assert "D4" in markdown
    research = 2 * (0.2908 - 0.2711) / 545
    assert report["d4_research_per_day"] == pytest.approx(research)
    assert report["binance_stress_minus_d4_per_day"] == pytest.approx(0.00075 - research)
    for venue in ("binance", "hyperliquid"):
        for variant, bps in [("stress", 15), ("base", 7.5)]:
            book = report["books"][venue][variant]
            assert book["turnover"] == pytest.approx(1.)
            assert book["rebalances"] == 2
            assert book["trading_cost"] == pytest.approx(bps / 10_000)
            assert book["funding"] == pytest.approx(-0.014)
            assert book["cost_per_day"] == pytest.approx(0.5 * bps / 10_000)

    partial = tmp_path / "partial"
    g3_paper.run(partial, now + pd.Timedelta(days=1))
    g3_paper.run(partial, now + pd.Timedelta(days=2))
    report, markdown = diagnose(partial, output, monkeypatch)
    assert report["complete_days"] == 0
    assert report["incomplete_days"] == ["2026-12-31"]
    assert report["books"]["binance"]["stress"]["cost_per_day"] is None
    assert report["binance_stress_minus_d4_per_day"] is None
    assert "no complete" in markdown.lower()


def test_missing_paper_directory(tmp_path, monkeypatch):
    root = tmp_path / "absent"
    report, markdown = diagnose(root, tmp_path / "diagnostics", monkeypatch)
    assert not root.exists()
    assert report["complete_days"] == 0
    assert "no complete" in markdown.lower()


def test_reject_output_inside_paper(tmp_path, monkeypatch):
    root = tmp_path / "paper"
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    with pytest.raises(ValueError):
        diagnose(root, alias / "diagnostics", monkeypatch)
    assert not list(root.iterdir())
