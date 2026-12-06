import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

# Ensure sibling modules inside chiller_ai_agent are importable
sys.path.insert(0, str(Path(__file__).parent))

from ai_agent import TRAJECTORY_FILE, run_diagnostic_agent

try:
    from plc_bridge import read_live_plc_tags
except ImportError:
    from chiller_ai_agent_ import read_live_plc_tags

st.set_page_config(
    page_title="Chiller-06 AI Maintenance Agent",
    layout="wide",
)


def run_async(coro):
    """Run an async coroutine safely inside Streamlit."""
    return asyncio.run(coro)


def load_trajectories() -> list:
    """Load saved diagnostic runs from trajectory.json."""
    if not TRAJECTORY_FILE.exists():
        return []
    try:
        data = json.loads(TRAJECTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def update_human_decision(run_id: str, decision: str, notes: str) -> bool:
    """Save engineer Approve/Reject decision and notes back to trajectory.json."""
    history = load_trajectories()
    updated = False
    for item in history:
        if item.get("run_id") == run_id:
            item["human_decision"] = decision
            item["engineer_notes"] = notes.strip()
            item["reviewed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            updated = True
            break
    if updated:
        TRAJECTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")
    return updated


def extract_fault_id(record: dict) -> str:
    """Pull matched fault_id from a run's check_fmsr_fault tool output."""
    for call in record.get("tool_calls", []):
        if call.get("tool_name") == "check_fmsr_fault":
            out = call.get("output", {})
            if isinstance(out, dict):
                return str(out.get("fault_id", "UNKNOWN"))
    return "NONE"


# --- Header ---
st.title("Chiller-06 Industrial AI Maintenance Dashboard")
st.caption("CODESYS OPC-UA (Read-Only)  |  SQLite IBM Knowledge Base  |  MCP + Ollama Llama 3.2  |  Human-in-the-Loop")

# --- Section 1: Live PLC Readings ---
col_head, col_btn = st.columns([4, 1])
with col_head:
    st.subheader("1. Live CODESYS PLC Telemetry")
with col_btn:
    refresh_plc = st.button("Refresh Live PLC", use_container_width=True)

if refresh_plc or "live_plc" not in st.session_state:
    try:
        st.session_state["live_plc"] = run_async(read_live_plc_tags())
    except Exception as e:
        st.session_state["live_plc"] = {"status": "ERROR", "message": str(e)}

plc = st.session_state.get("live_plc", {})

if plc.get("status") == "ERROR" or "Supply_Temp" not in plc:
    st.error(f"Could not read CODESYS OPC-UA: {plc.get('message', 'Check that CODESYS is in green RUN mode.')}")
else:
    alarm_code = plc.get("Alarm_Code", 0)
    if alarm_code and alarm_code > 0:
        st.warning(f"ACTIVE PLC ALARM: Alarm_Code = {alarm_code}  |  Timestamp: {plc.get('timestamp', '-')}")
    else:
        st.success(f"Chiller Running Normally (Alarm_Code = 0)  |  Timestamp: {plc.get('timestamp', '-')}")

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Supply Temp", f"{plc.get('Supply_Temp', 0):.1f} °C")
    m2.metric("Return Temp", f"{plc.get('Return_Temp', 0):.1f} °C")
    m3.metric("Evap Temp", f"{plc.get('Evap_Temp', 0):.1f} °C")
    m4.metric("Cond Flow", f"{plc.get('Cond_Flow', 0):.1f} L/min")
    m5.metric("Power", f"{plc.get('Power_kW', 0):.1f} kW")
    m6.metric("Load", f"{plc.get('Load_Pct', 0):.1f} %")

st.divider()

# --- Section 2: Run AI Agent ---
st.subheader("2. Run Local AI Diagnosis")
question = st.text_input(
    "Operator Question",
    value="Check live Chiller-06 PLC readings, diagnose any active fault, and draft a maintenance plan.",
)

if st.button("Run AI Diagnosis", type="primary"):
    with st.spinner("Calling MCP tools (CODESYS + IBM SQLite) and generating plan with Llama 3.2..."):
        new_run = run_async(run_diagnostic_agent(user_question=question, verbose=False))
        st.session_state["selected_run_id"] = new_run["run_id"]
        if isinstance(new_run.get("plc_snapshot"), dict) and "Supply_Temp" in new_run["plc_snapshot"]:
            st.session_state["live_plc"] = new_run["plc_snapshot"]
    st.success(f"Completed diagnosis: {new_run['run_id']}")
    st.rerun()

st.divider()

# --- Section 3: Human-in-the-Loop Review ---
st.subheader("3. Draft Maintenance Plan & Human Approval")
history = load_trajectories()

if not history:
    st.info("No runs found in trajectory.json yet. Click 'Run AI Diagnosis' above to start.")
else:
    # Show newest runs first
    reversed_history = list(reversed(history))
    run_ids = [r.get("run_id", "UNKNOWN") for r in reversed_history]

    default_idx = 0
    if st.session_state.get("selected_run_id") in run_ids:
        default_idx = run_ids.index(st.session_state["selected_run_id"])

    selected_id = st.selectbox("Select Diagnostic Run", run_ids, index=default_idx)
    current_run = next(r for r in reversed_history if r.get("run_id") == selected_id)

    decision = current_run.get("human_decision", "PENDING")
    if decision == "APPROVED":
        st.success(f"Status: APPROVED  |  Reviewed: {current_run.get('reviewed_at', '-')}")
    elif decision == "REJECTED":
        st.error(f"Status: REJECTED  |  Reviewed: {current_run.get('reviewed_at', '-')}")
    else:
        st.warning("Status: PENDING HUMAN APPROVAL  |  No automatic PLC command has been sent.")

    left_col, right_col = st.columns([3, 2])

    with left_col:
        st.markdown("### Draft Maintenance Plan")
        st.markdown(current_run.get("final_report", "_No report text recorded._"))

    with right_col:
        st.markdown("### Engineer Sign-Off")
        notes = st.text_area(
            "Engineer Notes / Verification Comments",
            value=current_run.get("engineer_notes", ""),
            height=120,
            key=f"notes_{selected_id}",
        )
        b1, b2 = st.columns(2)
        with b1:
            if st.button("Approve Plan", type="primary", use_container_width=True):
                update_human_decision(selected_id, "APPROVED", notes)
                st.session_state["selected_run_id"] = selected_id
                st.rerun()
        with b2:
            if st.button("Reject Plan", use_container_width=True):
                update_human_decision(selected_id, "REJECTED", notes)
                st.session_state["selected_run_id"] = selected_id
                st.rerun()

        st.info("Safety Interlock: Approving logs the work plan for technicians. It does NOT write to CODESYS PLC tags.")

    # Expandable MCP Tool Trace
    with st.expander("View MCP Tool Trace (Audit Evidence)", expanded=False):
        calls = current_run.get("tool_calls", [])
        if not calls:
            st.write("No MCP tool calls logged for this run.")
        else:
            for c in calls:
                caller = c.get("caller", "llama3.2")
                st.markdown(f"**Step {c.get('step', '-')}** — `{c.get('tool_name')}` *(invoked by `{caller}`)*")
                st.json({"arguments": c.get("arguments", {}), "output": c.get("output", {})})

    st.divider()

    # --- Section 4: Audit History Table ---
    st.subheader("4. Audit History (trajectory.json)")
    table_rows = []
    for r in reversed_history:
        snap = r.get("plc_snapshot", {}) if isinstance(r.get("plc_snapshot"), dict) else {}
        table_rows.append({
            "Run ID": r.get("run_id", ""),
            "Timestamp": r.get("timestamp", ""),
            "Alarm": snap.get("Alarm_Code", "-"),
            "Power (kW)": snap.get("Power_kW", "-"),
            "Matched Fault": extract_fault_id(r),
            "Tools Called": len(r.get("tool_calls", [])),
            "Decision": r.get("human_decision", "PENDING"),
            "Engineer Notes": r.get("engineer_notes", ""),
        })
    st.dataframe(table_rows, use_container_width=True, hide_index=True) 