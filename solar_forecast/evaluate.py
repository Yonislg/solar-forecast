"""Compare model output with measured production.

python -m solar_forecast.evaluate --actuals data/growatt/ [--start 2026-06-01 --end 2026-11-30]

Two weather sources are evaluated separately:
  observed  - satellite irradiance + reanalysis temperature: isolates MODEL error
  day-ahead - the forecast as it was ~24 h earlier: the error you get in practice
and the model is re-run with individual steps switched off, to show how much
each step matters.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib

from .actuals import load_actuals
from .config import Config, load_config
from .model import ModelOptions, forecast_power
from .weather import fetch_day_ahead, fetch_observed

VARIANTS = {
    "baseline": ModelOptions(),
    "isotropic sky": ModelOptions(transposition="isotropic"),
    "no IAM": ModelOptions(iam=False),
    "no temperature": ModelOptions(temperature=False),
    "no clipping": ModelOptions(clipping=False),
}


def _cached(fetch, name: str, cfg: Config, start: str, end: str, cache_dir: Path) -> pd.DataFrame:
    """Download once, then reuse (historical weather doesn't change)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    f = cache_dir / f"{name}_{cfg.latitude:.4f}_{cfg.longitude:.4f}_{start}_{end}.csv"
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)
    df = fetch(cfg.latitude, cfg.longitude, start, end)
    df.to_csv(f)
    return df


def metrics(model_w: pd.Series, actual_w: pd.Series, kwp: float) -> dict:
    """Error metrics over daylight hours where both values exist (hourly data)."""
    both = pd.concat([model_w.rename("m"), actual_w.rename("a")], axis=1).dropna()
    both = both[(both.m > 0) | (both.a > 0)]
    if both.empty:
        return {}
    err = both.m - both.a
    daily = both.resample("1D").sum(min_count=1).dropna() / 1000  # kWh (hourly W -> Wh)
    daily = daily[daily.a > 0]
    return {
        "hours": len(both),
        "days": len(daily),
        "actual kWh": both.a.sum() / 1000,
        "bias %": 100 * err.sum() / both.a.sum(),
        "hourly MAE W": err.abs().mean(),
        "hourly RMSE % kWp": 100 * np.sqrt((err ** 2).mean()) / (kwp * 1000),
        "daily MAE kWh": (daily.m - daily.a).abs().mean(),
        "daily MAE %": 100 * (daily.m - daily.a).abs().sum() / daily.a.sum(),
        "hourly corr": both.m.corr(both.a),
    }


def _sky_class(weather: pd.DataFrame, cfg: Config) -> pd.Series:
    """Clear / mixed / overcast per hour, from GHI relative to a clear-sky estimate."""
    times_mid = weather.index + pd.Timedelta(minutes=30)
    zen = pvlib.solarposition.get_solarposition(times_mid, cfg.latitude, cfg.longitude)["apparent_zenith"]
    cs = pvlib.clearsky.haurwitz(zen)["ghi"].to_numpy()
    kc = pd.Series(np.where(cs > 50, weather["ghi"].to_numpy() / np.maximum(cs, 1), np.nan),
                   index=weather.index)
    return pd.cut(kc, [-np.inf, 0.3, 0.7, np.inf], labels=["overcast", "mixed", "clear"])


def _table(rows: dict[str, dict], cols: list[str]) -> str:
    rows = {k: v for k, v in rows.items() if v}
    if not rows:
        return "  (no data)"
    df = pd.DataFrame(rows).T[cols]
    return df.to_string(float_format=lambda v: f"{v:8.1f}" if abs(v) >= 1 or v == 0 else f"{v:8.2f}")


def evaluate(cfg: Config, actual: pd.Series, start: str, end: str,
             out_dir: Path, cache_dir: Path, sources: list[str]) -> str:
    kwp = sum(a.kwp for a in cfg.arrays)
    lines = [f"Period {start} .. {end}, system {kwp:.2f} kWp, "
             f"{actual.notna().sum()} hours of measured data\n"]
    if actual.max() > kwp * 1000 * 1.1:
        lines.append(f"WARNING: measured peak {actual.max():.0f} W exceeds 110% of kWp - "
                     "check units (W vs kW) or the kWp in config.yaml.\n")

    fetchers = {"observed": fetch_observed, "day-ahead": fetch_day_ahead}
    cols = ["bias %", "daily MAE %", "hourly RMSE % kWp", "hourly corr"]
    comparison = pd.DataFrame({"actual_w": actual})

    for src in sources:
        try:
            weather = _cached(fetchers[src], src, cfg, start, end, cache_dir)
        except Exception as e:  # network / no archive for that period
            lines.append(f"[{src}] weather download failed: {e}\n")
            continue

        runs = {name: forecast_power(weather, cfg, opts)["total_w"] for name, opts in VARIANTS.items()
                if not (name == "no clipping" and not any(a.inverter_kw for a in cfg.arrays))}
        base = runs["baseline"]
        comparison[f"{src}_model_w"] = base

        lines.append(f"=== Weather: {src} ===")
        lines.append(_table({"baseline": metrics(base, actual, kwp)}, list(metrics(base, actual, kwp))))

        lines.append("\nModel variants (difference from baseline shows how much each step matters):")
        lines.append(_table({n: metrics(s, actual, kwp) for n, s in runs.items()}, cols))

        sky = _sky_class(weather, cfg)
        lines.append("\nBy sky condition:")
        lines.append(_table({str(k): metrics(base[sky == k], actual, kwp)
                             for k in ["clear", "mixed", "overcast"]}, cols))

        month = base.index.tz_convert(cfg.timezone).strftime("%Y-%m")
        lines.append("\nBy month:")
        lines.append(_table({m: metrics(base[month == m], actual, kwp)
                             for m in sorted(set(month))}, ["actual kWh"] + cols))

        # Ratio actual/model per local hour: a dip at certain hours on clear days
        # is the signature of shading (or a wrong azimuth).
        clear = sky == "clear"
        both = pd.concat([base[clear].rename("m"), actual.rename("a")], axis=1).dropna()
        both = both[both.m > 0.05 * kwp * 1000]
        if not both.empty:
            hours = both.index.tz_convert(cfg.timezone).hour
            ratio = both.groupby(hours).sum()
            ratio = (ratio.a / ratio.m)
            lines.append("\nClear hours, actual / model by local hour "
                         "(well below 1 at some hours only = shading or wrong orientation):")
            lines.append("  " + "  ".join(f"{h:02d}h {r:4.2f}" for h, r in ratio.items()))
        lines.append("")

    out_dir.mkdir(parents=True, exist_ok=True)
    comparison.index = comparison.index.tz_convert(cfg.timezone)
    comparison.round(1).to_csv(out_dir / "comparison_hourly.csv", index_label="period_start")
    _plots(comparison, out_dir)
    lines.append(f"Saved {out_dir / 'comparison_hourly.csv'} and plots in {out_dir}")
    return "\n".join(lines)


def _plots(comp: pd.DataFrame, out_dir: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    models = [c for c in comp.columns if c.endswith("_model_w")]
    if not models:
        return
    daily = comp.tz_localize(None).resample("1D").sum(min_count=1) / 1000

    fig, ax = plt.subplots(figsize=(5.5, 5))
    for c in models:
        ax.scatter(daily["actual_w"], daily[c], s=12, alpha=0.7, label=c.replace("_model_w", ""))
    lim = np.nanmax(daily.to_numpy()) * 1.05
    ax.plot([0, lim], [0, lim], color="grey", lw=1)
    ax.set(xlim=(0, lim), ylim=(0, lim), xlabel="measured kWh/day", ylabel="model kWh/day",
           title="Daily production")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(out_dir / "daily_scatter.png", dpi=120)

    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(daily.index, daily["actual_w"], color="black", lw=1.5, label="measured")
    for c in models:
        ax.plot(daily.index, daily[c], lw=1, label=c.replace("_model_w", ""))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m-%Y"))
    ax.set(ylabel="kWh/day", title="Daily production")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(out_dir / "daily_timeseries.png", dpi=120)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Evaluate the model against measured production")
    p.add_argument("--actuals", required=True, help="CSV/Excel file or folder of exports")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--start", help="YYYY-MM-DD (default: first day in the data)")
    p.add_argument("--end", help="YYYY-MM-DD (default: last day in the data)")
    p.add_argument("--source", choices=["observed", "day-ahead", "both"], default="both")
    p.add_argument("--out", default="evaluation", help="output folder")
    p.add_argument("--time-col"); p.add_argument("--power-col"); p.add_argument("--energy-col")
    p.add_argument("--energy-cumulative", action="store_true",
                   help="energy column is a running daily total")
    p.add_argument("--monthfirst", action="store_true", help="dates in the export are mm-dd")
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    actual = load_actuals(args.actuals, cfg.timezone, args.time_col, args.power_col,
                          args.energy_col, args.energy_cumulative, dayfirst=not args.monthfirst)
    start = args.start or f"{actual.first_valid_index():%Y-%m-%d}"
    end = args.end or f"{actual.last_valid_index():%Y-%m-%d}"
    actual = actual[start:end]
    sources = ["observed", "day-ahead"] if args.source == "both" else [args.source]

    print(evaluate(cfg, actual, start, end, Path(args.out), Path(".cache/weather"), sources))


if __name__ == "__main__":
    main()
