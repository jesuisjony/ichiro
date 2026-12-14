from ichiro import paper, report


def test_stop_and_recover_paper_journal(monkeypatch):
    rows = [paper.decision_row("A-S1-H4", "S1", {"market": "SOL", "ms": ms, "action": "no_trade"})
            for ms in (0, 900_000, 1_800_000)]
    assert report.rehearse_stop(rows)
    assert not report.rehearse_stop(rows[:1])
    assert not report.rehearse_stop([*rows, rows[-1]])
    monkeypatch.setattr(paper.Store, "save", lambda self: None)
    assert not report.rehearse_stop(rows)
