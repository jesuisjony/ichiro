"""Align anonymized public observations to paper decisions."""

from math import isfinite


def as_known(observations, decisions, *, max_age=None):
    """Each row contains event time, publication time and aggregate value.

    A publication at decision time first becomes eligible at a later decision.
    A delayed older event cannot replace a fresher observation.
    Optional max_age limits event age in timestamp units, including publication delay.
    """
    if max_age is not None and (not isfinite(max_age) or max_age < 0):
        raise ValueError("Expected finite nonnegative max_age")
    rows = sorted(observations, key=lambda row: row[1])
    seen = set()
    for event, published, value in rows:
        if not all(map(isfinite, (event, published, value))) or event > published:
            raise ValueError("Invalid observation")
        if (event, published) in seen:
            raise ValueError("Ambiguous revision")
        seen.add((event, published))
    latest = None
    index = 0
    previous = None
    for decision in decisions:
        if not isfinite(decision) or (previous is not None and decision <= previous):
            raise ValueError("Expected increasing decision times")
        previous = decision
        while index < len(rows) and rows[index][1] < decision:
            row = rows[index]
            if latest is None or row[0] >= latest[0]:
                latest = row
            index += 1
        if latest is not None and max_age is not None and decision - latest[0] > max_age:
            yield None
        else:
            yield latest
