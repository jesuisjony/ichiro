import re

SOL_MINT = "So11111111111111111111111111111111111111112"


def _change(delta, asset):
    matches = [row for row in delta["tokenChanges"] if row.get("address") == asset.address]
    if not matches and asset.chain_key == "solana" and asset.address == SOL_MINT:
        native = delta.get("nativeChange")
        if isinstance(native, dict) and native.get("address") is None and native.get("symbol") == "SOL":
            matches.append(native)
    if len(matches) != 1:
        return None
    change = matches[0]
    if change.get("decimals") not in (None, asset.decimals):
        return None
    raw = change.get("delta")
    if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]+", raw):
        return None
    try:
        return int(raw) / 10 ** asset.decimals
    except (ValueError, OverflowError):
        return None


def confirmed_amounts(outcome, base, quote, side):
    if not isinstance(outcome, dict) or outcome.get("state") != "confirmed":
        return None
    if not outcome.get("chainKey") == base.chain_key == quote.chain_key:
        return None
    delta = outcome.get("delta")
    if not isinstance(delta, dict) or not isinstance(delta.get("tokenChanges"), list):
        return None
    if any(not isinstance(row, dict) for row in delta["tokenChanges"]):
        return None
    qty = _change(delta, base)
    notional = _change(delta, quote)
    if qty is None or notional is None or side * qty <= 0 or side * notional >= 0:
        return None
    return abs(qty), abs(notional)
