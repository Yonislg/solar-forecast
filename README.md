# solar-forecast

An app to predict rooftop solar output, and advise on the best times to use household appliances.

It forecasts the production of your panels for the next days, at 15-minute
resolution, so you can plan when to run the dishwasher, washing machine and dryer.

Version 1: setup + production forecast. Planned next: base-load forecast, appliance
scheduler (day/night tariff), calibration against real production data.

## How it works

1. **Setup** – `config.yaml`: address (looked up via [PDOK](https://www.pdok.nl/)) or
   coordinates, plus one entry per roof face: tilt, azimuth, kWp, optional inverter limit.
2. **Weather** – 15-minute irradiance (GHI, DNI, DHI), temperature and wind from
   [Open-Meteo](https://open-meteo.com/) (free, no API key).
3. **Model** – [pvlib](https://pvlib-python.readthedocs.io/):
   sun position → Perez transposition onto each roof face → incidence-angle losses →
   cell temperature (SAPM) → PVWatts DC → system losses → inverter (with clipping).
4. **Output** – daily kWh and peak, an hourly table, optional PNG chart and CSV.

## Usage

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml   # edit with your roof and panels
python -m solar_forecast --days 2 --plot forecast.png --csv forecast.csv
```

Run tests with `pytest`.

## Limitations (v1)

- No shading yet (trees, neighbours, chimneys) – forecasts are optimistic for shaded roofs.
- Roof geometry is entered by hand; automatic extraction from 3D BAG / AHN is planned.
- Single deterministic forecast; no uncertainty band yet.

## Evaluating against real production

Export your production history (e.g. from the Growatt portal, 5-minute power data)
as CSV/Excel into a folder, then:

```bash
python -m solar_forecast.evaluate --actuals data/growatt/
```

This compares the model with your measurements using two weather sources:

- **observed** – satellite irradiance + reanalysis temperature: shows the error of the
  PV model itself.
- **day-ahead** – the forecast as it stood ~24 h earlier (archived from 2024): the
  error you get in practice when planning.

The report shows bias and daily/hourly errors, the effect of switching off individual
model steps (Perez, IAM, temperature, clipping), errors by sky condition and month, and
the actual/model ratio per hour on clear days, where shading shows up as dips.
Output: `evaluation/comparison_hourly.csv`, `daily_scatter.png`, `daily_timeseries.png`.

Columns are auto-detected; if that fails use `--time-col`, `--power-col` or
`--energy-col` (with `--energy-cumulative` for a running daily total).

## Downloading Growatt data

For a Growatt MIN inverter with an API token (put it in `.env` as `GROWATT_API_TOKEN`):

```bash
python -m solar_forecast.growatt --start 2026-12-01 --end 2026-12-08 --plot strings.png
```

This saves one CSV per day in `data/growatt/` (5-minute AC power, DC power and voltage
per string, inverter temperature, in local time) plus the full API records in
`data/growatt/raw/`. Days already downloaded are skipped. `--plot` draws the power per
string, to check which string belongs to which roof face (`growatt.strings` in
`config.yaml`). The evaluation reads these files directly:
`python -m solar_forecast.evaluate --actuals data/growatt/`.
