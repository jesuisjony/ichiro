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
