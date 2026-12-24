import json
from pathlib import Path

import numpy as np
import pandas as pd

from ichiro import journal
from ichiro.execution import Fill, PaperLedger
from ichiro.liquid import simulate, trailing_turnover
from ichiro.liquid_registry import MIN_ADV
from ichiro.paper import LABEL, Store, iso
from strategies.backtests.h3.signals import bounce_entries, targets

SYMBOLS = ("BTCUSDT", "ETHUSDT")
WARMUP = pd.Timedelta(days=61)
RULES = ("B-filter", "C-bounce")


def _decision(rule, symbol, time, action, **fields):
    ms = time.value // 10**6
    return {
        "id": f"h3-v1:{rule}:{symbol}:{ms}:{action}", "event": "decision",
        "ts": iso(ms), "ts_ms": ms, "track": rule, "market": symbol, "venue": "binance",
        "mode": "paper", "label": LABEL, "strategy_version": "h3-v1", "action": action, **fields,
    }


def _replay(bars, start, rule):
    ledger = PaperLedger(initial_equity=1, quote_symbol="USDT")
    weights = targets(bars, start, rule, "base")
    rows = []
    legs = []
    for symbol in SYMBOLS:
        frame = bars[symbol]
        live = frame.loc[start:]
        signal = weights[symbol]
        result = simulate(live, signal, "binance", history=frame.loc[frame.index < start],
                          symbol=symbol, flatten=False)
        legs.append(result)
        liquid = trailing_turnover(frame.turnover).loc[start:] > MIN_ADV
        rejected = (signal != 0) & ~liquid
        decisions = live.index.hour % 8 == 0
        reasons = pd.Series("liquidity", index=live.index).where(rejected)
        reasons.loc[decisions & signal.eq(0)] = "no_setup"
        if rule == "C-bounce":
            entries = bounce_entries(frame, 90, 1).loc[start:]
            available = start
            for time in live.index[decisions & entries]:
                if time < available:
                    reasons.loc[time] = "holding"
                else:
                    available = time + pd.Timedelta(hours=24)
        else:
            momentum = frame.close.pct_change(720).loc[start:]
            reasons.loc[decisions & signal.eq(0) & momentum.ne(0)] = "btc_filter"
        for time, reason in reasons.dropna().items():
            rows.append(_decision(rule, symbol, time + pd.Timedelta(hours=1),
                                  "no_trade" if reason == "no_setup" else "skip", reason=reason))

        units = signal.where(liquid, 0).shift(fill_value=0) / live.open
        changes = units - units.shift(fill_value=0)
        open_ratio = live.open / live.close.shift()
        for time, delta in changes[changes != 0].items():
            row = _decision(rule, symbol, time, "enter", direction="long" if delta > 0 else "short",
                            reason="rebalance", open_to_signal_close=open_ratio[time],
                            cost_bps=(result.fee[time] + result.slip[time]) * 10_000)
            price = live.open[time]
            fill = Fill(symbol, 1 if delta > 0 else -1, price, abs(delta), abs(delta) * price,
                        row["ts_ms"], "paper", "paper_fill", row["id"])
            ledger.record_fill(fill, None, symbol)
            rows.append(row)

    totals = pd.concat(legs)[["gross", "fund", "fee", "slip", "net"]].sum()
    report = {
        "rule": rule, "label": LABEL, "start": start.isoformat(),
        "last_bar": weights.index[-1].isoformat(), "fills": len(ledger.fills),
        "rejected": sum(row["action"] == "skip" for row in rows),
        **{f"{name}_bps": value * 10_000 for name, value in totals.items()},
    }
    return rows, report


def run(root: Path, bars: dict[str, pd.DataFrame], start: pd.Timestamp):
    if set(bars) != set(SYMBOLS) or str(start.tz) != "UTC" or start != start.normalize():
        raise ValueError("Expected frozen Binance symbols and midnight UTC")
    end = bars["BTCUSDT"].index.max()
    if pd.isna(end) or end < start:
        raise ValueError("No completed paper bars")
    hours = pd.date_range(start - WARMUP, end, freq="h")
    for frame in bars.values():
        if not frame.index.equals(hours) or not np.isfinite(frame.premium).all():
            raise ValueError("Incomplete hourly bars or premium")
        if not np.array_equal(frame.funding.notna(), hours.hour % 8 == 0):
            raise ValueError("Missing or unexpected settlement")

    rows, reports = [], {}
    for rule in RULES:
        decisions, reports[rule] = _replay(bars, start, rule)
        rows.extend(decisions)
    store = Store(root)
    located = journal.read(journal.files(root))
    errors = journal.check(located)
    if errors:
        raise ValueError(errors[0])
    store.state["written"] = [row["id"] for _, row in located]
    store.write(sorted(rows, key=lambda r: (r["ts_ms"], r["id"])))
    store.save()
    directory = store.root / "reports"
    directory.mkdir(exist_ok=True)
    for rule, report in reports.items():
        path = directory / f"{rule}.json"
        path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return reports
