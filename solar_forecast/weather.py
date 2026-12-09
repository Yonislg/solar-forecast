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


# --- Historical weather, for evaluating the model against real production ---

SATELLITE_URL = "https://satellite-api.open-meteo.com/v1/archive"
ERA5_URL = "https://archive-api.open-meteo.com/v1/archive"
PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

_RAD = {k: v for k, v in _VARS.items() if v in ("ghi", "dni", "dhi")}
_MET = {k: v for k, v in _VARS.items() if v in ("temp_air", "wind_speed")}


def _get_hourly(url: str, lat: float, lon: float, start: str, end: str,
                var_map: dict[str, str]) -> pd.DataFrame:
    resp = requests.get(
        url,
        params={
            "latitude": lat, "longitude": lon,
            "start_date": start, "end_date": end,
            "hourly": ",".join(var_map),
            "wind_speed_unit": "ms", "timezone": "UTC",
        },
        timeout=60,
    )
    resp.raise_for_status()
    block = resp.json()["hourly"]
    idx = pd.to_datetime(block["time"], utc=True) - pd.Timedelta(hours=1)  # period-start
    return pd.DataFrame({new: block[old] for old, new in var_map.items()}, index=idx).astype(float)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df[["ghi", "dni", "dhi"]] = df[["ghi", "dni", "dhi"]].fillna(0).clip(lower=0)
    df[["temp_air", "wind_speed"]] = df[["temp_air", "wind_speed"]].interpolate().bfill().ffill()
    return df


def fetch_observed(lat: float, lon: float, start: str, end: str) -> pd.DataFrame:
    """Measured weather: satellite irradiance (EUMETSAT) + ERA5 temperature and wind.

    Use this to test the PV model itself, with weather-forecast error removed.
    Dates are 'YYYY-MM-DD' (UTC). Hourly.
    """
    rad = _get_hourly(SATELLITE_URL, lat, lon, start, end, _RAD)
    met = _get_hourly(ERA5_URL, lat, lon, start, end, _MET)
    return _clean(rad.join(met, how="left"))


def fetch_day_ahead(lat: float, lon: float, start: str, end: str) -> pd.DataFrame:
    """The forecast as it stood ~24 h before each hour (Open-Meteo previous runs).

    Use this to see the total error you get in practice when planning a day ahead.
    Archived from about 2024. Hourly.
    """
    var_map = {f"{k}_previous_day1": v for k, v in _VARS.items()}
    return _clean(_get_hourly(PREVIOUS_RUNS_URL, lat, lon, start, end, var_map))
