import logging
from datetime import UTC, datetime

from ichiro.scanners.base import ScannerClient, ScannerError
from ichiro.scanners.privacy import RedactingFilter, redact_addresses
from ichiro.scanners.storage import now_ms

API = "https://api.hyperliquid.xyz/info"
ALLOWED_INFO_TYPES = frozenset({"clearinghouseState", "userFills", "userFillsByTime", "userFunding"})
FILLS_PAGE_LIMIT = 2000
FUNDING_PAGE_LIMIT = 500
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


class HyperliquidScanner:
    source = "hyperliquid"

    def __init__(self, pseudonymizer, client=None, api=API):
        self.pseudonymizer = pseudonymizer
        self.client = client or ScannerClient()
        self.api = api

    def _post_info(self, payload, raw_address):
        req_type = payload.get("type")
        if req_type not in ALLOWED_INFO_TYPES:
            raise ScannerError(f"disallowed Hyperliquid info type: {req_type}")
        return self.client.post_json(self.api, json_body=payload, secrets=(raw_address,))

    def clearinghouse_state(self, raw_address, *, recv_ts=None):
        tid = self.pseudonymizer.trader_id(self.source, raw_address)
        secrets = (raw_address,)
        data = self._post_info({"type": "clearinghouseState", "user": raw_address}, raw_address)
        t_recv = int(now_ms() if recv_ts is None else recv_ts)
        if not isinstance(data, dict):
            return []
        event_ts = _to_ms(data.get("time"), t_recv, secrets=secrets)
        summary = data.get("marginSummary") or {}
        account_value = _to_float(summary.get("accountValue"), secrets=secrets)
        rows = []
        for entry in data.get("assetPositions") or []:
            pos = entry.get("position") if isinstance(entry, dict) else None
            if not isinstance(pos, dict):
                continue
            szi = _to_float(pos.get("szi"), 0.0, secrets=secrets)
            if not szi:
                continue
            lev = pos.get("leverage") if isinstance(pos.get("leverage"), dict) else {}
            rows.append({
                "venue": self.source,
                "trader_id": tid,
                "symbol": str(pos.get("coin", "")),
                "side": "long" if szi > 0 else "short",
                "size": abs(szi),
                "entry_price": _to_float(pos.get("entryPx"), secrets=secrets),
                "position_value_usd": _to_float(pos.get("positionValue"), secrets=secrets),
                "unrealized_pnl_usd": _to_float(pos.get("unrealizedPnl"), secrets=secrets),
                "leverage": _to_float(lev.get("value"), secrets=secrets),
                "leverage_type": str(lev.get("type", "")) if lev.get("type") is not None else "",
                "liquidation_price": _to_float(pos.get("liquidationPx"), secrets=secrets),
                "margin_used_usd": _to_float(pos.get("marginUsed"), secrets=secrets),
                "account_value_usd": account_value,
                "event_ts": event_ts,
                "recv_ts": t_recv,
            })
        return rows

    def user_fills(self, raw_address, *, start_ms=None, end_ms=None, recv_ts=None, max_pages=20):
        tid = self.pseudonymizer.trader_id(self.source, raw_address)
        secrets = (raw_address,)
        use_window = start_ms is not None or end_ms is not None
        cursor = 0 if (use_window and start_ms is None) else (int(start_ms) if start_ms is not None else None)
        t_recv = int(now_ms() if recv_ts is None else recv_ts)
        rows = []
        seen = set()
        for _ in range(max_pages if use_window else 1):
            if use_window:
                payload = {"type": "userFillsByTime", "user": raw_address, "startTime": cursor}
                if end_ms is not None:
                    payload["endTime"] = int(end_ms)
            else:
                payload = {"type": "userFills", "user": raw_address}
            data = self._post_info(payload, raw_address)
            if not isinstance(data, list) or not data:
                break
            max_time = None
            for f in data:
                if not isinstance(f, dict):
                    continue
                ev_ts = _to_ms(f.get("time"), secrets=secrets)
                max_time = ev_ts if max_time is None else max(max_time, ev_ts)
                px = _to_float(f.get("px"), 0.0, secrets=secrets)
                sz = abs(_to_float(f.get("sz"), 0.0, secrets=secrets))
                fill_id = str(f.get("tid", ""))
                dedup = (fill_id, ev_ts, str(f.get("coin", "")), px, sz)
                if dedup in seen:
                    continue
                seen.add(dedup)
                crossed = f.get("crossed")
                is_maker = None if crossed is None else (not bool(crossed))
                raw_side = str(f.get("side", "")).upper()
                rows.append({
                    "venue": self.source,
                    "trader_id": tid,
                    "symbol": str(f.get("coin", "")),
                    "side": "buy" if raw_side in {"B", "BUY"} else "sell",
                    "direction": str(f.get("dir", "")),
                    "start_position": _to_float(f.get("startPosition"), secrets=secrets),
                    "price": px,
                    "size": sz,
                    "notional_usd": px * sz,
                    "fee_usd": _to_float(f.get("fee"), 0.0, secrets=secrets),
                    "closed_pnl_usd": _to_float(f.get("closedPnl"), 0.0, secrets=secrets),
                    "is_maker": is_maker,
                    "fill_id": fill_id,
                    "event_ts": ev_ts,
                    "recv_ts": t_recv,
                })
            if not use_window or len(data) < FILLS_PAGE_LIMIT or max_time is None:
                break
            next_cursor = max_time + 1
            if end_ms is not None and next_cursor > int(end_ms):
                break
            if next_cursor <= cursor:
                break
            cursor = next_cursor
        return rows

    def user_funding(self, raw_address, *, start_ms, end_ms=None, recv_ts=None, max_pages=20):
        tid = self.pseudonymizer.trader_id(self.source, raw_address)
        secrets = (raw_address,)
        cursor = int(start_ms)
        t_recv = int(now_ms() if recv_ts is None else recv_ts)
        rows = []
        seen = set()
        for _ in range(max_pages):
            payload = {"type": "userFunding", "user": raw_address, "startTime": cursor}
            if end_ms is not None:
                payload["endTime"] = int(end_ms)
            data = self._post_info(payload, raw_address)
            if not isinstance(data, list) or not data:
                break
            max_time = None
            for item in data:
                if not isinstance(item, dict):
                    continue
                ev_ts = _to_ms(item.get("time"), secrets=secrets)
                max_time = ev_ts if max_time is None else max(max_time, ev_ts)
                delta = item.get("delta") if isinstance(item.get("delta"), dict) else {}
                coin = str(delta.get("coin", ""))
                usdc = _to_float(delta.get("usdc"), 0.0, secrets=secrets)
                szi = _to_float(delta.get("szi"), 0.0, secrets=secrets)
                rate = _to_float(delta.get("fundingRate"), 0.0, secrets=secrets)
                dedup = (ev_ts, coin, usdc, szi, rate)
                if dedup in seen:
                    continue
                seen.add(dedup)
                rows.append({
                    "venue": self.source,
                    "trader_id": tid,
                    "symbol": coin,
                    "funding_usd": usdc,
                    "size": szi,
                    "funding_rate": rate,
                    "event_ts": ev_ts,
                    "recv_ts": t_recv,
                })
            if len(data) < FUNDING_PAGE_LIMIT or max_time is None:
                break
            next_cursor = max_time + 1
            if end_ms is not None and next_cursor > int(end_ms):
                break
            if next_cursor <= cursor:
                break
            cursor = next_cursor
        return rows

    def collect(self, traders, *, start_ms=None, end_ms=None, recv_ts=None, continue_on_error=True):
        out = {"positions": [], "fills": [], "funding": []}
        self.last_errors = 0
        for raw_address in traders:
            tid = self.pseudonymizer.trader_id(self.source, raw_address)
            try:
                out["positions"].extend(self.clearinghouse_state(raw_address, recv_ts=recv_ts))
                out["fills"].extend(self.user_fills(raw_address, start_ms=start_ms, end_ms=end_ms, recv_ts=recv_ts))
                if start_ms is not None:
                    out["funding"].extend(
                        self.user_funding(raw_address, start_ms=start_ms, end_ms=end_ms, recv_ts=recv_ts)
                    )
            except ScannerError as exc:
                self.last_errors += 1
                if not continue_on_error:
                    raise
                LOG.warning("hyperliquid scan skipped for trader %s: %s", tid, redact_addresses(str(exc), (raw_address,)))
        return out
