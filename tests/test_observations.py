import pytest

from ichiro.observations import as_known, as_received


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


def test_receipt_delay_audit():
    rows = [(0, 1, 1, 3), (3, 4, -1, 7), (7, 8, 1, 9)]
    decisions = range(2, 12)
    public = list(as_known([row[:3] for row in rows], decisions, max_age=4))
    collected = list(as_received(rows, decisions, max_age=4))
    assert public == [rows[0][:3]] * 3 + [rows[1][:3]] * 3 + [None] + [rows[2][:3]] * 3
    assert collected == [None, None, rows[0], None, None, None, None, None, rows[2], rows[2]]


def test_late_original_cannot_replace_received_revision():
    rows = [(1, 2, 1, 6), (1, 3, -1, 4), (0, 5, 2, 6)]
    assert list(as_received(rows, [4, 5, 7])) == [None, rows[1], rows[1]]


@pytest.mark.parametrize("receipt", [None, 1, float("nan"), float("inf")])
def test_reject_unverified_receipt(receipt):
    with pytest.raises(ValueError):
        list(as_received([(1, 2, 3, receipt)], [4]))
