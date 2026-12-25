import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

import requests
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from ichiro.liquid_download import BINANCE, HYPERLIQUID

MAJORS = ("BTC", "ETH", "SOL", "XRP", "BNB", "SUI", "AVAX", "LINK", "ADA", "LTC",
          "BCH", "AAVE", "UNI", "ARB", "OP", "NEAR", "HYPE", "TAO", "ENA", "ZEC")
BINANCE_KINDS = ("openInterest", "premiumIndex", "bookTicker")
FEEDS = {"binance": (tuple(s + "USDT" for s in MAJORS), BINANCE_KINDS),
         "hyperliquid": (MAJORS, ("metaAndAssetCtxs", "l2Book"))}


def selected(symbols):
    symbols = tuple(dict.fromkeys(symbols))
    if not symbols or not set(symbols).issubset(MAJORS):
        raise ValueError("Unknown public symbol")
    return symbols


def now_ms():
    return time.time_ns() // 1_000_000


def save(kind, rows):
    first = min(row["received_ms"] for row in rows)
    last = max(row["received_ms"] for row in rows)
    day = datetime.fromtimestamp(first / 1000, UTC).date()
    name = f"{kind}-{first}"
    path = Path(f"data/raw/prospective/{day}/{name}.jsonl")
    manifest = Path(f"data/manifests/prospective/{day}/{name}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(r, allow_nan=False) + "\n" for r in rows).encode()
    path.write_bytes(payload)
    metadata = {
        "path": str(path), "source": sorted({r["source"] for r in rows}),
        "start_ms": first, "end_ms": last, "rows": len(rows),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "feeds": sorted({r["feed"] for r in rows if "outage" not in r}),
        "outages": [r["feed"] for r in rows if "outage" in r],
    }
    temp = manifest.with_suffix(".tmp")
    temp.write_text(json.dumps(metadata, indent=2) + "\n")
    temp.replace(manifest)


def spread(bid, ask):
    bid, ask = float(bid), float(ask)
    if not 0 < bid <= ask:
        raise ValueError("Invalid book")
    return {"spread_bps": 20_000 * (ask - bid) / (ask + bid)}


def parse_snapshot(row, symbol, kind, data):
    try:
        if kind == "metaAndAssetCtxs":
            names = [item.get("name") if isinstance(item, dict) else None for item in data[0]["universe"]]
            ctx = data[1][names.index(symbol)]
            values = dict(open_interest=float(ctx["openInterest"]), funding=float(ctx["funding"]),
                          premium=float(ctx["markPx"]) / float(ctx["oraclePx"]) - 1)
        else:
            row["published_ms"] = int(data["time"])
            if kind == "openInterest":
                values = dict(open_interest=float(data["openInterest"]))
            elif kind == "premiumIndex":
                values = dict(premium=float(data["markPrice"]) / float(data["indexPrice"]) - 1,
                              funding=float(data["lastFundingRate"]))
            elif kind == "bookTicker":
                values = spread(data["bidPrice"], data["askPrice"])
            else:
                values = spread(*(side[0]["px"] for side in data["levels"]))
        if not all(map(isfinite, values.values())) or values.get("open_interest", 0) < 0:
            raise ValueError("Invalid snapshot")
        return row | values
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError) as error:
        return row | {"outage": type(error).__name__}


def _fetch(session, venue, symbols, kind, deadline):
    endpoint = "ticker/bookTicker" if kind == "bookTicker" else kind
    source = BINANCE + endpoint if venue == "binance" else HYPERLIQUID + " " + kind
    rows = [dict(feed=f"{venue}/{symbol}/{kind}", source=source, published_ms=None)
            for symbol in symbols]
    received = None
    try:
        timeout = min(10, deadline - time.monotonic())
        if timeout <= 0:
            raise requests.Timeout()
        if venue == "binance":
            response = session.get(source, params={"symbol": symbols[0]}, timeout=timeout, allow_redirects=False)
        else:
            body = {"type": kind}
            if kind == "l2Book":
                body["coin"] = symbols[0]
            response = session.request("POST", HYPERLIQUID, json=body, timeout=timeout, allow_redirects=False)
        received = now_ms()
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as error:
        if received is None:
            received = now_ms()
        return [row | dict(received_ms=received, outage=type(error).__name__) for row in rows]
    return [parse_snapshot(row | dict(received_ms=received), symbol, kind, data)
            for row, symbol in zip(rows, symbols, strict=True)]


def snapshot(session, venue, symbol, kind, deadline=float("inf")):
    if venue not in FEEDS or symbol not in FEEDS[venue][0] or kind not in FEEDS[venue][1]:
        raise ValueError("Unknown public feed")
    return _fetch(session, venue, (symbol,), kind, deadline)[0]


def snapshots(symbols=MAJORS):
    symbols = selected(symbols)
    deadline = time.monotonic() + 270
    with requests.Session() as session:
        session.trust_env = False
        rows = _fetch(session, "hyperliquid", symbols, "metaAndAssetCtxs", deadline)
        for symbol in symbols:
            for kind in BINANCE_KINDS:
                rows.append(snapshot(session, "binance", symbol + "USDT", kind, deadline))
            rows.append(snapshot(session, "hyperliquid", symbol, "l2Book", deadline))
    save("snapshots", rows)


def liquidations(symbols=MAJORS):
    contracts = tuple(s + "USDT" for s in selected(symbols))
    streams = "/".join(s.lower() + "@forceOrder" for s in contracts)
    stream = "wss://fstream.binance.com/market/stream?streams=" + streams
    feed = dict(feed="binance/forceOrder", source=stream, published_ms=None)
    while True:
        rows = []
        try:
            with connect(stream, proxy=None) as socket:
                deadline = time.monotonic() + 60
                while True:
                    try:
                        raw = socket.recv(timeout=max(0, deadline - time.monotonic()))
                    except TimeoutError:
                        rows.append(feed | dict(received_ms=now_ms(), heartbeat=True))
                        save("liquidations", rows)
                        rows = []
                        deadline = time.monotonic() + 60
                        continue
                    received = now_ms()
                    data = json.loads(raw)["data"]
                    order = data["o"]
                    if data["e"] != "forceOrder" or order["s"] not in contracts:
                        continue
                    rows.append(feed | dict(received_ms=received, published_ms=int(data["E"]),
                                            symbol=order["s"], side=order["S"],
                                            average_price=order["ap"], filled_quantity=order["z"]))
        except (WebSocketException, OSError, ValueError, KeyError, TypeError) as error:
            rows.append(feed | dict(received_ms=now_ms(), outage=type(error).__name__))
            save("liquidations", rows)
            time.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["snapshots", "liquidations"])
    parser.add_argument("--symbols", nargs="+", choices=MAJORS, default=MAJORS)
    args = parser.parse_args()
    if args.mode == "snapshots":
        snapshots(args.symbols)
    else:
        liquidations(args.symbols)
