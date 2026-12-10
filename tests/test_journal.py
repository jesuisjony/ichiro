import json

import pandas as pd
import pytest

from ichiro import journal, paper, phoenix
from ichiro.rules import Signal
from tests.conftest import bars

PRE = ["pre", "--ts", "2026-11-16T14:15:00Z", "--market", "SOL-PERP", "--track", "scalp", "--setup", "S1",
       "--direction", "long", "--thesis", "Sweep below 20-bar low rejected on a hot day", "--entry", "182.40",
       "--invalidation", "181.10", "--tp", "183.70", "184.95", "--risk-frac", "0.005",
       "--strategy-version", "v0.1"]
DID = "2026-11-16T14:15Z-SOL-PERP-S1"
REVIEW = ["review", "--decision-id", DID, "--ts", "2026-12-01T09:00:00Z", "--exit-reason", "tp2",
          "--r", "1.4", "--cost-r", "0.12", "--followed-plan", "yes"]


def run(argv, root):
    try:
        journal.main(argv + ["--root", str(root)])
    except SystemExit as e:
        return e.code
    return 0


def lines(root):
    return [json.loads(x) for p in journal.files(root) for x in p.read_text().splitlines()]


def test_pre_entry_and_review_link_and_validate(tmp_path, capsys):
    assert run(PRE, tmp_path) == 0
    assert run(REVIEW, tmp_path) == 0
    assert [p.name for p in journal.files(tmp_path)] == ["2026-11.jsonl", "2026-12.jsonl"]
    pre, review = lines(tmp_path)
    assert (pre["event"], pre["action"], pre["decision_id"], pre["invalidation"], pre["tp"]) == \
        ("decision", "enter", DID, 181.10, [183.70, 184.95])
    assert (review["event"], review["decision_id"], review["r_multiple"], review["followed_plan"]) == \
        ("review", DID, 1.4, True)
    assert run(["validate"], tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "ok"


def test_pre_entry_without_invalidation_is_refused(tmp_path, capsys):
    i = PRE.index("--invalidation")
    assert run(PRE[:i] + PRE[i + 2:], tmp_path) == 2
    assert "--invalidation" in capsys.readouterr().err
    assert journal.files(tmp_path) == []


def test_invalidation_on_the_profit_side_is_refused(tmp_path):
    i = PRE.index("--invalidation")
    assert run(PRE[:i + 1] + ["183.00"] + PRE[i + 2:], tmp_path) == 2
    assert journal.files(tmp_path) == []


def test_review_for_unknown_decision_is_refused(tmp_path, capsys):
    assert run(PRE, tmp_path) == 0
    assert run(REVIEW[:2] + ["2026-11-16T14:15Z-BTC-PERP-S1"] + REVIEW[3:], tmp_path) == 2
    assert "2026-11-16T14:15Z-BTC-PERP-S1" in capsys.readouterr().err
    assert [r["event"] for r in lines(tmp_path)] == ["decision"]


def test_second_review_of_a_decision_is_refused(tmp_path):
    assert run(PRE, tmp_path) == 0
    assert run(REVIEW, tmp_path) == 0
    assert run(REVIEW, tmp_path) == 2
    assert [r["event"] for r in lines(tmp_path)] == ["decision", "review"]


def test_validator_reports_malformed_and_unlinked_events(tmp_path, capsys):
    assert run(PRE, tmp_path) == 0
    path = journal.files(tmp_path)[0]
    orphan = {"id": "x:review", "event": "review", "decision_id": "x", "ts": "t", "ts_ms": 1, "track": "scalp",
              "market": "SOL-PERP", "exit_reason": "stop", "r_multiple": -1.0}
    bad = {**lines(tmp_path)[0], "id": "y:decision", "decision_id": "y", "direction": "up"}
    with path.open("a") as fh:
        fh.write("not json\n" + json.dumps(orphan) + "\n" + json.dumps(bad) + "\n")
    capsys.readouterr()
    assert run(["validate"], tmp_path) == 1
    out = capsys.readouterr().out
    assert f"{path}:2: not a decision or review event" in out
    assert f"{path}:3: review of unknown decision 'x'" in out
    assert f"{path}:4: bad direction: 'up'" in out
    assert len(out.splitlines()) == 3


T = 1_790_000_000_000
HOUR, QUARTER, MINUTE = 3_600_000, 900_000, 60_000
NOFUND = pd.DataFrame({"time_ms": pd.Series(dtype="int64"), "rate": pd.Series(dtype="float64")})
BOOK = {"half_spread": 0.0001, "tick_frac": 0.0001, "bid_depth_1pct_usd": 1e6}


class Upbit:
    @staticmethod
    def json():
        return [{"market": "KRW-SOL"}, {"market": "KRW-NEW"}]


def candles(symbol, timeframe, start_ms=None, end_ms=None):
    step = {"1h": HOUR, "15m": QUARTER, "1m": MINUTE}[timeframe]
    n = (T - start_ms) // step
    if timeframe == "1m":
        return bars([10.0] * 5 + [9.0] * (n - 5), start_ms=start_ms, step=step, spread=0.0)
    return bars([100.0 + 3 * (k % 7) for k in range(n)], start_ms=start_ms - start_ms % step, step=step)


def fire(name, f, h4):
    i = int(f.index[f["close_ms"] >= T - 6 * HOUR][0])
    return [Signal(i, 1, float(f["low"].iat[i]) * 0.97, mid=float(f["close"].iat[i]) * 1.5)]


def test_paper_bot_rows_pass_the_validator(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paper, "now_ms", lambda: T)
    monkeypatch.setattr(paper, "signals", fire)
    monkeypatch.setattr(paper.requests, "get", lambda *a, **k: Upbit)
    monkeypatch.setattr(phoenix, "candles", candles)
    monkeypatch.setattr(phoenix, "funding", lambda *a, **k: NOFUND)
    monkeypatch.setattr(phoenix, "book", lambda symbol: BOOK)
    monkeypatch.setattr(phoenix, "markets", lambda: ["SOL", "BTC", "ETH", "NEW"])
    store = paper.Store(tmp_path)
    store.state.update(start_ms=T - 30 * HOUR, costs={m: 0.0005 for m in paper.MARKETS}, upbit_known=["SOL"],
                       trackb_events=[], written=[])
    paper.cycle(store)
    monkeypatch.setattr(paper, "now_ms", lambda: T + 26 * HOUR)
    paper.cycle(store)
    rows = lines(tmp_path)
    kinds = {(r["track"], r["event"], r.get("action")) for r in rows}
    assert {("A-S1-H4", "decision", "enter"), ("A-S3-H4", "decision", "enter"),
            ("B-upbit-open-short", "decision", "enter"), ("B-upbit-open-short", "review", None)} <= kinds
    assert any(r["event"] == "review" and r["track"].startswith("A-") for r in rows)
    assert run(["validate"], tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "ok"
