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
