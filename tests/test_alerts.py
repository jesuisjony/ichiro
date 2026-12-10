import json

from ichiro import alerts
from tests.conftest import bars

N = 60


def frame(oversold=True, extra_bar=False):
    closes = [100.0] * (N - 2) + [90.0, 97.0] + ([100.0] if extra_bar else [])
    f = bars(closes)
    f["close_ms"] = f["time_ms"] + 3_600_000
    for col, v in {"ready": True, "funding_8h": 0.0, "funding_p90": 1.0, "funding_p10": -1.0, "trend": 0,
                   "hot": False, "atr": 1.0, "atr_pct": 0.99, "rv_pct": 0.5, "mean50": 100.0, "std50": 3.0,
                   "rsi": 50.0, "ema20": 100.0, "low20": 50.0, "high20": 200.0}.items():
        f[col] = v
    if oversold:
        f.loc[N - 2, "rsi"] = 15.0
    return f


def run(tmp_path, monkeypatch, f):
    monkeypatch.setattr(alerts, "now_ms", lambda: int(f["close_ms"].iat[-1]))
    monkeypatch.setattr(alerts, "market_frames", lambda t, start: {"SOL": {"1h": f, "15m": f}})
    alerts.main(["--root", str(tmp_path)])
    return [json.loads(line) for p in sorted((tmp_path / "alerts").glob("*.jsonl"))
            for line in p.read_text().splitlines()]


def test_a_bar_that_fires_a_setup_writes_one_event_with_the_rule_invalidation(tmp_path, monkeypatch):
    f = frame()
    events = run(tmp_path, monkeypatch, f)
    close_ms = int(f["close_ms"].iat[-1])
    assert [(e["market"], e["setup"], e["h4"], e["side"], e["ts_ms"]) for e in events] == [
        ("SOL", "S4", False, "long", close_ms)]
    assert events[0]["invalidation"] == f["low"].iloc[-3:].min() - 0.5
    assert (tmp_path / "alerts" / "2026-01.jsonl").exists()


def test_running_the_same_bar_twice_writes_one_event(tmp_path, monkeypatch):
    f = frame()
    run(tmp_path, monkeypatch, f)
    assert len(run(tmp_path, monkeypatch, f)) == 1


def test_no_signal_writes_nothing(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, frame(oversold=False)) == []


def test_a_signal_on_an_earlier_bar_is_not_alerted(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, frame(extra_bar=True)) == []
