import json
import math
from dataclasses import dataclass
from pathlib import Path

from ichiro import trackb
from ichiro.backtest import bootstrap_ci
from ichiro.paper import FRAME_MS, LABEL, TRACK_A, iso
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
