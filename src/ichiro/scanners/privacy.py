import hashlib
import hmac
import logging
import os
import re
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

SALT_ENV = "ICHIRO_TRADER_SALT"
EVM_ADDRESS_RE = re.compile(r"0[xX][0-9a-fA-F]{40}(?![0-9a-fA-F])")
EVM_ABI_ADDRESS_RE = re.compile(r"0[xX]0{24}[0-9a-fA-F]{40}(?![0-9a-fA-F])")
SOLANA_PUBKEY_RE = re.compile(
    r"(?<![1-9A-HJ-NP-Za-km-z])(?=[1-9A-HJ-NP-Za-km-z]*[A-Za-z])[1-9A-HJ-NP-Za-km-z]{32,44}(?![1-9A-HJ-NP-Za-km-z])"
)
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
REDACTED = "[REDACTED_WALLET]"


def load_salt(salt=None):
    raw = os.environ.get(SALT_ENV, "") if salt is None else salt
    if isinstance(raw, bytes):
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError(f"{SALT_ENV} must be set and non-empty")
        return cleaned
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError(f"{SALT_ENV} must be set and non-empty")
        return cleaned.encode("utf-8")
    raise TypeError("salt must be str, bytes, or None")


def normalize_address(venue, raw_address):
    if not isinstance(raw_address, str) or not raw_address.strip():
        raise ValueError("raw_address must be a non-empty string")
    addr = ZERO_WIDTH_RE.sub("", raw_address.strip())
    if not addr:
        raise ValueError("raw_address must be a non-empty string")
    if addr[:2].lower() == "0x":
        return addr.lower()
    return addr


class Pseudonymizer:
    def __init__(self, salt=None):
        self._salt = load_salt(salt)

    def __repr__(self):
        return "Pseudonymizer(<redacted>)"

    def trader_id(self, venue, raw_address):
        if not isinstance(venue, str) or not venue.strip():
            raise ValueError("venue must be a non-empty string")
        v = venue.strip().lower()
        norm = normalize_address(v, raw_address)
        msg = f"{v}:{norm}".encode("utf-8")
        return hmac.new(self._salt, msg, hashlib.sha256).hexdigest()[:16]


def _extra_patterns(extra_secrets):
    out = []
    for s in extra_secrets or ():
        if not isinstance(s, str):
            continue
        cleaned = ZERO_WIDTH_RE.sub("", s.strip())
        if not cleaned:
            continue
        flags = re.IGNORECASE if cleaned[:2].lower() == "0x" else 0
        out.append(re.compile(re.escape(cleaned), flags))
        if cleaned[:2].lower() == "0x" and len(cleaned) == 42:
            out.append(re.compile(re.escape(cleaned[2:]), re.IGNORECASE))
    return out


def redact_addresses(text, extra_secrets=()):
    if not isinstance(text, str):
        text = str(text)
    out = ZERO_WIDTH_RE.sub("", text)
    for pat in _extra_patterns(extra_secrets):
        out = pat.sub(REDACTED, out)
    out = EVM_ABI_ADDRESS_RE.sub(REDACTED, out)
    out = EVM_ADDRESS_RE.sub(REDACTED, out)
    out = SOLANA_PUBKEY_RE.sub(REDACTED, out)
    return out


def find_wallet_leaks(text, known_addresses=()):
    if not isinstance(text, str):
        text = str(text)
    cleaned = ZERO_WIDTH_RE.sub("", text)
    hits = []
    for pat in _extra_patterns(known_addresses):
        if pat.search(cleaned):
            hits.append("known_address")
    if EVM_ABI_ADDRESS_RE.search(cleaned) or EVM_ADDRESS_RE.search(cleaned):
        hits.append("evm_address")
    if SOLANA_PUBKEY_RE.search(cleaned):
        hits.append("solana_pubkey")
    return hits


def _scan_value(value, known_addresses, hits):
    if value is None or isinstance(value, bool | int | float):
        return
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="ignore")
        hits.extend(find_wallet_leaks(text, known_addresses))
        return
    if isinstance(value, str):
        hits.extend(find_wallet_leaks(value, known_addresses))
        return
    if isinstance(value, dict):
        for k, v in value.items():
            _scan_value(k, known_addresses, hits)
            _scan_value(v, known_addresses, hits)
        return
    if isinstance(value, pd.DataFrame):
        for col in value.columns:
            _scan_value(str(col), known_addresses, hits)
            for item in value[col].tolist():
                _scan_value(item, known_addresses, hits)
        return
    if isinstance(value, Path):
        if value.suffix == ".parquet":
            _scan_value(pd.read_parquet(value), known_addresses, hits)
        else:
            _scan_value(value.read_text(encoding="utf-8", errors="ignore"), known_addresses, hits)
        return
    if isinstance(value, Iterable):
        for item in value:
            _scan_value(item, known_addresses, hits)
        return
    hits.extend(find_wallet_leaks(str(value), known_addresses))


def assert_no_wallet_leaks(payload, known_addresses=()):
    hits = []
    _scan_value(payload, known_addresses, hits)
    if hits:
        kinds = ", ".join(sorted(set(hits)))
        raise ValueError(f"wallet address leak detected: {kinds}")


class RedactingFilter(logging.Filter):
    def __init__(self, extra_secrets=()):
        super().__init__()
        self._extra_secrets = tuple(extra_secrets)

    def filter(self, record):
        msg = record.getMessage()
        record.msg = redact_addresses(msg, self._extra_secrets)
        record.args = ()
        if record.exc_info:
            record.exc_info = None
        return True


def install_redacting_filter(extra_secrets=()):
    flt = RedactingFilter(extra_secrets)
    for name in (
        "ichiro.scanners",
        "ichiro.scanners.hyperliquid",
        "ichiro.scanners.phoenix_traders",
        "urllib3",
        "urllib3.connectionpool",
    ):
        logger = logging.getLogger(name)
        logger.filters = [f for f in logger.filters if not isinstance(f, RedactingFilter)]
        logger.addFilter(flt)
    for handler in logging.getLogger().handlers:
        handler.filters = [f for f in handler.filters if not isinstance(f, RedactingFilter)]
        handler.addFilter(flt)
    return flt
