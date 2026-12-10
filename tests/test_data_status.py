import json
import shutil
from pathlib import Path

import pandas as pd

from ichiro import data_status
from tests.conftest import bars

HOUR = 3_600_000
DAY = 24 * HOUR
START = 1_790_000_000_000 - 1_790_000_000_000 % HOUR
ROADMAP = Path(__file__).resolve().parents[1] / "docs" / "roadmap.md"


def write(root, frames, roadmap=ROADMAP):
    files = []
    for symbol, df in frames.items():
        path = f"data/raw/phoenix/candles/1h/{symbol}.parquet"
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(root / path, index=False)
        files.append({"path": path, "symbol": symbol, "kind": "candles_1h", "rows": len(df)})
    files.append({"path": "data/raw/phoenix/funding/SOL.parquet", "symbol": "SOL", "kind": "funding"})
    (root / "data" / "manifests").mkdir(parents=True)
    (root / "data" / "manifests" / "test.json").write_text(json.dumps({"files": files}))
    if roadmap:
        (root / "docs").mkdir()
        shutil.copy(roadmap, root / "docs" / "roadmap.md")


def run(root, now, monkeypatch, capsys):
    monkeypatch.setattr(data_status, "now_ms", lambda: now)
    try:
        data_status.main(["--root", str(root)])
        code = 0
    except SystemExit as e:
        code = e.code
    return code, capsys.readouterr()


def hourly(n):
    return bars([100.0] * n, start_ms=START, step=HOUR)


def test_gap_free_series_reports_zero_gaps_and_meets_the_roadmap(tmp_path, monkeypatch, capsys):
    write(tmp_path, {"SOL": hourly(40 * 24)})
    last = START + (40 * 24 - 1) * HOUR
    code, out = run(tmp_path, last + HOUR, monkeypatch, capsys)
    assert code == 0
    assert out.out.splitlines() == [
        "SOL 1h first 2026-09-21T14:00Z last 2026-10-31T13:00Z missing 0 gaps 0.00% age 1.0h",
        "Phase 1 data criteria (30 days, under 1% gaps): met",
    ]


def test_removed_bars_report_the_exact_missing_count(tmp_path, monkeypatch, capsys):
    df = hourly(40 * 24)
    df = pd.concat([df, df.iloc[[40, 41]]]).drop(index=[5, 6, 7, 300, 501])
    write(tmp_path, {"SOL": df.sample(frac=1, random_state=1)})
    code, out = run(tmp_path, START + 40 * DAY, monkeypatch, capsys)
    assert code == 0
    assert " missing 5 gaps 0.52% " in out.out.splitlines()[0]


def test_gaps_over_the_roadmap_bar_fail_the_criteria(tmp_path, monkeypatch, capsys):
    df = hourly(40 * 24)
    write(tmp_path, {"SOL": df.drop(index=range(100, 110)), "BTC": hourly(10 * 24)})
    code, out = run(tmp_path, START + 40 * DAY, monkeypatch, capsys)
    assert out.out.splitlines()[-1] == ("Phase 1 data criteria (30 days, under 1% gaps): not met: "
                                        "BTC 1h spans 10.0 days; SOL 1h has 1.04% gaps")


def test_stale_last_bar_reports_its_age(tmp_path, monkeypatch, capsys):
    write(tmp_path, {"SOL": hourly(40 * 24)})
    last = START + (40 * 24 - 1) * HOUR
    code, out = run(tmp_path, last + 3 * DAY + 6 * HOUR, monkeypatch, capsys)
    assert out.out.splitlines()[0].endswith(" age 78.0h")


def test_missing_local_file_is_reported(tmp_path, monkeypatch, capsys):
    write(tmp_path, {"SOL": hourly(40 * 24)})
    (tmp_path / "data/raw/phoenix/candles/1h/SOL.parquet").unlink()
    code, out = run(tmp_path, START, monkeypatch, capsys)
    assert out.out.splitlines() == [
        "SOL 1h missing file data/raw/phoenix/candles/1h/SOL.parquet",
        "Phase 1 data criteria (30 days, under 1% gaps): not met: SOL 1h has no local file",
    ]


def test_unreadable_criteria_are_reported(tmp_path, monkeypatch, capsys):
    write(tmp_path, {"SOL": hourly(40 * 24)}, roadmap=None)
    code, out = run(tmp_path, START, monkeypatch, capsys)
    assert out.out.splitlines()[-1] == "Phase 1 data criteria: cannot read them from docs/roadmap.md"


def test_missing_data_directory_exits_non_zero(tmp_path, monkeypatch, capsys):
    code, out = run(tmp_path, START, monkeypatch, capsys)
    assert code != 0
    assert "no data directory" in out.err
    assert out.out == ""
