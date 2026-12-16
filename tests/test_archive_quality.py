from datetime import date, datetime, timedelta

import pytest

from ichiro.archive_quality import coverage


DAY = date(2026, 1, 1)


def point(index):
    stamp = datetime(2026, 1, 1) + timedelta(minutes=5 * index)
    return dict(create_time=str(stamp), symbol="TEST", sum_open_interest="1")


def test_coverage_keeps_holes_and_accepts_unsorted_records():
    rows = [point(i) for i in reversed(range(288)) if i != 20]
    assert coverage(DAY, "TEST", rows) == {"observed": 287, "missing": [20]}
    assert coverage(DAY, "TEST", [])["observed"] == 0


@pytest.mark.parametrize("bad", [point(0), point(288), dict(point(1), symbol="OTHER"),
                                 dict(point(1), sum_open_interest="NaN"),
                                 dict(point(1), create_time="2026-01-01 00:01:00")])
def test_reject_ambiguous_history(bad):
    with pytest.raises(ValueError):
        coverage(DAY, "TEST", [point(0), bad])


def test_window_carries_outages_across_midnight_and_absent_files():
    from ichiro.archive_quality import window_coverage

    end = DAY + timedelta(days=2)
    report = window_coverage(DAY, end, "TEST", {DAY: [point(286)], end: [point(577)]})
    assert report == {"days": 3, "absent_days": 1, "incomplete_files": 2,
                      "observed": 2, "missing": 862, "longest_gap_minutes": 1450}
    assert window_coverage(DAY, DAY, "TEST", {})["longest_gap_minutes"] == 1440
    with pytest.raises(ValueError):
        window_coverage(DAY, DAY, "TEST", {end: []})
    with pytest.raises(ValueError):
        window_coverage(DAY, DAY, "TEST", {DAY: [point(300)]})
