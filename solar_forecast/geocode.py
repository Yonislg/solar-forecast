"""Address -> coordinates via PDOK Locatieserver (Dutch addresses, free, no key)."""
from __future__ import annotations

import re

import requests

PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"


def geocode(address: str) -> tuple[float, float]:
    resp = requests.get(
        PDOK_URL,
        params={"q": address, "fq": "type:adres", "rows": 1, "fl": "weergavenaam,centroide_ll"},
        timeout=15,
    )
    resp.raise_for_status()
    docs = resp.json().get("response", {}).get("docs", [])
    if not docs:
        raise ValueError(f"Address not found: {address!r}")
    m = re.match(r"POINT\(([-\d.]+) ([-\d.]+)\)", docs[0]["centroide_ll"])
    if not m:
        raise ValueError(f"Unexpected PDOK response: {docs[0]}")
    lon, lat = float(m.group(1)), float(m.group(2))
    return lat, lon
