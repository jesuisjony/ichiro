import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

import pandas as pd

from ichiro import liquid_download, liquid_paper

ROOT = Path("state/liquid-paper")


def cycle(start, end):
    if start < pd.Timestamp("2026-12-25", tz="UTC") or start != start.normalize():
        raise ValueError("Start on a full UTC day after the benchmark freeze")
    if end <= start:
        raise ValueError("Wait for the first completed paper hour")

    index = ROOT / "inputs.json"
    state = {"start": start.isoformat(), "chunks": []}
    if index.exists():
        state = json.loads(index.read_text())
        if state["start"] != start.isoformat():
            raise ValueError("Cannot change the frozen paper start")

    frames = {symbol: [] for symbol in liquid_paper.SYMBOLS}
    cursor = start - liquid_paper.WARMUP
    for chunk in state["chunks"]:
        stop = pd.Timestamp(chunk["end"])
        if not cursor < stop <= end:
            raise ValueError("Invalid paper history range")
        for symbol in frames:
            path, manifest = liquid_download.paths("binance", symbol, cursor, stop)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != chunk[symbol] or digest != json.loads(manifest.read_text())["sha256"]:
                raise ValueError(f"Changed paper input at {path}")
            frames[symbol].append(pd.read_parquet(path))
        cursor = stop

    if cursor < end:
        chunk = {"end": end.isoformat()}
        for symbol in frames:
            frames[symbol].append(liquid_download.download("binance", symbol, cursor, end))
            _, manifest = liquid_download.paths("binance", symbol, cursor, end)
            chunk[symbol] = json.loads(manifest.read_text())["sha256"]
        state["chunks"].append(chunk)
        ROOT.mkdir(parents=True, exist_ok=True)
        tmp = index.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2) + "\n")
        tmp.replace(index)

    bars = {symbol: pd.concat(parts) for symbol, parts in frames.items()}
    return liquid_paper.run(ROOT, bars, start)


def main():
    parser = argparse.ArgumentParser(description="Replay completed UTC hours for frozen H3 paper rules")
    parser.add_argument("start", type=date.fromisoformat, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    cycle(pd.Timestamp(args.start, tz="UTC"), pd.Timestamp.now(tz="UTC").floor("h"))


if __name__ == "__main__":
    main()
