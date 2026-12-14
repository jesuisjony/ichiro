import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from ichiro import trackb
from ichiro.backtest import bootstrap_ci
from ichiro.paper import FRAME_MS, LABEL, TRACK_A, Store, iso
from ichiro.rules import SETUPS

REGISTRY = {
    **{track: (name, f"{name} H4 {'on' if h4 else 'off'}",
               SETUPS[name].hold_ms + FRAME_MS[SETUPS[name].timeframe])
       for track, (name, h4) in TRACK_A.items()},
    "B-upbit-open-short": ("upbit-open", None, trackb.HOLD_MS + 2 * trackb.MINUTE),
}


@dataclass(frozen=True)
class TrackReport:
    track: str
    setup: str
    label: str
    n: int
    expectancy: float | None
    ci: tuple[float, float] | None
    cost_r: float | None
    max_dd_r: float
    backtest_ci: tuple[float, float] | None
    vs_backtest: str
    gaps: tuple[tuple[str, int], ...]


def load_journal(root):
    rows = []
    for path in sorted((Path(root) / "journal").glob("*.jsonl")):
        rows += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return rows


def load_backtest(path):
    return {t["setup"]: t for t in json.loads(Path(path).read_text())}


def interval(trial):
    h = (trial or {}).get("holdout", {})
    return (h["ci_low"], h["ci_high"]) if "ci_low" in h else None


def drawdown(r):
    cum = peak = worst = 0.0
    for x in r:
        cum += x
        peak = max(peak, cum)
        worst = min(worst, cum - peak)
    return worst


def link(row):
    return row["id"].rsplit(":", 1)[0]


def gaps(track, rows, as_of_ms):
    if track not in REGISTRY:
        return ()
    due = REGISTRY[track][2]
    resolved = {link(x) for x in rows if x["event"] == "review" or x.get("action") == "skip"}
    return tuple((x["market"], x["ts_ms"]) for x in rows
                 if x["event"] == "decision" and x.get("action") == "enter"
                 and link(x) not in resolved and as_of_ms > x["ts_ms"] + due)


def track_report(track, rows, backtest, as_of_ms):
    setup, key, _ = REGISTRY.get(track, ("-", None, None))
    reviews = [x for x in rows if x["event"] == "review"]
    trial = backtest.get(key)
    r = [x["r_multiple"] for x in sorted(reviews, key=lambda x: x["ts_ms"])]
    costs = [x["cost_r"] for x in reviews if "cost_r" in x]
    exp = sum(r) / len(r) if r else None
    lo, hi = bootstrap_ci(r)
    bt = interval(trial)
    return TrackReport(
        track=track, setup=setup,
        label="" if trial and trial["verdict"] == "PASS" else LABEL,
        n=len(r), expectancy=exp, ci=None if math.isnan(lo) else (lo, hi),
        cost_r=sum(costs) / len(costs) if costs else None, max_dd_r=drawdown(r), backtest_ci=bt,
        vs_backtest="n/a" if exp is None or bt is None else ("inside" if bt[0] <= exp <= bt[1] else "outside"),
        gaps=gaps(track, rows, as_of_ms),
    )


def build(rows, backtest, as_of_ms):
    tracks = list(REGISTRY) + sorted({x["track"] for x in rows} - set(REGISTRY))
    return [track_report(t, [x for x in rows if x["track"] == t], backtest, as_of_ms) for t in tracks]


def fmt(x):
    return "n/a" if x is None else f"{x:+.2f}R"


def span(ci):
    return "n/a" if ci is None else f"[{ci[0]:+.2f}, {ci[1]:+.2f}]"


def render(reports):
    labels = sorted({t.label for t in reports if t.label})
    out = [f"paper report, label {', '.join(labels) or 'none'}"]
    for t in reports:
        out.append(f"{t.track} ({t.setup}){' ' + t.label if t.label else ''}: n {t.n}, "
                   f"expectancy {fmt(t.expectancy)}, 95% CI {span(t.ci)}, costs {fmt(t.cost_r)}, "
                   f"max drawdown {fmt(t.max_dd_r)}, "
                   + (f"backtest CI {span(t.backtest_ci)} {t.vs_backtest}" if t.backtest_ci else "no backtest"))
    found = [(t.track, m, ms) for t in reports for m, ms in t.gaps]
    out.append(f"gaps: {len(found)}")
    out += [f"  {track} {m} entry {iso(ms)} UTC" for track, m, ms in found]
    return "\n".join(out)


def rehearse_stop(rows):
    if len(rows) < 2 or any(row.get("mode") != "paper" for row in rows):
        return False
    ordered = sorted(rows, key=lambda row: row["ts_ms"])
    ids = [row["id"] for row in ordered]
    if len(set(ids)) != len(ids):
        return False
    checkpoint = ordered[:len(ordered) // 2]
    with TemporaryDirectory() as root:
        store = Store(root)
        store.write(checkpoint)
        store.save()
        recovered = Store(root)
        if recovered.write(checkpoint) != 0:
            return False
        recovered.write(ordered[len(checkpoint):])
        recovered.save()
        return [row["id"] for row in load_journal(root)] == ids


@dataclass(frozen=True)
class ReadinessReport:
    week_start: str
    summary: TrackReport
    decisions: int
    missing_days: tuple[str, ...]
    duplicates: tuple[str, ...]
    unmatched: tuple[str, ...]
    recovered: bool

    @property
    def can_request_approval(self):
        return (self.recovered and self.summary.n > 0 and not self.missing_days
                and not self.duplicates and not self.unmatched and not self.summary.gaps)


def readiness(track, rows, as_of_ms):
    day = 24 * FRAME_MS["1h"]
    end = as_of_ms - as_of_ms % day
    start = end - 7 * day
    paper = [r for r in rows if r["track"] == track and r.get("mode") == "paper" and r["ts_ms"] < end]
    week = [r for r in paper if r["ts_ms"] >= start]
    counts = Counter(r["id"] for r in week)
    duplicates = tuple(sorted(key for key, n in counts.items() if n > 1))
    unique = list({r["id"]: r for r in week}.values())
    decisions = [r for r in unique if r["event"] == "decision"]
    days = {r["ts_ms"] // day for r in decisions}
    missing = tuple(iso(ms)[:10] for ms in range(start, end, day) if ms // day not in days)
    due = REGISTRY[track][2]
    prior = [r for r in paper if start - due <= r["ts_ms"] < start]
    closed = {link(r) for r in prior if r["event"] == "review" or r.get("action") == "skip"}
    carry = [r for r in prior if r.get("action") == "enter" and link(r) not in closed]
    entries = {link(r): r["ts_ms"] for r in paper if r.get("action") == "enter"}
    reviews = [r for r in unique if r["event"] == "review"]
    matched = [r for r in reviews if entries.get(link(r), end) <= r["ts_ms"]]
    resolved = {link(r) for r in matched} | {link(r) for r in decisions if r["action"] == "skip"}
    unmatched = {link(r) for r in decisions if r["action"] == "enter"} - resolved
    unmatched.update({link(r) for r in reviews} - {link(r) for r in matched})
    summary = track_report(track, carry + decisions + matched, {}, end)
    return ReadinessReport(iso(start)[:10], summary, len(decisions),
                           missing, duplicates, tuple(sorted(unmatched)), rehearse_stop(week))


def render_readiness(result):
    lines = [f"Paper week starting {result.week_start} UTC, decisions {result.decisions}",
             render([result.summary]),
             "Reviewed entries: " + str(result.summary.n),
             "Missing days: " + (", ".join(result.missing_days) or "none"),
             "Duplicate events: " + (", ".join(result.duplicates) or "none"),
             "Unmatched decisions or reviews: " + (", ".join(result.unmatched) or "none"),
             "Journal stop and recovery rehearsal: " + ("passed" if result.recovered else "unproven"),
             "May request Jhonny's separate approval only." if result.can_request_approval else "Request blocked."]
    return "\n".join(lines)
