import argparse
import hashlib
import json
import os
from datetime import date
from pathlib import Path

import pandas as pd

from ichiro import journal
from ichiro.g3_paper import BAR, SPEC
from ichiro.g3_sim import _summary, scorecard

RESEARCH_STRESS_COST_PER_DAY = 2 * (0.2908 - 0.2711) / 545
RULES = SPEC.with_name("g3-interim-review.md")
VENUES = ("binance", "hyperliquid")


def checksum(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != path.with_suffix(".sha256").read_text().split()[0]:
        raise ValueError("Checksum mismatch")
    return digest


def stressed_books(rows):
    data = {venue: {} for venue in VENUES}
    for _, row in rows:
        if row.get("variant") != "stress" or "result" not in row:
            continue
        venue = row["venue"]
        time = pd.Timestamp(row["ts_ms"], unit="ms", tz="UTC")
        result = row["result"]
        if (time != time.floor("4h") or row["target_bar"] != (time - 2 * BAR).isoformat()
                or row["id"] != f"g3:{row['ts_ms']}:{venue}:stress:result"
                or not isinstance(result["active"], bool)
                or not all(journal.number(result[k]) for k in ("net", "gross", "funding", "cost"))
                or result["cost"] < 0
                or result["net"] != result["gross"] + result["funding"] - result["cost"]):
            raise ValueError("Invalid stressed result")
        data[venue][time] = result
    books = {}
    for venue, results in data.items():
        frame = pd.DataFrame.from_records(list(results.values()), columns=["active", "net", "cost"])
        frame.index = pd.DatetimeIndex(list(results), tz="UTC")
        books[venue] = {"stress": frame.astype({"active": bool, "net": float, "cost": float}).sort_index()}
    return books


def snapshot(root, state):
    checksum(RULES)
    if checksum(SPEC) != state["spec"]:
        raise ValueError("G3 freeze changed")
    card = json.loads((root / "reports/scorecard.json").read_text())
    rows = journal.read(journal.files(root))
    if journal.check(rows) or state["written"] != [row["id"] for _, row in rows]:
        raise ValueError("Journal mismatch")
    books = stressed_books(rows)
    end = pd.Timestamp(state["end_exclusive"])
    if card["start"] != state["start"] or card["end_exclusive"] != state["end_exclusive"]:
        raise ValueError("Scorecard period mismatch")
    for venue in VENUES:
        frame = books[venue]["stress"]
        if (not frame.empty and (frame.index.min() < pd.Timestamp(state["start"]) or frame.index.max() >= end)
                or _summary(frame) != card["books"][venue]["stress"]):
            raise ValueError("Scorecard mismatch")
    return books


def condition(value, passed):
    return {"value": value, "passed": passed}


def evaluate(books, start, valid, elapsed):
    card = scorecard(books)
    binance = card["books"]["binance"]["stress"]
    days = binance["days"]
    integrity = {
        "I1": condition(dict(days=days, valid=valid, elapsed=elapsed), valid and elapsed and days >= 18),
        "I2": condition(start, start == "2026-12-30T00:00:00+00:00"),
    }
    net = binance["net"]
    other = card["books"]["hyperliquid"]["stress"]["net"]
    drawdown = binance["max_drawdown"]
    cost = float(books["binance"]["stress"].cost.sum())
    limit = 2 * RESEARCH_STRESS_COST_PER_DAY * days
    discard = {
        "D1": condition(drawdown, drawdown > 0.132),
        "D2": condition(net, net <= -0.08),
        "D3": condition(dict(binance=net, hyperliquid=other), net * other < 0 and abs(net - other) > 0.06),
        "D4": condition(dict(cost=cost, limit=limit), cost > limit),
    }
    pilot = {
        "P1": condition(binance["active_days"], binance["active_days"] >= 10),
        "P2": condition(net, net > 0),
        "P3": condition(other, other > 0),
        "P4": condition(drawdown, drawdown <= 0.066),
        "P5": condition(20 - days, days == 20),
    }
    reason = None
    if not all(rule["passed"] for rule in integrity.values()):
        verdict, reason = "CONTINUE", "INTEGRITY"
    elif any(rule["passed"] for rule in discard.values()):
        verdict = "DISCARD"
    elif all(rule["passed"] for rule in pilot.values()):
        verdict = "PROPOSE_PILOT"
    else:
        verdict = "CONTINUE"
    return dict(verdict=verdict, reason=reason, conditions=integrity | discard | pilot,
                daily_ci_bps=card["daily_ci_bps"])


def review(root, cutoff):
    end = pd.Timestamp(cutoff, tz="UTC")
    begin = max(pd.Timestamp("2026-12-30", tz="UTC"), end - pd.Timedelta(days=20))
    start = None
    error = None
    try:
        state = json.loads((root / "state/paper.json").read_text())
        start = state["start"]
        books = snapshot(root, state)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        error = type(exc).__name__
        books = stressed_books([])
    days = {}
    for venue in VENUES:
        frame = books[venue]["stress"]
        window = frame.loc[(frame.index >= begin) & (frame.index < end)]
        complete = window.groupby(window.index.normalize()).net.transform("size") == 6
        books[venue]["stress"] = window.loc[complete]
        days[venue] = window.index[complete].normalize().unique()
    valid = error is None and days["binance"].equals(days["hyperliquid"])
    report = evaluate(books, start, valid, end - begin == pd.Timedelta(days=20))
    if error:
        for key, rule in report["conditions"].items():
            if key.startswith(("D", "P")):
                rule.update(value=None, passed=False)
    report.update(window_start=str(begin.date()), cutoff=str(cutoff), input_error=error)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cutoff", type=date.fromisoformat, required=True)
    cutoff = parser.parse_args().cutoff
    root = Path(os.getenv("G3_STATE_DIR", "data/derived/g3"))
    report = review(root, cutoff)
    lines = [f"# G3 interim review through {cutoff} (exclusive)", "",
             f"Window start {report['window_start']}", "", f"Verdict **{report['verdict']}**"]
    if report["input_error"]:
        lines.extend(["", "Input validation failed. Discard and pilot rules are unavailable."])
    if report["reason"]:
        lines.extend(["", "INTEGRITY. Repeat at the next complete 20-day window."])
    lines.extend(["", f"Binance daily 95% interval in bps {report['daily_ci_bps']}", "",
                  "| Rule | Value | Passed |", "|---|---|---|"])
    for key, rule in report["conditions"].items():
        lines.append(f"| {key} | {json.dumps(rule['value'])} | {'yes' if rule['passed'] else 'no'} |")
    if report["verdict"] == "PROPOSE_PILOT":
        lines.extend(["", "Execution-quality proposal only. Requires Jhonny's explicit approval."])
    path = root / "reports" / f"interim-{cutoff}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    path.with_suffix(".md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
