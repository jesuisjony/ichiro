import argparse
import sys
from pathlib import Path

from ichiro.scanners.hyperliquid import HyperliquidScanner
from ichiro.scanners.phoenix_traders import PhoenixTraderScanner
from ichiro.scanners.privacy import Pseudonymizer, install_redacting_filter
from ichiro.scanners.storage import write_parquet


def read_traders(path):
    if path is None:
        return []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def parser():
    ap = argparse.ArgumentParser(prog="python -m ichiro.scanners")
    ap.add_argument("--source", choices=["hyperliquid", "phoenix"], required=True)
    ap.add_argument("--root", default=".", type=Path)
    ap.add_argument("--traders-file", type=Path)
    ap.add_argument("--symbols", nargs="*", default=[])
    ap.add_argument("--start-ms", type=int)
    ap.add_argument("--end-ms", type=int)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--trader-pda-index", type=int, default=0)
    return ap


def main(argv=None):
    A = parser().parse_args(argv)
    traders = read_traders(A.traders_file)
    install_redacting_filter(traders)
    pseudo = Pseudonymizer()
    if A.source == "hyperliquid":
        scanner = HyperliquidScanner(pseudo)
        data = scanner.collect(traders, start_ms=A.start_ms, end_ms=A.end_ms)
        total_targets = len(traders)
    else:
        scanner = PhoenixTraderScanner(pseudo)
        data = scanner.collect(
            traders,
            symbols=A.symbols,
            limit=A.limit,
            start_ms=A.start_ms,
            before_ms=A.end_ms,
            trader_pda_index=A.trader_pda_index,
        )
        total_targets = len(traders) + len(A.symbols)
    written = []
    for channel, rows in data.items():
        paths = write_parquet(A.root, scanner.source, channel, rows, known_addresses=traders)
        written.extend((channel, len(rows), p) for p in paths)
    if not written:
        if total_targets > 0 and getattr(scanner, "last_errors", 0) >= total_targets:
            print("all scanner requests failed", file=sys.stderr)
            raise SystemExit(1)
        print("no rows collected")
        return
    for channel, count, path in written:
        print(f"{scanner.source} {channel} {count} {path}")


if __name__ == "__main__":
    main()
