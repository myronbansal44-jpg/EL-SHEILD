from datetime import datetime
import json
from pathlib import Path
import urllib.request

import altair as alt
import pandas as pd
import streamlit as st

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
                "mode": "preset",
            },
            {
                "village": "Village B",
                "water_pct": 50,
                "soil_pct": 45,
                "temp_c": 30,
                "mode": "preset",
            },
            {
                "village": "Village C",
                "water_pct": 20,
                "soil_pct": 25,
                "temp_c": 38,
                "mode": "preset",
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
                    {"": None, "NA": None, "nan": None, "None": None, "-99.99": None}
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
                y=alt.Y("value:Q", title="RONI / Index", scale=alt.Scale(zero=False)),
                detail="series:N",
                color=alt.Color(
                    "legend_label:N",
                    scale=color_scale,
                    legend=alt.Legend(title="Series & Thresholds"),
                ),
                tooltip=[
                    alt.Tooltip(
                        f"{x_plot_col}:O" if x_type == "T" else f"{x_plot_col}:{x_type}",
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
        fallback = melted.pivot_table(index=x_plot_col, columns="series", values="value")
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
    "🌍 Serial View: Stage 1 (NOAA) → Stage 2 (Weather & Sensors) → Stage 3 (Dashboard & Live Ludhiana Weather) → Stage 4 (Water Action) → Stage 5 (Alerts & Relay)"
)

df = load_villages()

# Sidebar Controls
st.sidebar.header("🌍 Stage 2 & 3: Village B Live Demo")
st.sidebar.caption(
    "Sliders simulate Arduino Uno USB (`pyserial`) readings: Soil, DHT22 Temp & Water Level."
)
b_water = st.sidebar.slider("Village B Water % (40%)", 0, 100, 50)
b_soil = st.sidebar.slider("Village B Soil % (40%)", 0, 100, 45)
b_temp = st.sidebar.slider("Village B Temp °C / DHT22 (20%)", 10, 50, 30)

mask = df["village"] == "Village B"
df.loc[mask, ["water_pct", "soil_pct", "temp_c", "mode"]] = [
    b_water,
    b_soil,
    b_temp,
    "live (USB/demo)",
]

st.sidebar.divider()
st.sidebar.subheader("Separate Checks (Not in 0–100 Score)")
rain_status = st.sidebar.radio("Rain Sensor (Live Check)", ["Dry", "Raining"])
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
            f"Score: {b_row['score']}/100",
        )
    else:
        st.metric(
            "Stage 3: Village B Score",
            f"{b_row['score']} / 100",
            f"Tier: {b_row['tier']}",
        )
with m4:
    short_action = (
        "Pump OFF"
        if b_row["tier"] == "Green"
        else ("Timed Drip" if b_row["tier"] == "Yellow" else "Stop Watering")
    )
    st.metric(
        "Stage 4: Water Action",
        short_action,
        f"W:{b_water}% S:{b_soil}% T:{b_temp}°C",
    )
with m5:
    alert_count = len(log_df) if log_df is not None else 0
    st.metric("Stage 5: Alerts Logged", f"{alert_count}", "Hub 4G + Offline Relay")

st.divider()

# ==========================================================
# STAGE 1: GLOBAL CLIMATE DATA
# ==========================================================
st.header("🌍 Stage 1: Global Climate Data — NOAA CSV (Niño 3.4, RONI, SOI)")
st.info(f"🌍 **Seasonal Outlook (Separate Input):** {el_nino}")
if roni_df is not None:
    st.caption(f"Full timeline graph showing ALL {len(roni_df)} rows from `roni_noaa.csv`")
    plot_full_csv(
        roni_df, chart_type="line", height=450, show_enso_thresholds=True
    )
    with st.expander("View latest NOAA RONI data rows"):
        st.dataframe(roni_df.tail(15), use_container_width=True)
else:
    st.warning("`roni_noaa.csv` not found in repository.")

st.divider()

# ==========================================================
# STAGE 2: WEATHER & FIELD SENSORS
# ==========================================================
st.header("🌍 Stage 2: Weather (IMD + Open-Meteo Ludhiana) & Field Sensors")
s2_col1, s2_col2, s2_col3, s2_col4 = st.columns(4)
s2_col1.metric("Stored Water (40%)", f"{b_water}%")
s2_col2.metric("Soil Moisture (40%)", f"{b_soil}%")
s2_col3.metric("Temp / DHT22 (20%)", f"{b_temp} °C")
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
        f"Updated at: {ludhiana_weather.get('time')} IST  |  Coordinates: 30.9010°N, 75.8573°E"
    )
else:
    st.warning(
        f"Live Ludhiana weather unavailable offline ({weather_err}). Local sensor values are still active."
    )

st.subheader("Village Preparedness Table (USB/`pyserial` Ready + Simulated Villages)")
styled_df = result_df.style.apply(highlight_tier, axis=1)
st.dataframe(styled_df, use_container_width=True)

st.markdown("**Village Preparedness Score Graph (0–100)**")
st.bar_chart(
    result_df.set_index("village")["score"], height=320, use_container_width=True
)

st.divider()

# ==========================================================
# STAGE 4: SMART WATER-SAVING ACTION
# ==========================================================
import pandas as pd
import streamlit as st

st.subheader("Stage 4: Village Water-Preparedness Scoring")

# 1. Show the formula clearly on the dashboard
st.latex(
    r"\text{Score} = (0.40 \times \text{Stored Water \%}) + (0.40 \times \text{Soil Moisture \%}) + (0.20 \times \text{Temp Score})"
)
st.caption(
    "Temp Score = 100 if Temp ≤ 25°C; decreases by 5 points for every 1°C above 25°C (minimum 0)."
)


# 2. Scoring & tier function
def calculate_score(water_pct: float, soil_pct: float, temp_c: float) -> float:
    temp_score = max(0.0, 100.0 - max(0.0, temp_c - 25.0) * 5.0)
    return round(0.40 * water_pct + 0.40 * soil_pct + 0.20 * temp_score, 1)


def get_tier(score: float) -> tuple[str, str]:
    if score >= 70:
        return "GREEN", "Pump OFF / Routine"
    elif score >= 40:
        return "YELLOW", "Timed Drip / Save Water"
    else:
        return "RED", "Stop Watering / Shortage Alert"


# 3. Village data (replace with your sidebar sliders or live CSV/sensor values)
villages = [
    {"Village": "Village A", "Stored Water %": 78, "Soil Moisture %": 65, "Temp °C": 24},
    {"Village": "Village B", "Stored Water %": 45, "Soil Moisture %": 38, "Temp °C": 30},
    {"Village": "Village C", "Stored Water %": 25, "Soil Moisture %": 20, "Temp °C": 34},
]

# 4. Calculate scores & build sorted ranking table
rows = []
for v in villages:
    score = calculate_score(v["Stored Water %"], v["Soil Moisture %"], v["Temp °C"])
    tier, action = get_tier(score)
    rows.append({
        **v,
        "Score (0–100)": score,
        "Status": tier,
        "Recommended Action": action,
    })

df_scores = pd.DataFrame(rows).sort_values("Score (0–100)", ascending=True)

st.dataframe(df_scores, use_container_width=True, hide_index=True)

# 5. Quick visual bar chart
st.bar_chart(df_scores.set_index("Village")["Score (0–100)"])

# ==========================================================
# STAGE 5: COMMUNITY NOTIFICATION & OFFLINE RELAY
# ==========================================================
st.header("🌍 Stage 5: Community Notification, Punjabi Alerts & Offline Relay")
st.info(
    "📡 **Network Architecture:** 1 Hub Village (Internet / 4G) → Nearby Villages alerted offline via local radio relay."
)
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
        "No alerts logged yet. Click 'Test Red Alert' or 'Save Red Alerts to Log' in the sidebar."
    )
    
