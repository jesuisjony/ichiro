import json

import pytest

from ichiro.phoenix_report import ARCHIVE, report


def test_frozen_results():
    before = ARCHIVE.read_bytes()
    rows = list(report(json.loads(before)))
    assert len(rows) == 7
    assert rows[1] == "S1 H4 off | FAIL | 45.21% | 9.75% | -9.75%"
    assert rows[4] == "S3 H4 on | FAIL | 40.62% | 4.75% | -0.75%"
    assert all(row.endswith("INCONCLUSIVE | N/A | N/A | N/A") for row in rows[-2:])
    assert ARCHIVE.read_bytes() == before


def test_missing_metric_cannot_be_silently_replaced():
    with pytest.raises(KeyError):
        list(report([{"setup": "sample", "verdict": "FAIL", "holdout": {"n": 1}}]))
