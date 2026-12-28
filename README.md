## EL-SHIELD: 5-Stage Climate & Village Alert System

EL-SHIELD combines seasonal climate baselines with live village preparedness scoring and offline-ready alerts on a single Streamlit dashboard (`app.py`):

- **Stage 1 — Global Climate Data:** Full-timeline graph from `roni_noaa.csv` (Niño 3.4, RONI, SOI) plus a separate seasonal outlook check.
- **Stage 2 — Weather & Field Sensors:** Historical rainfall from `ludhiana_monthly_rainfall.csv` (IMD + Open-Meteo Ludhiana), a separate rain sensor check, and live Village B inputs (stored water 40%, soil moisture 40%, temperature/DHT22 20%).
- **Stage 3 — 1-Page Dashboard & Live City Weather:** Real-time Ludhiana weather (Open-Meteo), USB/`pyserial`-ready Village B controls, Village A/C presets, and a 0–100 preparedness score chart.
- **Stage 4 — Smart Water-Saving Action:** 16×2 LCD preview and action tiers (**Green:** Pump OFF | **Yellow:** Timed Drip | **Red:** Buzzer + Stop Normal Watering).
- **Stage 5 — Community Notification & Offline Relay:** LED, buzzer, SMS, Punjabi voice alert, and Hub (4G) → offline radio relay status, logged with timestamps to `alerts_log.csv`.

### Run Locally
```bash
pip install streamlit pandas
streamlit run app.py
