"""Load measured production (e.g. a Growatt export) into hourly average AC power."""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

_POWER_HINTS = ("pac", "power", "vermogen", "output power")
_ENERGY_HINTS = ("eac", "energy", "kwh", "opbrengst")


def _read(path: Path) -> list[pd.DataFrame]:
    if path.is_dir():
        frames = []
        for p in sorted(path.iterdir()):
            if p.suffix.lower() in (".csv", ".xlsx", ".xls"):
                frames += _read(p)
        return frames
    if path.suffix.lower() in (".xlsx", ".xls"):
        # Portal exports often have a few title rows above the header: find it.
        raw = pd.read_excel(path, header=None)
        header_row = next(
            (i for i, row in raw.head(20).iterrows()
             if any(isinstance(v, str) and re.search(r"time|tijd|date|datum", v, re.I) for v in row)),
            0,
        )
        return [pd.read_excel(path, header=header_row)]
    return [pd.read_csv(path, sep=None, engine="python")]


def _find_col(df: pd.DataFrame, hints, given: str | None) -> str | None:
    if given:
        return given
    for c in df.columns:
        if any(h in str(c).lower() for h in hints):
            return c
    return None


def load_actuals(path: str | Path, tz: str = "Europe/Amsterdam",
                 time_col: str | None = None, power_col: str | None = None,
                 energy_col: str | None = None, energy_cumulative: bool = False,
                 dayfirst: bool = True) -> pd.Series:
    """Return hourly mean AC power (W), UTC-indexed by period start.

    Accepts one CSV/Excel file or a folder of them. Columns are auto-detected
    (a time column plus a power column in W, or an energy column in kWh);
    override with time_col / power_col / energy_col if detection fails.
    energy_cumulative: energy column is a running total (e.g. 'today so far').
    """
    frames = _read(Path(path))
    if not frames:
        raise ValueError(f"No CSV/Excel files found in {path}")
    df = pd.concat(frames, ignore_index=True)

    tcol = time_col or next((c for c in df.columns
                             if re.search(r"time|tijd|date|datum", str(c), re.I)), df.columns[0])
    # ISO dates (YYYY-MM-DD, as written by growatt.py) first; otherwise day-first.
    t = pd.to_datetime(df[tcol], format="ISO8601", errors="coerce")
    if t.isna().mean() > 0.5:
        t = pd.to_datetime(df[tcol], dayfirst=dayfirst, errors="coerce")
    if t.dt.tz is None:
        t = t.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT")
    df = df.assign(_t=t.dt.tz_convert("UTC")).dropna(subset=["_t"])
    df = df.sort_values("_t").drop_duplicates("_t").set_index("_t")

    pcol = None if energy_col else _find_col(df, _POWER_HINTS, power_col)
    if pcol is not None:
        p = pd.to_numeric(df[pcol], errors="coerce").clip(lower=0)
        # Samples are instants: average them per hour (period-start labels).
        out = p.resample("1h").mean()
    else:
        ecol = _find_col(df, _ENERGY_HINTS, energy_col)
        if ecol is None:
            raise ValueError(f"No power or energy column found. Columns: {list(df.columns)}")
        e = pd.to_numeric(df[ecol], errors="coerce")
        if energy_cumulative:
            e = e.diff()
            e[e < 0] = 0  # counter reset (new day)
        # kWh per interval -> sum per hour -> average W over that hour
        out = e.resample("1h").sum(min_count=1) * 1000
    out.name = "actual_w"
    return out
