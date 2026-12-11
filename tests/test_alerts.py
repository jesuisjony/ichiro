import json

import numpy as np
import pandas as pd
import pytest

from ichiro import alerts
from ichiro.backtest import TAKER, cost_side
from ichiro.rules import SETUPS, size
from tests.conftest import bars

N = 60
HOUR = 3_600_000
QTR = 900_000


def frame(oversold=True, extra_bar=False, atr_pct=0.99, rv_pct=0.5, trend=0, hot=False,
          funding_8h=0.0, funding_p90=1.0, funding_p10=-1.0, vol_z=0.5, step=HOUR):
    closes = [100.0] * (N - 2) + [90.0, 97.0] + ([100.0] if extra_bar else [])
    f = bars(closes, step=step)
    f["close_ms"] = f["time_ms"] + step
    for col, v in {"ready": True, "funding_8h": funding_8h, "funding_p90": funding_p90,
                   "funding_p10": funding_p10, "trend": trend, "hot": hot, "atr": 1.0,
                   "atr_pct": atr_pct, "rv_pct": rv_pct, "vol_z": vol_z, "mean50": 100.0,
                   "std50": 3.0, "rsi": 50.0, "ema20": 100.0, "low20": 50.0, "high20": 200.0}.items():
        f[col] = v
    if oversold:
        f.loc[N - 2, "rsi"] = 15.0
    return f


def quiet_15m(end_close_ms, n=N):
    start_ms = end_close_ms - n * QTR
    f = bars([100.0] * n, start_ms=start_ms, step=QTR)
    f["close_ms"] = f["time_ms"] + QTR
    for col, v in {"ready": True, "funding_8h": 0.0, "funding_p90": 1.0, "funding_p10": -1.0,
                   "trend": 0, "hot": False, "atr": 1.0, "atr_pct": 0.5, "rv_pct": 0.5,
                   "low20": 50.0, "high20": 200.0}.items():
        f[col] = v
    return f


def read_events(root):
    alerts_dir = root / "alerts"
    if not alerts_dir.exists():
        return []
    return [json.loads(line) for p in sorted(alerts_dir.glob("*.jsonl"))
            for line in p.read_text().splitlines() if line.strip()]


def run(tmp_path, monkeypatch, f, now=None, f15=None, costs=None, extra_args=None):
    t = int(f["close_ms"].iat[-1]) if now is None else now
    q = quiet_15m(t) if f15 is None else f15
    c = {"SOL": TAKER} if costs is None else costs
    monkeypatch.setattr(alerts, "now_ms", lambda: t)
    monkeypatch.setattr(alerts, "market_frames", lambda t_, start: {"SOL": {"1h": f, "15m": q}})
    monkeypatch.setattr(alerts, "market_costs", lambda markets: {m: c.get(m, TAKER) for m in markets})
    alerts.main(["--root", str(tmp_path)] + list(extra_args or []))
    return read_events(tmp_path)


def test_a_bar_that_fires_a_setup_writes_one_event_with_the_rule_invalidation(tmp_path, monkeypatch):
    f = frame(atr_pct=0.99)
    events = run(tmp_path, monkeypatch, f)
    close_ms = int(f["close_ms"].iat[-1])
    assert [(e["kind"], e["market"], e["setup"], e["h4_pass"], e["side"], e["ts_ms"]) for e in events] == [
        ("setup", "SOL", "S4", False, "long", close_ms)]
    assert events[0]["id"] == f"setup:SOL:S4:{close_ms}"
    assert events[0]["invalidation"] == f["low"].iloc[-3:].min() - 0.5
    assert (tmp_path / "alerts" / "2026-01.jsonl").exists()


def test_setup_deduplicates_base_and_h4_into_one_event_with_h4_pass_true(tmp_path, monkeypatch):
    f = frame(atr_pct=0.5, rv_pct=0.5)
    events = run(tmp_path, monkeypatch, f)
    close_ms = int(f["close_ms"].iat[-1])
    assert len(events) == 1
    assert events[0]["id"] == f"setup:SOL:S4:{close_ms}"
    assert events[0]["kind"] == "setup"
    assert events[0]["h4_pass"] is True


def test_s3_h4_only_signal_on_later_bar_is_emitted_with_h4_pass_true(tmp_path, monkeypatch):
    closes = [100.0] * (N - 3) + [101.0, 105.0, 106.0]
    f = bars(closes, step=HOUR)
    f["close_ms"] = f["time_ms"] + HOUR
    for col, v in {"ready": True, "funding_8h": 0.0, "funding_p90": 1.0, "funding_p10": -1.0,
                   "trend": 1, "hot": False, "atr": 1.0, "atr_pct": 0.5, "rv_pct": 0.5,
                   "mean50": 100.0, "std50": 3.0, "rsi": 50.0, "ema20": 100.0,
                   "low20": 50.0, "high20": 200.0}.items():
        f[col] = v
    f.loc[N - 3, "low"] = 99.0
    f.loc[N - 3, "high"] = 102.0
    f.loc[N - 3, "close"] = 101.0
    f.loc[N - 2, "low"] = 101.0
    f.loc[N - 2, "close"] = 105.0
    f.loc[N - 2, "atr_pct"] = 0.99
    f.loc[N - 1, "low"] = 103.0
    f.loc[N - 1, "close"] = 106.0
    f.loc[N - 1, "atr_pct"] = 0.5

    events = run(tmp_path, monkeypatch, f)
    close_ms = int(f["close_ms"].iat[-1])
    assert [(e["kind"], e["setup"], e["h4_pass"], e["side"], e["ts_ms"]) for e in events] == [
        ("setup", "S3", True, "long", close_ms)]
    assert events[0]["invalidation"] == 99.0 - 0.5


def test_setup_alert_includes_exact_prefilled_journal_fields_and_equity_flag(tmp_path, monkeypatch):
    f = frame(atr_pct=0.5, rv_pct=0.5)
    cost = 0.0005
    equity = 20_000.0
    events = run(tmp_path, monkeypatch, f, costs={"SOL": cost}, extra_args=["--equity", str(equity)])
    assert len(events) == 1
    ev = events[0]
    close = float(f["close"].iat[-1])
    stop = float(f["low"].iloc[-3:].min() - 0.5)
    expected_sz = size(equity, 0.005, close, stop, cost, SETUPS["S4"].leverage_cap)
    expected_cost_r = (2 * cost * expected_sz["notional"]) / expected_sz["risk_usd"]
    assert ev["track"] == "swing"
    assert ev["close"] == close
    assert ev["invalidation"] == stop
    assert ev["tp"] == [100.0]
    assert ev["risk_frac"] == 0.005
    assert ev["notional"] == pytest.approx(expected_sz["notional"])
    assert ev["leverage"] == pytest.approx(expected_sz["leverage"])
    assert ev["regime"] == "range"
    assert ev["cost_r"] == pytest.approx(expected_cost_r)
    assert ev["strategy_version"] == "v0.1"


def test_setup_alert_handles_size_none_when_stop_fails_liquidation_distance():
    f = frame(atr_pct=0.5, rv_pct=0.5)
    t = int(f["close_ms"].iat[-1])
    events = alerts.fired({"SOL": {"1h": f}}, t=t, costs={"SOL": TAKER}, risk_frac=0.25)
    assert len(events) == 1
    ev = events[0]
    assert ev["notional"] is None
    assert ev["leverage"] is None
    assert ev["cost_r"] is None
    assert ev["tp"] == [100.0]


def test_setup_regime_handles_hot_trends_and_nan(tmp_path, monkeypatch):
    f = frame(oversold=False)
    f.loc[N - 1, "hot"] = True
    f.loc[N - 1, "trend"] = 1
    assert alerts.regime_of(f, N - 1) == "hot"
    f.loc[N - 1, "hot"] = False
    assert alerts.regime_of(f, N - 1) == "trend_up"
    f.loc[N - 1, "trend"] = -1
    assert alerts.regime_of(f, N - 1) == "trend_down"
    f.loc[N - 1, "trend"] = 0
    assert alerts.regime_of(f, N - 1) == "range"
    f["hot"] = f["hot"].astype(object)
    f["trend"] = f["trend"].astype(float)
    f.loc[N - 1, "hot"] = np.nan
    f.loc[N - 1, "trend"] = np.nan
    assert alerts.regime_of(f, N - 1) == "range"


def test_running_the_same_bar_twice_writes_one_event(tmp_path, monkeypatch):
    f = frame()
    run(tmp_path, monkeypatch, f)
    assert len(run(tmp_path, monkeypatch, f)) == 1


def test_no_signal_writes_nothing(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, frame(oversold=False)) == []


def test_a_signal_on_an_earlier_bar_is_not_alerted(tmp_path, monkeypatch):
    assert run(tmp_path, monkeypatch, frame(extra_bar=True)) == []


def test_cursor_lookback_catches_missed_bar_after_cron_jitter(tmp_path, monkeypatch):
    f_full = frame(oversold=True, extra_bar=True, atr_pct=0.5)
    f_init = f_full.iloc[:-2].reset_index(drop=True)
    init_close_ms = int(f_init["close_ms"].iat[-1])
    assert run(tmp_path, monkeypatch, f_init) == []

    state = json.loads((tmp_path / "state" / "alerts.json").read_text())
    assert state["last_alerted_ms"]["SOL:1h"] == init_close_ms

    seen_starts = []
    t_later = int(f_full["close_ms"].iat[-1])
    q_later = quiet_15m(t_later)
    monkeypatch.setattr(alerts, "now_ms", lambda: t_later)

    def capture_frames(t_, start):
        seen_starts.append(start)
        return {"SOL": {"1h": f_full, "15m": q_later}}

    monkeypatch.setattr(alerts, "market_frames", capture_frames)
    monkeypatch.setattr(alerts, "market_costs", lambda markets: {m: TAKER for m in markets})
    alerts.main(["--root", str(tmp_path)])

    assert seen_starts == [init_close_ms]
    events = read_events(tmp_path)
    missed_ms = int(f_full["close_ms"].iat[-2])
    assert [(e["kind"], e["setup"], e["h4_pass"], e["ts_ms"]) for e in events] == [
        ("setup", "S4", True, missed_ms)]
    state_after = json.loads((tmp_path / "state" / "alerts.json").read_text())
    assert state_after["last_alerted_ms"]["SOL:1h"] == t_later


def test_crash_before_cursor_save_is_idempotent_on_retry(tmp_path, monkeypatch):
    f = frame(atr_pct=0.5)
    real_save = alerts.save_cursor

    def boom(root, cursor):
        raise RuntimeError("disk full")

    monkeypatch.setattr(alerts, "save_cursor", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        run(tmp_path, monkeypatch, f)

    assert not (tmp_path / "state" / "alerts.json").exists()
    assert len(read_events(tmp_path)) == 1

    monkeypatch.setattr(alerts, "save_cursor", real_save)
    events = run(tmp_path, monkeypatch, f)
    assert len(events) == 1
    assert (tmp_path / "state" / "alerts.json").exists()


def test_hot_market_fires_on_transition_and_does_not_spam(tmp_path, monkeypatch):
    f = frame(oversold=False, hot=False, vol_z=2.4, rv_pct=0.82)
    f.loc[N - 1, "hot"] = True
    events = run(tmp_path, monkeypatch, f)
    close_ms = int(f["close_ms"].iat[-1])
    assert len(events) == 1
    ev = events[0]
    assert ev["id"] == f"hot_market:SOL:{close_ms}"
    assert ev["kind"] == "hot_market"
    assert ev["timeframe"] == "1h"
    assert ev["vol_z"] == 2.4
    assert ev["rv_pct"] == 0.82

    f_next = frame(oversold=False, extra_bar=True, hot=False, vol_z=2.6, rv_pct=0.85)
    f_next.loc[N - 1, "hot"] = True
    f_next.loc[N, "hot"] = True
    events_after = run(tmp_path, monkeypatch, f_next)
    assert len(events_after) == 1


def test_funding_extreme_high_low_normal_and_nan(tmp_path, monkeypatch):
    f_high = frame(oversold=False, funding_8h=0.002, funding_p90=0.001, funding_p10=-0.001)
    events = run(tmp_path, monkeypatch, f_high)
    close_ms = int(f_high["close_ms"].iat[-1])
    assert len(events) == 1
    assert events[0]["id"] == f"funding_extreme:SOL:{close_ms}"
    assert events[0]["kind"] == "funding_extreme"
    assert events[0]["extreme"] == "high"
    assert events[0]["funding_8h"] == 0.002

    f_low = frame(oversold=False, extra_bar=True, funding_8h=-0.002, funding_p90=0.001, funding_p10=-0.001)
    events_low = run(tmp_path, monkeypatch, f_low)
    low_ms = int(f_low["close_ms"].iat[-1])
    assert len(events_low) == 2
    assert events_low[1]["id"] == f"funding_extreme:SOL:{low_ms}"
    assert events_low[1]["extreme"] == "low"

    f_norm = frame(oversold=False, funding_8h=0.0005, funding_p90=0.001, funding_p10=-0.001)
    assert alerts.fired({"SOL": {"1h": f_norm}}, t=int(f_norm["close_ms"].iat[-1])) == []

    f_nan = frame(oversold=False, funding_8h=np.nan, funding_p90=0.001, funding_p10=-0.001)
    assert alerts.fired({"SOL": {"1h": f_nan}}, t=int(f_nan["close_ms"].iat[-1])) == []


def test_data_stale_empty_frame_is_idempotent(tmp_path, monkeypatch):
    t = 1_767_225_600_000 + 10 * HOUR + 123_000
    empty = pd.DataFrame()
    q = quiet_15m(t)
    events = run(tmp_path, monkeypatch, empty, now=t, f15=q)
    expected_bucket = (t // HOUR) * HOUR
    assert len(events) == 1
    assert events[0]["id"] == f"data_stale:SOL:1h:empty:{expected_bucket}"
    assert events[0]["kind"] == "data_stale"
    assert events[0]["reason"] == "empty"
    assert len(run(tmp_path, monkeypatch, empty, now=t + 60_000, f15=q)) == 1


def test_data_stale_feed_suppresses_setup_hot_funding_and_is_idempotent(tmp_path, monkeypatch):
    f = frame(oversold=True, atr_pct=0.5, hot=False, funding_8h=0.002, funding_p90=0.001, funding_p10=-0.001)
    f.loc[N - 1, "hot"] = True
    last_close_ms = int(f["close_ms"].iat[-1])
    stale_now = last_close_ms + 3 * HOUR
    q = quiet_15m(stale_now)
    events = run(tmp_path, monkeypatch, f, now=stale_now, f15=q)
    assert len(events) == 1
    ev = events[0]
    assert ev["id"] == f"data_stale:SOL:1h:stale:{last_close_ms}"
    assert ev["kind"] == "data_stale"
    assert ev["reason"] == "stale"
    assert ev["last_close_ms"] == last_close_ms
    assert ev["age_ms"] == 3 * HOUR
    assert len(run(tmp_path, monkeypatch, f, now=stale_now + 60_000, f15=q)) == 1
    state = json.loads((tmp_path / "state" / "alerts.json").read_text())
    assert "SOL:1h" not in state["last_alerted_ms"]


def test_stale_run_does_not_advance_cursor_past_suppressed_signal(tmp_path, monkeypatch):
    f_full = frame(oversold=True, extra_bar=True, atr_pct=0.5)
    f_init = f_full.iloc[:-2].reset_index(drop=True)
    f_stale = f_full.iloc[:-1].reset_index(drop=True)
    init_close_ms = int(f_init["close_ms"].iat[-1])
    stale_close_ms = int(f_stale["close_ms"].iat[-1])
    assert run(tmp_path, monkeypatch, f_init) == []

    stale_events = run(tmp_path, monkeypatch, f_stale, now=stale_close_ms + 3 * HOUR)
    assert [e["kind"] for e in stale_events] == ["data_stale"]
    state_mid = json.loads((tmp_path / "state" / "alerts.json").read_text())
    assert state_mid["last_alerted_ms"]["SOL:1h"] == init_close_ms

    recovered = run(tmp_path, monkeypatch, f_full)
    setups = [e for e in recovered if e["kind"] == "setup"]
    assert [(e["setup"], e["ts_ms"]) for e in setups] == [("S4", stale_close_ms)]


def test_stale_alert_dedup_holds_across_month_boundary(tmp_path, monkeypatch):
    jan_end = 1_769_893_200_000
    f = frame(oversold=False)
    shift = jan_end - int(f["close_ms"].iat[-1])
    f["time_ms"] = f["time_ms"] + shift
    f["close_ms"] = f["close_ms"] + shift
    last_close_ms = int(f["close_ms"].iat[-1])
    jan_stale_now = last_close_ms + 2 * HOUR + 60_000
    feb_stale_now = last_close_ms + 4 * HOUR
    assert len(run(tmp_path, monkeypatch, f, now=jan_stale_now)) == 1
    assert len(run(tmp_path, monkeypatch, f, now=feb_stale_now)) == 1


def test_data_stale_gap_reports_missing_bars(tmp_path, monkeypatch):
    f = frame(oversold=False)
    f.loc[N - 1, "time_ms"] = int(f.loc[N - 2, "time_ms"]) + 4 * HOUR
    f.loc[N - 1, "close_ms"] = int(f.loc[N - 1, "time_ms"]) + HOUR
    events = run(tmp_path, monkeypatch, f)
    ms = int(f["close_ms"].iat[-1])
    assert len(events) == 1
    ev = events[0]
    assert ev["id"] == f"data_stale:SOL:1h:gap:{ms}"
    assert ev["kind"] == "data_stale"
    assert ev["reason"] == "gap"
    assert ev["missing_bars"] == 3
    assert ev["prev_time_ms"] == int(f.loc[N - 2, "time_ms"])
    assert ev["time_ms"] == int(f.loc[N - 1, "time_ms"])


def test_market_costs_uses_book_and_falls_back_to_taker(monkeypatch):
    sample_book = {"half_spread": 0.0001, "tick_frac": 0.00005}

    def fake_book(sym):
        if sym == "SOL":
            return sample_book
        raise RuntimeError("offline")

    monkeypatch.setattr(alerts.phoenix, "book", fake_book)
    got = alerts.market_costs(["SOL", "BTC"])
    assert got["SOL"] == pytest.approx(cost_side(sample_book))
    assert got["BTC"] == TAKER
