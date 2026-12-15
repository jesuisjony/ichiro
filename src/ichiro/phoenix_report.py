"""Display the frozen Phoenix study without opening market data or a venue."""

import json
from math import isfinite
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[2] / "strategies/backtests/v0.1/2026-11-15-phoenix-majors/summary.json"


def report(trials):
    yield "Phoenix | verdict | win rate | max drawdown | PnL"
    for trial in trials:
        sample = trial["holdout"]
        row = [trial["setup"], trial["verdict"]]
        if not sample["n"]:
            row.extend(["N/A"] * 3)
        else:
            win, dd, pnl = (sample[key] for key in ("win_rate", "max_dd", "return"))
            if not all(map(isfinite, (win, dd, pnl))) or not 0 <= win <= 1 or dd > 0:
                raise ValueError("Invalid archived performance")
            row.extend([f"{win:.2%}", f"{abs(dd):.2%}", f"{pnl:+.2%}"])
        yield " | ".join(row)


if __name__ == "__main__":
    print(*report(json.loads(ARCHIVE.read_text())), sep="\n")
