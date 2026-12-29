import fcntl
import hashlib
import json
import os
from pathlib import Path

import pandas as pd

from ichiro import g3_data, journal
from ichiro.g3_signal import ORIGIN, targets
from ichiro.g3_sim import LABEL, scorecard, simulate
from ichiro.paper import Store, iso

CADENCE = pd.Timedelta(hours=48)
BAR = pd.Timedelta(hours=4)
SPEC = Path(__file__).resolve().parents[2] / "strategies/g3.md"


def records(weights, books, start):
    for time, signal in weights.loc[start:].iterrows():
        ms = time.value // 10**6
        key = f"g3:{ms}"
        common = dict(event="decision", ts=iso(ms), ts_ms=ms, track="G3_majors_tsmom",
                      mode="paper", label=LABEL, decision_id=key)
        yield dict(common, id=f"{key}:signal", market="majors", action="no_trade",
                   target=signal.to_dict(), close_time=(time + BAR).isoformat())
        for venue, variants in books.items():
            for variant, frame in variants.items():
                result = frame.loc[time].to_dict()
                fills = result.pop("fills")
                lag = 2 if variant == "stress" else 1
                book = dict(common, venue=venue, variant=variant,
                            target_bar=(time - lag * BAR).isoformat())
                prefix = f"{key}:{venue}:{variant}"
                yield dict(book, id=f"{prefix}:result", market="majors",
                           action="no_trade", result=result)
                for fill in fills:
                    coin = fill["coin"]
                    yield dict(book, id=f"{prefix}:{coin}", market=coin, action="enter",
                               direction="long" if fill["delta_units"] > 0 else "short",
                               fill=fill)


def publish(root, card):
    directory = root / "reports"
    directory.mkdir(exist_ok=True)
    lines = ["# G3 paper scorecard", "", LABEL, "", f"Start {card['start']}",
             f"Through {card['end_exclusive']} exclusive", "", "## Review criteria", ""]
    for criterion, passed in card["criteria"].items():
        lines.append(f"- [{'x' if passed else ' '}] {criterion}")
    lines.extend(["", f"Eligible for Jhonny's review only: {card['eligible_for_jhonny_review']}",
                  f"Binance stressed daily 95% interval in bps: {card['daily_ci_bps']}",
                  "", "| Venue | Book | Days | Active days | Net | Max drawdown |",
                  "|---|---|---:|---:|---:|---:|"])
    for venue, variants in card["books"].items():
        for variant, stats in variants.items():
            lines.append(f"| {venue} | {variant} | {stats['days']} | {stats['active_days']} "
                         f"| {stats['net']:.4%} | {stats['max_drawdown']:.4%} |")
    for ext, body in [("json", json.dumps(card, indent=2, allow_nan=False)), ("md", "\n".join(lines))]:
        path = directory / f"scorecard.{ext}"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(body + "\n")
        tmp.replace(path)


def replay(store, start, end):
    history = g3_data.binance_history(store.root, end)
    weights = targets(history)
    markets = g3_data.load(store.root, start - pd.Timedelta(days=30), end)
    books = {
        venue: {"stress": simulate(bars, weights, start, 2, 2),
                "base": simulate(bars, weights, start, 1, 1)}
        for venue, bars in markets.items()
    }
    card = scorecard(books) | dict(start=start.isoformat(), end_exclusive=end.isoformat())
    existing = journal.read(journal.files(store.root))
    errors = journal.check(existing)
    if errors:
        raise ValueError(errors[0])
    rows = list(records(weights, books, start))
    prior = [row for _, row in existing]
    written = store.state.get("written", [])
    ids = [row["id"] for row in prior]
    if ids[:len(written)] != written or prior != rows[:len(prior)]:
        raise ValueError("G3 journal history changed")
    store.state["written"] = ids
    store.write(rows[len(ids):])
    store.state["end_exclusive"] = end.isoformat()
    store.save()
    publish(store.root, card)
    return card


def run(root, now, *, require_state=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        store = Store(root)
        digest = hashlib.sha256(SPEC.read_bytes()).hexdigest()
        if digest != SPEC.with_suffix(".sha256").read_text().split()[0]:
            raise ValueError("G3 spec checksum mismatch")
        if not store.state:
            if require_state or journal.files(root):
                raise ValueError("Missing G3 state")
            start = now.normalize() + pd.Timedelta(days=1)
            store.state.update(start=start.isoformat(), label=LABEL, spec=digest)
            store.save()
        if store.state["spec"] != digest:
            raise ValueError("G3 freeze changed")
        start = pd.Timestamp(store.state["start"])
        end = now - ((now - ORIGIN - BAR) % CADENCE)
        if end <= start:
            if journal.files(root):
                raise ValueError("G3 clock precedes recorded history")
            empty = pd.DataFrame({"active": pd.Series(dtype=bool), "net": pd.Series(dtype=float)},
                                 index=pd.DatetimeIndex([], tz="UTC"))
            books = {venue: {"stress": empty, "base": empty} for venue in ("binance", "hyperliquid")}
            card = scorecard(books) | dict(start=start.isoformat(), end_exclusive=start.isoformat())
            publish(root, card)
            return card
        return replay(store, start, end)


def run_configured(now):
    root = os.getenv("G3_STATE_DIR", "data/derived/g3")
    return run(root, now, require_state=os.getenv("G3_REQUIRE_STATE") == "1")


if __name__ == "__main__":
    print(json.dumps(run_configured(pd.Timestamp.now(tz="UTC")), indent=2))
