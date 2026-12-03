import pandas as pd
import pvlib

from solar_forecast.config import Array, Config
from solar_forecast.model import forecast_power
from solar_forecast.weather import parse_open_meteo


def _clear_sky_weather(day="2026-06-21", freq="15min"):
    loc = pvlib.location.Location(52.37, 4.89, tz="UTC")
    idx = pd.date_range(day, periods=96, freq=freq, tz="UTC")
    cs = loc.get_clearsky(idx)
    return pd.DataFrame({"ghi": cs.ghi, "dni": cs.dni, "dhi": cs.dhi,
                         "temp_air": 20.0, "wind_speed": 2.0}, index=idx)


def _cfg(**kw):
    arr = Array(name="south", tilt=35, azimuth=180, kwp=4.0, **kw)
    return Config(address=None, latitude=52.37, longitude=4.89, arrays=[arr])


def test_clear_summer_day_is_plausible():
    p = forecast_power(_clear_sky_weather(), _cfg())
    kwh = p["total_w"].sum() * 0.25 / 1000
    # 4 kWp south-facing in NL on a clear June day: roughly 5-7 kWh/kWp
    assert 20 < kwh < 30
    assert p["total_w"].max() < 4000
    assert p["total_w"].iloc[0] == 0  # night


def test_inverter_clips():
    p = forecast_power(_clear_sky_weather(), _cfg(inverter_kw=2.0))
    assert p["total_w"].max() <= 2000 + 1


def test_north_facing_produces_less():
    w = _clear_sky_weather()
    south = forecast_power(w, _cfg())["total_w"].sum()
    north_cfg = _cfg()
    north_cfg.arrays[0].azimuth = 0
    north = forecast_power(w, north_cfg)["total_w"].sum()
    assert north < south


def test_parse_open_meteo_shifts_to_period_start():
    payload = {"minutely_15": {
        "time": ["2026-06-21T12:00", "2026-06-21T12:15"],
        "shortwave_radiation": [500, 600], "direct_normal_irradiance": [400, None],
        "diffuse_radiation": [100, 120], "temperature_2m": [20, 21], "wind_speed_10m": [2, 3],
    }}
    df = parse_open_meteo(payload)
    assert str(df.index[0]) == "2026-06-21 11:45:00+00:00"
    assert df["dni"].iloc[1] == 0
