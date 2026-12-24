import pandas as pd
import pytest

from ichiro.liquid_gates import Gates, bootstrap_bps, evaluate, walk_forward


def test_dec20_b_filter():
    gates = Gates(
        validation=-0.08598556457335164,
        oos=0.45299097974341564,
        double_cost=0.429033844237917,
        delayed=0.4476847285962301,
        interval_bps=(-16.852064775257144, 68.96362216705649),
        neighbors={
            ("lookback", 0.75): 0.3568411111137257,
            ("lookback", 1.25): 0.6358198973801365,
            ("threshold", 0.75): 0.4871963171167336,
            ("threshold", 1.25): 0.4540271804875643,
            ("cadence", 0.75): 0.5984245395945973,
            ("cadence", 1.25): 0.5514123375370011,
        },
        active_days=172,
    )
    report = gates.report()
    print(report)
    assert "PASS OOS +45.2991%" in report
    assert [line for line in report.splitlines() if line.startswith("FAIL")] == [
        "FAIL validation -8.5986%",
        "FAIL 95% daily CI [-16.8521, 68.9636] bps",
        "FAIL overall",
    ]


def test_circular_blocks_keep_every_day_of_the_week():
    assert bootstrap_bps(pd.Series([0.007] + [0.0] * 6)) == pytest.approx((10, 10))


def bars(start, days):
    index = pd.date_range(start, periods=days * 24, freq="h", tz="UTC")
    return pd.DataFrame({"active": True, "net": 0.00001}, index=index)


def test_stresses_and_strict_gates():
    validation = bars("2026-01", 31)
    oos = bars("2026-02", 30)
    assert evaluate(validation, lambda **kwargs: oos).report().endswith("PASS overall")
    oos.loc[oos.index[-24:], "active"] = False

    def run(*, cost=1, delay=0, lookback=1, threshold=1, cadence=1):
        if (
            cost == 2
            or delay == 1
            or lookback == 0.75
            or threshold == 1.25
            or cadence == 0.75
        ):
            return oos.assign(net=0.0)
        return oos

    report = evaluate(validation, run).report()
    for label in (
        "2x costs",
        "extra bar",
        "lookback 0.75x",
        "threshold 1.25x",
        "cadence 0.75x",
        "active OOS days 29",
        "overall",
    ):
        assert f"FAIL {label}" in report


def test_reject_partial_evidence():
    validation = bars("2026-01", 31)
    oos = bars("2026-02", 30)
    with pytest.raises(ValueError):
        evaluate(validation, lambda **kwargs: oos.iloc[1:] if kwargs else oos)
    with pytest.raises(ValueError):
        evaluate(validation, lambda: oos.drop(oos.index[10]))
    with pytest.raises(ValueError):
        evaluate(validation, lambda: validation)


def test_rolling_folds_have_disjoint_holdouts():
    frame = bars("2026-02", 7)
    (train, test), (next_train, next_test) = walk_forward(frame, 3, 2)
    pd.testing.assert_frame_equal(train, frame.iloc[:72])
    pd.testing.assert_frame_equal(test, frame.iloc[72:120])
    pd.testing.assert_frame_equal(next_train, frame.iloc[48:120])
    pd.testing.assert_frame_equal(next_test, frame.iloc[120:])
