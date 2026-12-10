import argparse
import json
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path


def text(v):
    return isinstance(v, str) and v != ""


def integer(v):
    return isinstance(v, int) and not isinstance(v, bool)


def number(v):
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def one_of(*values):
    return lambda v: isinstance(v, str) and v in values


COMMON = {"id": text, "decision_id": text, "ts": text, "ts_ms": integer, "track": text, "market": text}
SCHEMA = {
    "decision": COMMON | {"mode": text, "action": one_of("enter", "no_trade", "skip")},
    "review": COMMON | {"exit_reason": text, "r_multiple": number},
}
ENTER = {"direction": one_of("long", "short")}


def files(root):
    return sorted((Path(root) / "journal").glob("*.jsonl"))


def append(journal_dir, rows):
    Path(journal_dir).mkdir(parents=True, exist_ok=True)
    for r in rows:
        with (Path(journal_dir) / f"{datetime.fromtimestamp(r['ts_ms'] / 1000, UTC):%Y-%m}.jsonl").open("a") as fh:
            fh.write(json.dumps(r, default=float) + "\n")


def read(paths):
    rows = []
    for path in paths:
        for n, line in enumerate(Path(path).read_text().splitlines(), 1):
            if line.strip():
                try:
                    rows.append((f"{path}:{n}", json.loads(line)))
                except json.JSONDecodeError:
                    rows.append((f"{path}:{n}", None))
    return rows


def problems(row):
    if not isinstance(row, dict) or row.get("event") not in SCHEMA:
        return ["not a decision or review event"]
    rules = SCHEMA[row["event"]] | (ENTER if row.get("action") == "enter" else {})
    out = [f"bad {k}: {row.get(k)!r}" for k, ok in rules.items() if not ok(row.get(k))]
    side = {"long": 1, "short": -1}.get(row.get("direction"))
    if side and number(row.get("entry")) and number(row.get("invalidation")):
        if (row["entry"] - row["invalidation"]) * side <= 0:
            out.append("invalidation is not beyond entry against the direction")
    return out


def check(located):
    rows = [(where, r) for where, r in located if isinstance(r, dict)]
    out = [f"{where}: {p}" for where, r in located for p in problems(r)]
    counts = Counter(r.get("id") for _, r in rows)
    out += [f"{where}: duplicate id {r['id']}" for where, r in rows if text(r.get("id")) and counts[r["id"]] > 1]
    decided = {r.get("decision_id") for _, r in rows if r.get("event") == "decision"}
    out += [f"{where}: review of unknown decision {r.get('decision_id')!r}" for where, r in rows
            if r.get("event") == "review" and r.get("decision_id") not in decided]
    return out


def utc(s):
    dt = datetime.fromisoformat(s) if s else datetime.now(UTC)
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return f"{dt:%Y-%m-%dT%H:%M:%SZ}", int(dt.timestamp() * 1000)


def pre_row(A):
    ts, ts_ms = utc(A.ts)
    did = A.decision_id or f"{ts[:16]}Z-{A.market}-{A.setup}"
    row = {"id": f"{did}:decision", "event": "decision", "decision_id": did, "ts": ts, "ts_ms": ts_ms,
           "mode": A.mode, "market": A.market, "track": A.track, "setup": A.setup, "regime": A.regime,
           "action": "enter", "direction": A.direction, "thesis": A.thesis, "entry": A.entry,
           "invalidation": A.invalidation, "tp": A.tp, "risk_frac": A.risk_frac, "notional": A.notional,
           "leverage": A.leverage, "liq_to_stop": A.liq_to_stop, "strategy_version": A.strategy_version}
    return {k: v for k, v in row.items() if v is not None}


def review_row(A, decision):
    ts, ts_ms = utc(A.ts)
    return {"id": f"{A.decision_id}:review", "event": "review", "decision_id": A.decision_id, "ts": ts,
            "ts_ms": ts_ms, "mode": decision["mode"], "track": decision["track"], "market": decision["market"],
            "exit_reason": A.exit_reason, "r_multiple": A.r, "cost_r": A.cost_r,
            "followed_plan": A.followed_plan == "yes", "mistake": A.mistake, "lesson": A.lesson}


def parser():
    ap = argparse.ArgumentParser(prog="python -m ichiro.journal")
    sub = ap.add_subparsers(dest="command", required=True)
    pre = sub.add_parser("pre", help="journal a decision before the order")
    review = sub.add_parser("review", help="journal the review of a closed decision")
    validate = sub.add_parser("validate", help="report malformed or unlinked events")
    for p in (pre, review, validate):
        p.add_argument("--root", default=".")
    for p in (pre, review):
        p.add_argument("--ts", help="ISO time, UTC if no offset, default now")
    pre.add_argument("--decision-id")
    pre.add_argument("--mode", choices=["manual", "simulated"], default="manual")
    for name in ("market", "track", "setup", "thesis", "strategy-version"):
        pre.add_argument(f"--{name}", required=True)
    pre.add_argument("--direction", choices=["long", "short"], required=True)
    for name in ("entry", "invalidation", "risk-frac"):
        pre.add_argument(f"--{name}", type=float, required=True)
    pre.add_argument("--tp", type=float, nargs="+", required=True)
    pre.add_argument("--regime")
    for name in ("notional", "leverage", "liq-to-stop"):
        pre.add_argument(f"--{name}", type=float)
    review.add_argument("--decision-id", required=True)
    review.add_argument("--exit-reason", required=True)
    review.add_argument("--r", type=float, required=True)
    review.add_argument("--cost-r", type=float, required=True)
    review.add_argument("--followed-plan", choices=["yes", "no"], required=True)
    review.add_argument("--mistake", default="none")
    review.add_argument("--lesson", default="")
    validate.add_argument("files", nargs="*", type=Path)
    return ap


def main(argv=None):
    ap = parser()
    A = ap.parse_args(argv)
    if A.command == "validate":
        errors = check(read(A.files or files(A.root)))
        print("\n".join(errors) or "ok")
        raise SystemExit(1 if errors else 0)
    rows = [r for _, r in read(files(A.root)) if isinstance(r, dict)]
    if A.command == "pre":
        row = pre_row(A)
    else:
        decision = next((r for r in rows if r.get("event") == "decision" and r.get("action") == "enter"
                         and r.get("decision_id") == A.decision_id), None)
        if decision is None:
            ap.error(f"no entered decision {A.decision_id!r} in {Path(A.root) / 'journal'}")
        row = review_row(A, decision)
    errors = problems(row) + [f"{row['decision_id']} already has a {row['event']}"
                              for r in rows if r.get("id") == row["id"]]
    if errors:
        ap.error("; ".join(errors))
    append(Path(A.root) / "journal", [row])
    print(row["decision_id"])


if __name__ == "__main__":
    main()
