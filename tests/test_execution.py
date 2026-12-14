from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import multiprocessing
from pathlib import Path
from threading import Barrier
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
import numpy as np
import pandas as pd
import pytest

from ichiro import paper
from ichiro.authorization import Approval, LiveAuthorization, approval_message
from ichiro.execution import (
    DEFAULT_ASSETS,
    DEFAULT_QUOTE_ASSET,
    ExecutionAdapter,
    LiveExecutionRefused,
    OrderRequest,
    PaperLedger,
    SimulatorAdapter,
    WhaleAdapter,
    has_capital_authorization,
)
from ichiro.features import hourly, quarter_hourly
from ichiro.rules import SETUPS, Signal, signals
from ichiro.sim import Simulator
from tests.conftest import bars


class FakeWhaleMcpClient:
    def __init__(self, responses=None, wrap_mcp=False):
        self.calls = []
        self.responses = list(responses or [])
        self.wrap_mcp = wrap_mcp

    def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if self.responses:
            item = self.responses.pop(0)
            result = item(arguments) if callable(item) else item
        else:
            sell = arguments["sell"]
            buy = arguments["buy"]
            slippage = arguments["slippageBps"]
            quoted = int(arguments["sellAmount"]) * (10 ** buy["decimals"]) // (10 ** sell["decimals"])
            if buy["symbol"] == "SOL":
                quoted = quoted // 100
            elif sell["symbol"] == "SOL":
                quoted = quoted * 100
            filled = (quoted * (10_000 - slippage)) // 10_000
            result = {
                "kind": "swap",
                "status": "paper_fill",
                "fill": {
                    "chainKey": sell["chainKey"],
                    "sell": {"address": sell["address"], "symbol": sell["symbol"], "amount": arguments["sellAmount"]},
                    "buy": {
                        "address": buy["address"],
                        "symbol": buy["symbol"],
                        "amount": str(filled),
                        "quotedAmount": str(quoted),
                    },
                    "route": [f"{sell['symbol']}->{buy['symbol']}"],
                    "quoteSource": "jupiter",
                    "slippageBps": slippage,
                },
                "reason": "paper: simulated fill",
            }
        if self.wrap_mcp:
            return {"content": [{"type": "text", "text": json.dumps(result)}]}
        return result


class FakeWhaleHostedClient:
    def __init__(self, response):
        self.payloads = []
        self.response = response

    def swap(self, payload):
        self.payloads.append(payload)
        return self.response


def synthetic_data():
    start = 1_767_225_600_000
    n_1h = 120
    n_15m = n_1h * 4
    rng = np.random.default_rng(7)
    base_1h = 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.006, n_1h)))
    base_15m = 100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.003, n_15m)))
    data = {}
    for offset, market in enumerate(paper.MARKETS):
        h = bars(base_1h * (1 + 0.1 * offset), start_ms=start, step=3_600_000, spread=0.004)
        q = bars(base_15m * (1 + 0.1 * offset), start_ms=start, step=900_000, spread=0.004)
        f = pd.DataFrame({
            "time_ms": start + 3_600_000 * np.arange(n_1h),
            "rate": np.full(n_1h, 0.0001),
        })
        hf = hourly(h, f)
        qf = quarter_hourly(q, hf)
        data[market] = {"1h": hf, "15m": qf, "funding": f}
    return data


def test_adapters_satisfy_execution_interface(setup_scalp):
    f = bars([100.0, 101.0, 102.0], step=900_000)
    f["close_ms"] = f["time_ms"] + 900_000
    f["atr"] = 1.0
    sim_adapter = SimulatorAdapter(setup_scalp, {"SOL": f}, {"SOL": 0.0}, {"SOL": pd.DataFrame(columns=["time_ms", "rate"])})
    whale_adapter = WhaleAdapter(FakeWhaleMcpClient())
    assert isinstance(sim_adapter, ExecutionAdapter)
    assert isinstance(whale_adapter, ExecutionAdapter)


def test_paper_bot_results_unchanged_on_synthetic_series(tmp_path):
    data = synthetic_data()
    t = int(data["SOL"]["1h"]["close_ms"].iat[-1])
    start_ms = int(data["SOL"]["1h"]["time_ms"].iat[60])
    store = paper.Store(tmp_path)
    store.state = {
        "start_ms": start_ms,
        "costs": {m: 0.0005 for m in paper.MARKETS},
        "upbit_known": [],
        "trackb_events": [],
        "written": [],
    }
    rows, status = paper.track_a(store, data, t)
    for track, (name, h4) in paper.TRACK_A.items():
        setup = SETUPS[name]
        frames = {m: d[setup.timeframe] for m, d in data.items()}
        sigs = {m: signals(name, f, h4) for m, f in frames.items()}
        direct = Simulator(setup, frames, store.state["costs"], {m: d["funding"] for m, d in data.items()})
        trades = direct.run(sigs, start_ms, t, close_at_end=False)
        st = status[track]
        assert st["equity"] == pytest.approx(direct.equity)
        assert st["trades"] == len(trades)
        assert st["pending"] == (None if direct.pending is None else direct.pending[0])
        if direct.pos is None:
            assert st["open"] is None
        else:
            assert st["open"] == {
                "market": direct.pos.market,
                "side": direct.pos.side,
                "entry": direct.pos.entry,
                "stop": direct.pos.stop,
                "entry_ts": paper.iso(direct.pos.entry_ms),
                "leverage": round(direct.pos.leverage, 2),
            }
        review_rows = [r for r in rows if r["track"] == track and r["event"] == "review"]
        assert len(review_rows) == len(trades)
        for row, tr in zip(review_rows, trades):
            assert row["pnl"] == pytest.approx(tr["pnl"])
            assert row["r_multiple"] == pytest.approx(tr["r"])
            assert row["exit_reason"] == tr["exit_reason"]


def test_paper_bot_accepts_whale_adapter_factory(tmp_path):
    data = synthetic_data()
    t = int(data["SOL"]["1h"]["close_ms"].iat[-1])
    start_ms = int(data["SOL"]["1h"]["time_ms"].iat[60])
    store = paper.Store(tmp_path)
    store.state = {
        "start_ms": start_ms,
        "costs": {m: 0.0005 for m in paper.MARKETS},
        "upbit_known": [],
        "trackb_events": [],
        "written": [],
    }
    client = FakeWhaleMcpClient()
    rows, status = paper.track_a(store, data, t, adapter_factory=lambda *_: WhaleAdapter(client))
    assert set(status) == set(paper.TRACK_A)
    assert len(rows) > 0
    for tool_name, payload in client.calls:
        assert tool_name == "swap"
        assert payload["mode"] == "paper"
        assert "notionalUsd" not in payload


def test_simulator_adapter_place_order_and_positions(setup_scalp):
    f = bars([100.0, 100.0, 101.0], step=900_000)
    f["close_ms"] = f["time_ms"] + 900_000
    f["atr"] = 1.0
    adapter = SimulatorAdapter(setup_scalp, {"SOL": f}, {"SOL": 0.0}, {"SOL": pd.DataFrame(columns=["time_ms", "rate"])})
    assert adapter.positions() == []
    sig = Signal(0, 1, 99.0, mid=105.0)
    order = OrderRequest("SOL", 1, sig, notional_usd=500.0, price=100.0, ts_ms=int(f["close_ms"].iat[0]), setup="S1")
    fill = adapter.place_order(order)
    assert fill.status == "pending"
    assert fill.mode == "paper"
    second = adapter.place_order(order)
    assert second.status == "skipped"
    assert second.reason == "position_open"
    adapter.on_bar(int(f["time_ms"].iat[1]), "SOL", 1)
    open_positions = adapter.positions()
    assert len(open_positions) == 1
    assert open_positions[0].market == "SOL"
    assert open_positions[0].entry == pytest.approx(100.0)


def test_whale_adapter_sends_paper_mode_and_unwraps_mcp_envelope():
    client = FakeWhaleMcpClient(wrap_mcp=True)
    adapter = WhaleAdapter(client)
    sig = Signal(10, 1, 95.0)
    order = OrderRequest(
        market="SOL",
        side=1,
        signal=sig,
        notional_usd=500.0,
        price=100.0,
        ts_ms=1_767_225_600_000,
        setup="S3",
        track="A-S3-H4",
        slippage_bps=50,
    )
    fill = adapter.place_order(order)
    assert len(client.calls) == 1
    tool_name, payload = client.calls[0]
    assert tool_name == "swap"
    assert payload["mode"] == "paper"
    assert "notionalUsd" not in payload
    assert payload["sell"] == DEFAULT_QUOTE_ASSET.to_whale()
    assert payload["buy"] == DEFAULT_ASSETS["SOL"].to_whale()
    assert payload["sellAmount"] == "500000000"
    assert payload["slippageBps"] == 50
    assert payload["idempotencyKey"] == "A-S3-H4:SOL:1767225600000:1"
    assert fill.status == "paper_fill"
    assert fill.mode == "paper"
    assert fill.quote_source == "jupiter"
    assert fill.route == ["USDC->SOL"]
    assert fill.qty == pytest.approx(4.975)
    assert fill.price == pytest.approx(500.0 / 4.975)
    positions = adapter.positions()
    assert len(positions) == 1
    assert positions[0].market == "SOL"
    assert positions[0].side == 1
    assert positions[0].qty == pytest.approx(4.975)
    assert adapter.ledger.balances["USDC"] == pytest.approx(9_500.0)
    assert adapter.ledger.balances["SOL"] == pytest.approx(4.975)
    replay = adapter.place_order(order)
    assert replay == fill
    assert len(client.calls) == 1
    assert adapter.ledger.balances["USDC"] == pytest.approx(9_500.0)


def test_whale_adapter_tracks_paper_ledger_pnl_locally():
    entry_resp = {
        "kind": "swap",
        "status": "paper_fill",
        "fill": {
            "chainKey": "solana",
            "sell": {"address": DEFAULT_QUOTE_ASSET.address, "symbol": "USDC", "amount": "1000000000"},
            "buy": {
                "address": DEFAULT_ASSETS["SOL"].address,
                "symbol": "SOL",
                "amount": "10000000000",
                "quotedAmount": "10050000000",
            },
            "route": ["USDC->SOL"],
            "quoteSource": "jupiter",
            "slippageBps": 50,
        },
        "reason": "paper fill",
    }
    exit_resp = {
        "kind": "swap",
        "status": "paper_fill",
        "fill": {
            "chainKey": "solana",
            "sell": {"address": DEFAULT_ASSETS["SOL"].address, "symbol": "SOL", "amount": "10000000000"},
            "buy": {
                "address": DEFAULT_QUOTE_ASSET.address,
                "symbol": "USDC",
                "amount": "1100000000",
                "quotedAmount": "1105500000",
            },
            "route": ["SOL->USDC"],
            "quoteSource": "jupiter",
            "slippageBps": 50,
        },
        "reason": "paper fill",
    }
    client = FakeWhaleMcpClient([entry_resp, exit_resp])
    ledger = PaperLedger(initial_equity=10_000.0)
    adapter = WhaleAdapter(client, ledger=ledger)
    adapter.place_order(OrderRequest("SOL", 1, Signal(1, 1, 95.0), 1000.0, 100.0, 1_000, setup="S3"))
    assert ledger.unrealized_pnl({"SOL": 110.0}) == pytest.approx(100.0)
    assert ledger.total_equity({"SOL": 110.0}) == pytest.approx(10_100.0)
    adapter.place_order(OrderRequest("SOL", -1, Signal(2, -1, 115.0), 1100.0, 110.0, 2_000, setup="S3"))
    assert adapter.positions() == []
    assert ledger.realized_pnl == pytest.approx(100.0)
    assert ledger.equity == pytest.approx(10_100.0)
    assert ledger.balances["USDC"] == pytest.approx(10_100.0)
    assert ledger.balances["SOL"] == pytest.approx(0.0)
    assert len(ledger.trades) == 1
    assert ledger.trades[0]["pnl"] == pytest.approx(100.0)


def test_whale_adapter_skipped_and_zero_output_leave_ledger_unchanged():
    client = FakeWhaleHostedClient({"kind": "swap", "status": "skipped", "quote": None, "reason": "chain solana is disabled"})
    adapter = WhaleAdapter(client)
    fill = adapter.place_order(OrderRequest("SOL", 1, Signal(1, 1, 95.0), 500.0, 100.0, 1_000, setup="S1"))
    assert fill.status == "skipped"
    assert fill.reason == "chain solana is disabled"
    assert adapter.positions() == []
    assert adapter.ledger.fills == []
    assert adapter.ledger.balances["USDC"] == pytest.approx(10_000.0)
    assert client.payloads[0]["mode"] == "paper"
    dust_client = FakeWhaleMcpClient([{
        "kind": "swap",
        "status": "paper_fill",
        "fill": {
            "chainKey": "solana",
            "sell": {"address": DEFAULT_QUOTE_ASSET.address, "symbol": "USDC", "amount": "1"},
            "buy": {"address": DEFAULT_ASSETS["SOL"].address, "symbol": "SOL", "amount": "0", "quotedAmount": "1"},
            "route": ["USDC->SOL"],
            "quoteSource": "jupiter",
            "slippageBps": 50,
        },
        "reason": "paper fill",
    }])
    dust_adapter = WhaleAdapter(dust_client)
    dust_fill = dust_adapter.place_order(OrderRequest("SOL", 1, Signal(1, 1, 95.0), 500.0, 100.0, 1_000, setup="S1"))
    assert dust_fill.status == "skipped"
    assert dust_adapter.positions() == []
    assert dust_adapter.ledger.fills == []


def test_whale_adapter_refuses_live_without_authorization_file(tmp_path, monkeypatch):
    client = FakeWhaleMcpClient()
    order = OrderRequest("SOL", 1, Signal(1, 1, 95.0), 500.0, 100.0, 1_000, setup="S3")
    adapter = WhaleAdapter(client, mode="live", decisions_dir=tmp_path)
    with pytest.raises(LiveExecutionRefused):
        adapter.place_order(order)
    paper_adapter = WhaleAdapter(client, mode="paper", decisions_dir=tmp_path)
    with pytest.raises(LiveExecutionRefused):
        paper_adapter.place_order(order, mode="live")
    fake_cwd = tmp_path / "other_cwd"
    (fake_cwd / "decisions").mkdir(parents=True)
    (fake_cwd / "decisions" / "0003-capital-authorization.md").write_text("spoofed\n")
    monkeypatch.chdir(fake_cwd)
    default_adapter = WhaleAdapter(client, mode="live")
    with pytest.raises(LiveExecutionRefused):
        default_adapter.place_order(order)
    assert client.calls == []
    assert not has_capital_authorization()


@pytest.fixture
def live_case(tmp_path):
    signer = Ed25519PrivateKey.generate()
    auth = LiveAuthorization("reviewed-run", signer.public_key(), tmp_path / "used.sqlite")
    order = OrderRequest("SOL", 1, Signal(1, 1, 95.0), 500.0, 100.0, 1_000, setup="S3")
    payload = {
        "mode": "live",
        "idempotencyKey": "S3:SOL:1000:1",
        "sell": DEFAULT_QUOTE_ASSET.to_whale(),
        "buy": DEFAULT_ASSETS["SOL"].to_whale(),
        "sellAmount": "500000000",
        "slippageBps": 50,
        "notionalUsd": 500.0,
    }

    def approve(test_id="first", expires_at=None, strategy="ichiro"):
        expiry = int(time.time()) + 300 if expires_at is None else expires_at
        message = approval_message(auth.run_id, test_id, expiry, payload)
        if strategy != "ichiro":
            message = message.replace(b'"ichiro"', json.dumps(strategy).encode())
        return Approval(test_id, expiry, signer.sign(message))

    return auth, order, approve


def test_live_rejects_unreviewed_requests_before_consumption(live_case):
    auth, order, approve = live_case
    client = FakeWhaleMcpClient([{"kind": "swap", "status": "signed"}])
    approval = approve()
    for config, token, request in [
        (None, approval, order),
        (replace(auth, database=auth.database.parent), approval, order),
        (auth, None, order),
        (replace(auth, run_id="other"), approval, order),
        (replace(auth, owner=Ed25519PrivateKey.generate().public_key()), approval, order),
        (auth, approve(strategy="fomo"), order),
        (auth, approve(expires_at=int(time.time()) - 1), order),
        (auth, replace(approval, expires_at=approval.expires_at + 1), order),
        (auth, replace(approval, test_id="other"), order),
        (auth, approval, replace(order, slippage_bps=10)),
        (auth, approval, replace(order, market="BTC")),
        (auth, approval, replace(order, notional_usd=100.0)),
        (auth, approval, replace(order, idempotency_key="other")),
    ]:
        adapter = WhaleAdapter(client, authorization=config, approval=token)
        with pytest.raises(LiveExecutionRefused):
            adapter.place_order(request, mode="live")
    assert client.calls == []
    adapter = WhaleAdapter(client, authorization=auth, approval=approval)
    assert adapter.place_order(order, mode="live").status == "signed"
    with pytest.raises(LiveExecutionRefused):
        adapter.place_order(replace(order, market="BTC"), mode="live")
    assert len(client.calls) == 1


def test_live_concurrent_retries(live_case):
    auth, order, approve = live_case
    approval = approve()
    client = FakeWhaleMcpClient([{"kind": "swap", "status": "signed"}])
    barrier = Barrier(8)

    def attempt(_):
        adapter = WhaleAdapter(client, mode="live", authorization=replace(auth), approval=approval)
        barrier.wait(timeout=10)
        try:
            return adapter.place_order(order).status
        except LiveExecutionRefused:
            return "denied"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert results.count("signed") == 1
    assert results.count("denied") == 7
    assert len(client.calls) == 1


def _execute_in_process(run_id, owner_bytes, database, approval, order):
    auth = LiveAuthorization(run_id, Ed25519PublicKey.from_public_bytes(owner_bytes), database)
    client = FakeWhaleMcpClient([{"kind": "swap", "status": "signed"}])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approval)
    assert adapter.place_order(order).status == "signed"


def test_live_restart_denies_consumed_approval(live_case):
    auth, order, approve = live_case
    approval = approve()
    process = multiprocessing.get_context("spawn").Process(
        target=_execute_in_process,
        args=(auth.run_id, auth.owner.public_bytes_raw(), auth.database, approval, order),
    )
    process.start()
    process.join(timeout=30)
    assert process.exitcode == 0
    client = FakeWhaleMcpClient()
    with pytest.raises(LiveExecutionRefused):
        WhaleAdapter(client, mode="live", authorization=auth, approval=approval).place_order(order)
    assert client.calls == []


def test_live_timeout_spends_test_id_even_if_signed_again(live_case):
    auth, order, approve = live_case

    def timeout(payload):
        raise TimeoutError

    client = FakeWhaleMcpClient([timeout, {"kind": "swap", "status": "signed"}])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approve())
    with pytest.raises(TimeoutError):
        adapter.place_order(order)
    retry = approve(expires_at=int(time.time()) + 600)
    with pytest.raises(LiveExecutionRefused):
        WhaleAdapter(client, mode="live", authorization=auth, approval=retry).place_order(order)
    assert len(client.calls) == 1
    fresh = WhaleAdapter(client, mode="live", authorization=auth, approval=approve("second"))
    assert fresh.place_order(order).status == "signed"
    assert len(client.calls) == 2


def test_whale_adapter_checks_exact_authorization_filename_and_live_response(tmp_path, live_case):
    (tmp_path / "0001-repo-and-safety-posture.md").write_text("not a capital auth\n")
    (tmp_path / "0003-capital-authorization.md").mkdir()
    assert not has_capital_authorization(tmp_path)
    auth_dir = tmp_path / "authorized"
    auth_dir.mkdir()
    (auth_dir / "0003-capital-authorization.md").write_text("authorized\n")
    assert has_capital_authorization(auth_dir)
    client = FakeWhaleMcpClient([{"kind": "swap", "status": "signed", "reason": "broadcast off"}])
    adapter = WhaleAdapter(client, mode="live", decisions_dir=auth_dir)
    auth, order, approve = live_case
    with pytest.raises(LiveExecutionRefused):
        adapter.place_order(order)
    assert client.calls == []
    adapter = WhaleAdapter(client, mode="live", decisions_dir=auth_dir, authorization=auth, approval=approve())
    fill = adapter.place_order(order)
    assert fill.status == "signed"
    assert fill.mode == "live"
    assert client.calls[0][1]["mode"] == "live"
    assert client.calls[0][1]["notionalUsd"] == pytest.approx(500.0)
    assert adapter.place_order(order) == fill
    assert len(client.calls) == 1


def test_whale_adapter_rejects_invalid_mode_and_bad_responses():
    client = FakeWhaleMcpClient([
        {"kind": "swap", "status": "paper_fill", "fill": {"sell": {"amount": "0"}, "buy": {"amount": "1", "quotedAmount": "1"}}},
        {"isError": True, "content": [{"type": "text", "text": "no quote provider"}]},
    ])
    with pytest.raises(ValueError):
        WhaleAdapter(client, mode="dry_run")
    adapter = WhaleAdapter(client)
    order = OrderRequest("SOL", 1, Signal(1, 1, 95.0), 500.0, 100.0, 1_000, setup="S3")
    with pytest.raises(ValueError):
        adapter.place_order(order, mode="dry_run")
    assert client.calls == []
    with pytest.raises(ValueError):
        adapter.place_order(order)
    with pytest.raises(RuntimeError, match="no quote provider"):
        adapter.place_order(order)


@pytest.mark.parametrize("market,side,reason", [
    ("UNKNOWN", 1, "unsupported_market"),
    ("USDC", 1, "unsupported_market"),
    ("SOL", -1, "insufficient_spot_inventory"),
])
def test_ineligible_paper_order_never_calls_whale(market, side, reason):
    client = FakeWhaleMcpClient()
    adapter = WhaleAdapter(client)
    fill = adapter.place_order(OrderRequest(market, side, Signal(1, side, 95), 100, 100, 1))
    assert (fill.status, fill.reason) == ("skipped", reason)
    assert not client.calls
    assert not adapter.ledger.fills


def test_mismatched_paper_asset_never_reaches_whale():
    client = FakeWhaleMcpClient()
    adapter = WhaleAdapter(client, assets={"SOL": DEFAULT_ASSETS["ETH"]})
    fill = adapter.place_order(OrderRequest("SOL", 1, Signal(1, 1, 95), 100, 100, 1))
    assert fill.reason == "unsupported_market"
    assert not client.calls


@pytest.mark.parametrize("elapsed", [3 * 3_600_000, 60_000])
def test_forward_once_recovers_fill_before_cycle_save(tmp_path, monkeypatch, elapsed):
    from contextlib import nullcontext
    import sys

    data = synthetic_data()
    data["UNKNOWN"] = data.pop("ETH")
    t = int(data["SOL"]["1h"]["close_ms"].iat[-1])
    store = paper.Store(tmp_path)
    store.state.update(start_ms=t - elapsed, costs={m: 0.0005 for m in data},
                       upbit_known=[], trackb_events=[])
    store.save()
    client = FakeWhaleMcpClient(wrap_mcp=True)
    monkeypatch.setattr(sys, "argv", ["paper", "once", "--root", str(tmp_path)])
    monkeypatch.setattr(paper, "WhaleClient", lambda: nullcontext(client))
    monkeypatch.setattr(paper, "now_ms", lambda: t)
    monkeypatch.setattr(paper, "market_frames", lambda *_: data)
    monkeypatch.setattr(paper, "TRACK_A", {"A-S3-H4": ("S3", True)})
    monkeypatch.setattr(paper.phoenix, "markets", lambda: ["SOL"])
    monkeypatch.setattr(paper.phoenix, "book", lambda _: {"bid_depth_1pct_usd": 1e9})
    def interrupt_cycle(*args, **kwargs):
        raise RuntimeError("interrupted before save")

    monkeypatch.setattr(paper.requests, "get", interrupt_cycle)

    def signals(name, frame, h4):
        side = -1 if frame is data["BTC"]["1h"] else 1
        return [Signal(i, side, float(frame.close.iat[i]) * (1 - side * 0.05))
                for i in (len(frame) - 2, len(frame) - 1)]

    monkeypatch.setattr(paper, "signals", signals)
    with pytest.raises(RuntimeError, match="interrupted before save"):
        paper.main()
    assert len(client.calls) == 1
    assert client.calls[0][1]["idempotencyKey"] == f"A-S3-H4:SOL:{t}:1"
    assert client.calls[0][1]["mode"] == "paper"

    class Listings:
        def json(self):
            return [{"market": "KRW-SOL"}]

    monkeypatch.setattr(paper.requests, "get", lambda *a, **kw: Listings())
    paper.main()
    paper.main()
    rows = [row for _, row in paper.journal.read(paper.journal.files(tmp_path))]
    assert len(client.calls) == 1
    assert len([r for r in rows if r["action"] == "enter"]) == 1
    assert {(r["market"], r["reason"]) for r in rows if r["action"] == "skip"} == {
        ("BTC", "short_requires_derivatives"), ("UNKNOWN", "unsupported_market"),
        ("SOL", "short_requires_derivatives"),
    }
    restarted = paper.Store(tmp_path)
    assert restarted.state["last_cycle"]["new_rows"] == 0
    ledger = paper.ForwardPaper(restarted, client).adapters["A-S3-H4"].ledger
    assert len(ledger.fills) == 1
    assert ledger.balances["SOL"] == ledger.positions["SOL"].qty == ledger.fills[0].qty
    assert ledger.balances["USDC"] == ledger.initial_equity - ledger.fills[0].notional_usd


@pytest.mark.parametrize("side", [1, -1])
def test_historical_replay_accepts_both_directions(tmp_path, monkeypatch, side):
    data = {"SOL": synthetic_data()["SOL"]}
    frame = data["SOL"]["1h"]
    store = paper.Store(tmp_path)
    store.state.update(start_ms=int(frame.time_ms.iat[60]), costs={"SOL": 0.0005})
    monkeypatch.setattr(paper, "TRACK_A", {"A-S3-H4": ("S3", True)})
    monkeypatch.setattr(paper, "WhaleClient", lambda: pytest.fail("replay started whale"))
    stop = float(frame.close.iat[65]) * (1 - side * 0.05)
    monkeypatch.setattr(paper, "signals", lambda *_: [Signal(65, side, stop)])
    rows, _ = paper.track_a(store, data, int(frame.close_ms.iat[-1]))
    assert [r["direction"] for r in rows if r.get("action") == "enter"] == ["long" if side == 1 else "short"]


def spot_response(state, tx="signature"):
    outcome = {"chainKey": "solana", "tx": tx, "state": state}
    if state == "confirmed":
        outcome["delta"] = {
            "nativeChange": {"symbol": "SOL", "address": None, "decimals": 9, "delta": "2000000000"},
            "tokenChanges": [{"address": DEFAULT_QUOTE_ASSET.address, "decimals": 6, "delta": "-240000000"}],
        }
    return {"kind": "swap", "status": "sent", "outcome": outcome}


@pytest.mark.parametrize("response", [
    spot_response("held"), spot_response("reverted"),
    {"kind": "swap", "status": "sent"},
    {"kind": "swap", "report": {"decision": "sent"}},
])
def test_nonfills_are_never_booked_or_polled(live_case, response):
    auth, order, approve = live_case
    client = FakeWhaleMcpClient([response])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approve())
    result = adapter.place_order(order)
    assert result.qty == result.notional_usd == result.price == 0
    assert adapter.reconcile_pending() == []
    assert adapter.ledger.fills == []
    assert len(client.calls) == 1


@pytest.mark.parametrize("state", ["submitted", "delayed", "confirmed"])
def test_reconcile_after_restart_only_reads_and_posts_once(live_case, state):
    auth, order, approve = live_case
    response = spot_response(state)
    if state == "confirmed":
        response["outcome"]["delta"]["tokenChanges"][0]["address"] = "unrelated"
    if state == "delayed":
        response = {"isError": True, "content": [{"type": "text", "text": json.dumps(response)}]}
    first = WhaleAdapter(FakeWhaleMcpClient([response]), mode="live", authorization=auth, approval=approve())
    assert first.place_order(order).qty == 0
    assert first.ledger.fills == []

    client = FakeWhaleMcpClient([spot_response("delayed"), spot_response("confirmed")], wrap_mcp=True)
    restarted = WhaleAdapter(client, mode="live", authorization=auth, approval=approve("another"))
    with pytest.raises(LiveExecutionRefused):
        restarted.place_order(order)
    assert restarted.reconcile_pending() == []
    assert restarted.ledger.fills == []
    fill, = restarted.reconcile_pending()
    assert (fill.status, fill.qty, fill.notional_usd, fill.price) == ("confirmed", 2, 240, 120)
    assert restarted.reconcile_pending() == []
    assert restarted.ledger.fills == [fill]
    restored = WhaleAdapter(client, authorization=auth)
    assert restored.reconcile_pending() == []
    assert restored.ledger.fills == [fill]
    assert restored.ledger.balances["SOL"] == 2
    assert client.calls == [("verify_tx", {"chainKey": "solana", "tx": "signature"})] * 2


def test_confirmed_swap_uses_actual_changes(live_case):
    auth, order, approve = live_case
    client = FakeWhaleMcpClient([spot_response("confirmed")])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approve())
    fill = adapter.place_order(order)
    assert fill.price == 120
    assert adapter.place_order(order) == fill
    assert adapter.ledger.fills == [fill]
    assert len(client.calls) == 1


def test_verification_must_match_original_transaction_and_sender(live_case):
    auth, order, approve = live_case
    response = spot_response("submitted")
    response["txs"] = [{"chainKey": "solana", "txHash": "signature", "from": "sender"}]
    client = FakeWhaleMcpClient([
        response,
        spot_response("confirmed", "other"),
        dict(spot_response("confirmed"), wallet="other"),
        spot_response("reverted"),
    ])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approve())
    assert adapter.place_order(order).status == "submitted"
    for _ in range(2):
        with pytest.raises(ValueError, match="mismatched whale verification"):
            adapter.reconcile_pending()
    assert adapter.reconcile_pending() == []
    assert adapter.place_order(order).status == "reverted"
    assert adapter.reconcile_pending() == []
    assert adapter.ledger.fills == []
    assert client.calls[1:] == [
        ("verify_tx", {"chainKey": "solana", "tx": "signature", "address": "sender"})
    ] * 3


def test_restart_recovers_confirmation_before_ledger_update(live_case, monkeypatch):
    auth, order, approve = live_case
    client = FakeWhaleMcpClient([spot_response("confirmed")])
    adapter = WhaleAdapter(client, mode="live", authorization=auth, approval=approve())

    def interrupt(*args):
        raise InterruptedError

    monkeypatch.setattr(adapter.ledger, "record_fill", interrupt)
    with pytest.raises(InterruptedError):
        adapter.place_order(order)
    restarted = WhaleAdapter(client, authorization=auth)
    restarted.reconcile_pending()
    restarted.reconcile_pending()
    assert len(restarted.ledger.fills) == 1
    assert restarted.ledger.fills[0].price == 120
    assert len(client.calls) == 1
