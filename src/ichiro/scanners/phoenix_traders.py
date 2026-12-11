import hashlib
import logging
from datetime import UTC, datetime
from urllib.parse import quote

from ichiro.scanners.base import ScannerClient, ScannerError
from ichiro.scanners.privacy import RedactingFilter, redact_addresses
from ichiro.scanners.storage import now_ms

API = "https://perp-api.phoenix.trade"
LOG = logging.getLogger(__name__)
LOG.addFilter(RedactingFilter())


def _to_float(value, default=None, *, secrets=()):
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ScannerError(redact_addresses(str(exc), secrets)) from None


def _to_ms(value, fallback=None, *, secrets=()):
    if value is None or value == "":
        if fallback is not None:
            return int(fallback)
        raise ScannerError("missing event timestamp")
    try:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned.lstrip("-").isdigit():
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
                dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
                return int(dt.timestamp() * 1000)
            ts = int(cleaned)
        else:
            ts = int(value)
    except (TypeError, ValueError) as exc:
        raise ScannerError(redact_addresses(str(exc), secrets)) from None
    return ts * 1000 if ts < 10_000_000_000 else ts


def _normalize_side(raw_side, signed_size=0.0):
    if isinstance(raw_side, str) and raw_side.strip():
        s = raw_side.strip().lower()
        if s in {"b", "bid", "buy", "long"}:
            return "long"
        if s in {"a", "ask", "sell", "short"}:
            return "short"
    return "long" if signed_size >= 0 else "short"


def _extract_list(payload, keys):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in keys:
            v = payload.get(k)
            if isinstance(v, list):
                return v
    return []


def _next_cursor(payload):
    if not isinstance(payload, dict):
        return None
    if not payload.get("hasMore"):
        return None
    return payload.get("nextCursor")


def _safe_fill_id(f):
    for key in ("id", "fillId", "sequenceNumber"):
        v = f.get(key)
        if v is not None and str(v).strip():
            return str(v)
    sig = f.get("transactionSignature")
    if isinstance(sig, str) and sig.strip():
        return hashlib.sha256(sig.strip().encode("utf-8")).hexdigest()[:16]
    return ""


class PhoenixTraderScanner:
    source = "phoenix"

    def __init__(self, pseudonymizer, client=None, api=API):
        self.pseudonymizer = pseudonymizer
        self.client = client or ScannerClient()
        self.api = api.rstrip("/")

    def user_positions(self, raw_pubkey, *, trader_pda_index=0, status="open", recv_ts=None, max_pages=10):
        tid = self.pseudonymizer.trader_id(self.source, raw_pubkey)
        secrets = (raw_pubkey,)
        encoded = quote(raw_pubkey.strip(), safe="")
        t_recv = int(now_ms() if recv_ts is None else recv_ts)
        rows = []
        cursor = None
        for _ in range(max_pages):
            params = {"traderPdaIndex": int(trader_pda_index)}
            if status:
                params["status"] = status
            if cursor is not None:
                params["cursor"] = cursor
            data = self.client.get_json(f"{self.api}/v1/users/{encoded}/positions", params=params, secrets=secrets)
            items = _extract_list(data, ("data", "positions", "items"))
            for p in items:
                if not isinstance(p, dict):
                    continue
                if "entrySize" in p and p.get("size") is None and p.get("baseSize") is None and p.get("quantity") is None:
                    entry_sz = _to_float(p.get("entrySize"), 0.0, secrets=secrets)
                    exit_sz = _to_float(p.get("exitSize"), 0.0, secrets=secrets)
                    raw_size = entry_sz - exit_sz
                else:
                    raw_size = _to_float(p.get("size", p.get("baseSize", p.get("quantity"))), 0.0, secrets=secrets)
                if not raw_size:
                    continue
                ev_raw = p.get("updatedAt", p.get("openedAt", p.get("timestamp", p.get("time"))))
                rows.append({
                    "venue": self.source,
                    "trader_id": tid,
                    "symbol": str(p.get("marketSymbol") or p.get("symbol") or p.get("market") or ""),
                    "side": _normalize_side(p.get("side"), raw_size),
                    "size": abs(raw_size),
                    "entry_price": _to_float(
                        p.get("avgEntryPrice", p.get("entryPrice", p.get("averageEntryPrice"))),
                        secrets=secrets,
                    ),
                    "mark_price": _to_float(p.get("markPrice"), secrets=secrets),
                    "position_value_usd": _to_float(p.get("positionValue", p.get("notionalUsd")), secrets=secrets),
                    "unrealized_pnl_usd": _to_float(p.get("unrealizedPnl"), secrets=secrets),
                    "leverage": _to_float(p.get("leverage"), secrets=secrets),
                    "liquidation_price": _to_float(p.get("liquidationPrice"), secrets=secrets),
                    "margin_used_usd": _to_float(p.get("marginUsed", p.get("initialMargin")), secrets=secrets),
                    "event_ts": _to_ms(ev_raw, t_recv, secrets=secrets),
                    "recv_ts": t_recv,
                })
            cursor = _next_cursor(data)
            if cursor is None:
                break
        return rows

    def market_fills(self, symbol, *, limit=200, start_ms=None, before_ms=None, recv_ts=None, max_pages=10):
        encoded = quote(str(symbol).strip(), safe="")
        t_recv = int(now_ms() if recv_ts is None else recv_ts)
        rows = []
        cursor = None
        for _ in range(max_pages):
            params = {"limit": int(limit)}
            if start_ms is not None:
                params["startTime"] = int(start_ms)
            if before_ms is not None:
                params["endTime"] = int(before_ms)
            if cursor is not None:
                params["cursor"] = cursor
            data = self.client.get_json(f"{self.api}/v1/trades/{encoded}/fills", params=params)
            items = _extract_list(data, ("data", "fills", "trades", "items"))
            for f in items:
                if not isinstance(f, dict):
                    continue
                maker_raw = f.get("maker") or f.get("makerAddress") or f.get("makerPubkey")
                taker_raw = f.get("taker") or f.get("takerAddress") or f.get("takerPubkey")
                user_raw = f.get("user") or f.get("trader") or f.get("owner") or f.get("pubkey")
                maker_id = self.pseudonymizer.trader_id(self.source, maker_raw) if isinstance(maker_raw, str) and maker_raw.strip() else None
                taker_id = self.pseudonymizer.trader_id(self.source, taker_raw) if isinstance(taker_raw, str) and taker_raw.strip() else None
                user_id = self.pseudonymizer.trader_id(self.source, user_raw) if isinstance(user_raw, str) and user_raw.strip() else None
                px = _to_float(f.get("price"), 0.0)
                raw_qty = _to_float(f.get("baseQty", f.get("size", f.get("quantity", f.get("baseQuantity")))), 0.0)
                sz = abs(raw_qty)
                notional = _to_float(f.get("quoteQty"))
                rows.append({
                    "venue": self.source,
                    "symbol": str(f.get("marketSymbol") or f.get("symbol") or symbol),
                    "trader_id": taker_id or user_id or maker_id or "",
                    "maker_id": maker_id or "",
                    "taker_id": taker_id or "",
                    "side": _normalize_side(f.get("side"), raw_qty),
                    "price": px,
                    "size": sz,
                    "notional_usd": abs(notional) if notional is not None else px * sz,
                    "fee_usd": _to_float(f.get("fee", f.get("feeUsd")), 0.0),
                    "is_amm": bool(f.get("isAmm", f.get("is_amm", False))),
                    "fill_id": _safe_fill_id(f),
                    "event_ts": _to_ms(f.get("timestamp", f.get("time"))),
                    "recv_ts": t_recv,
                })
            cursor = _next_cursor(data)
            if cursor is None:
                break
        return rows

    def collect(
        self,
        traders=(),
        *,
        symbols=(),
        limit=200,
        start_ms=None,
        before_ms=None,
        trader_pda_index=0,
        status="open",
        recv_ts=None,
        continue_on_error=True,
    ):
        out = {"positions": [], "fills": []}
        self.last_errors = 0
        for raw_pubkey in traders:
            tid = self.pseudonymizer.trader_id(self.source, raw_pubkey)
            try:
                out["positions"].extend(
                    self.user_positions(raw_pubkey, trader_pda_index=trader_pda_index, status=status, recv_ts=recv_ts)
                )
            except ScannerError as exc:
                self.last_errors += 1
                if not continue_on_error:
                    raise
                LOG.warning("phoenix position scan skipped for trader %s: %s", tid, redact_addresses(str(exc), (raw_pubkey,)))
        for symbol in symbols:
            try:
                out["fills"].extend(
                    self.market_fills(symbol, limit=limit, start_ms=start_ms, before_ms=before_ms, recv_ts=recv_ts)
                )
            except ScannerError as exc:
                self.last_errors += 1
                if not continue_on_error:
                    raise
                LOG.warning("phoenix fills scan skipped for %s: %s", redact_addresses(str(symbol)), redact_addresses(str(exc)))
        return out
