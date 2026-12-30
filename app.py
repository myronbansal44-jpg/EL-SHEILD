import json
from datetime import datetime
import streamlit as st

# --- Page Setup ---
st.set_page_config(
    page_title="EL-SHIELD | 5-Stage Climate & Village Alert System",
    page_icon="🛡️",
    layout="wide",
)

# --- Custom Styling for Compact Cards & Badges ---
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
    .badge-green {
        background: #16a34a; color: white; padding: 3px 10px;
        border-radius: 12px; font-size: 0.85rem; font-weight: 600;
    }
    .badge-yellow {
        background: #eab308; color: #111827; padding: 3px 10px;
        border-radius: 12px; font-size: 0.85rem; font-weight: 600;
    }
    .badge-red {
        background: #dc2626; color: white; padding: 3px 10px;
        border-radius: 12px; font-size: 0.85rem; font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- Sidebar Simulation Controls ---
st.sidebar.title("⚙️ EL-SHIELD Controls")
selected_tier = st.sidebar.selectbox(
    "Alert Tier (Stage 3 Trigger)",
    ["GREEN", "YELLOW", "RED"],
    index=1,
)
network_online = st.sidebar.toggle("LoRa Mesh Link Online (Stage 5)", value=False)
village_vote_ration = st.sidebar.slider(
    "Demand-Shift Poll: Water Saving Target (%)", 0, 50, 20
)
show_diagram = st.sidebar.checkbox("Show Architecture Image (if uploaded)", value=False)

# --- Preset Telemetry & Invention States ---
tier_presets = {
    "GREEN": {
        "score": 90,
        "badge_class": "badge-green",
        "noaa_roni": "+0.2 °C",
        "noaa_status": "Neutral",
        "temp_c": 13.4,
        "humidity": 63,
        "soil_moisture": 48,
        "water_level_cm": 185,
        "rain_mm": 0.0,
        "valve_mode": "NORMAL",
        "flow_lpm": 24.0,
        "crate_remaining_h": 48.0,
        "crate_priority": "P3 (Standard Dispatch)",
        "totem_alert": "NORMAL",
        "wet_bulb_c": 24.5,
        "dead_drop_queued": 0,
    },
    "YELLOW": {
        "score": 62,
        "badge_class": "badge-yellow",
        "noaa_roni": "+0.8 °C",
        "noaa_status": "El Niño Watch",
        "temp_c": 29.8,
        "humidity": 68,
        "soil_moisture": 31,
        "water_level_cm": 132,
        "rain_mm": 0.0,
        "valve_mode": "RATIONED (PWM Duty)",
        "flow_lpm": 12.4,
        "crate_remaining_h": 14.5,
        "crate_priority": "P1 (Dispatch First)",
        "totem_alert": "YELLOW ADVISORY",
        "wet_bulb_c": 29.1,
        "dead_drop_queued": 3,
    },
    "RED": {
        "score": 34,
        "badge_class": "badge-red",
        "noaa_roni": "+1.6 °C",
        "noaa_status": "Strong El Niño Alert",
        "temp_c": 41.2,
        "humidity": 71,
        "soil_moisture": 18,
        "water_level_cm": 84,
        "rain_mm": 0.0,
        "valve_mode": "RESERVE ONLY",
        "flow_lpm": 4.2,
        "crate_remaining_h": 4.0,
        "crate_priority": "P0 (Urgent Cold Storage)",
        "totem_alert": "RED STROBE + SIREN",
        "wet_bulb_c": 32.4,
        "dead_drop_queued": 7,
    },
}

state = tier_presets[selected_tier]
queued_count = 0 if network_online else state["dead_drop_queued"]
sync_label = "SYNCED" if network_online else "OFFLINE QUEUE"

# --- Stage 5 LoRa Payload ---
payload = {
    "pole_id": "HUB-A",
    "stage": 5,
    "tier": selected_tier,
    "seq_no": 42,
    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "inventions": {
        "water_valve": {
            "id": "VLV-01",
            "mode": state["valve_mode"],
            "flow_lpm": state["flow_lpm"],
            "demand_shift_target_pct": village_vote_ration,
            "manual_bypass": "READY",
        },
        "food_tag": {
            "id": "CRT-19",
            "remaining_h": state["crate_remaining_h"],
            "priority": state["crate_priority"],
            "model": "Q10 Thermal-Decay",
        },
        "health_totem": {
            "id": "TTM-02",
            "alert": state["totem_alert"],
            "wet_bulb_c": state["wet_bulb_c"],
            "misting": selected_tier != "GREEN",
        },
        "dead_drop": {
            "id": "DDR-08",
            "queued_receipts": queued_count,
            "synced": network_online,
            "storage": "Append-Only Hash Log",
        },
    },
}

# --- Header ---
st.title("🛡️ EL-SHIELD: Climate & Village Alert System")
st.caption(
    "5-Stage Community LoRa Mesh Network & Cross-Sector Physical Interventions"
)

# --- Optional Architecture Diagram ---
if show_diagram:
    try:
        st.image("assets/el_shield_5stage.png", use_container_width=True)
    except Exception:
        st.info(
            "Diagram image not found at `assets/el_shield_5stage.png`. "
            "Upload it there anytime—the dashboard works fully without it."
        )

# --- STAGE 1: Global Climate Sensing Baseline ---
st.header("Stage 1: Global Climate Sensing Baseline (NOAA)")
s1_c1, s1_c2, s1_c3 = st.columns(3)
s1_c1.metric("Niño 3.4 / RONI Feed", state["noaa_roni"], state["noaa_status"])
s1_c2.metric("Data Source", "NOAA Satellite", "Historical CSV Trend")
s1_c3.metric("Regional Impact Window", "Ludhiana, Punjab", "Seasonal Watch")

st.divider()

# --- STAGE 2: Local Weather & Field Sensors ---
st.header("Stage 2: Local Weather & Field Sensors (Arduino #1 / LoRa Node)")
s2_c1, s2_c2, s2_c3, s2_c4 = st.columns(4)
s2_c1.metric("Ambient Temp", f"{state['temp_c']} °C", "DHT22 / Field")
s2_c2.metric("Relative Humidity", f"{state['humidity']}%", "DHT22")
s2_c3.metric("Soil Moisture", f"{state['soil_moisture']}%", "Analog Probe")
s2_c4.metric("Water Level", f"{state['water_level_cm']} cm", "Ultrasonic Sensor")

st.divider()

# --- STAGE 3: Edge Analytics & 1-Page Dashboard ---
st.header("Stage 3: Edge Analytics & Preparedness Scoring")
s3_c1, s3_c2 = st.columns([2, 1])
with s3_c1:
    st.markdown(
        f"**Hub Village Preparedness Score:** {state['score']} / 100 "
        f"<span class='{state['badge_class']}'>{selected_tier}</span>",
        unsafe_allow_html=True,
    )
    st.progress(state["score"] / 100)
with s3_c2:
    st.markdown(
        """
        **Threshold Limits:**  
        🟢 Green (Normal) • 🟡 Yellow (Warning) • 🔴 Red (Alert)
        """
    )

st.divider()

# --- STAGE 4: 4 Core Physical Interventions ---
st.header("Stage 4: Multi-Village Action Plans & 4 Smart Inventions")
col_w, col_f, col_h, col_i = st.columns(4)

with col_w:
    st.markdown(
        f"""
        <div class='el-card'>
            <strong>1. Water — Smart Hydro-Ticket Valve</strong><br/>
            <small>12V/24V motorized valve + Hall-effect flow sensor + manual bypass</small><hr/>
            <b>Mode:</b> {state['valve_mode']}<br/>
            <b>Flow Rate:</b> {state['flow_lpm']} L/min<br/>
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
            <b>Shelf-Life Left:</b> {state['crate_remaining_h']} hrs<br/>
            <b>Dispatch Priority:</b> {state['crate_priority']}<br/>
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
            <b>Wet-Bulb Temp:</b> {state['wet_bulb_c']} °C<br/>
            <b>Alert State:</b> {state['totem_alert']}<br/>
            <b>Misting:</b> {'ACTIVE' if selected_tier != 'GREEN' else 'STANDBY'}<br/>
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

# --- STAGE 5: Physical Poles, LoRa Relay & Demand-Shift ---
st.header("Stage 5: Physical Poles, LoRa Relay Infrastructure & Demand-Shift")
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

with st.expander("View Live Stage 5 LoRa JSON Payload"):
    st.code(json.dumps(payload, indent=2), language="json")
    
