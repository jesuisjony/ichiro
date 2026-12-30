import json
import os
import subprocess
import sys

import pandas as pd
import pytest

from ichiro import g3_paper
from ichiro.paper import Store


def paper_run(root, *, days=20, returns=(0.01,), other=(0.01,), cost=0.0):
    start = pd.Timestamp("2026-12-30", tz="UTC")
    end = start + pd.Timedelta(days=days)
    grid = pd.date_range(start, end, inclusive="left", freq="4h")
    weights = pd.DataFrame({"BTC": 0.1}, index=grid)

    def book(changes, fee=0.0):
        frame = pd.DataFrame(dict(active=True, net=0., cost=0., funding=0.), index=grid)
        frame.loc[grid[:len(changes)], "net"] = changes
        frame.loc[grid[0], "cost"] = fee
        frame["gross"] = frame.net + frame.cost
        frame["fills"] = [[] for _ in grid]
        return frame

    books = {
        "binance": {"stress": book(returns, cost), "base": book((-0.2,))},
        "hyperliquid": {"stress": book(other), "base": book((-0.2,))},
    }
    store = Store(root)
    dates = dict(start=start.isoformat(), end_exclusive=end.isoformat())
    store.state.update(dates, label=g3_paper.LABEL,
                       spec=g3_paper.SPEC.with_suffix(".sha256").read_text().split()[0])
    store.write(g3_paper.records(weights, books, start))
    store.save()
    g3_paper.publish(root, g3_paper.scorecard(books) | dates)
    return store


def review(root, cutoff="2027-01-19"):
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    subprocess.run([sys.executable, "-m", "ichiro.g3_interim", "--cutoff", cutoff],
                   env=dict(os.environ, G3_STATE_DIR=str(root)), check=True)
    assert all(path.read_bytes() == content for path, content in before.items())
    path = root / f"reports/interim-{cutoff}.json"
    report = json.loads(path.read_text())
    markdown = path.with_suffix(".md").read_text()
    assert set(report["conditions"]) == set("I1 I2 D1 D2 D3 D4 P1 P2 P3 P4 P5".split())
    for key, condition in report["conditions"].items():
        assert key in markdown
        assert "value" in condition and isinstance(condition["passed"], bool)
    assert [v for v in ("CONTINUE", "DISCARD", "PROPOSE_PILOT") if v in markdown] == [report["verdict"]]
    return report


@pytest.mark.parametrize(("inputs", "verdict", "rule"), [
    ({}, "PROPOSE_PILOT", "P1"),
    ({"returns": (0.,)}, "CONTINUE", "P2"),
    ({"returns": (0.01, -0.14, 0.14)}, "DISCARD", "D1"),
    ({"returns": (-0.08,), "other": (-0.08,)}, "DISCARD", "D2"),
    ({"other": (-0.06,)}, "DISCARD", "D3"),
    ({"cost": 0.01}, "DISCARD", "D4"),
    ({"days": 18}, "CONTINUE", "P5"),
])
def test_interim_verdict(tmp_path, inputs, verdict, rule):
    paper_run(tmp_path, **inputs)
    report = review(tmp_path)
    assert report["verdict"] == verdict
    conditions = report["conditions"]
    assert conditions["I1"]["passed"]
    assert conditions[rule]["passed"] == (verdict != "CONTINUE")
    if rule == "D4":
        assert all(conditions[f"P{i}"]["passed"] for i in range(1, 6))


@pytest.mark.parametrize("failure", ["short", "start", "checksum", "journal"])
def test_integrity_precedes_discard(tmp_path, failure):
    store = paper_run(tmp_path, days=17 if failure == "short" else 20, returns=(-0.2,))
    if failure == "start":
        store.state["start"] = "2026-12-31T00:00:00+00:00"
    if failure == "checksum":
        store.state["spec"] = "0" * 64
    if failure == "journal":
        store.state["written"].pop()
    store.save()
    report = review(tmp_path)
    assert report["verdict"] == "CONTINUE"
    assert report["reason"] == "INTEGRITY"
    assert not report["conditions"]["I2" if failure == "start" else "I1"]["passed"]


def test_cutoff_excludes_later_loss(tmp_path):
    paper_run(tmp_path, days=21, returns=(0.01,) + (0.,) * 119 + (-0.2,))
    report = review(tmp_path)
    assert report["verdict"] == "PROPOSE_PILOT"
    assert report["conditions"]["P2"]["value"] == 0.01


def test_early_cutoff_and_extended_window(tmp_path):
    paper_run(tmp_path, days=21, returns=(-0.2,) + (0.,) * 5 + (0.01,))
    assert review(tmp_path, "2027-01-18")["reason"] == "INTEGRITY"
    rolled = review(tmp_path, "2027-01-20")
    assert rolled["verdict"] == "CONTINUE"
    assert rolled["conditions"]["P3"]["value"] == 0.


def test_extended_window_excludes_first_day_loss(tmp_path):
    paper_run(tmp_path, days=21, returns=(-0.2,) + (0.,) * 5 + (0.01,),
              other=(0.,) * 6 + (0.01,))
    assert review(tmp_path, "2027-01-20")["verdict"] == "PROPOSE_PILOT"
