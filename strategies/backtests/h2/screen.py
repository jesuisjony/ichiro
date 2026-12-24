import requests
import pandas as pd

from ichiro.liquid import trailing_turnover
from ichiro.liquid_download import BINANCE, HYPERLIQUID
from ichiro.liquid_registry import MIN_ADV

EXCLUDED = set("""
DOGE MEME WIF PEOPLE MYRO BOME POPCAT TURBO BRETT MEW NEIROETH GOAT MOODENG PNUT
CHILLGUY PENGU FARTCOIN AI16Z AIXBT ZEREBRO GRIFFAIN SPX TRUMP MELANIA VINE TST
PAXG USELESS HMSTR
""".split())
HOURS = pd.date_range("2026-07-01", "2026-12-23", freq="h", inclusive="left", tz="UTC")
START_MS = HOURS[0].value // 10**6
END_MS = (HOURS[-1] + pd.Timedelta(hours=1)).value // 10**6 - 1


def screen(coin):
    req = dict(interval="1h", coin=coin, startTime=START_MS, endTime=END_MS)
    response = requests.post(HYPERLIQUID, json={"type": "candleSnapshot", "req": req}, timeout=60)
    response.raise_for_status()
    rows = response.json()
    times = pd.to_datetime([r["t"] for r in rows], unit="ms", utc=True)
    if not times.equals(HOURS):
        return "incomplete"
    turnover = pd.Series([float(r["v"]) * float(r["c"]) for r in rows], index=times)
    return "candidate" if (trailing_turnover(turnover).loc["2026-08":] > MIN_ADV).any() else "below"


def overlap():
    contracts = requests.get(BINANCE + "exchangeInfo", timeout=30).json()["symbols"]
    listed = {r["baseAsset"] for r in contracts if r["quoteAsset"] == "USDT"
              and r["contractType"] == "PERPETUAL" and r["onboardDate"] <= START_MS}
    markets = requests.post(HYPERLIQUID, json={"type": "meta"}, timeout=30).json()["universe"]
    return sorted({r["name"] for r in markets} & listed - EXCLUDED)


if __name__ == "__main__":
    for coin in overlap():
        print(coin, screen(coin), flush=True)
