"""Command line: python -m solar_forecast [--config config.yaml] [--days 2] [--plot out.png]"""
from __future__ import annotations

import argparse

import pandas as pd

from .config import load_config
from .model import forecast_power
from .weather import fetch_forecast


def summarize(power: pd.DataFrame, tz: str) -> str:
    step_h = power.index.to_series().diff().median() / pd.Timedelta(hours=1)
    local = power.copy()
    local.index = local.index.tz_convert(tz)
    lines = []

    daily_kwh = (local["total_w"] * step_h / 1000).groupby(local.index.date).sum()
    lines.append("Daily total")
    for day, kwh in daily_kwh.items():
        day_rows = local[local.index.date == day]["total_w"]
        peak_t = day_rows.idxmax()
        lines.append(f"  {day}: {kwh:5.1f} kWh   peak {day_rows.max()/1000:4.2f} kW at {peak_t:%H:%M}")

    hourly = local["total_w"].resample("1h").mean() / 1000
    hourly = hourly[hourly > 0.01]
    lines.append("\nHourly average power (kW)")
    for t, kw in hourly.items():
        bar = "#" * int(round(kw / max(hourly.max(), 1e-9) * 30))
        lines.append(f"  {t:%a %d %H:%M}  {kw:5.2f}  {bar}")
    return "\n".join(lines)


def plot(power: pd.DataFrame, tz: str, path: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates

    local = power.copy()
    local.index = local.index.tz_convert(tz).tz_localize(None)
    fig, ax = plt.subplots(figsize=(10, 4))
    cols = [c for c in local.columns if c != "total_w"]
    if len(cols) > 1:
        ax.stackplot(local.index, *(local[c] / 1000 for c in cols), labels=cols, alpha=0.8)
        ax.legend(loc="upper left", frameon=False)
    else:
        ax.fill_between(local.index, local["total_w"] / 1000, alpha=0.8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m %H:%M"))
    fig.autofmt_xdate()
    ax.set_ylabel("kW")
    ax.set_title("Solar production forecast")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Rooftop solar production forecast")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--days", type=int, default=2, help="forecast days (1-16)")
    p.add_argument("--plot", help="save a PNG chart to this path")
    p.add_argument("--csv", help="save the 15-minute forecast to this CSV path")
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    print(f"Location: {cfg.address or ''} ({cfg.latitude:.5f}, {cfg.longitude:.5f})")
    print("Arrays:  " + ", ".join(f"{a.name} {a.kwp} kWp tilt {a.tilt}° az {a.azimuth}°"
                                  for a in cfg.arrays) + "\n")

    weather = fetch_forecast(cfg.latitude, cfg.longitude, days=args.days)
    power = forecast_power(weather, cfg)
    print(summarize(power, cfg.timezone))

    if args.csv:
        out = power.copy()
        out.index = out.index.tz_convert(cfg.timezone)
        out.round(1).to_csv(args.csv, index_label="period_start")
        print(f"\nSaved {args.csv}")
    if args.plot:
        plot(power, cfg.timezone, args.plot)
        print(f"Saved {args.plot}")


if __name__ == "__main__":
    main()
