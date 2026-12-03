"""Load and validate the user's setup (config.yaml)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Array:
    """One group of panels on one roof face."""
    name: str
    tilt: float            # degrees from horizontal (0 = flat, 90 = vertical)
    azimuth: float         # degrees, 0 = north, 90 = east, 180 = south, 270 = west
    kwp: float             # total panel peak power (kWp)
    inverter_kw: float | None = None  # AC limit; None = same as kwp (no clipping)
    gamma_pdc: float = -0.0035        # power temp. coefficient (1/C), from datasheet
    losses: float = 0.10              # wiring, mismatch, soiling, degradation (fraction)


@dataclass
class Config:
    address: str | None
    latitude: float
    longitude: float
    altitude: float = 0.0
    albedo: float = 0.2
    inverter_efficiency: float = 0.96
    timezone: str = "Europe/Amsterdam"
    arrays: list[Array] = field(default_factory=list)


def load_config(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    loc = raw.get("location", {})
    lat, lon = loc.get("latitude"), loc.get("longitude")
    address = loc.get("address")
    if (lat is None or lon is None):
        if not address:
            raise ValueError("config: give location.address or latitude + longitude")
        from .geocode import geocode
        lat, lon = geocode(address)

    arrays = [Array(**a) for a in raw.get("arrays", [])]
    if not arrays:
        raise ValueError("config: define at least one entry under 'arrays'")
    for a in arrays:
        if not 0 <= a.tilt <= 90:
            raise ValueError(f"array {a.name}: tilt must be 0-90")
        if not 0 <= a.azimuth < 360:
            raise ValueError(f"array {a.name}: azimuth must be 0-359")

    sys_ = raw.get("system", {})
    return Config(
        address=address,
        latitude=float(lat),
        longitude=float(lon),
        altitude=float(loc.get("altitude", 0.0)),
        albedo=float(sys_.get("albedo", 0.2)),
        inverter_efficiency=float(sys_.get("inverter_efficiency", 0.96)),
        timezone=raw.get("timezone", "Europe/Amsterdam"),
        arrays=arrays,
    )
