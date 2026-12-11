import hashlib
import hmac
import logging

import pandas as pd
import pytest
import requests

from ichiro.scanners import (
    SALT_ENV,
    HyperliquidScanner,
    PhoenixTraderScanner,
    Pseudonymizer,
    RedactingFilter,
    ScannerClient,
    ScannerError,
    __main__ as scanners_cli,
    append_jsonl,
    assert_no_wallet_leaks,
    find_wallet_leaks,
    install_redacting_filter,
    redact_addresses,
    write_parquet,
)

EVM_MIXED = "0xAbCdEf0123456789aBcDeF0123456789AbCdEf01"
EVM_LOWER = EVM_MIXED.lower()
SOL_PUBKEY_A = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
SOL_PUBKEY_B = "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin"
TEST_SALT = "unit-test-local-salt-only"
RECV_MS = 1_765_459_200_000


class FakeResponse:
    def __init__(self, payload, status_code=200, url="https://example.test"):
        self._payload = payload
        self.status_code = status_code
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error for url: {self.url}")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responder):
        self.responder = responder
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(("GET", url, params, None))
        return self.responder("GET", url, params, None)

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url, None, json))
        return self.responder("POST", url, None, json)


def test_pseudonymizer_requires_non_empty_salt(monkeypatch):
    monkeypatch.delenv(SALT_ENV, raising=False)
    with pytest.raises(ValueError, match=SALT_ENV):
        Pseudonymizer()
    monkeypatch.setenv(SALT_ENV, "   ")
    with pytest.raises(ValueError, match=SALT_ENV):
        Pseudonymizer()


def test_pseudonymizer_hmac_normalization_and_domain_separation():
    p = Pseudonymizer(TEST_SALT)
    expected_hl = hmac.new(
        TEST_SALT.encode("utf-8"),
        f"hyperliquid:{EVM_LOWER}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:16]
    assert p.trader_id("hyperliquid", EVM_MIXED) == expected_hl
    assert p.trader_id("hyperliquid", EVM_LOWER) == expected_hl
    assert p.trader_id("phoenix", EVM_LOWER) != expected_hl
    assert p.trader_id("phoenix", SOL_PUBKEY_A) != p.trader_id("phoenix", SOL_PUBKEY_A.lower())
    assert p.trader_id("hyperliquid", EVM_LOWER) != Pseudonymizer("different-salt").trader_id("hyperliquid", EVM_LOWER)
    assert TEST_SALT not in repr(p)


def test_hyperliquid_scanner_collects_and_pseudonymizes_without_leaks(tmp_path):
    def responder(method, url, params, body):
        assert method == "POST"
        assert url == "https://api.hyperliquid.xyz/info"
        req_type = body["type"]
        if req_type == "clearinghouseState":
            return FakeResponse({
                "time": RECV_MS - 1_000,
                "marginSummary": {"accountValue": "125000.50"},
                "assetPositions": [
                    {
                        "position": {
                            "coin": "BTC",
                            "szi": "1.25",
                            "entryPx": "95000.0",
                            "positionValue": "120000.0",
                            "unrealizedPnl": "1250.5",
                            "leverage": {"type": "cross", "value": 5},
                            "liquidationPx": "78000.0",
                            "marginUsed": "24000.0",
                        }
                    },
                    {
                        "position": {
                            "coin": "ETH",
                            "szi": "0",
                            "entryPx": "3200.0",
                        }
                    },
                ],
            })
        if req_type == "userFillsByTime":
            return FakeResponse([
                {
                    "coin": "BTC",
                    "px": "96000.0",
                    "sz": "0.5",
                    "side": "B",
                    "dir": "Open Long",
                    "startPosition": "0.0",
                    "time": RECV_MS - 5_000,
                    "fee": "12.0",
                    "closedPnl": "0.0",
                    "crossed": False,
                    "tid": 9911,
                },
                {
                    "coin": "BTC",
                    "px": "96500.0",
                    "sz": "0.25",
                    "side": "A",
                    "dir": "Close Long",
                    "startPosition": "0.5",
                    "time": RECV_MS - 3_000,
                    "fee": "6.0",
                    "closedPnl": "125.0",
                    "crossed": None,
                    "tid": 9912,
                },
            ])
        if req_type == "userFunding":
            return FakeResponse([
                {
                    "time": RECV_MS - 3_600_000,
                    "delta": {"coin": "BTC", "usdc": "-4.25", "szi": "1.25", "fundingRate": "0.0001"},
                }
            ])
        raise AssertionError(f"unexpected request type: {req_type}")

    session = FakeSession(responder)
    pseudo = Pseudonymizer(TEST_SALT)
    scanner = HyperliquidScanner(pseudo, client=ScannerClient(session=session))
    data = scanner.collect([EVM_MIXED], start_ms=RECV_MS - 86_400_000, recv_ts=RECV_MS)

    expected_tid = pseudo.trader_id("hyperliquid", EVM_MIXED)
    assert len(data["positions"]) == 1
    assert data["positions"][0]["trader_id"] == expected_tid
    assert data["positions"][0]["symbol"] == "BTC"
    assert data["positions"][0]["side"] == "long"
    assert data["positions"][0]["event_ts"] == RECV_MS - 1_000
    assert data["positions"][0]["recv_ts"] == RECV_MS

    assert len(data["fills"]) == 2
    assert data["fills"][0]["trader_id"] == expected_tid
    assert data["fills"][0]["side"] == "buy"
    assert data["fills"][0]["is_maker"] is True
    assert data["fills"][0]["notional_usd"] == pytest.approx(48000.0)
    assert data["fills"][1]["side"] == "sell"
    assert data["fills"][1]["direction"] == "Close Long"
    assert data["fills"][1]["start_position"] == pytest.approx(0.5)
    assert data["fills"][1]["is_maker"] is None

    assert len(data["funding"]) == 1
    assert data["funding"][0]["trader_id"] == expected_tid
    assert data["funding"][0]["funding_usd"] == pytest.approx(-4.25)

    assert_no_wallet_leaks(data, known_addresses=(EVM_MIXED, EVM_LOWER))

    for channel, rows in data.items():
        paths = write_parquet(tmp_path, scanner.source, channel, rows, known_addresses=(EVM_MIXED,))
        assert len(paths) == 1
        assert "date=2025-12-11" in str(paths[0])
        assert_no_wallet_leaks(paths[0], known_addresses=(EVM_MIXED, EVM_LOWER))
        df = pd.read_parquet(paths[0])
        assert str(df["event_ts"].dtype) == "int64"
        assert str(df["recv_ts"].dtype) == "int64"
        raw_bytes = paths[0].read_bytes()
        assert EVM_LOWER.encode() not in raw_bytes.lower()


def test_hyperliquid_scanner_honors_end_ms_and_rejects_missing_fill_time():
    seen_payloads = []

    def responder(method, url, params, body):
        seen_payloads.append(body)
        return FakeResponse([{"coin": "BTC", "px": "90000", "sz": "0.1", "side": "B", "time": None}])

    scanner = HyperliquidScanner(Pseudonymizer(TEST_SALT), client=ScannerClient(session=FakeSession(responder)))
    with pytest.raises(ScannerError, match="missing event timestamp"):
        scanner.user_fills(EVM_MIXED, end_ms=RECV_MS, recv_ts=RECV_MS)
    assert seen_payloads[0]["type"] == "userFillsByTime"
    assert seen_payloads[0]["startTime"] == 0
    assert seen_payloads[0]["endTime"] == RECV_MS


def test_hyperliquid_scanner_rejects_disallowed_info_type():
    scanner = HyperliquidScanner(Pseudonymizer(TEST_SALT), client=ScannerClient(session=FakeSession(lambda *a: FakeResponse({}))))
    with pytest.raises(ScannerError, match="disallowed"):
        scanner._post_info({"type": "placeOrder", "user": EVM_MIXED}, EVM_MIXED)


def test_phoenix_scanner_live_schema_pagination_and_pseudonymization(tmp_path):
    def responder(method, url, params, body):
        assert method == "GET"
        if url.endswith(f"/v1/users/{SOL_PUBKEY_A}/positions"):
            assert params["traderPdaIndex"] == 0
            assert params["status"] == "open"
            if params.get("cursor") is None:
                return FakeResponse({
                    "data": [
                        {
                            "marketSymbol": "BTC",
                            "side": "short",
                            "status": "open",
                            "entrySize": "0.4",
                            "exitSize": "0.1",
                            "avgEntryPrice": "96500.0",
                            "openedAt": "2026-12-01T00:00:00Z",
                            "userPubkey": SOL_PUBKEY_A,
                        }
                    ],
                    "hasMore": True,
                    "nextCursor": "pos-page-2",
                })
            assert params["cursor"] == "pos-page-2"
            return FakeResponse({
                "data": [
                    {
                        "marketSymbol": "ETH",
                        "side": "long",
                        "status": "open",
                        "entrySize": "2.0",
                        "exitSize": "0.5",
                        "avgEntryPrice": "3400.0",
                        "openedAt": "2026-12-02T00:00:00Z",
                        "userPubkey": SOL_PUBKEY_A,
                    }
                ],
                "hasMore": False,
            })
        if url.endswith("/v1/trades/BTC/fills"):
            return FakeResponse({
                "data": [
                    {
                        "marketSymbol": "BTC",
                        "baseQty": "-0.0001",
                        "quoteQty": "4.6478",
                        "price": "46478",
                        "timestamp": "2026-12-11T14:05:38Z",
                        "transactionSignature": "5xMockSigBase58Value1111111111111111111111111111111111111111111111111111111111111111111",
                        "maker": SOL_PUBKEY_A,
                        "taker": SOL_PUBKEY_B,
                        "isAmm": False,
                    }
                ],
                "hasMore": False,
            })
        raise AssertionError(f"unexpected url: {url}")

    session = FakeSession(responder)
    pseudo = Pseudonymizer(TEST_SALT)
    scanner = PhoenixTraderScanner(pseudo, client=ScannerClient(session=session))
    data = scanner.collect([SOL_PUBKEY_A], symbols=["BTC"], recv_ts=RECV_MS)

    tid_a = pseudo.trader_id("phoenix", SOL_PUBKEY_A)
    tid_b = pseudo.trader_id("phoenix", SOL_PUBKEY_B)
    assert len(data["positions"]) == 2
    assert data["positions"][0]["trader_id"] == tid_a
    assert data["positions"][0]["symbol"] == "BTC"
    assert data["positions"][0]["size"] == pytest.approx(0.3)
    assert data["positions"][0]["side"] == "short"
    assert data["positions"][1]["symbol"] == "ETH"
    assert data["positions"][1]["size"] == pytest.approx(1.5)

    assert len(data["fills"]) == 1
    assert data["fills"][0]["maker_id"] == tid_a
    assert data["fills"][0]["taker_id"] == tid_b
    assert data["fills"][0]["trader_id"] == tid_b
    assert data["fills"][0]["side"] == "short"
    assert data["fills"][0]["size"] == pytest.approx(0.0001)
    assert data["fills"][0]["notional_usd"] == pytest.approx(4.6478)
    assert data["fills"][0]["is_amm"] is False

    known = (SOL_PUBKEY_A, SOL_PUBKEY_B)
    assert_no_wallet_leaks(data, known_addresses=known)

    jsonl_path = tmp_path / "events.jsonl"
    assert append_jsonl(jsonl_path, data["fills"], known_addresses=known) == 1
    assert_no_wallet_leaks(jsonl_path, known_addresses=known)

    for channel, rows in data.items():
        paths = write_parquet(tmp_path, scanner.source, channel, rows, known_addresses=known)
        assert len(paths) == 1
        assert_no_wallet_leaks(paths[0], known_addresses=known)
        raw_bytes = paths[0].read_bytes()
        assert SOL_PUBKEY_A.encode() not in raw_bytes
        assert SOL_PUBKEY_B.encode() not in raw_bytes


def test_http_errors_malformed_numbers_and_logs_never_leak_wallet_addresses(caplog):
    def fail_responder(method, url, params, body):
        return FakeResponse({}, status_code=404, url=url)

    pseudo = Pseudonymizer(TEST_SALT)
    scanner = PhoenixTraderScanner(pseudo, client=ScannerClient(session=FakeSession(fail_responder)))

    with pytest.raises(ScannerError) as exc_info:
        scanner.user_positions(SOL_PUBKEY_A, recv_ts=RECV_MS)
    err_text = str(exc_info.value)
    assert SOL_PUBKEY_A not in err_text
    assert find_wallet_leaks(err_text, known_addresses=(SOL_PUBKEY_A,)) == []
    assert exc_info.value.__cause__ is None

    def poisoned_number_responder(method, url, params, body):
        return FakeResponse({"time": RECV_MS, "assetPositions": [{"position": {"coin": "BTC", "szi": EVM_MIXED}}]})

    hl = HyperliquidScanner(pseudo, client=ScannerClient(session=FakeSession(poisoned_number_responder)))
    with pytest.raises(ScannerError) as num_exc:
        hl.clearinghouse_state(EVM_MIXED, recv_ts=RECV_MS)
    assert EVM_MIXED not in str(num_exc.value)
    assert find_wallet_leaks(str(num_exc.value), known_addresses=(EVM_MIXED,)) == []

    install_redacting_filter((EVM_MIXED, SOL_PUBKEY_A))
    for logger_name in ("ichiro.scanners.phoenix_traders", "urllib3.connectionpool"):
        with caplog.at_level(logging.DEBUG, logger=logger_name):
            logging.getLogger(logger_name).warning("GET /v1/users/%s/positions for %s", SOL_PUBKEY_A, EVM_MIXED)
    assert EVM_MIXED not in caplog.text
    assert EVM_LOWER not in caplog.text
    assert SOL_PUBKEY_A not in caplog.text
    assert find_wallet_leaks(caplog.text, known_addresses=(EVM_MIXED, SOL_PUBKEY_A)) == []


def test_client_retries_timeout_and_connection_errors():
    attempts = {"n": 0}

    def flaky(method, url, params, body):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise requests.Timeout(f"timeout for {SOL_PUBKEY_A}")
        return FakeResponse({"ok": True})

    client = ScannerClient(session=FakeSession(flaky), tries=3, backoff=0.0)
    assert client.get_json("https://example.test", secrets=(SOL_PUBKEY_A,)) == {"ok": True}
    assert attempts["n"] == 3


def test_storage_refuses_obfuscated_wallets_and_allows_numeric_fill_ids(tmp_path):
    abi_word = "0x" + ("0" * 24) + EVM_LOWER[2:]
    zw_split = EVM_MIXED[:10] + "\u200b" + EVM_MIXED[10:]
    upper_x = "0X" + EVM_LOWER[2:]
    glued = f"prefix{EVM_MIXED}suffix"
    for bad in (EVM_MIXED, abi_word, zw_split, upper_x, glued, f"owner {SOL_PUBKEY_A}"):
        row = {"trader_id": "a1b2c3d4e5f60708", "note": bad, "event_ts": RECV_MS, "recv_ts": RECV_MS}
        with pytest.raises(ValueError, match="wallet address leak"):
            write_parquet(tmp_path, "hyperliquid", "positions", [row], known_addresses=(EVM_MIXED, SOL_PUBKEY_A))
    assert list(tmp_path.rglob("*.parquet")) == []

    numeric_id_row = {
        "venue": "hyperliquid",
        "trader_id": "a1b2c3d4e5f60708",
        "fill_id": "12345678912345678912345678912345",
        "event_ts": RECV_MS,
        "recv_ts": RECV_MS,
    }
    paths = write_parquet(tmp_path, "hyperliquid", "fills", [numeric_id_row])
    assert len(paths) == 1


def test_parquet_storage_is_append_only_and_date_partitioned(tmp_path):
    row_day1 = {"venue": "hyperliquid", "trader_id": "a1b2c3d4e5f60708", "symbol": "BTC", "event_ts": RECV_MS, "recv_ts": RECV_MS}
    row_day2 = {"venue": "hyperliquid", "trader_id": "a1b2c3d4e5f60708", "symbol": "ETH", "event_ts": RECV_MS + 86_400_000, "recv_ts": RECV_MS + 86_400_000}

    p1 = write_parquet(tmp_path, "hyperliquid", "positions", [row_day1])
    p2 = write_parquet(tmp_path, "hyperliquid", "positions", [row_day1, row_day2])
    assert len(p1) == 1
    assert len(p2) == 2
    all_parts = sorted((tmp_path / "data" / "raw" / "scanners" / "hyperliquid").rglob("*.parquet"))
    assert len(all_parts) == 3
    assert any("date=2025-12-11" in str(p) for p in all_parts)
    assert any("date=2025-12-12" in str(p) for p in all_parts)


def test_cli_runs_without_leaking_addresses_and_fails_on_total_outage(tmp_path, monkeypatch, capsys):
    traders_file = tmp_path / "traders.txt"
    traders_file.write_text(f"{EVM_MIXED}\n", encoding="utf-8")
    monkeypatch.setenv(SALT_ENV, TEST_SALT)

    def fake_collect(self, traders, *, start_ms=None, end_ms=None, recv_ts=None, continue_on_error=True):
        tid = self.pseudonymizer.trader_id(self.source, traders[0])
        self.last_errors = 0
        return {
            "positions": [{"venue": "hyperliquid", "trader_id": tid, "symbol": "BTC", "event_ts": RECV_MS, "recv_ts": RECV_MS}],
            "fills": [],
            "funding": [],
        }

    monkeypatch.setattr(HyperliquidScanner, "collect", fake_collect)
    scanners_cli.main(["--source", "hyperliquid", "--root", str(tmp_path), "--traders-file", str(traders_file)])
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "hyperliquid positions 1" in captured.out
    assert EVM_MIXED not in combined
    assert EVM_LOWER not in combined
    assert TEST_SALT not in combined
    assert find_wallet_leaks(combined, known_addresses=(EVM_MIXED,)) == []

    def all_fail(self, traders, *, start_ms=None, end_ms=None, recv_ts=None, continue_on_error=True):
        self.last_errors = len(traders)
        return {"positions": [], "fills": [], "funding": []}

    monkeypatch.setattr(HyperliquidScanner, "collect", all_fail)
    with pytest.raises(SystemExit) as exit_info:
        scanners_cli.main(["--source", "hyperliquid", "--root", str(tmp_path), "--traders-file", str(traders_file)])
    assert exit_info.value.code == 1


def test_redact_addresses_scrubs_both_evm_and_solana():
    raw = f"error fetching {EVM_MIXED} and {SOL_PUBKEY_A} for trader a1b2c3d4e5f60708"
    cleaned = redact_addresses(raw)
    assert EVM_MIXED not in cleaned
    assert SOL_PUBKEY_A not in cleaned
    assert "a1b2c3d4e5f60708" in cleaned
    assert find_wallet_leaks(cleaned) == []
