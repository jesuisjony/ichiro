import numpy as np
import pandas as pd
import pytest

from ichiro.liquid import example_signal, simulate


def market(interval=8, daily=600e6, hours=4):
    index = pd.date_range("2026-12-01 06:00", periods=720 + hours, freq="h", tz="UTC")
    bars = pd.DataFrame(
        {
            "open": 1.0,
            "close": 1.0,
            "turnover": daily / 24,
            "premium": 0.0,
            "funding": np.where(index.hour % interval == 0, 0.01, np.nan),
        },
        index=index,
    )
    return bars.iloc[:720], bars.iloc[720:].copy()


def test_two_leg_cashflows():
    deep, bars = market()
    thin, _ = market(daily=100e6)
    signal = pd.Series([1, 0, 0, 0], index=bars.index)
    bars["open"] = [1, 1, 1.1, 1]
    bars["mark"] = 1.05
    long = simulate(bars, signal, "binance", history=deep)
    short = simulate(bars, -signal, "binance", history=thin)
    assert long.gross.sum() == pytest.approx(0.1)
    assert short.gross.sum() == pytest.approx(-0.1)
    assert long.fund.sum() == pytest.approx(-0.0105)
    assert short.fund.sum() == pytest.approx(0.0105)
    assert long.fee.sum() == pytest.approx(2.1 * 0.00045)
    assert short.fee.sum() == pytest.approx(2.1 * 0.00045)
    assert long.slip.sum() == pytest.approx(2.1 * 0.0003)
    assert short.slip.sum() == pytest.approx(2.1 * 0.0005)
    assert long.net.sum() + short.net.sum() == pytest.approx(-2.1 * 0.0017)
    bars["funding"] *= -1
    assert simulate(bars, signal, "binance", history=deep).fund.sum() == pytest.approx(0.0105)


@pytest.mark.parametrize("venue, interval", [("binance", 8), ("hyperliquid", 1)])
@pytest.mark.parametrize("delay", [0, 1])
def test_outgoing_book_owns_next_boundary(venue, interval, delay):
    history, bars = market(interval)
    signal = pd.Series([1, 0, 0, 0], index=bars.index)
    bars["open"] = [0.9, 1, 1.1, 0.99]
    result = simulate(bars, signal, venue, history=history, delay=delay)
    assert list(result.index[result.active]) == [bars.index[1 + delay]]
    assert result.gross.sum() == pytest.approx(-0.1 if delay else 0.1)
    settlement = -0.011 if not delay else (-0.009 if interval == 1 else 0)
    assert result.fund.iloc[1 + delay] == pytest.approx(settlement)
    assert result.fund.sum() == pytest.approx(settlement)
    if interval == 1:
        assert result.slip.sum() == pytest.approx((1.9 if delay else 2.1) * 0.0004)


def test_liquidity_available_only_after_full_trailing_window():
    history, bars = market()
    full = pd.concat([history, bars])
    result = simulate(full, pd.Series(1, index=full.index), "binance")
    assert result.active.idxmax() == bars.index[0]
    thin, _ = market(daily=10e6)
    bars["turnover"] = 100e9
    result = simulate(bars, pd.Series(1, index=bars.index), "binance", history=thin)
    assert result.active.iloc[1]
    assert result.fee.sum() == pytest.approx(2 * 0.00045)


def test_no_future_inputs_change_past_targets():
    history, bars = market(hours=80)
    full = pd.concat([history, bars])
    full["close"] = np.linspace(1, 1.1, len(full))
    baseline = example_signal(full)
    assert baseline.iloc[:750].ne(0).any()
    for field in ["open", "close", "turnover", "premium", "funding"]:
        changed = full.copy()
        changed.loc[full.index[750]:, field] = 0.001
        pd.testing.assert_series_equal(example_signal(changed).iloc[:750], baseline.iloc[:750])


def test_gaps_rejected_before_simulation():
    history, bars = market()
    with pytest.raises(ValueError):
        simulate(bars.iloc[::2], bars.open.iloc[::2], "binance", history=history)
    bars["funding"] = np.nan
    with pytest.raises(ValueError):
        simulate(bars, bars.open, "binance", history=history)


def test_delay_preserves_signal_time_eligibility():
    history, bars = market(daily=10e6)
    bars.loc[bars.index[1], "turnover"] = 100e9
    signal = pd.Series([1, -1, 0, 0], index=bars.index)
    delayed = simulate(bars, signal, "binance", history=history, delay=1)
    assert delayed.active.tolist() == [False, False, False, True]


def test_paper_marks_open_position_without_charging_an_exit():
    history, bars = market(hours=2)
    bars.loc[bars.index[-1], "close"] = 1.1
    signal = pd.Series([1, 0], index=bars.index)
    paper = simulate(bars, signal, "binance", history=history, flatten=False)
    closed = simulate(bars, signal, "binance", history=history)
    assert paper.net.sum() == pytest.approx(0.1 - 0.00075)
    assert closed.net.sum() == pytest.approx(0.1 - 2.1 * 0.00075)
