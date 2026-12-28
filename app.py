from datetime import datetime
from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title="EL-SHIELD", layout="wide")

LOG_PATH = Path("alerts_log.csv")
RONI_PATH = Path("roni_noaa.csv")
RAIN_PATH = Path("ludhiana_monthly_rainfall.csv")


def clamp_0_100(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def temperature_score(temp_c: float, safe_max_c: float = 25.0, penalty_per_c: float = 4.0) -> float:
    if temp_c <= safe_max_c:
        return 100.0
    return clamp_0_100(100.0 - (temp_c - safe_max_c) * penalty_per_c)


def score_village(water_pct: float, soil_pct: float, temp_c: float) -> dict:
    water_s = clamp_0_100(water_pct)
    soil_s = clamp_0_100(soil_pct)
    temp_s = temperature_score(temp_c)

    total_score = round(0.40 * water_s + 0.40 * soil_s + 0.20 * temp_s)

    if total_score >= 70:
        tier = "Green"
        action = "Pump OFF (Routine monitoring)"
        notify = "Green LED | LCD Normal | Relay: Standby"
        status = "Routine monitoring"
    elif total_score >= 40:
        tier = "Yellow"
        action = "Timed Drip (Save water)"
        notify = "Yellow LED | SMS + Punjabi Voice Alert | Offline Radio Relay"
        status = "ਪਾਣੀ ਬਚਾਓ! ਸਿੰਚਾਈ ਸਮਝਦਾਰੀ ਨਾਲ ਕਰੋ।"
    else:
        tier = "Red"
        action = "Buzzer + Stop Normal Watering"
        notify = "Red LED + Buzzer | SMS + Punjabi Voice Alert | Offline Radio Relay"
        status = "ਪਾਣੀ ਦੀ ਕਮੀ ਦਾ ਖ਼ਤਰਾ ਹੈ। ਪਾਣੀ ਦੀ ਵਰਤੋਂ ਸੰਭਾਲ ਕੇ ਕਰੋ।"

    return {
        "water_score": water_s,
        "soil_score": soil_s,
        "temp_score": temp_s,
        "score": total_score,
        "tier": tier,
        "action": action,
        "notify": notify,
        "status": status,
    }


def log_alert(village: str, tier: str, score: float, alert_type: str, message: str) -> None:
    new_row = pd.DataFrame(
        [
            {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "village": village,
                "tier": tier,
                "score": score,
                "type": alert_type,
                "message": message,
            }
        ]
    )
    if LOG_PATH.exists():
        new_row.to_csv(LOG_PATH, mode="a", header=False, index=False)
    else:
        new_row.to_csv(LOG_PATH, index=False)


def load_villages() -> pd.DataFrame:
    csv_path = Path("villages.csv")
    if csv_path.exists():
        return pd.read_csv(csv_path)
    return pd.DataFrame(
        [
            {"village": "Village A", "water_pct": 90, "soil_pct": 85, "temp_c": 24, "mode": "preset"},
            {"village": "Village B", "water_pct": 50, "soil_pct": 45, "temp_c": 30, "mode": "preset"},
            {"village": "Village C", "water_pct": 20, "soil_pct": 25, "temp_c": 38, "mode": "preset"},
        ]
    )


def highlight_tier(row):
    if row["tier"] == "Green":
        return ["background-color: #d4edda; color: #155724"] * len(row)
    elif row["tier"] == "Yellow":
        return ["background-color: #fff3cd; color: #856404"] * len(row)
    else:
        return ["background-color: #f8d7da; color: #721c24"] * len(row)


def plot_csv_trend(df: pd.DataFrame, chart_type: str = "line", tail_n: int = 24) -> None:
    """Safely plots numeric columns from any CSV without needing hardcoded column names."""
    recent = df.tail(tail_n).copy()
    num_cols = recent.select_dtypes(include="number").columns.tolist()
    if not num_cols:
        st.caption("No numeric columns found to graph.")
        return

    # Use first non-numeric column (like Date/Month) as index if available
    non_num_cols = [c for c in recent.columns if c not in num_cols]
    if non_num_cols:
        recent = recent.set_index(non_num_cols[0])

    # Avoid plotting Year as a big bar alongside rainfall/RONI
    plot_cols = [c for c in num_cols if c.lower() not in ("year", "yr", "id")]
    if not plot_cols:
        plot_cols = num_cols

    if chart_type == "bar":
        st.bar_chart(recent[plot_cols], use_container_width=True)
    else:
        st.line_chart(recent[plot_cols], use_container_width=True)


st.title("EL-SHIELD: 5-Stage Climate & Village Alert System")
st.caption(
    "Stage 1: NOAA (Niño 3.4, RONI, SOI)  |  Stage 2: IMD + Open-Meteo (Ludhiana) & Field Sensors  |  "
    "Stage 3: 1-Page Dashboard (USB/pyserial ready)  |  Stage 4: Smart Water-Saving Action  |  "
    "Stage 5: LEDs, Buzzer, SMS, Punjabi Voice & Offline Radio Relay"
)

df = load_villages()

# Sidebar Controls
st.sidebar.header("Stage 2 & 3: Village B Live Demo")
st.sidebar.caption("Sliders simulate Arduino Uno USB (`pyserial`) readings: Soil, DHT22 Temp & Water Level.")
b_water = st.sidebar.slider("Village B Water % (40%)", 0, 100, 50)
b_soil = st.sidebar.slider("Village B Soil % (40%)", 0, 100, 45)
b_temp = st.sidebar.slider("Village B Temp °C / DHT22 (20%)", 10, 50, 30)
mask = df["village"] == "Village B"
df.loc[mask, ["water_pct", "soil_pct", "temp_c", "mode"]] = [b_water, b_soil, b_temp, "live (USB/demo)"]

st.sidebar.divider()
st.sidebar.subheader("Separate Checks (Not in 0–100 Score)")
rain_status = st.sidebar.radio("Rain Sensor (Live Check)", ["Dry", "Raining"])
el_nino = st.sidebar.selectbox("El Niño Seasonal Outlook (RONI / Niño 3.4 / SOI)", ["Normal", "Watch", "El Niño Alert"])

# Top Row: Separate Inputs + Hub Status
top_col1, top_col2, top_col3 = st.columns(3)
with top_col1:
    if rain_status == "Raining":
        st.info("🌧️ **Rain Sensor:** Raining (Live Check)")
    else:
        st.info("☀️ **Rain Sensor:** Dry (Live Check)")
with top_col2:
    if el_nino == "El Niño Alert":
        st.warning("🌍 **Stage 1 Outlook:** El Niño Alert (Separate Input)")
    else:
        st.info(f"🌍 **Stage 1 Outlook:** {el_nino} (Separate Input)")
with top_col3:
    st.success("📡 **Stage 5 Network:** 1 Hub Village (4G) + Offline Radio Relay")

# Main Table: Stages 3, 4 & 5 Combined
st.subheader("Stages 3–5: Live Village Smart Pole Alerts & Water-Saving Actions")
scored_rows = []
for _, row in df.iterrows():
    res = score_village(row["water_pct"], row["soil_pct"], row["temp_c"])
    scored_rows.append(
        {
            "village": row["village"],
            "mode": row["mode"],
            "water_pct": row["water_pct"],
            "soil_pct": row["soil_pct"],
            "temp_c": row["temp_c"],
            "score": res["score"],
            "tier": res["tier"],
            "stage_4_action": res["action"],
            "stage_5_outputs": res["notify"],
            "punjabi_alert": res["status"],
        }
    )

result_df = pd.DataFrame(scored_rows)

st.sidebar.divider()
selected_village = st.sidebar.selectbox("Select village to test", df["village"].tolist())
if st.sidebar.button("Test Red Alert"):
    msg = "ਪਾਣੀ ਦੀ ਕਮੀ ਦਾ ਖ਼ਤਰਾ ਹੈ। ਪਾਣੀ ਦੀ ਵਰਤੋਂ ਸੰਭਾਲ ਕੇ ਕਰੋ।"
    st.error(f"TEST ALERT ({selected_village}): {msg}")
    log_alert(selected_village, "Red", 0, "TEST", msg)

if st.sidebar.button("Save Red Alerts to Log"):
    red_rows = result_df[result_df["tier"] == "Red"]
    if red_rows.empty:
        st.sidebar.info("No villages are currently in Red.")
    else:
        for _, r in red_rows.iterrows():
            log_alert(r["village"], r["tier"], r["score"], r["mode"].upper(), r["punjabi_alert"])
        st.sidebar.success(f"Saved {len(red_rows)} Red alert(s) to alerts_log.csv")

styled_df = result_df.style.apply(highlight_tier, axis=1)
st.dataframe(styled_df, use_container_width=True)

# 16x2 LCD Preview for Village B
b_row = result_df[result_df["village"] == "Village B"].iloc[0]
st.code(
    f"16x2 LCD PREVIEW (Village B) |  SCORE: {b_row['score']}/100  [{b_row['tier'].upper()}]  |  {b_row['stage_4_action']}",
    language="text",
)

# NEW: Live Score Bar Chart
st.markdown("**Village Preparedness Score Graph (0–100)**")
st.bar_chart(result_df.set_index("village")["score"], use_container_width=True)

# Side-by-Side Climate & Rainfall Baseline Data + Graphs (Stages 1 & 2)
st.divider()
st.subheader("Stages 1–2: Global Climate & Local Weather Baseline Data & Graphs")
data_col1, data_col2 = st.columns(2)

with data_col1:
    st.markdown("**Stage 1: Global Climate Data — NOAA CSV (Niño 3.4, RONI, SOI)**")
    if RONI_PATH.exists():
        roni_df = pd.read_csv(RONI_PATH)
        st.caption(f"Loaded `roni_noaa.csv` ({len(roni_df)} rows — graph shows latest 24)")
        plot_csv_trend(roni_df, chart_type="line", tail_n=24)
        st.dataframe(roni_df.tail(5), use_container_width=True)
    else:
        st.warning("`roni_noaa.csv` not found in repository.")

with data_col2:
    st.markdown("**Stage 2: Weather Data — IMD + Open-Meteo (Ludhiana Rainfall)**")
    if RAIN_PATH.exists():
        rain_df = pd.read_csv(RAIN_PATH)
        st.caption(f"Loaded `ludhiana_monthly_rainfall.csv` ({len(rain_df)} rows — graph shows latest 24)")
        plot_csv_trend(rain_df, chart_type="bar", tail_n=24)
        st.dataframe(rain_df.tail(5), use_container_width=True)
    else:
        st.warning("`ludhiana_monthly_rainfall.csv` not found in repository.")

# Alert Log at Bottom
st.divider()
st.subheader("Stage 5: Offline Alert Log (`alerts_log.csv`)")
if LOG_PATH.exists():
    log_df = pd.read_csv(LOG_PATH)
    st.dataframe(log_df.iloc[::-1], use_container_width=True)
else:
    st.caption("No alerts logged yet. Click 'Test Red Alert' or 'Save Red Alerts to Log' in the sidebar.")
    
