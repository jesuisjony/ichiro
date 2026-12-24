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

STREAM = "wss://fstream.binance.com/market/stream?streams=btcusdt@forceOrder/ethusdt@forceOrder"


FEEDS = {"binance": (("BTCUSDT", "ETHUSDT"), ("openInterest", "premiumIndex", "bookTicker")),
         "hyperliquid": (("BTC", "ETH"), ("metaAndAssetCtxs", "l2Book"))}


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


def snapshot(session, venue, symbol, kind):
    if venue not in FEEDS or symbol not in FEEDS[venue][0] or kind not in FEEDS[venue][1]:
        raise ValueError("Unknown public feed")
    feed = f"{venue}/{symbol}/{kind}"
    endpoint = "ticker/bookTicker" if kind == "bookTicker" else kind
    source = BINANCE + endpoint if venue == "binance" else HYPERLIQUID + " " + kind
    row = dict(feed=feed, source=source, published_ms=None)
    try:
        if venue == "binance":
            response = session.get(source, params={"symbol": symbol}, timeout=10, allow_redirects=False)
        else:
            body = {"type": kind}
            if kind == "l2Book":
                body["coin"] = symbol
            response = session.request("POST", HYPERLIQUID, json=body, timeout=10, allow_redirects=False)
        row["received_ms"] = now_ms()
        response.raise_for_status()
        data = response.json()
        if kind == "metaAndAssetCtxs":
            names = [item["name"] for item in data[0]["universe"]]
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
    except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, ArithmeticError) as error:
        row.setdefault("received_ms", now_ms())
        return row | {"outage": type(error).__name__}


def snapshots():
    with requests.Session() as session:
        session.trust_env = False
        rows = [snapshot(session, venue, symbol, kind)
                for venue, (symbols, kinds) in FEEDS.items() for symbol in symbols for kind in kinds]
    save("snapshots", rows)


def liquidations():
    feed = dict(feed="binance/forceOrder", source=STREAM, published_ms=None)
    while True:
        rows = []
        try:
            with connect(STREAM, proxy=None) as socket:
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
                    if data["e"] != "forceOrder" or order["s"] not in ("BTCUSDT", "ETHUSDT"):
                        raise ValueError("Unexpected stream")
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
    args = parser.parse_args()
    if args.mode == "snapshots":
        snapshots()
    else:
        liquidations()
