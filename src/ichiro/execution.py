from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import re
from typing import Protocol, runtime_checkable

from ichiro import spot
from ichiro.deltas import SOL_MINT, confirmed_amounts
from ichiro.authorization import Approval, LiveAuthorization, LiveExecutionRefused
from ichiro.rules import Signal
from ichiro.sim import Simulator

CAPITAL_AUTH_RE = re.compile(r"^\d{4}-capital-authorization\.md$")
DEFAULT_DECISIONS_DIR = Path(__file__).resolve().parents[2] / "decisions"


@dataclass(frozen=True)
class Asset:
    chain_key: str
    chain: dict
    address: str
    symbol: str
    decimals: int

    def to_whale(self):
        return {
            "chain": dict(self.chain),
            "chainKey": self.chain_key,
            "address": self.address,
            "symbol": self.symbol,
            "decimals": self.decimals,
        }


SOLANA_CHAIN = {"kind": "solana"}
DEFAULT_QUOTE_ASSET = Asset(
    "solana",
    SOLANA_CHAIN,
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "USDC",
    6,
)
DEFAULT_ASSETS = {
    "USDC": DEFAULT_QUOTE_ASSET,
    "SOL": Asset(
        "solana",
        SOLANA_CHAIN,
        SOL_MINT,
        "SOL",
        9,
    ),
    "BTC": Asset(
        "solana",
        SOLANA_CHAIN,
        "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",
        "WBTC",
        8,
    ),
    "ETH": Asset(
        "solana",
        SOLANA_CHAIN,
        "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",
        "WETH",
        8,
    ),
}


@dataclass(frozen=True)
class OrderRequest:
    market: str
    side: int
    signal: Signal
    notional_usd: float
    price: float
    ts_ms: int
    setup: str = ""
    track: str = ""
    idempotency_key: str = ""
    slippage_bps: int = 50


@dataclass(frozen=True)
class Fill:
    market: str
    side: int
    price: float
    qty: float
    notional_usd: float
    ts_ms: int
    mode: str
    status: str
    idempotency_key: str = ""
    reason: str | None = None
    route: list[str] = field(default_factory=list)
    quote_source: str | None = None
    slippage_bps: int | None = None
    sell_amount: str | None = None
    buy_amount: str | None = None
    quoted_amount: str | None = None


@dataclass
class OpenPosition:
    market: str
    side: int
    entry: float
    stop: float
    qty: float
    notional: float
    entry_ms: int
    leverage: float = 1.0


@runtime_checkable
class ExecutionAdapter(Protocol):
    def place_order(self, order: OrderRequest) -> Fill:
        ...

    def positions(self) -> list[OpenPosition]:
        ...


def has_capital_authorization(decisions_dir=DEFAULT_DECISIONS_DIR):
    root = Path(decisions_dir)
    if not root.is_dir():
        return False
    return any(p.is_file() and CAPITAL_AUTH_RE.match(p.name) for p in root.iterdir())


class PaperLedger:
    def __init__(self, initial_equity=10_000.0, quote_symbol="USDC"):
        self.initial_equity = float(initial_equity)
        self.quote_symbol = quote_symbol
        self.balances = {quote_symbol: float(initial_equity)}
        self.positions: dict[str, OpenPosition] = {}
        self.realized_pnl = 0.0
        self.fills: list[Fill] = []
        self.fills_by_key: dict[str, Fill] = {}
        self.trades: list[dict] = []

    @property
    def equity(self):
        return self.initial_equity + self.realized_pnl

    def fill_for(self, key):
        return self.fills_by_key.get(key)

    def unrealized_pnl(self, marks):
        return sum(
            p.qty * (marks[m] - p.entry) * p.side
            for m, p in self.positions.items()
            if m in marks
        )

    def total_equity(self, marks):
        return self.equity + self.unrealized_pnl(marks)

    def record_fill(self, fill, stop, base_symbol):
        if fill.idempotency_key and self.fill_for(fill.idempotency_key):
            return
        self.balances[self.quote_symbol] -= fill.side * fill.notional_usd
        self.balances[base_symbol] = self.balances.get(base_symbol, 0.0) + fill.side * fill.qty
        self.fills.append(fill)
        if fill.idempotency_key:
            self.fills_by_key[fill.idempotency_key] = fill
        existing = self.positions.get(fill.market)
        if existing is None:
            lev = fill.notional_usd / self.equity if self.equity > 0 else 0.0
            self.positions[fill.market] = OpenPosition(
                market=fill.market,
                side=fill.side,
                entry=fill.price,
                stop=stop,
                qty=fill.qty,
                notional=fill.notional_usd,
                entry_ms=fill.ts_ms,
                leverage=lev,
            )
            return
        if existing.side == fill.side:
            new_qty = existing.qty + fill.qty
            existing.entry = (existing.entry * existing.qty + fill.price * fill.qty) / new_qty
            existing.qty = new_qty
            existing.notional += fill.notional_usd
            existing.stop = stop
            existing.leverage = existing.notional / self.equity if self.equity > 0 else 0.0
            return
        closed_qty = min(existing.qty, fill.qty)
        pnl = closed_qty * (fill.price - existing.entry) * existing.side
        self.realized_pnl += pnl
        self.trades.append({
            "market": existing.market,
            "side": existing.side,
            "entry": existing.entry,
            "exit": fill.price,
            "qty": closed_qty,
            "entry_ms": existing.entry_ms,
            "exit_ms": fill.ts_ms,
            "pnl": pnl,
        })
        rem_existing = existing.qty - closed_qty
        rem_fill = fill.qty - closed_qty
        if rem_existing > 1e-12:
            existing.qty = rem_existing
            existing.notional = rem_existing * existing.entry
            existing.leverage = existing.notional / self.equity if self.equity > 0 else 0.0
        elif rem_fill > 1e-12:
            notional = rem_fill * fill.price
            lev = notional / self.equity if self.equity > 0 else 0.0
            self.positions[fill.market] = OpenPosition(
                market=fill.market,
                side=fill.side,
                entry=fill.price,
                stop=stop,
                qty=rem_fill,
                notional=notional,
                entry_ms=fill.ts_ms,
                leverage=lev,
            )
        else:
            del self.positions[fill.market]


class SimulatorAdapter:
    def __init__(self, setup, frames, costs, funding, limits=None, equity=10_000.0):
        self.sim = Simulator(setup, frames, costs, funding, limits=limits, equity=equity)

    @property
    def equity(self):
        return self.sim.equity

    @property
    def decisions(self):
        return self.sim.decisions

    @property
    def trades(self):
        return self.sim.trades

    @property
    def pending(self):
        return self.sim.pending

    @property
    def pause_until(self):
        return self.sim.pause_until

    @property
    def block_until(self):
        return self.sim.block_until

    def on_bar(self, t, market, index):
        f = self.sim.frames[market]
        row = f.iloc[index]
        self.sim.roll_periods(t)
        if self.sim.pending and self.sim.pending[0] == market:
            _, psig, sig_ms = self.sim.pending
            self.sim.pending = None
            why = self.sim.open(market, psig, row, sig_ms)
            if why:
                self.sim.decisions.append({"ms": t, "market": market, "action": "skip", "reason": why})
        if self.sim.pos is not None and self.sim.pos.market == market:
            self.sim.manage(market, row, f, index)

    def place_order(self, order: OrderRequest) -> Fill:
        f = self.sim.frames.get(order.market)
        why = self.sim.can_enter(order.market, order.ts_ms)
        has_next = f is not None and order.signal.i + 1 < len(f)
        if why is None and has_next:
            self.sim.pending = (order.market, order.signal, order.ts_ms)
            self.sim.decisions.append({
                "ms": order.ts_ms,
                "market": order.market,
                "action": "enter",
                "side": order.signal.side,
                "stop": order.signal.stop,
            })
            qty = order.notional_usd / order.price if order.price > 0 else 0.0
            return Fill(
                market=order.market,
                side=order.side,
                price=order.price,
                qty=qty,
                notional_usd=order.notional_usd,
                ts_ms=order.ts_ms,
                mode="paper",
                status="pending",
                idempotency_key=order.idempotency_key,
            )
        reason = why or "end_of_data"
        self.sim.decisions.append({
            "ms": order.ts_ms,
            "market": order.market,
            "action": "no_trade",
            "reason": reason,
        })
        return Fill(
            market=order.market,
            side=order.side,
            price=order.price,
            qty=0.0,
            notional_usd=0.0,
            ts_ms=order.ts_ms,
            mode="paper",
            status="skipped",
            idempotency_key=order.idempotency_key,
            reason=reason,
        )

    def positions(self) -> list[OpenPosition]:
        p = self.sim.pos
        if p is None:
            return []
        return [
            OpenPosition(
                market=p.market,
                side=p.side,
                entry=p.entry,
                stop=p.stop,
                qty=p.qty,
                notional=p.notional,
                entry_ms=p.entry_ms,
                leverage=p.leverage,
            )
        ]


def _unwrap_whale_response(response, *, live=False):
    is_error = response.get("isError") if isinstance(response, dict) else getattr(response, "isError", False)
    content = response.get("content") if isinstance(response, dict) else getattr(response, "content", None)
    if isinstance(content, list):
        texts = []
        for item in content:
            item_type = item.get("type") if isinstance(item, dict) else getattr(item, "type", None)
            item_text = item.get("text") if isinstance(item, dict) else getattr(item, "text", None)
            if item_type == "text" and isinstance(item_text, str):
                texts.append(item_text)
        if is_error and live and texts:
            try:
                error = json.loads(texts[0])
            except json.JSONDecodeError:
                error = None
            outcome = error.get("outcome") if isinstance(error, dict) else None
            if isinstance(outcome, dict) and outcome.get("state") == "delayed":
                return {"kind": "swap", "outcome": outcome}
        if is_error:
            raise RuntimeError(f"whale tool error: {' '.join(texts) or 'unknown error'}")
        if texts:
            try:
                return json.loads(texts[0])
            except json.JSONDecodeError as exc:
                raise ValueError(f"whale returned non-JSON text: {texts[0]!r}") from exc
    if is_error:
        raise RuntimeError(f"whale tool error: {response!r}")
    return response


def _invoke_whale(client, payload):
    if hasattr(client, "call_tool"):
        raw = client.call_tool("swap", payload)
    elif hasattr(client, "swap"):
        raw = client.swap(payload)
    elif callable(client):
        raw = client("swap", payload)
    else:
        raise TypeError("whale client must provide call_tool, swap, or be callable")
    return _unwrap_whale_response(raw, live=payload["mode"] == "live")


def _parse_nonneg_int(raw, label):
    if not isinstance(raw, str) or not raw.isdigit():
        raise ValueError(f"invalid {label}: {raw!r}")
    return int(raw)


class WhaleAdapter:
    def __init__(
        self,
        client,
        mode="paper",
        decisions_dir=DEFAULT_DECISIONS_DIR,
        assets=None,
        quote_asset=DEFAULT_QUOTE_ASSET,
        ledger=None,
        *,
        authorization: LiveAuthorization | None = None,
        approval: Approval | None = None,
    ):
        if mode not in ("paper", "live"):
            raise ValueError(f"unsupported execution mode: {mode!r}")
        self.client = client
        self.mode = mode
        self.authorization = authorization
        self.approval = approval
        self._live_request = None
        self._live_result = None
        self.assets = dict(DEFAULT_ASSETS if assets is None else assets)
        self.quote_asset = quote_asset
        self.ledger = PaperLedger(quote_symbol=quote_asset.symbol) if ledger is None else ledger

    @property
    def equity(self):
        return self.ledger.equity

    def paper_skip_reason(self, market):
        base = self.assets.get(market)
        if (base is None or base == self.quote_asset or base != DEFAULT_ASSETS.get(market)
                or self.quote_asset != DEFAULT_QUOTE_ASSET):
            return "unsupported_market"
        return None

    def _validate_order(self, order):
        if order.side not in (1, -1):
            raise ValueError(f"side must be 1 or -1, got {order.side!r}")
        if not (isinstance(order.notional_usd, (int, float)) and math.isfinite(order.notional_usd) and order.notional_usd > 0):
            raise ValueError(f"notional_usd must be positive, got {order.notional_usd!r}")
        if not (isinstance(order.price, (int, float)) and math.isfinite(order.price) and order.price > 0):
            raise ValueError(f"price must be positive, got {order.price!r}")
        if not (isinstance(order.slippage_bps, int) and not isinstance(order.slippage_bps, bool) and 0 <= order.slippage_bps < 10_000):
            raise ValueError(f"slippage_bps must be in [0, 10000), got {order.slippage_bps!r}")
        if order.market not in self.assets:
            raise ValueError(f"unknown market asset: {order.market!r}")

    def _idempotency_key(self, order):
        return order.idempotency_key or f"{order.track or order.setup}:{order.market}:{order.ts_ms}:{order.side}"

    def _swap_payload(self, order, effective_mode, key):
        base = self.assets[order.market]
        quote = self.quote_asset
        if order.side == 1:
            sell_asset, buy_asset = quote, base
            sell_raw = round(order.notional_usd * (10 ** sell_asset.decimals))
        else:
            sell_asset, buy_asset = base, quote
            sell_raw = round((order.notional_usd / order.price) * (10 ** sell_asset.decimals))
        if sell_raw <= 0:
            raise ValueError("order size rounds to zero in smallest units")
        payload = {
            "idempotencyKey": key,
            "sell": sell_asset.to_whale(),
            "buy": buy_asset.to_whale(),
            "sellAmount": str(sell_raw),
            "slippageBps": order.slippage_bps,
            "mode": effective_mode,
        }
        if effective_mode == "live":
            payload["notionalUsd"] = float(order.notional_usd)
        return payload, sell_asset, buy_asset

    def _book(self, request, fill):
        self.ledger.record_fill(fill, request["stop"], request["base"]["symbol"])

    def _resolve(self, key, request, outcome):
        state = outcome["state"]
        path = self.authorization.database
        market, side, timestamp = request["market"], request["side"], request["timestamp"]
        amounts = confirmed_amounts(outcome, Asset(**request["base"]), Asset(**request["quote"]), side)
        if amounts:
            qty, notional = amounts
            fill = Fill(market, side, notional / qty, qty, notional, timestamp, "live", state, key)
            if spot.settle(path, key, outcome["tx"], asdict(fill)):
                self._book(request, fill)
                return fill
            state = "delayed"
        if state == "reverted":
            spot.settle(path, key, outcome["tx"], None)
        if state == "confirmed":
            state = "delayed"
        return Fill(market, side, 0, 0, 0, timestamp, "live", state, key)

    def reconcile_pending(self):
        posted = []
        for row in spot.orders(self.authorization.database):
            key = row["order_key"]
            request = json.loads(row["request"])
            if row["fill"]:
                self._book(request, Fill(**json.loads(row["fill"])))
                continue
            lookup = {"chainKey": row["chain"], "tx": row["tx"]}
            if row["sender"]:
                lookup["address"] = row["sender"]
            response = _unwrap_whale_response(self.client.call_tool("verify_tx", lookup))
            outcome = response.get("outcome") if isinstance(response, dict) else None
            if (not isinstance(outcome, dict) or outcome.get("chainKey") != row["chain"]
                    or outcome.get("tx") != row["tx"]
                    or outcome.get("state") not in ("confirmed", "reverted", "delayed")
                    or (row["sender"] and response.get("wallet", row["sender"]) != row["sender"])):
                raise ValueError("mismatched whale verification")
            fill = self._resolve(key, request, outcome)
            if self._live_result and self._live_result.idempotency_key == key:
                self._live_result = fill
            if fill.status == "confirmed":
                posted.append(fill)
        return posted

    def _live_swap(self, order, payload, key):
        path = self.authorization.database
        request = dict(market=order.market, side=order.side, timestamp=order.ts_ms, stop=order.signal.stop,
                       base=asdict(self.assets[order.market]), quote=asdict(self.quote_asset))
        self.authorization.consume(self.approval, payload, request=request)
        try:
            response = _invoke_whale(self.client, payload)
        except TimeoutError:
            spot.release(path, key)
            raise
        if not isinstance(response, dict) or response.get("kind") != "swap":
            raise ValueError("unexpected whale swap response")
        outcome = response.get("outcome")
        if outcome is None:
            report = response.get("report", response)
            status = report.get("decision", response.get("status"))
            if status in ("signed", "skipped", "held"):
                spot.release(path, key)
            else:
                status = "unverified"
            return Fill(order.market, order.side, 0, 0, 0, order.ts_ms, "live", status, key, report.get("reason"))
        if not isinstance(outcome, dict) or outcome.get("state") not in (
            "held", "submitted", "delayed", "confirmed", "reverted"
        ):
            raise ValueError("invalid whale outcome")
        chain, tx = outcome.get("chainKey"), outcome.get("tx")
        if chain != request["base"]["chain_key"] or not isinstance(tx, str) or not tx.strip():
            raise ValueError("invalid whale transaction")
        if outcome["state"] == "held":
            spot.release(path, key)
        else:
            sender = next((item.get("from") for item in response.get("txs", [])
                           if item.get("txHash") == tx and item.get("chainKey") == chain), None)
            spot.track(path, key, chain, tx, sender)
        return self._resolve(key, request, outcome)

    def place_order(self, order: OrderRequest, mode=None) -> Fill:
        effective_mode = self.mode if mode is None else mode
        if effective_mode not in ("paper", "live"):
            raise ValueError(f"unsupported execution mode: {effective_mode!r}")
        authorization, approval = self.authorization, self.approval
        if effective_mode == "live" and (
            not isinstance(authorization, LiveAuthorization) or not isinstance(approval, Approval)
        ):
            raise LiveExecutionRefused("live approval required")
        key = self._idempotency_key(order)
        if effective_mode == "paper" and (reason := self.paper_skip_reason(order.market)):
            return Fill(order.market, order.side, order.price, 0, 0, order.ts_ms, "paper", "skipped", key, reason)
        self._validate_order(order)
        prior = self.ledger.fill_for(key)
        if effective_mode == "paper" and prior is not None:
            return prior
        payload, sell_asset, buy_asset = self._swap_payload(order, effective_mode, key)
        if effective_mode == "live":
            request = (authorization, approval, order, payload)
            if self._live_request == request:
                return prior or self._live_result
            if prior is not None:
                raise LiveExecutionRefused("conflicting live request")
            result = self._live_swap(order, payload, key)
            self._live_result = result
            self._live_request = request
            return result
        if effective_mode == "paper" and order.side == -1:
            owned = self.ledger.balances.get(sell_asset.symbol, 0)
            if int(payload["sellAmount"]) > round(owned * 10 ** sell_asset.decimals):
                return Fill(order.market, order.side, order.price, 0, 0, order.ts_ms,
                            "paper", "skipped", key, "insufficient_spot_inventory")
        response = _invoke_whale(self.client, payload)
        if not isinstance(response, dict) or response.get("kind") != "swap":
            raise ValueError(f"unexpected whale response: {response!r}")
        status = response.get("status")
        if status == "skipped":
            return Fill(
                market=order.market,
                side=order.side,
                price=order.price,
                qty=0.0,
                notional_usd=0.0,
                ts_ms=order.ts_ms,
                mode=effective_mode,
                status="skipped",
                idempotency_key=key,
                reason=response.get("reason"),
            )
        if status == "paper_fill":
            raw_fill = response.get("fill")
            if not isinstance(raw_fill, dict):
                raise ValueError("whale paper_fill missing fill object")
            sell_raw = _parse_nonneg_int(raw_fill.get("sell", {}).get("amount"), "sell.amount")
            buy_raw = _parse_nonneg_int(raw_fill.get("buy", {}).get("amount"), "buy.amount")
            quoted_raw = _parse_nonneg_int(raw_fill.get("buy", {}).get("quotedAmount"), "buy.quotedAmount")
            if sell_raw <= 0:
                raise ValueError(f"sell.amount must be positive: {sell_raw}")
            if buy_raw == 0:
                return Fill(
                    market=order.market,
                    side=order.side,
                    price=order.price,
                    qty=0.0,
                    notional_usd=0.0,
                    ts_ms=order.ts_ms,
                    mode=effective_mode,
                    status="skipped",
                    idempotency_key=key,
                    reason="paper fill rounded to zero output",
                    route=list(raw_fill.get("route", [])),
                    quote_source=raw_fill.get("quoteSource"),
                    slippage_bps=raw_fill.get("slippageBps"),
                    sell_amount=str(sell_raw),
                    buy_amount="0",
                    quoted_amount=str(quoted_raw),
                )
            if effective_mode == "paper" and (
                raw_fill.get("chainKey") != sell_asset.chain_key
                or raw_fill["sell"].get("address") != sell_asset.address
                or raw_fill["buy"].get("address") != buy_asset.address
                or str(sell_raw) != payload["sellAmount"]
            ):
                raise ValueError("whale fill does not match requested swap")
            sell_qty = sell_raw / (10 ** sell_asset.decimals)
            buy_qty = buy_raw / (10 ** buy_asset.decimals)
            if order.side == 1:
                qty = buy_qty
                fill_price = sell_qty / buy_qty
                notional_usd = sell_qty
            else:
                qty = sell_qty
                fill_price = buy_qty / sell_qty
                notional_usd = buy_qty
            fill = Fill(
                market=order.market,
                side=order.side,
                price=fill_price,
                qty=qty,
                notional_usd=notional_usd,
                ts_ms=order.ts_ms,
                mode=effective_mode,
                status="paper_fill",
                idempotency_key=key,
                reason=response.get("reason"),
                route=list(raw_fill.get("route", [])),
                quote_source=raw_fill.get("quoteSource"),
                slippage_bps=raw_fill.get("slippageBps"),
                sell_amount=str(sell_raw),
                buy_amount=str(buy_raw),
                quoted_amount=str(quoted_raw),
            )
            self.ledger.record_fill(fill, order.signal.stop, self.assets[fill.market].symbol)
            return fill
        raise ValueError(f"unsupported whale swap status: {status!r}")

    def positions(self) -> list[OpenPosition]:
        return list(self.ledger.positions.values())
