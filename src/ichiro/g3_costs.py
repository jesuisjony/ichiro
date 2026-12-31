import argparse
import json
import math
import os
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ichiro import g3_sim, journal, liquid_download
from ichiro.g3_interim import RESEARCH_STRESS_COST_PER_DAY, VENUES, checksum
from ichiro.g3_paper import SPEC
from ichiro.g3_signal import COINS, ORIGIN, targets
from ichiro.liquid_registry import settlement_hours

CUTOFF = pd.Timestamp("2025-07-01", tz="UTC")
HISTORY_START = ORIGIN + pd.Timedelta(days=120)


def _hours(path, symbol):
    with pq.ParquetFile(path) as source:
        index, = source.schema_arrow.pandas_metadata["index_columns"]
        column = source.schema.names.index(index)
        for i in range(source.num_row_groups):
            stats = source.metadata.row_group(i).column(column).statistics
            if not stats or not stats.has_min_max or stats.max >= CUTOFF:
                raise ValueError("Cannot establish strictly pre-cutoff history")
        bars = source.read().to_pandas()
    expected = pd.date_range(ORIGIN, CUTOFF, freq="h", inclusive="left")
    if not bars.index.equals(expected):
        raise ValueError("Expected contiguous training and validation hours")
    prices = bars[["open", "close", "mark"]].fillna({"mark": bars.open})
    if not np.isfinite(prices).all().all() or (prices <= 0).any().any():
        raise ValueError("Invalid historical price")
    if not np.isfinite(bars.turnover).all() or (bars.turnover < 0).any():
        raise ValueError("Invalid historical turnover")
    due = expected.hour % settlement_hours("binance", symbol) == 0
    if not np.array_equal(bars.funding.notna(), due) or not np.isfinite(bars.funding[due]).all():
        raise ValueError("Invalid historical settlement")
    return bars


def historical(directory: Path):
    bars = {}
    for coin in COINS:
        symbol = coin + "USDT"
        path, _ = liquid_download.paths("binance", symbol, ORIGIN, CUTOFF)
        bars[coin] = _hours(directory / path.name, symbol)
    weights = targets({
        coin: frame.resample("4h").agg({"close": "last", "turnover": "sum"})
        for coin, frame in bars.items()
    })
    return {"binance": {
        "base": g3_sim.simulate(bars, weights, HISTORY_START, 1, 1),
        "stress": g3_sim.simulate(bars, weights, HISTORY_START, 2, 2),
    }}


def prospective(root):
    spec = checksum(SPEC)
    state_path = root / "state/paper.json"
    card_path = root / "reports/scorecard.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    card = json.loads(card_path.read_text()) if card_path.exists() else {}
    if state and state["spec"] != spec:
        raise ValueError("G3 freeze changed")
    if state and card and (state["start"] != card["start"] or
                           state.get("end_exclusive", state["start"]) != card["end_exclusive"]):
        raise ValueError("Scorecard period mismatch")
    rows = journal.read(journal.files(root))
    if journal.check(rows) or ("written" in state and state["written"] != [r["id"] for _, r in rows]):
        raise ValueError("Invalid G3 journal")
    results = {}
    fills = defaultdict(list)
    for _, row in rows:
        if "variant" not in row:
            continue
        time = pd.Timestamp(row["ts_ms"], unit="ms", tz="UTC")
        key = row["venue"], row["variant"], time
        if time != time.floor("4h") or (key in results and "result" in row):
            raise ValueError("Invalid G3 result time")
        if "result" in row:
            results[key] = row["result"]
        elif "fill" in row:
            fills[key].append(row["fill"])
    if fills.keys() - results.keys():
        raise ValueError("Missing G3 result")
    books = {venue: {"base": {}, "stress": {}} for venue in VENUES}
    for (venue, variant, time), result in results.items():
        trades = fills[venue, variant, time]
        cost = sum(abs(f["delta_units"]) * f["open"] * f["cost_bps"] / 10000 for f in trades)
        if not math.isclose(cost, result["cost"]):
            raise ValueError("G3 fills disagree with trading cost")
        books[venue][variant][time] = dict(cost=result["cost"], funding=result["funding"], fills=trades)
    return {
        venue: {name: pd.DataFrame.from_dict(data, orient="index", columns=["cost", "funding", "fills"])
                for name, data in variants.items()}
        for venue, variants in books.items()
    }


def summarize(books):
    frames = [frame for variants in books.values() for frame in variants.values()]
    observed = sorted({t.date() for frame in frames for t in frame.index})
    complete = set(observed)
    for frame in frames:
        counts = pd.Series([t.date() for t in frame.index]).value_counts()
        complete.intersection_update(counts[counts == 6].index)
    stats = {}
    for venue, variants in books.items():
        stats[venue] = {}
        for name, frame in variants.items():
            daily = None
            if complete:
                daily = float(frame.cost.loc[[t.date() in complete for t in frame.index]].sum()) / len(complete)
            stats[venue][name] = dict(
                turnover=sum(abs(f["delta_units"]) * f["open"] for trades in frame.fills for f in trades),
                rebalances=sum(bool(trades) for trades in frame.fills),
                trading_cost=float(frame.cost.sum()), funding=float(frame.funding.sum()),
                cost_per_day=daily,
            )
    stress = stats["binance"]["stress"]["cost_per_day"]
    return dict(first_day=str(observed[0]) if observed else None, last_day=str(observed[-1]) if observed else None,
                complete_days=len(complete), incomplete_days=[str(d) for d in observed if d not in complete],
                books=stats, d4_research_per_day=RESEARCH_STRESS_COST_PER_DAY,
                binance_stress_minus_d4_per_day=None if stress is None else stress - RESEARCH_STRESS_COST_PER_DAY)


def markdown(report):
    lines = ["# G3 cost diagnostic", "", "Totals include partial days. Daily rates use complete UTC days only.",
             "Costs and signed funding are fractions of fixed capital. Each open with fills counts once."]
    for label, section in report.items():
        lines.extend(["", f"## {label}", ""])
        if section is None:
            lines.append("No historical input supplied.")
            continue
        if section["first_day"] is not None:
            lines.append(f"Observed {section['first_day']} through {section['last_day']} UTC.")
        lines.append(f"Complete days: {section['complete_days']}. Incomplete days: "
                     + (", ".join(section["incomplete_days"]) or "none"))
        gap = section["binance_stress_minus_d4_per_day"]
        if gap is None:
            lines.append("No complete day. Daily comparison unavailable.")
        else:
            lines.append(f"Binance stress minus D4 research ({RESEARCH_STRESS_COST_PER_DAY:.8f}/day): {gap:+.8f}/day")
        lines.extend(["", "| Venue | Book | Turnover | Rebalances | Trading cost | Funding | Cost/day |",
                      "|---|---|---:|---:|---:|---:|---:|"])
        for venue, variants in section["books"].items():
            for name, s in variants.items():
                rate = "n/a" if gap is None else f"{s['cost_per_day']:.8f}"
                lines.append(f"| {venue} | {name} | {s['turnover']:.8f} | {s['rebalances']} | "
                             f"{s['trading_cost']:.8f} | {s['funding']:.8f} | {rate} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, help="Directory of hourly Binance training/validation Parquet files")
    parser.add_argument("--output", type=Path, default=Path("data/derived/g3-costs"))
    args = parser.parse_args()
    root = Path(os.getenv("G3_STATE_DIR", "data/derived/g3")).resolve()
    reports = (args.output / "reports").resolve()
    if args.output.resolve().is_relative_to(root) or reports.is_relative_to(root):
        raise ValueError("Output must be outside G3 state")
    report = {"historical": None, "exploratory": summarize(prospective(root))}
    if args.history:
        report["historical"] = summarize(historical(args.history))
    reports.mkdir(parents=True, exist_ok=True)
    for ext, body in [("json", json.dumps(report, indent=2, allow_nan=False)), ("md", markdown(report))]:
        with NamedTemporaryFile("w", dir=reports, delete=False) as tmp:
            tmp.write(body + "\n")
        Path(tmp.name).replace(reports / f"g3-cost-diagnostic.{ext}")


if __name__ == "__main__":
    main()
