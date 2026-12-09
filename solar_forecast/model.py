"""Physical PV model: weather -> plane-of-array irradiance -> AC power."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import pvlib

from .config import Config, Array


@dataclass(frozen=True)
class ModelOptions:
    """Switches for the model steps, so their importance can be evaluated."""
    transposition: str = "perez"   # "perez" or "isotropic"
    iam: bool = True               # incidence-angle (reflection) losses
    temperature: bool = True       # cell-temperature losses
    clipping: bool = True          # inverter AC limit


def array_power(weather: pd.DataFrame, cfg: Config, arr: Array,
                opts: ModelOptions = ModelOptions()) -> pd.Series:
    """AC power (W) of one roof array.

    `weather` is indexed by UTC timestamps (period-start) and needs columns
    ghi, dni, dhi (W/m2), temp_air (C), wind_speed (m/s).
    """
    # Values are averages over the period; evaluate sun position mid-period.
    step = weather.index.to_series().diff().median()
    times_mid = weather.index + step / 2
    solpos = pvlib.solarposition.get_solarposition(
        times_mid, cfg.latitude, cfg.longitude, altitude=cfg.altitude
    )
    solpos.index = weather.index

    dni_extra = pvlib.irradiance.get_extra_radiation(weather.index)
    poa = pvlib.irradiance.get_total_irradiance(
        surface_tilt=arr.tilt,
        surface_azimuth=arr.azimuth,
        solar_zenith=solpos["apparent_zenith"],
        solar_azimuth=solpos["azimuth"],
        dni=weather["dni"],
        ghi=weather["ghi"],
        dhi=weather["dhi"],
        dni_extra=dni_extra,
        albedo=cfg.albedo,
        model=opts.transposition,
    )

    # Incidence-angle (reflection) losses on the direct component.
    direct = poa["poa_direct"].clip(lower=0)
    if opts.iam:
        aoi = pvlib.irradiance.aoi(arr.tilt, arr.azimuth,
                                   solpos["apparent_zenith"], solpos["azimuth"])
        direct = direct * pvlib.iam.martin_ruiz(aoi)
    effective = (direct + poa["poa_diffuse"].clip(lower=0)).fillna(0)

    # Cell temperature (roof-mounted, close to roof: open rack would be cooler).
    if opts.temperature:
        params = pvlib.temperature.TEMPERATURE_MODEL_PARAMETERS["sapm"]["close_mount_glass_glass"]
        t_cell = pvlib.temperature.sapm_cell(
            poa["poa_global"].fillna(0), weather["temp_air"], weather["wind_speed"], **params
        )
    else:
        t_cell = 25.0

    pdc0 = arr.kwp * 1000
    dc = pvlib.pvsystem.pvwatts_dc(effective, t_cell, pdc0, arr.gamma_pdc)
    dc = dc * (1 - arr.losses)

    pac0 = (arr.inverter_kw or arr.kwp) * 1000
    inv_pdc0 = pac0 / cfg.inverter_efficiency
    ac = pvlib.inverter.pvwatts(dc, pdc0=inv_pdc0, eta_inv_nom=cfg.inverter_efficiency)
    if not opts.clipping:
        # Above the inverter limit, continue at nominal efficiency instead of capping.
        over = dc > inv_pdc0
        ac = ac.where(~over, dc * cfg.inverter_efficiency)
    return ac.clip(lower=0).fillna(0)


def forecast_power(weather: pd.DataFrame, cfg: Config,
                   opts: ModelOptions = ModelOptions()) -> pd.DataFrame:
    """Per-array and total AC power (W)."""
    out = pd.DataFrame(index=weather.index)
    for arr in cfg.arrays:
        out[arr.name] = array_power(weather, cfg, arr, opts)
    out["total_w"] = out[[a.name for a in cfg.arrays]].sum(axis=1)
    return out
