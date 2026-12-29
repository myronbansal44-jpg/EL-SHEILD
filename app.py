from datetime import datetime
import json
from pathlib import Path
import urllib.request

import altair as alt
import pandas as pd
import streamlit as st

try:
    import serial
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

st.set_page_config(page_title="EL-SHIELD", page_icon="🌍", layout="wide")

LOG_PATH = Path("alerts_log.csv")
RONI_PATH = Path("roni_noaa.csv")
RAIN_PATH = Path("ludhiana_monthly_rainfall.csv")


def clamp_0_100(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def temperature_score(
    temp_c: float, safe_max_c: float = 25.0, penalty_per_c: float = 4.0
) -> float:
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


def read_arduino_stage2(port: str, baud: int = 9600):
    """Reads Stage 2 sensors from Arduino #1 (Village A Hub). Format: W:90,S:85,T:24,R:Dry"""
    if not SERIAL_AVAILABLE:
        return None, "pyserial not installed (run: pip install pyserial)"
    try:
        with serial.Serial(port, baud, timeout=2) as ser:
            line = ser.readline().decode("utf-8", errors="ignore").strip()
        if not line:
            return None, "No data received from Arduino #1"
        data = {}
        for part in line.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                data[k.strip().upper()] = v.strip()
        return {
            "water_pct": int(float(data.get("W", 90))),
            "soil_pct": int(float(data.get("S", 85))),
            "temp_c": int(float(data.get("T", 24))),
            "rain": data.get("R", "Dry"),
        }, None
    except Exception as e:
        return None, str(e)


def send_arduino_cmd(port: str, command: str, baud: int = 9600):
    """Sends Stage 4 (ACT:OFF/DRIP/ALARM) or Stage 5 (TX:B,score,TIER) to Arduino #1."""
    if not SERIAL_AVAILABLE:
        return False, "pyserial not installed (run: pip install pyserial)"
    try:
        with serial.Serial(port, baud, timeout=2) as ser:
            ser.write((command.strip() + "\n").encode("utf-8"))
        return True, None
    except Exception as e:
        return False, str(e)


def log_alert(
    village: str, tier: str, score: float, alert_type: str, message: str
) -> None:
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
            {
                "village": "Village A",
                "water_pct": 90,
                "soil_pct": 85,
                "temp_c": 24,
                "mode": "live (Hub Arduino #1)",
            },
            {
                "village": "Village B",
                "water_pct": 50,
                "soil_pct": 45,
                "temp_c": 30,
                "mode": "LoRa RX (Arduino #2)",
            },
            {
                "village": "Village C",
                "water_pct": 20,
                "soil_pct": 25,
                "temp_c": 38,
                "mode": "preset (no Arduino)",
            },
        ]
    )


def highlight_tier(row):
    if row["tier"] == "Green":
        return ["background-color: #d4edda; color: #155724"] * len(row)
    elif row["tier"] == "Yellow":
        return ["background-color: #fff3cd; color: #856404"] * len(row)
    else:
        return ["background-color: #f8d7da; color: #721c24"] * len(row)


def _detect_date_col(df: pd.DataFrame):
    for c in df.columns:
        cl = c.strip().lower()
        if any(k in cl for k in ("date", "time", "month", "period", "ym")):
            parsed = pd.to_datetime(df[c], errors="coerce")
            if parsed.notna().sum() >= max(3, int(0.5 * len(df))):
                return c, parsed
    return None, None


def _coerce_numeric_cols(df: pd.DataFrame, date_col: str | None) -> list[str]:
    num_cols = []
    for c in df.columns:
        if c == date_col:
            continue
        cl = c.strip().lower()
        if cl in ("year", "yr", "id", "index", "date", "month"):
            continue
        if pd.api.types.is_numeric_dtype(df[c]):
            num_cols.append(c)
        else:
            coerced = pd.to_numeric(
                df[c]
                .astype(str)
                .str.strip()
                .replace(
                    {
                        "": None,
                        "NA": None,
                        "nan": None,
                        "None": None,
                        "-99.99": None,
                    }
                ),
                errors="coerce",
            )
            if coerced.notna().sum() >= max(3, int(0.3 * len(df))):
                df[c] = coerced
                num_cols.append(c)
    return num_cols


def get_latest_value(df: pd.DataFrame):
    work = df.copy()
    date_col, _ = _detect_date_col(work)
    num_cols = _coerce_numeric_cols(work, date_col)
    if not num_cols:
        num_cols = work.select_dtypes(include="number").columns.tolist()
    if not num_cols:
        return None, None
    col = num_cols[-1]
    series = work[col].dropna()
    val = round(float(series.iloc[-1]), 3) if not series.empty else None
    return col, val


def plot_full_csv(
    df: pd.DataFrame,
    chart_type: str = "line",
    height: int = 450,
    show_enso_thresholds: bool = False,
    wide_scroll: bool = False,
) -> None:
    plot_df = df.copy()
    date_col, parsed_dates = _detect_date_col(plot_df)
    num_cols = _coerce_numeric_cols(plot_df, date_col)
    if not num_cols:
        st.caption("No numeric columns found to graph.")
        return

    if date_col is not None:
        plot_df["_x_dt"] = parsed_dates
        plot_df = plot_df.dropna(subset=["_x_dt"]).sort_values("_x_dt")
        x_col, x_type, x_title = "_x_dt", "T", date_col
    else:
        non_num_cols = [c for c in plot_df.columns if c not in num_cols]
        if non_num_cols:
            x_col, x_type, x_title = non_num_cols[0], "N", non_num_cols[0]
        else:
            plot_df = plot_df.reset_index().rename(columns={"index": "row_idx"})
            x_col, x_type, x_title = "row_idx", "Q", "Index"

    if chart_type == "bar":
        melted_bar = plot_df.melt(
            id_vars=[x_col],
            value_vars=num_cols,
            var_name="series",
            value_name="value",
        )
        melted_bar["value"] = pd.to_numeric(melted_bar["value"], errors="coerce")
        melted_bar = melted_bar.dropna(subset=["value"])
        if melted_bar.empty:
            st.caption("No valid numeric values to plot.")
            return

        x_axis = (
            alt.Axis(labelAngle=-45, format="%Y-%m")
            if x_type == "T"
            else alt.Axis(labelAngle=-45)
        )
        bar_chart = (
            alt.Chart(melted_bar)
            .mark_bar()
            .encode(
                x=alt.X(f"{x_col}:{x_type}", title=x_title, axis=x_axis),
                y=alt.Y("value:Q", title="Rainfall"),
                color=alt.Color("series:N", title="Series"),
                tooltip=[
                    alt.Tooltip(f"{x_col}:{x_type}", title=x_title),
                    alt.Tooltip("series:N", title="Series"),
                    alt.Tooltip("value:Q", title="Value", format=".2f"),
                ],
            )
            .interactive()
        )
        if wide_scroll:
            chart_width = max(1200, len(plot_df) * 14)
            st.markdown('<div style="overflow-x:auto;">', unsafe_allow_html=True)
            st.altair_chart(
                bar_chart.properties(width=chart_width, height=height),
                use_container_width=False,
            )
            st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.altair_chart(
                bar_chart.properties(width="container", height=height),
                use_container_width=True,
            )
        return

    melted = plot_df.melt(
        id_vars=[x_col],
        value_vars=num_cols,
        var_name="series",
        value_name="value",
    )
    melted["value"] = pd.to_numeric(melted["value"], errors="coerce")
    melted = melted.dropna(subset=["value"])
    if show_enso_thresholds:
        in_range = melted[melted["value"].between(-10.0, 10.0)]
        if not in_range.empty:
            melted = in_range
    if melted.empty:
        st.caption("No valid numeric values to plot.")
        return

    if x_type == "T":
        melted["_x_plot"] = pd.to_datetime(melted[x_col]).dt.strftime("%Y-%m-%d")
        x_plot_col = "_x_plot"
        tick_vals = (
            melted[x_plot_col]
            .iloc[:: max(1, len(melted) // 14)]
            .tolist()
        )
        x_enc = alt.X(
            f"{x_plot_col}:O",
            title=x_title,
            axis=alt.Axis(labelAngle=-45, values=tick_vals),
        )
    else:
        x_plot_col = x_col
        x_enc = alt.X(
            f"{x_plot_col}:{x_type}", title=x_title, axis=alt.Axis(labelAngle=-45)
        )

    melted["legend_label"] = melted["series"].apply(lambda s: f"RONI ({s})")
    try:
        series_labels = melted["legend_label"].unique().tolist()
        domain = [*series_labels, "El Niño (+0.5)", "La Niña (-0.5)"]
        palette = ["#111827", "#0f766e", "#7c3aed", "#e11d48", "#2563eb"][
            : len(domain)
        ]
        color_scale = alt.Scale(domain=domain, range=palette)

        roni_line = (
            alt.Chart(melted)
            .mark_line(strokeWidth=2.4)
            .encode(
                x=x_enc,
                y=alt.Y(
                    "value:Q", title="RONI / Index", scale=alt.Scale(zero=False)
                ),
                detail="series:N",
                color=alt.Color(
                    "legend_label:N",
                    scale=color_scale,
                    legend=alt.Legend(title="Series & Thresholds"),
                ),
                tooltip=[
                    alt.Tooltip(
                        f"{x_plot_col}:O"
                        if x_type == "T"
                        else f"{x_plot_col}:{x_type}",
                        title=x_title,
                    ),
                    alt.Tooltip("series:N", title="Series"),
                    alt.Tooltip("value:Q", title="Value", format=".2f"),
                ],
            )
        )
        layers = [roni_line]
        if show_enso_thresholds:
            thresh_df = pd.DataFrame(
                [
                    {"y": 0.5, "legend_label": "El Niño (+0.5)"},
                    {"y": -0.5, "legend_label": "La Niña (-0.5)"},
                ]
            )
            ref_lines = (
                alt.Chart(thresh_df)
                .mark_rule(strokeDash=[6, 4], strokeWidth=2.2)
                .encode(
                    y="y:Q",
                    color=alt.Color(
                        "legend_label:N",
                        scale=color_scale,
                        legend=alt.Legend(title="Series & Thresholds"),
                    ),
                )
            )
            layers.append(ref_lines)

        st.altair_chart(
            alt.layer(*layers).properties(height=height).interactive(),
            use_container_width=True,
        )
    except Exception:
        fallback = melted.pivot_table(
            index=x_plot_col, columns="series", values="value"
        )
        st.line_chart(fallback, height=height, use_container_width=True)


@st.cache_data(ttl=600)
def fetch_ludhiana_weather():
    """Fetches live weather for Ludhiana, Punjab from Open-Meteo (no API key needed)."""
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        "latitude=30.9010&longitude=75.8573"
        "&current=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m"
        "&timezone=Asia/Kolkata"
    )
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data.get("current"), None
    except Exception as e:
        return None, str(e)


# Load CSVs up front
roni_df = pd.read_csv(RONI_PATH) if RONI_PATH.exists() else None
rain_df = pd.read_csv(RAIN_PATH) if RAIN_PATH.exists() else None
log_df = pd.read_csv(LOG_PATH) if LOG_PATH.exists() else None
ludhiana_weather, weather_err = fetch_ludhiana_weather()

st.title("🌍 EL-SHIELD: 5-Stage Climate & Village Alert System")
st.caption(
    "🌍 Serial View: Stage 1 (NOAA) → Stage 2 (Weather & Sensors) → "
    "Stage 3 (Dashboard & Live Ludhiana Weather) → Stage 4 (Water Action) → "
    "Stage 5 (LoRa Alerts & Relay)"
)

df = load_villages()

# Sidebar Controls (Village A = Hub Arduino #1)
st.sidebar.header("🌍 Stage 2 & 3: Village A (Hub) Live")
st.sidebar.caption(
    "Arduino #1 (Village A Hub): Stage 2 sensors, Stage 4 relay/buzzer, and Stage 5 LoRa TX."
)
input_mode = st.sidebar.radio(
    "Stage 2 Input Source", ["Demo Sliders", "Live Arduino (USB)"]
)
com_port = st.sidebar.text_input("Arduino #1 COM Port", value="COM3")

if input_mode == "Live Arduino (USB)":
    if st.sidebar.button("Read Sensors Now"):
        reading, err = read_arduino_stage2(com_port)
        if reading:
            st.session_state["a_live"] = reading
            st.sidebar.success(f"Connected to {com_port}")
        else:
            st.sidebar.error(f"USB Error: {err}")

    live = st.session_state.get(
        "a_live", {"water_pct": 90, "soil_pct": 85, "temp_c": 24, "rain": "Dry"}
    )
    a_water = live["water_pct"]
    a_soil = live["soil_pct"]
    a_temp = live["temp_c"]
    rain_status = live["rain"]
    mode_label = f"live ({com_port})"
else:
    a_water = st.sidebar.slider("Village A Water % (40%)", 0, 100, 90)
    a_soil = st.sidebar.slider("Village A Soil % (40%)", 0, 100, 85)
    a_temp = st.sidebar.slider("Village A Temp °C / DHT22 (20%)", 10, 50, 24)
    rain_status = st.sidebar.radio("Rain Sensor (Live Check)", ["Dry", "Raining"])
    mode_label = "live (Hub Demo)"

mask_a = df["village"] == "Village A"
df.loc[mask_a, ["water_pct", "soil_pct", "temp_c", "mode"]] = [
    a_water,
    a_soil,
    a_temp,
    mode_label,
]
df.loc[df["village"] == "Village B", "mode"] = "LoRa RX (Arduino #2)"
df.loc[df["village"] == "Village C", "mode"] = "preset (no Arduino)"

st.sidebar.divider()
st.sidebar.subheader("Separate Check (Not in 0–100 Score)")
el_nino = st.sidebar.selectbox(
    "🌍 El Niño Seasonal Outlook (RONI / Niño 3.4 / SOI)",
    ["Normal", "Watch", "El Niño Alert"],
)

# Score all villages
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
a_row = result_df[result_df["village"] == "Village A"].iloc[0]
b_row = result_df[result_df["village"] == "Village B"].iloc[0]

# Sidebar Alert Buttons
st.sidebar.divider()
selected_village = st.sidebar.selectbox(
    "Select village to test", df["village"].tolist()
)
if st.sidebar.button("Test Red Alert"):
    msg = "ਪਾਣੀ ਦੀ ਕਮੀ ਦਾ ਖ਼ਤਰਾ ਹੈ। ਪਾਣੀ ਦੀ ਵਰਤੋਂ ਸੰਭਾਲ ਕੇ ਕਰੋ।"
    st.error(f"TEST ALERT ({selected_village}): {msg}")
    log_alert(selected_village, "Red", 0, "TEST", msg)
    log_df = pd.read_csv(LOG_PATH) if LOG_PATH.exists() else None

if st.sidebar.button("Save Red Alerts to Log"):
    red_rows = result_df[result_df["tier"] == "Red"]
    if red_rows.empty:
        st.sidebar.info("No villages are currently in Red.")
    else:
        for _, r in red_rows.iterrows():
            log_alert(
                r["village"],
                r["tier"],
                r["score"],
                r["mode"].upper(),
                r["punjabi_alert"],
            )
        st.sidebar.success(f"Saved {len(red_rows)} Red alert(s) to alerts_log.csv")
        log_df = pd.read_csv(LOG_PATH) if LOG_PATH.exists() else None

# Real Values Strip
st.subheader("🌍 Live Real Values Summary (All 5 Stages)")
m1, m2, m3, m4, m5 = st.columns(5)

with m1:
    if roni_df is not None:
        r_col, r_val = get_latest_value(roni_df)
        st.metric(
            "🌍 Stage 1: NOAA RONI",
            f"{r_val}" if r_val is not None else "Loaded",
            f"{len(roni_df)} rows ({r_col})",
        )
    else:
        st.metric("🌍 Stage 1: NOAA RONI", "Missing", "Check roni_noaa.csv")

with m2:
    if rain_df is not None:
        rn_col, rn_val = get_latest_value(rain_df)
        st.metric(
            "Stage 2: Ludhiana Rain",
            f"{rn_val}" if rn_val is not None else "Loaded",
            f"Sensor: {rain_status}",
        )
    else:
        st.metric("Stage 2: Ludhiana Rain", rain_status, "Live Sensor")

with m3:
    if ludhiana_weather:
        st.metric(
            "Stage 3: Ludhiana Temp",
            f"{ludhiana_weather.get('temperature_2m')} °C",
            f"Hub A Score: {a_row['score']}/100",
        )
    else:
        st.metric(
            "Stage 3: Village A Score",
            f"{a_row['score']} / 100",
            f"Tier: {a_row['tier']}",
        )

with m4:
    short_action = (
        "Pump OFF"
        if a_row["tier"] == "Green"
        else ("Timed Drip" if a_row["tier"] == "Yellow" else "Stop Watering")
    )
    st.metric(
        "Stage 4: Water Action",
        short_action,
        f"W:{a_water}% S:{a_soil}% T:{a_temp}°C",
    )

with m5:
    alert_count = len(log_df) if log_df is not None else 0
    st.metric("Stage 5: Alerts Logged", f"{alert_count}", "LoRa Hub A → B")

st.divider()

# ==========================================================
# STAGE 1: GLOBAL CLIMATE DATA
# ==========================================================
st.header("🌍 Stage 1: Global Climate Data — NOAA CSV (Niño 3.4, RONI, SOI)")
st.info(f"🌍 **Seasonal Outlook (Separate Input):** {el_nino}")
if roni_df is not None:
    st.caption(
        f"Full timeline graph showing ALL {len(roni_df)} rows from `roni_noaa.csv`"
    )
    plot_full_csv(
        roni_df, chart_type="line", height=450, show_enso_thresholds=True
    )
    with st.expander("View latest NOAA RONI data rows"):
        st.dataframe(roni_df.tail(15), use_container_width=True)
else:
    st.warning("`roni_noaa.csv` not found in repository.")

st.divider()

# ==========================================================
# STAGE 2: WEATHER & FIELD SENSORS (Hub Arduino #1)
# ==========================================================
st.header("🌍 Stage 2: Weather (IMD + Open-Meteo Ludhiana) & Field Sensors")
s2_col1, s2_col2, s2_col3, s2_col4 = st.columns(4)
s2_col1.metric("Stored Water (40%)", f"{a_water}%")
s2_col2.metric("Soil Moisture (40%)", f"{a_soil}%")
s2_col3.metric("Temp / DHT22 (20%)", f"{a_temp} °C")
s2_col4.metric("Rain Sensor (Separate)", rain_status)

if rain_df is not None:
    st.caption(
        f"Full historical graph showing ALL {len(rain_df)} rows from `ludhiana_monthly_rainfall.csv`"
    )
    wide_rain_scroll = st.checkbox(
        "Wide horizontal scroll for Stage 2 rainfall graph", value=False
    )
    plot_full_csv(
        rain_df, chart_type="bar", height=500, wide_scroll=wide_rain_scroll
    )
    with st.expander("View latest Ludhiana rainfall data rows"):
        st.dataframe(rain_df.tail(15), use_container_width=True)
else:
    st.warning("`ludhiana_monthly_rainfall.csv` not found in repository.")

st.divider()

# ==========================================================
# STAGE 3: 1-PAGE DASHBOARD + LIVE LUDHIANA CITY WEATHER
# ==========================================================
st.header("🌍 Stage 3: 1-Page Streamlit Dashboard & Live Ludhiana City Weather")
st.subheader("Live Weather — Ludhiana, Punjab (Open-Meteo)")
if ludhiana_weather:
    w1, w2, w3, w4 = st.columns(4)
    w1.metric("Temperature", f"{ludhiana_weather.get('temperature_2m')} °C")
    w2.metric("Humidity", f"{ludhiana_weather.get('relative_humidity_2m')} %")
    w3.metric("Precipitation (Rain)", f"{ludhiana_weather.get('precipitation')} mm")
    w4.metric("Wind Speed", f"{ludhiana_weather.get('wind_speed_10m')} km/h")
    st.caption(
        f"Updated at: {ludhiana_weather.get('time')} IST  |  "
        "Coordinates: 30.9010°N, 75.8573°E"
    )
else:
    st.warning(
        f"Live Ludhiana weather unavailable offline ({weather_err}). "
        "Local sensor values are still active."
    )

st.subheader("Village Preparedness Scoring Formula & Ranking (0–100)")
st.latex(
    r"\text{Score} = (0.40 \times \text{Stored Water \%}) + "
    r"(0.40 \times \text{Soil Moisture \%}) + "
    r"(0.20 \times \text{Temp Score})"
)
st.caption(
    "Temp Score = 100 if Temp ≤ 25°C; decreases by 4 points for every 1°C above "
    "25°C (minimum 0)."
)

stage3_cols = [
    "village",
    "mode",
    "water_pct",
    "soil_pct",
    "temp_c",
    "score",
    "tier",
    "stage_4_action",
]
sorted_df = result_df.sort_values("score", ascending=True)
styled_df = sorted_df[stage3_cols].style.apply(highlight_tier, axis=1)
st.dataframe(styled_df, use_container_width=True, hide_index=True)

st.markdown("**Village Preparedness Score Graph (0–100)**")
st.bar_chart(
    sorted_df.set_index("village")["score"],
    height=320,
    use_container_width=True,
)

st.divider()

# ==========================================================
# STAGE 4: SMART WATER-SAVING ACTION (Village A Hub Arduino #1)
# ==========================================================
st.header("🌍 Stage 4: Smart Water-Saving Action (Village A Hub)")
c1, c2, c3 = st.columns(3)
c1.metric("Village A Score", f"{a_row['score']} / 100", f"Tier: {a_row['tier']}")
c2.metric("Recommended Action", a_row["stage_4_action"])
c3.metric("Live Inputs", f"W:{a_water}% | S:{a_soil}% | T:{a_temp}°C")

if a_row["tier"] == "Green":
    st.success(f"✅ **Green Tier (70–100):** {a_row['stage_4_action']}")
elif a_row["tier"] == "Yellow":
    st.warning(f"⚠️ **Yellow Tier (40–69):** {a_row['stage_4_action']}")
else:
    st.error(f"🚨 **Red Tier (0–39):** {a_row['stage_4_action']}")

act_cmd = (
    "ACT:OFF"
    if a_row["tier"] == "Green"
    else ("ACT:DRIP" if a_row["tier"] == "Yellow" else "ACT:ALARM")
)
if st.button(f"Send Stage 4 Action to Village A ({act_cmd})"):
    ok, err = send_arduino_cmd(com_port, act_cmd)
    if ok:
        st.success(f"Sent `{act_cmd}` to Arduino #1 ({com_port})")
    else:
        st.warning(f"USB offline or error: {err}")

st.divider()

# ==========================================================
# STAGE 5: COMMUNITY NOTIFICATION & LORA RELAY (Hub A -> B)
# ==========================================================
st.header("🌍 Stage 5: Community Notification, Punjabi Alerts & LoRa Relay")
st.info(
    "📡 **Hardware Layout:** Village A (Hub Arduino #1, LoRa TX) → "
    "Village B (Arduino #2, LoRa RX)  |  Village C (Dashboard only, no Arduino)."
)

lora_packet = f"TX:B,{int(b_row['score'])},{b_row['tier'].upper()}"
col_l1, col_l2 = st.columns([2, 1])
with col_l1:
    st.caption(f"Ready to send over LoRa (3.3V SX1278): `{lora_packet}`")
with col_l2:
    if st.button("Send LoRa Alert to Village B"):
        log_alert(
            "Village B", b_row["tier"], b_row["score"], "LORA_TX", lora_packet
        )
        ok, err = send_arduino_cmd(com_port, lora_packet)
        if ok:
            st.success(f"Sent over USB → LoRa: `{lora_packet}`")
        else:
            st.warning(f"Logged, but USB offline: {err}")
        log_df = pd.read_csv(LOG_PATH) if LOG_PATH.exists() else None

if b_row["tier"] == "Green":
    st.success(
        f"**Village B Status ({b_row['score']}/100):** {b_row['punjabi_alert']}  |  {b_row['stage_5_outputs']}"
    )
elif b_row["tier"] == "Yellow":
    st.warning(
        f"**Village B Alert ({b_row['score']}/100):** {b_row['punjabi_alert']}  |  {b_row['stage_5_outputs']}"
    )
else:
    st.error(
        f"**Village B Alert ({b_row['score']}/100):** {b_row['punjabi_alert']}  |  {b_row['stage_5_outputs']}"
    )

st.subheader("Offline Alert Log (`alerts_log.csv`)")
if log_df is not None:
    st.dataframe(log_df.iloc[::-1], use_container_width=True)
else:
    st.caption(
        "No alerts logged yet. Click 'Test Red Alert', 'Save Red Alerts to Log', or 'Send LoRa Alert to Village B'."
    )
    
