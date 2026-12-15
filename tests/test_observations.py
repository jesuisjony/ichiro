import pytest

from ichiro.observations import as_known


def test_late_events_and_revisions():
    rows = [(2, 3, 1), (1, 4, 2), (2, 5, 3)]
    assert list(as_known(rows[::-1], [3, 4, 5, 6])) == [
        None, rows[0], rows[0], rows[2]
    ]


@pytest.mark.parametrize("rows", [[(2, 1, 0)], [(1, 1, 0)] * 2, [(1, 1, float("nan"))]])
def test_invalid_history(rows):
    with pytest.raises(ValueError):
        list(as_known(rows, [3]))


def test_expiry_uses_event_time_even_for_revisions_and_recovers():
    rows = [(1, 2, 1), (1, 4, 2), (5, 6, 3)]
    assert list(as_known(rows, [3, 4, 5, 6, 7], max_age=2)) == [
        rows[0], None, None, None, rows[2]
    ]


@pytest.mark.parametrize("age", [-1, float("nan"), float("inf")])
def test_invalid_age(age):
    with pytest.raises(ValueError):
        list(as_known([], [], max_age=age))
