from datetime import datetime
import json
from pathlib import Path
import urllib.request

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="EL-SHIELD", page_icon="🌍", layout="wide")

# --- Custom Styling for Compact Cards (Stage 4 Inventions) ---
st.markdown(
    """
    <style>
    .el-card {
        padding: 1rem;
        border-radius: 10px;
        border: 1px solid #d0d7de;
        background-color: #f8fafc;
        margin-bottom: 0.75rem;
        height: 100%;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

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
    "🌍 Serial View: Stage 1 (NOAA) → Stage 2 (Weather & Sensors) → Stage 3 (Dashboard & Live Ludhiana Weather) → Stage 4 (Water Action & 4 Smart Inventions) → Stage 5 (LoRa Relay, Demand-Shift & Alerts)"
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

st.sidebar.divider()
st.sidebar.subheader("Stage 4 & 5: Inventions & LoRa Mesh")
network_online = st.sidebar.toggle("LoRa Mesh Link Online (Stage 5)", value=False)
village_vote_ration = st.sidebar.slider(
    "Demand-Shift Poll: Water Saving Target (%)", 0, 50, 20
)
show_diagram = st.sidebar.checkbox("Show Architecture Image (if uploaded)", value=False)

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

# Map Village B's live tier to the 4 Smart Inventions
b_tier_upper = b_row["tier"].upper()
if b_row["tier"] == "Green":
    valve_mode, flow_lpm = "NORMAL", 24.0
    crate_h, crate_priority = 48.0, "P3 (Standard Dispatch)"
    totem_alert, wet_bulb_c = "NORMAL", 24.5
    base_queued = 0
elif b_row["tier"] == "Yellow":
    valve_mode, flow_lpm = "RATIONED (PWM Duty)", 12.4
    crate_h, crate_priority = 14.5, "P1 (Dispatch First)"
    totem_alert, wet_bulb_c = "YELLOW ADVISORY", 29.1
    base_queued = 3
else:
    valve_mode, flow_lpm = "RESERVE ONLY", 4.2
    crate_h, crate_priority = 4.0, "P0 (Urgent Cold Storage)"
    totem_alert, wet_bulb_c = "RED STROBE + SIREN", 32.4
    base_queued = 7

queued_count = 0 if network_online else base_queued
sync_label = "SYNCED" if network_online else "OFFLINE QUEUE"

stage5_payload = {
    "pole_id": "HUB-A",
    "stage": 5,
    "tier": b_tier_upper,
    "village_b_score": int(b_row["score"]),
    "seq_no": 42,
    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "inventions": {
        "water_valve": {
            "id": "VLV-01",
            "mode": valve_mode,
            "flow_lpm": flow_lpm,
            "demand_shift_target_pct": village_vote_ration,
            "manual_bypass": "READY",
        },
        "food_tag": {
            "id": "CRT-19",
            "remaining_h": crate_h,
            "priority": crate_priority,
            "model": "Q10 Thermal-Decay",
        },
        "health_totem": {
            "id": "TTM-02",
            "alert": totem_alert,
            "wet_bulb_c": wet_bulb_c,
            "misting": b_row["tier"] != "Green",
        },
        "dead_drop": {
            "id": "DDR-08",
            "queued_receipts": queued_count,
            "synced": network_online,
            "storage": "Append-Only Hash Log",
        },
    },
}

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
    st.metric("Stage 5: Alerts Logged", f"{alert_count}", f"Mesh: {sync_label}")

if show_diagram:
    try:
        st.image("assets/el_shield_5stage.png", use_container_width=True)
    except Exception:
        st.info(
            "Diagram image not found at `assets/el_shield_5stage.png`. "
            "Upload it there anytime—the dashboard works fully without it."
        )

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
# STAGE 4: SMART WATER-SAVING ACTION + 4 NEW INVENTIONS
# ==========================================================
st.header("🌍 Stage 4: Smart Water-Saving Action, 16×2 LCD & 4 Smart Inventions")
st.code(
    f"16x2 LCD PREVIEW (Village B) |  SCORE: {b_row['score']}/100  [{b_row['tier'].upper()}]  |  {b_row['stage_4_action']}",
    language="text",
)
a1, a2, a3 = st.columns(3)
a1.success("**GREEN (70–100):** Pump OFF — Routine monitoring")
a2.warning("**YELLOW (40–69):** Timed Drip — Save water")
a3.error("**RED (0–39):** Buzzer + Stop Normal Watering")

st.subheader("4 Cross-Sector Physical Inventions (Live Tier-Synced)")
col_w, col_f, col_h, col_i = st.columns(4)

with col_w:
    st.markdown(
        f"""
        <div class='el-card'>
            <strong>1. Water — Smart Hydro-Ticket Valve</strong><br/>
            <small>12V/24V motorized valve + Hall-effect flow sensor + manual bypass</small><hr/>
            <b>Mode:</b> {valve_mode}<br/>
            <b>Flow Rate:</b> {flow_lpm} L/min<br/>
            <b>Demand-Shift Target:</b> {village_vote_ration}% saved<br/>
            <b>Node ID:</b> VLV-01
        </div>
        """,
        unsafe_allow_html=True,
    )

with col_f:
    st.markdown(
        f"""
        <div class='el-card'>
            <strong>2. Food — Spoilage-Clock Crate Tag</strong><br/>
            <small>E-ink/LED tag using Q10 thermal-time decay countdown</small><hr/>
            <b>Crate ID:</b> CRT-19<br/>
            <b>Shelf-Life Left:</b> {crate_h} hrs<br/>
            <b>Dispatch Priority:</b> {crate_priority}<br/>
            <b>Sync:</b> LoRa Beacon Scan
        </div>
        """,
        unsafe_allow_html=True,
    )

with col_h:
    st.markdown(
        f"""
        <div class='el-card'>
            <strong>3. Health — Wet-Bulb Shade Totem</strong><br/>
            <small>Psychrometric sensor, cooling mist/shade & RGB siren</small><hr/>
            <b>Wet-Bulb Temp:</b> {wet_bulb_c} °C<br/>
            <b>Alert State:</b> {totem_alert}<br/>
            <b>Misting:</b> {'ACTIVE' if b_row['tier'] != 'Green' else 'STANDBY'}<br/>
            <b>Node ID:</b> TTM-02
        </div>
        """,
        unsafe_allow_html=True,
    )

with col_i:
    st.markdown(
        f"""
        <div class='el-card'>
            <strong>4. Infrastructure — Dead-Drop Proof Receipt</strong><br/>
            <small>Append-only offline log, QR receipt & store-and-forward</small><hr/>
            <b>Link State:</b> {sync_label}<br/>
            <b>Queued Receipts:</b> {queued_count}<br/>
            <b>Reconciliation:</b> Idempotent Sync<br/>
            <b>Node ID:</b> DDR-08
        </div>
        """,
        unsafe_allow_html=True,
    )

st.divider()

# ==========================================================
# STAGE 5: COMMUNITY NOTIFICATION, LoRa POLES & OFFLINE RELAY
# ==========================================================
st.header("🌍 Stage 5: Community Notification, LoRa Relay Poles & Demand-Shift")
st.info(
    "📡 **Network Architecture:** 1 Hub Village (Internet / 4G) → Nearby Villages alerted offline via SX1278 LoRa radio relay."
)

p1, p2, p3 = st.columns(3)
p1.info(
    "**Hub Village A**\n\n"
    "12m Water Tank Roof Mast • SX1278 868/915MHz Gateway • Buzzer & Status LEDs"
)
p2.info(
    "**Spoke Village B**\n\n"
    "9m Solar LoRa Relay Pole • Offline Store-and-Forward Buffer"
)
p3.info(
    "**Spoke Village C**\n\n"
    "10.5m Canal Ridge Relay Pole • Mesh Hop Link to Hub A"
)

st.markdown(
    f"**Active Community Demand-Shift Poll:** Villagers voted to shift/save **{village_vote_ration}%** "
    "of peak water demand during Yellow/Red windows."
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

with st.expander("View Live Stage 5 LoRa JSON Payload"):
    st.code(json.dumps(stage5_payload, indent=2), language="json")

st.subheader("Offline Alert Log (`alerts_log.csv`)")
if log_df is not None:
    st.dataframe(log_df.iloc[::-1], use_container_width=True)
else:
    st.caption(
        "No alerts logged yet. Click 'Test Red Alert' or 'Save Red Alerts to Log' in the sidebar."
    )
    
