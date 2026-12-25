import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

from ichiro import data_status, liquid_archive as archive


def read(root):
    for manifest in sorted((root / "data/manifests/prospective").glob("*/*.json")):
        info = json.loads(manifest.read_text())
        payload = (root / info["path"]).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == info["sha256"]
        rows = [json.loads(line) for line in payload.splitlines()]
        assert info["rows"] == len(rows)
        assert info["start_ms"] == rows[0]["received_ms"]
        assert info["end_ms"] == rows[-1]["received_ms"]
        yield from rows


def test_fixed_public_requests_and_outages(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(archive, "now_ms", lambda: 300_000)
    calls = []

    def request(session, method, url, **kwargs):
        assert not session.trust_env
        assert kwargs.pop("allow_redirects") is False
        assert kwargs.pop("timeout") == 10
        calls.append((method, url))
        response = Mock()
        if method == "GET":
            assert url in {"https://fapi.binance.com/fapi/v1/" + k
                           for k in ("openInterest", "premiumIndex", "ticker/bookTicker")}
            assert kwargs in [{"params": {"symbol": s}} for s in ("BTCUSDT", "ETHUSDT")]
            response.json.return_value = dict(time=291000, openInterest="4", bidPrice="99",
                                              askPrice="101", markPrice="99", indexPrice="100",
                                              lastFundingRate="-0.001")
        else:
            assert method == "POST" and url == "https://api.hyperliquid.xyz/info"
            if kwargs == {"json": {"type": "metaAndAssetCtxs"}}:
                ctx = dict(markPx="99", oraclePx="100", funding="0.001", openInterest="1")
                response.json.return_value = [{"universe": [{"name": "ETH"}, {"name": "BTC"}]},
                                              [ctx, ctx | {"openInterest": "2"}]]
            else:
                assert kwargs in [{"json": {"type": "l2Book", "coin": s}} for s in ("BTC", "ETH")]
                if kwargs["json"]["coin"] == "ETH":
                    raise archive.requests.Timeout()
                response.json.return_value = dict(time=292000, levels=[[{"px": "99"}], [{"px": "101"}]])
        return response

    monkeypatch.setattr(archive.requests.Session, "request", request)
    archive.snapshots(("BTC", "ETH"))
    rows = {r["feed"]: r for r in read(tmp_path)}
    assert len(calls) == 9
    assert len(rows) == 10
    assert all(r["received_ms"] == 300_000 for r in rows.values())
    assert rows["binance/BTCUSDT/openInterest"]["published_ms"] == 291000
    assert rows["binance/ETHUSDT/premiumIndex"]["funding"] == -0.001
    assert rows["hyperliquid/BTC/metaAndAssetCtxs"]["published_ms"] is None
    assert rows["hyperliquid/BTC/metaAndAssetCtxs"]["open_interest"] == 2
    assert rows["hyperliquid/BTC/l2Book"]["spread_bps"] == 200
    monkeypatch.setattr(data_status, "now_ms", lambda: 900_000)
    data_status.main([])
    report = capsys.readouterr().out
    assert "hyperliquid/ETH/l2Book 5m missing 2 outages 1" in report
    assert "binance/BTCUSDT/openInterest 5m missing 1 outages 0" in report


def test_public_liquidation_receipt_and_disconnect(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(archive, "now_ms", lambda: 300_000)
    socket = Mock(spec=["recv"])
    event = dict(e="forceOrder", E=290000, o=dict(s="BTCUSDT", S="BUY", ap="100", z="1"))
    socket.recv.side_effect = [json.dumps({"data": event}), OSError()]
    connect = Mock(return_value=nullcontext(socket))
    monkeypatch.setattr(archive, "connect", connect)
    monkeypatch.setattr(archive.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        archive.liquidations(("BTC", "ETH"))
    connect.assert_called_once_with(
        "wss://fstream.binance.com/market/stream?streams=btcusdt@forceOrder/ethusdt@forceOrder",
        proxy=None)
    liquidation, outage = read(tmp_path)
    assert liquidation["published_ms"] == 290000
    assert liquidation["received_ms"] == 300000
    assert liquidation["symbol"] == "BTCUSDT"
    assert outage["outage"] == "OSError"


@pytest.mark.parametrize("venue,symbol,kind", [
    ("binance", "BTCUSDT", "order"), ("hyperliquid", "BTC", "order"),
    ("binance", "ETHUSDT", "forceOrders"), ("binance", "PUMPUSDT", "openInterest"),
])
def test_unregistered_feed_never_reaches_transport(venue, symbol, kind):
    with pytest.raises(ValueError, match="Unknown public feed"):
        archive.snapshot(object(), venue, symbol, kind)


def test_status_keeps_last_success_across_gaps(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    btc = dict(feed="binance/BTCUSDT/openInterest", source=archive.BINANCE, received_ms=300001)
    sol = dict(feed="binance/SOLUSDT/openInterest", source=archive.BINANCE, received_ms=300012)
    archive.save("snapshots", [btc, sol])
    archive.save("snapshots", [btc | dict(received_ms=600010),
                               sol | dict(received_ms=600020, outage="Timeout")])
    monkeypatch.setattr(data_status, "now_ms", lambda: 1200000)
    data_status.main([])
    report = capsys.readouterr().out
    assert "SOLUSDT/openInterest 5m missing 2 outages 1 observed 1 received_ms 300012" in report
    assert "BTCUSDT/openInterest 5m missing 1 outages 0 observed 2 received_ms 600010" in report


def test_default_public_universe(tmp_path, monkeypatch):
    registry = json.loads(Path("data/manifests/liquid-perps-registry.json").read_text())["venues"]
    common = {s for s in registry["hyperliquid"]["instruments"]
              if s + "USDT" in registry["binance"]["instruments"]}
    assert set(archive.MAJORS) == common - {"PUMP", "LIT", "XMR"}
    monkeypatch.chdir(tmp_path)
    calls = []

    def request(session, method, url, **kwargs):
        calls.append(url)
        response = Mock()
        if method == "GET":
            if kwargs["params"]["symbol"] == "SOLUSDT":
                raise archive.requests.Timeout()
            data = dict(time=123, openInterest="4", bidPrice="99", askPrice="101",
                        markPrice="99", indexPrice="100", lastFundingRate="-0.001")
        elif kwargs["json"]["type"] == "metaAndAssetCtxs":
            ctx = dict(markPx="99", oraclePx="100", funding="0.001", openInterest="1")
            data = [{"universe": [{"name": "SOL"}, {}, {"name": "ZEC"}]}, [ctx, {}, ctx | {"openInterest": "3"}]]
        else:
            data = dict(time=234, levels=[[{"px": "99"}], [{"px": "101"}]])
        response.json.return_value = data
        return response

    monkeypatch.setattr(archive.requests.Session, "request", request)
    archive.snapshots()
    rows = {r["feed"]: r for r in read(tmp_path)}
    assert len(rows) == 100
    assert len(calls) == 81
    assert calls.count(archive.HYPERLIQUID) == 21
    assert rows["binance/SOLUSDT/openInterest"]["outage"] == "Timeout"
    assert rows["binance/ZECUSDT/openInterest"]["open_interest"] == 4
    sol = rows["hyperliquid/SOL/metaAndAssetCtxs"]
    zec = rows["hyperliquid/ZEC/metaAndAssetCtxs"]
    assert (sol["open_interest"], zec["open_interest"]) == (1, 3)
    assert sol["received_ms"] == zec["received_ms"]
    assert "outage" in rows["hyperliquid/BTC/metaAndAssetCtxs"]


def test_liquidations_filter_unsubscribed_symbols(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    socket = Mock(spec=["recv"])

    def event(symbol):
        order = dict(s=symbol, S="SELL", ap="100", z="1")
        return json.dumps({"data": dict(e="forceOrder", E=123, o=order)})

    socket.recv.side_effect = [event("PUMPUSDT"), event("BTCUSDT"), event("SOLUSDT"), OSError()]
    connect = Mock(return_value=nullcontext(socket))
    monkeypatch.setattr(archive, "connect", connect)
    monkeypatch.setattr(archive.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        archive.liquidations(("SOL", "XRP"))
    connect.assert_called_once_with(
        "wss://fstream.binance.com/market/stream?streams=solusdt@forceOrder/xrpusdt@forceOrder",
        proxy=None)
    liquidation, outage = read(tmp_path)
    assert liquidation["symbol"] == "SOLUSDT"
    assert outage["outage"] == "OSError"


def test_snapshot_budget_preserves_unattempted_gaps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    clock = Mock()
    clock.monotonic.return_value = 0
    clock.time_ns.return_value = 300_000_000_000
    monkeypatch.setattr(archive, "time", clock)

    def timeout(*args, **kwargs):
        clock.monotonic.return_value = 300
        raise archive.requests.Timeout()

    request = Mock(side_effect=timeout)
    monkeypatch.setattr(archive.requests.Session, "request", request)
    archive.snapshots(("BTC", "SOL"))
    request.assert_called_once()
    rows = list(read(tmp_path))
    assert len(rows) == 10
    assert all(row["outage"] == "Timeout" for row in rows)
