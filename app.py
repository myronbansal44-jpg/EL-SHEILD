from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

st.set_page_config(page_title="EL-SHIELD", page_icon="🌍", layout="wide")

st.title("🌍 EL-SHIELD")
st.subheader("AI-Powered Climate Intelligence & Early Response System")
st.write("Connecting global climate data with local community preparedness.")
st.divider()

data_folder = Path(__file__).parent / "data"
roni_path = data_folder / "roni_noaa.csv"
ludhiana_path = data_folder / "ludhiana_monthly_rainfall.csv"

latest_roni = 0.0

# --- STAGE 1: GLOBAL CLIMATE DATA (NOAA RONI) ---
try:
  roni = pd.read_csv(roni_path)
  roni["Date"] = pd.to_datetime(roni["Date"])

  st.header("Stage 1: Global Climate Data (NOAA RONI)")
  st.success("Real NOAA RONI data loaded successfully!")

  latest_row = roni.iloc[-1]
  latest_roni = float(latest_row["RONI"])

  col1, col2, col3 = st.columns(3)
  col1.metric("Latest RONI Value", f"{latest_roni:.2f}")
  col2.metric("Latest Season", f"{latest_row['SEAS']} {latest_row['YR']}")
  col3.metric("Total Records", f"{len(roni)}")

  fig = px.line(
      roni,
      x="Date",
      y="RONI",
      title="NOAA Relative Oceanic Niño Index (RONI) — 1958 to Present",
      labels={"RONI": "RONI Anomaly (°C)", "Date": "Year"},
  )
  fig.add_hline(
      y=0.5,
      line_dash="dash",
      line_color="red",
      annotation_text="El Niño (+0.5)",
  )
  fig.add_hline(
      y=-0.5,
      line_dash="dash",
      line_color="blue",
      annotation_text="La Niña (-0.5)",
  )
  st.plotly_chart(fig, use_container_width=True)

except FileNotFoundError:
  st.error(
      "Could not find data/roni_noaa.csv. Please run `python convert_roni.py`"
      " first."
  )

st.divider()

# --- STAGE 2: LOCAL LUDHIANA RAINFALL ---
st.header("Stage 2: Local Ludhiana Monthly Rainfall (2026)")
try:
  rain = pd.read_csv(ludhiana_path)
  rain["Date"] = pd.to_datetime(rain["Date"])
  rain["Month_Label"] = rain["Date"].dt.strftime("%b %Y")

  st.success("Ludhiana monthly rainfall data loaded successfully!")

  fig_rain = go.Figure()
  fig_rain.add_bar(
      x=rain["Month_Label"],
      y=rain["Actual_mm"],
      name="Actual Rainfall (mm)",
      marker_color="#1f77b4",
  )
  fig_rain.add_bar(
      x=rain["Month_Label"],
      y=rain["Normal_mm"],
      name="Normal Rainfall (mm)",
      marker_color="#aec7e8",
  )
  fig_rain.update_layout(
      barmode="group",
      title="Ludhiana: Actual vs. Normal Monthly Rainfall (mm)",
      xaxis_title="Month",
      yaxis_title="Rainfall (mm)",
  )
  st.plotly_chart(fig_rain, use_container_width=True)

  with st.expander("View Ludhiana Monthly Rainfall Table"):
    st.dataframe(rain, use_container_width=True)

except FileNotFoundError:
  st.error(
      "Could not find data/ludhiana_monthly_rainfall.csv. Please run `python"
      " make_monthly.py` first."
  )

st.divider()

# --- STAGE 3: LIVE LUDHIANA WEATHER (OPEN-METEO) ---
st.header("Stage 3: Live Ludhiana Weather (Open-Meteo)")
live_temp = 32
try:
  url = (
      "https://api.open-meteo.com/v1/forecast"
      "?latitude=30.9010&longitude=75.8573"
      "&current=temperature_2m,relative_humidity_2m,precipitation"
  )
  response = requests.get(url, timeout=10)
  response.raise_for_status()
  current = response.json()["current"]

  live_temp = float(current["temperature_2m"])
  live_humidity = float(current["relative_humidity_2m"])
  live_rain = float(current["precipitation"])

  w_col1, w_col2, w_col3 = st.columns(3)
  w_col1.metric("Live Temperature", f"{live_temp:.1f} °C")
  w_col2.metric("Humidity", f"{live_humidity:.0f}%")
  w_col3.metric("Current Rain", f"{live_rain:.1f} mm")
  st.success("Live Ludhiana weather updated from Open-Meteo!")

except Exception as e:
  st.warning(f"Could not fetch live weather right now: {e}")

st.divider() 
from plotly.subplots import make_subplots; merged = pd.merge(roni.assign(YR=roni["YR"].astype(int), Month=pd.to_datetime(roni["Date"]).dt.month)[["YR", "Month", "RONI"]], rain.assign(YR=rain["YR"].astype(int), Month=rain["Month"].astype(int))[["YR", "Month", "Month_Label", "Departure_Pct"]], on=["YR", "Month"]); fig_cmp = make_subplots(specs=[[{"secondary_y": True}]]); fig_cmp.add_trace(go.Bar(x=merged["Month_Label"], y=merged["Departure_Pct"], name="Rain % vs Normal"), secondary_y=False); fig_cmp.add_trace(go.Scatter(x=merged["Month_Label"], y=merged["RONI"], name="RONI", mode="lines+markers"), secondary_y=True); st.plotly_chart(fig_cmp, use_container_width=True)

# --- STAGE 4: LOCAL SENSOR SIMULATOR (ARDUINO SLIDERS) ---
st.caption("Hardware Ready (Simulated Mode) — Arduino Uno serial disabled")

p1, p2, p3 = st.columns(3)
if p1.button("Normal"):
  st.session_state.update(
      {"soil": 60, "water": 75, "temp": 30.0, "mode": "Normal"}
  )
if p2.button("Heatwave Watch"):
  st.session_state.update(
      {"soil": 35, "water": 45, "temp": 42.0, "mode": "Heatwave Watch"}
  )
if p3.button("Drought Alert"):
  st.session_state.update(
      {"soil": 18, "water": 25, "temp": 44.5, "mode": "Drought Alert"}
  )

soil = st.slider(
    "Soil Moisture (%)", 0, 100, st.session_state.get("soil", 60)
)
water = st.slider(
    "Water Level (%)", 0, 100, st.session_state.get("water", 75)
)
temp = st.slider(
    "Field Temp (°C)", 10.0, 50.0, st.session_state.get("temp", 30.0)
)

st.info(
    f"Active Mode: {st.session_state.get('mode', 'Custom')} | Soil: {soil}% |"
    f" Water: {water}% | Temp: {temp}°C"
)
st.header("Stage 4: Local Field Sensors (Ludhiana Prototype)")
st.write(
    "Move these sliders to simulate your Arduino Uno sensors (replace with USB"
    " serial later)."
)

s_col1, s_col2, s_col3 = st.columns(3)
temperature = s_col3.slider(
    "Air Temperature (°C)", 15, 50, int(round(live_temp))
)
key= "soil_slider" , "water_slider" , "temp_slider"

st.divider()

# --- STAGE 5: SMART WATER-SAVING DECISION (GREEN / YELLOW / RED) ---
st.header("Stage 5: Drought Alert & Water-Saving Action")

if soil < 25 or water < 20 or (
    temperature >= 42 and soil_moisture < 40
):
  st.error(
      "🔴 **RED — DROUGHT ALERT:** Buzzer ON | Stop normal watering | Send SMS"
      " / Punjabi Voice Alert"
  )
elif latest_roni >= 0.5 or soil_moisture < 45 or temperature >= 38:
  st.warning(
      "🟡 **YELLOW — WATCH MODE:** Timed Drip Irrigation ON | Monitor soil and"
      " tank closely"
  )
else:
  st.success(
      "🟢 **GREEN — SAFE:** Normal conditions | Water Pump OFF | Conserve energy"
  )
  