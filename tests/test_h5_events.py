from datetime import UTC, datetime

import pytest

from strategies.backtests.h5.events import events


def test_chicago_clocks_cross_both_dst_changes():
    calendar = dict(events("BTCUSDT"))
    assert calendar[datetime(2025, 3, 7, 22, tzinfo=UTC)] == datetime(2025, 3, 9, 22, tzinfo=UTC)
    assert calendar[datetime(2025, 10, 31, 21, tzinfo=UTC)] == datetime(2025, 11, 2, 23, tzinfo=UTC)


def test_skip_extended_closures_but_keep_normal_sunday_reopens():
    fridays = {close.date().isoformat() for close, _ in events("ETHUSDT")}
    assert fridays.isdisjoint({"2020-07-03", "2022-12-23", "2023-12-29", "2025-11-28", "2026-04-03"})
    assert {"2021-12-31", "2025-05-23", "2025-12-26"} <= fridays


@pytest.mark.parametrize("symbol, first", [
    ("BTCUSDT", "2020-01-03"),
    ("ETHUSDT", "2020-01-03"),
    ("SOLUSDT", "2025-03-21"),
    ("XRPUSDT", "2025-05-23"),
])
def test_first_eligible_friday_and_end_of_weekend_gaps(symbol, first):
    calendar = list(events(symbol))
    assert calendar[0][0].date().isoformat() == first
    assert calendar[-1] == (
        datetime(2026, 5, 22, 21, tzinfo=UTC),
        datetime(2026, 5, 24, 22, tzinfo=UTC),
    )
