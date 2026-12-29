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
                    "legend_
                    
