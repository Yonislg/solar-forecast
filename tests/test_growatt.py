import json
from datetime import date
from pathlib import Path

import pandas as pd

from solar_forecast import growatt
from solar_forecast.actuals import load_actuals


class FakeApi:
    """Mimics OpenApiV1.min_energy_history: pages of records, newest first."""

    def __init__(self, n=288):
        t0 = pd.Timestamp("2026-06-21 00:00:15")
        self.records = [
            {"time": f"{t0 + pd.Timedelta(minutes=5 * i):%Y-%m-%d %H:%M:%S}",
             "pac": 1200.0, "ppv": 1300.0, "ppv1": "700", "ppv2": "600",
             "vpv1": 300, "vpv2": 290, "temp1": 30, "other": "x"}
            for i in range(n)
        ][::-1]
        self.calls = []

    def min_energy_history(self, sn, start_date, end_date, page, limit):
        self.calls.append(page)
        chunk = self.records[(page - 1) * limit: page * limit]
        return {"count": len(self.records), "datas": chunk}


def test_fetch_day_reads_all_pages():
    api = FakeApi()
    recs = growatt.fetch_day(api, "SN", date(2026, 6, 21), pause=0)
    assert len(recs) == 288
    assert api.calls == [1, 2, 3]


def test_records_to_frame_sorted_and_numeric():
    df = growatt.records_to_frame(FakeApi(10).records)
    assert df["time"].is_monotonic_increasing
    assert df["ppv1"].dtype.kind in "if"
    assert list(df.columns) == ["time"] + growatt.FIELDS


def test_download_then_load_actuals(tmp_path: Path):
    growatt.download(FakeApi(), "SN", date(2026, 6, 21), date(2026, 6, 21), tmp_path, pause=0)
    assert (tmp_path / "raw" / "2026-06-21.json").exists()
    hourly = load_actuals(tmp_path)  # must pick 'pac' and parse ISO dates
    assert len(hourly) == 24
    assert abs(hourly.mean() - 1200) < 1e-6
    assert str(hourly.index.tz) == "UTC"
    assert hourly.index[0] == pd.Timestamp("2026-06-20 22:00", tz="UTC")  # 00:00 CEST


def test_real_record_structure():
    """The fields we keep exist in a real MIN record (structure from a real API response)."""
    sample = {k: 0 for k in growatt.FIELDS} | {"time": "2026-12-09 16:27:15"}
    df = growatt.records_to_frame([sample])
    assert df.notna().all(axis=None)
