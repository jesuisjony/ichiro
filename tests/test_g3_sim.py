import pandas as pd
import pytest

from ichiro.g3_sim import scorecard, simulate


START = pd.Timestamp("2027-01-01", tz="UTC")


@pytest.mark.parametrize("daily,base", [(500e6, 9.5), (501e6, 7.5)])
def test_delayed_entry_cost_tier_and_funding_on_prior_units(daily, base):
    hours = pd.date_range(START - pd.Timedelta(days=30), periods=720 + 12, freq="h")
    frame = pd.DataFrame({
        "open": 100., "close": 100., "turnover": daily / 24,
        "funding": 0., "mark": float("nan"),
    }, index=hours)
    frame.loc[hours[-4], "turnover"] = 1e9
    frame.loc[hours[-4], ["open", "funding", "mark"]] = [110., .01, 120.]
    frame.loc[hours[-3], "funding"] = .02
    targets = pd.DataFrame({"BTC": [0, 0, .5, 0, 0]}, index=hours[-20::4])
    diagnostic = simulate({"BTC": frame}, targets, START, 1, 1)
    stress = simulate({"BTC": frame}, targets, START, 2, 2)
    assert diagnostic.cost.tolist() == pytest.approx([0, .5 * base / 10000, .55 * base / 10000])
    assert diagnostic.funding.tolist() == pytest.approx([0, 0, -.005 * 120 * .01])
    assert diagnostic.gross.tolist() == pytest.approx([0, 0, .05])
    assert diagnostic.fills.iloc[2][0]["delta_units"] == -.005
    assert stress.active.tolist() == [False, False, True]
    assert stress.fills.iloc[2] == [{
        "coin": "BTC", "open": 110., "delta_units": .5 / 110, "cost_bps": base * 2,
    }]
    assert stress.net.iloc[2] == pytest.approx(.5 / 110 * (-10 - 2) - base / 10000)


def test_scorecard_counts_complete_days_and_uses_only_stressed_books():
    index = pd.date_range(START, periods=180 * 6, freq="4h")
    frame = pd.DataFrame({"net": .0001, "active": index < index[180]}, index=index)
    books = {venue: {"base": frame.assign(net=-.001), "stress": frame.copy()}
             for venue in ("binance", "hyperliquid")}
    card = scorecard(books)
    assert card["daily_ci_bps"] == pytest.approx([6, 6])
    assert card["eligible_for_jhonny_review"]
    assert card["books"]["binance"]["stress"]["active_days"] == 30
    books["hyperliquid"]["stress"]["net"] = 0.
    assert not scorecard(books)["eligible_for_jhonny_review"]
    books["hyperliquid"]["stress"] = frame
    books["binance"]["stress"] = frame.iloc[:-1]
    assert not scorecard(books)["eligible_for_jhonny_review"]
    books["binance"]["stress"] = frame.iloc[:5]
    assert scorecard(books)["daily_ci_bps"] is None


def test_scorecard_includes_drawdown_from_start_and_checks_ci():
    index = pd.date_range(START, periods=180 * 6, freq="4h")
    frame = pd.DataFrame({"net": .0002, "active": True}, index=index)
    frame.iloc[0, 0] = -.133
    card = scorecard({venue: {"stress": frame} for venue in ("binance", "hyperliquid")})
    assert card["books"]["binance"]["stress"]["max_drawdown"] == .133
    assert card["daily_ci_bps"][0] < 0
    assert list(card["criteria"].values()).count(False) == 2
