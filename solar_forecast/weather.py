"""Weather forecast from Open-Meteo (free, no API key)."""
from __future__ import annotations

import pandas as pd
import requests

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

_VARS = {
    "shortwave_radiation": "ghi",
    "direct_normal_irradiance": "dni",
    "diffuse_radiation": "dhi",
    "temperature_2m": "temp_air",
    "wind_speed_10m": "wind_speed",
}


def fetch_forecast(lat: float, lon: float, days: int = 2,
                   resolution: str = "minutely_15") -> pd.DataFrame:
    """Return a UTC-indexed DataFrame (period-start) with ghi, dni, dhi, temp_air, wind_speed.

    Open-Meteo labels radiation values with the END of the averaging period;
    we shift to period-start so the index means "the next 15 min / hour".
    resolution: "minutely_15" or "hourly".
    """
    resp = requests.get(
        OPEN_METEO_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            resolution: ",".join(_VARS),
            "forecast_days": days,
            "wind_speed_unit": "ms",
            "timezone": "UTC",
        },
        timeout=30,
    )
    resp.raise_for_status()
    return parse_open_meteo(resp.json(), resolution)


def parse_open_meteo(payload: dict, resolution: str = "minutely_15") -> pd.DataFrame:
    block = payload[resolution]
    idx = pd.to_datetime(block["time"], utc=True)
    df = pd.DataFrame({new: block[old] for old, new in _VARS.items()}, index=idx)
    step = idx.to_series().diff().median()
    df.index = idx - step
    df = df.astype(float)
    df[["ghi", "dni", "dhi"]] = df[["ghi", "dni", "dhi"]].fillna(0).clip(lower=0)
    df[["temp_air", "wind_speed"]] = df[["temp_air", "wind_speed"]].interpolate().bfill().ffill()
    return df
