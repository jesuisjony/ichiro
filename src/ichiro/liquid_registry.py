import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Venue:
    symbols: tuple[str, ...]
    interval_hours: int
    fee_bps: float
    deep_bps: float
    thin_bps: float


_manifest = Path(__file__).resolve().parents[2] / "data/manifests/liquid-perps-registry.json"
_registry = json.loads(_manifest.read_text())
MIN_ADV = _registry["liquidity"]["minimum"] * 1e6
DEEP_ADV = _registry["liquidity"]["deep"] * 1e6
VENUES = {
    name: Venue(
        tuple(spec["instruments"]),
        spec["interval_hours"],
        spec["fee_bps"],
        spec["deep_bps"],
        spec["thin_bps"],
    )
    for name, spec in _registry["venues"].items()
}


def settlement_hours(venue, symbol):
    market = _registry["venues"][venue]
    if symbol is None:
        return market["interval_hours"]
    return market["instruments"][symbol].get("interval_hours", market["interval_hours"])
