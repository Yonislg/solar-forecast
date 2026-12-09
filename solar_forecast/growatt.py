"""Download measured production from a Growatt MIN inverter (token-based OpenAPI V1).

python -m solar_forecast.growatt --start 2026-12-01 --end 2026-12-08 [--plot strings.png]

Needs GROWATT_API_TOKEN in the environment or in a .env file in the project folder.
Writes per day:
  data/growatt/YYYY-MM-DD.csv        selected columns, 5-minute records, local time
  data/growatt/raw/YYYY-MM-DD.json   the full API records, in case other fields are needed
Days already downloaded are skipped, except today (still incomplete).
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yaml

# Fields kept in the CSV. pac = AC output (W), ppvN = DC power per string (W),
# vpvN = DC voltage per string (V), temp1 = inverter temperature (C).
FIELDS = ["pac", "ppv", "ppv1", "ppv2", "vpv1", "vpv2", "temp1"]

PAGE_SIZE = 100       # records per request (a day has ~288)
PAUSE_S = 1.0         # pause between requests, to stay well inside Growatt's rate limits
MAX_PAGES = 20        # safety stop


def _connect():
    import growattServer
    from dotenv import load_dotenv

    load_dotenv()  # copies .env lines into os.environ (existing variables win)
    token = os.environ.get("GROWATT_API_TOKEN")
    if not token:
        raise SystemExit("GROWATT_API_TOKEN is not set. Put it in .env in the project folder.")
    return growattServer.OpenApiV1(token=token)


def _find_inverter(api, settings: dict) -> str:
    """Serial number of the MIN inverter: from config.yaml, else the first one found."""
    if settings.get("device_sn"):
        return settings["device_sn"]
    import growattServer

    plant_id = settings.get("plant_id") or api.plant_list()["plants"][0]["plant_id"]
    for dev in api.device_list(plant_id)["devices"]:
        if dev["type"] == growattServer.DeviceType.MIN.value:
            return dev["device_sn"]
    raise SystemExit(f"No MIN inverter found in plant {plant_id}.")


def fetch_day(api, device_sn: str, day: date, pause: float = PAUSE_S) -> list[dict]:
    """All 5-minute records of one day (the API returns them in pages, newest first)."""
    records: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        resp = api.min_energy_history(device_sn, start_date=day, end_date=day,
                                      page=page, limit=PAGE_SIZE)
        batch = resp.get("datas") or []
        records += batch
        total = resp.get("count")
        if len(batch) < PAGE_SIZE or (total is not None and len(records) >= int(total)):
            break
        time.sleep(pause)
    return records


def records_to_frame(records: list[dict]) -> pd.DataFrame:
    """Keep the useful fields, sorted by time (local time, as Growatt reports it)."""
    if not records:
        return pd.DataFrame(columns=["time"] + FIELDS)
    df = pd.DataFrame(records)
    df["time"] = pd.to_datetime(df["time"])
    for f in FIELDS:
        df[f] = pd.to_numeric(df[f], errors="coerce") if f in df else float("nan")
    return (df[["time"] + FIELDS].drop_duplicates("time")
            .sort_values("time").reset_index(drop=True))


def download(api, device_sn: str, start: date, end: date, out_dir: Path,
             pause: float = PAUSE_S) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "raw").mkdir(exist_ok=True)
    today = datetime.now().date()
    written = []
    day = start
    while day <= end:
        csv_path = out_dir / f"{day:%Y-%m-%d}.csv"
        if csv_path.exists() and day < today:
            print(f"{day}: already downloaded")
        else:
            records = fetch_day(api, device_sn, day, pause)
            (out_dir / "raw" / f"{day:%Y-%m-%d}.json").write_text(json.dumps(records))
            df = records_to_frame(records)
            df.to_csv(csv_path, index=False, date_format="%Y-%m-%d %H:%M:%S")
            print(f"{day}: {len(df)} records, {df['pac'].sum() * 5 / 60 / 1000:.2f} kWh (AC)")
            written.append(csv_path)
            time.sleep(pause)
        day += timedelta(days=1)
    return written


def load_downloaded(out_dir: Path, start: date, end: date) -> pd.DataFrame:
    files = [out_dir / f"{d:%Y-%m-%d}.csv" for d in pd.date_range(start, end).date]
    frames = [pd.read_csv(f, parse_dates=["time"]) for f in files if f.exists()]
    return pd.concat(frames, ignore_index=True) if frames else records_to_frame([])


def plot_strings(df: pd.DataFrame, names: dict[str, str], path: str) -> None:
    """AC output and DC power per string, to check which string is which roof face."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 4))
    for col in ("ppv1", "ppv2"):
        ax.plot(df["time"], df[col] / 1000, lw=1.2, label=f"{col} ({names.get(col, '?')})")
    ax.plot(df["time"], df["pac"] / 1000, color="black", lw=1, alpha=0.6, label="pac (AC total)")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d-%m %H:%M"))
    ax.set(ylabel="kW", title="Measured power per string")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=120)


def _settings(config_path: str) -> dict:
    p = Path(config_path)
    raw = yaml.safe_load(p.read_text()) if p.exists() else {}
    return (raw or {}).get("growatt", {}) or {}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Download Growatt MIN production data")
    p.add_argument("--start", required=True, help="YYYY-MM-DD")
    p.add_argument("--end", help="YYYY-MM-DD (default: same as start)")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--out", default="data/growatt")
    p.add_argument("--plot", help="save a per-string power chart to this PNG path")
    args = p.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else start
    settings = _settings(args.config)
    out_dir = Path(args.out)

    api = _connect()
    device_sn = _find_inverter(api, settings)
    download(api, device_sn, start, end, out_dir)

    if args.plot:
        names = settings.get("strings", {"ppv1": "east", "ppv2": "west"})
        plot_strings(load_downloaded(out_dir, start, end), names, args.plot)
        print(f"Saved {args.plot}")


if __name__ == "__main__":
    main()
