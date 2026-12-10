import json
import sys

import pytest

from ichiro import paper, report

T = 1_790_000_000_000
HOUR = 3_600_000


def review(track, market, entry_ms, exit_ms, r, cost_r):
    return {"id": f"{track}:{market}:{entry_ms}:review", "event": "review", "ts_ms": exit_ms, "track": track,
            "market": market, "r_multiple": r, "cost_r": cost_r}


def decision(track, market, ms, action):
    return {"id": f"{track}:{market}:{ms}:{action}", "event": "decision", "ts_ms": ms, "track": track,
            "market": market, "action": action}


def summary(s3_verdict="FAIL"):
    return [
        {"setup": "S3 H4 on", "verdict": s3_verdict, "holdout": {"n": 40, "ci_low": -0.1, "ci_high": 0.4}},
        {"setup": "S1 H4 on", "verdict": "FAIL", "holdout": {"n": 40, "ci_low": 0.5, "ci_high": 0.9}},
    ]


def journal(tmp_path):
    s3 = [(T - 100 * HOUR, 2.0, 0.1), (T - 90 * HOUR, -1.0, 0.2), (T - 80 * HOUR, -1.5, 0.3), (T - 70 * HOUR, 1.5, 0.2)]
    s3_rows = [review("A-S3-H4", "SOL", ts - 10 * HOUR, ts, r, c) for ts, r, c in s3]
    s1_rows = [review("A-S1-H4", "BTC", T - 50 * HOUR, T - 49 * HOUR, -1.0, 0.1),
               review("A-S1-H4", "ETH", T - 40 * HOUR, T - 39 * HOUR, 0.0, 0.3)]
    gap_rows = [decision("A-S1-H4", "SOL", T - 5 * HOUR, "enter"),
                decision("A-S1-H4", "BTC", T - 1 * HOUR, "enter"),
                decision("A-S1-H4", "ETH", T - 6 * HOUR, "enter"),
                decision("A-S1-H4", "ETH", T - 6 * HOUR, "skip"),
                decision("A-S1-H4", "BTC", T - 4 * HOUR - 900_000, "enter"),
                decision("A-S1-H4", "BTC", T - 50 * HOUR, "enter")]
    d = tmp_path / "journal"
    d.mkdir()
    (d / "2026-10.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [s3_rows[2], s3_rows[0], *s1_rows]))
    (d / "2026-11.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [s3_rows[3], s3_rows[1], *gap_rows]))
    bt = tmp_path / "summary.json"
    bt.write_text(json.dumps(summary()))
    return report.build(report.load_journal(tmp_path), report.load_backtest(bt), T)


def by_track(reports):
    return {t.track: t for t in reports}


def test_per_track_numbers_match_hand_computed_values(tmp_path):
    reports = by_track(journal(tmp_path))
    s3, s1 = reports["A-S3-H4"], reports["A-S1-H4"]
    assert s3.n == 4
    assert s3.expectancy == pytest.approx(0.25)
    assert s3.cost_r == pytest.approx(0.2)
    assert s3.max_dd_r == pytest.approx(-2.5)
    assert s3.ci[0] <= 0.25 <= s3.ci[1]
    assert s3.vs_backtest == "inside"
    assert s1.n == 2
    assert s1.expectancy == pytest.approx(-0.5)
    assert s1.cost_r == pytest.approx(0.2)
    assert s1.max_dd_r == pytest.approx(-1.0)
    assert s1.vs_backtest == "outside"


def test_track_without_trades_is_listed_with_zero(tmp_path):
    reports = journal(tmp_path)
    b = by_track(reports)["B-upbit-open-short"]
    assert (b.n, b.expectancy, b.vs_backtest) == (0, None, "n/a")
    assert "B-upbit-open-short (upbit-open) exploratory: n 0, expectancy n/a," in report.render(reports)


def test_unreviewed_pre_entry_past_its_hold_is_a_gap(tmp_path):
    reports = journal(tmp_path)
    assert by_track(reports)["A-S1-H4"].gaps == (("SOL", T - 5 * HOUR),)
    assert all(not t.gaps for t in reports if t.track != "A-S1-H4")
    out = report.render(reports)
    assert f"gaps: 1\n  A-S1-H4 SOL entry {paper.iso(T - 5 * HOUR)} UTC" in out


def test_output_marks_exploratory_unless_backtest_passed(tmp_path, monkeypatch, capsys):
    (tmp_path / "journal").mkdir()
    (tmp_path / "journal" / "2026-11.jsonl").write_text(json.dumps(review("A-S3-H4", "SOL", T, T + HOUR, 1.0, 0.1)) + "\n")
    for name, verdict in [("2026-01-01-old", "FAIL"), ("2026-02-01-new", "PASS")]:
        d = tmp_path / "strategies" / "backtests" / "v0.1" / name
        d.mkdir(parents=True)
        (d / "summary.json").write_text(json.dumps(summary(verdict)))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["paper", "report", "--root", str(tmp_path)])
    paper.main()
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "paper report, label exploratory"
    rows = {line.split(" ", 1)[0]: line for line in lines[1:4]}
    assert "exploratory" not in rows["A-S3-H4"]
    assert rows["A-S3-H4"].startswith("A-S3-H4 (S3): n 1, expectancy +1.00R")
    assert "exploratory" in rows["A-S1-H4"]
    assert "exploratory" in rows["B-upbit-open-short"]
