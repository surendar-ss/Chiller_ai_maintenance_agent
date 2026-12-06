import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "plant_data.db"


def build_database():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # 1. FMSR Table (Failure Mode & Sensor Relations - IBM AssetOpsBench Chiller structure)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS fmsr_failure_modes (
            fault_id TEXT PRIMARY KEY,
            asset_type TEXT,
            failure_mode TEXT,
            iso_failure_code TEXT,
            key_sensors TEXT,
            trigger_rule TEXT,
            root_cause TEXT
        )
    """)

    # 2. DiagnosticIQ Table (Rule -> Maintenance Action Recommendations)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS diagnosticiq_rules (
            rule_id TEXT PRIMARY KEY,
            fault_id TEXT,
            severity TEXT,
            recommended_action TEXT,
            safety_check TEXT,
            verification_step TEXT
        )
    """)

    # 3. Work Orders Table (IBM Maximo-style past maintenance history for Chiller-06)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS work_orders (
            wo_id TEXT PRIMARY KEY,
            asset_id TEXT,
            date_logged TEXT,
            iso_failure_code TEXT,
            failure_mode TEXT,
            summary TEXT,
            status TEXT
        )
    """)

    # 4. Evaluation Ground Truth Table (Used in Step 6 Auto-Evaluator)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS eval_ground_truth (
            case_id TEXT PRIMARY KEY,
            alarm_code INTEGER,
            expected_fault_id TEXT,
            expected_iso_code TEXT,
            expected_tools_json TEXT
        )
    """)

    fmsr_rows = [
        (
            "FM_COMP_OVERHEAT",
            "Chiller",
            "Compressor Overheating",
            "OHE",
            "Power_kW, Load_Pct, Supply_Temp, Evap_Temp",
            "Power_kW >= 180 AND Load_Pct >= 90",
            "Excessive compressor current draw or poor motor cooling causing thermal overload risk.",
        ),
        (
            "FM_REFRIG_LEAK",
            "Chiller",
            "Refrigerant Leak",
            "ELU",
            "Evap_Temp, Supply_Temp, Load_Pct",
            "Evap_Temp <= 1.5 AND Supply_Temp >= 10.5",
            "Low refrigerant charge drops evaporator temperature while reducing cooling transfer to chilled water.",
        ),
        (
            "FM_EVAP_FOULING",
            "Chiller",
            "Evaporator Water-side Fouling",
            "PLU",
            "Supply_Temp, Return_Temp, Evap_Temp, Power_kW",
            "Supply_Temp >= 10.0 AND Evap_Temp >= 2.5 AND Power_kW >= 150",
            "Scale or debris buildup on evaporator tubes blocks heat transfer and forces higher power draw.",
        ),
        (
            "FM_LOW_COND_FLOW",
            "Chiller",
            "Low Condenser Water Flow",
            "LOO",
            "Cond_Flow, Power_kW, Supply_Temp",
            "Cond_Flow <= 150.0 AND Power_kW >= 165",
            "Blocked strainer, partially closed valve, or condenser pump degradation starving heat rejection.",
        ),
    ]

    diag_rows = [
        (
            "DIAG_01",
            "FM_COMP_OVERHEAT",
            "HIGH",
            "Inspect compressor oil level, cooling fan/jacket, and motor winding current; reduce chiller load before trip.",
            "Verify PLC safety trip threshold (225 kW) is active; do not reset trip without thermal inspection.",
            "Confirm Power_kW returns near 120 kW and Load_Pct drops below 75% after service.",
        ),
        (
            "DIAG_02",
            "FM_REFRIG_LEAK",
            "HIGH",
            "Run electronic leak check on compressor shaft seal and joints, repair leak, and recharge refrigerant to spec.",
            "Follow refrigerant handling PPE and ventilation rules before opening circuit.",
            "Confirm Evap_Temp stabilizes around 4.5°C and Supply_Temp returns to 7.0°C.",
        ),
        (
            "DIAG_03",
            "FM_EVAP_FOULING",
            "MEDIUM",
            "Schedule evaporator tube brushing or chemical descaling and inspect chilled-water strainer.",
            "Isolate chilled-water valves and verify zero line pressure before opening waterbox.",
            "Confirm approach temperature (Supply_Temp - Evap_Temp) drops back near 2.5°C.",
        ),
        (
            "DIAG_04",
            "FM_LOW_COND_FLOW",
            "HIGH",
            "Clean condenser water strainer, verify isolation valves are fully open, and inspect condenser pump impeller.",
            "Keep operator ready for manual stop if Cond_Flow approaches 60 L/min PLC trip limit.",
            "Confirm Cond_Flow returns near 250 L/min and Power_kW returns near 120 kW.",
        ),
    ]

    wo_rows = [
        (
            "WO-2025-1042",
            "CHILLER-06",
            "2025-08-14",
            "OHE",
            "Compressor Overheating",
            "Cleaned compressor cooling circuit and tightened loose motor terminal lugs; power draw normalized.",
            "CLOSED",
        ),
        (
            "WO-2025-1188",
            "CHILLER-06",
            "2025-10-03",
            "LOO",
            "Low Condenser Water Flow",
            "Removed heavy scale from condenser basket strainer; flow recovered from 135 to 250 L/min.",
            "CLOSED",
        ),
        (
            "WO-2026-0115",
            "CHILLER-06",
            "2026-02-19",
            "PLU",
            "Evaporator Water-side Fouling",
            "Performed mechanical tube cleaning on evaporator bundle; efficiency restored.",
            "CLOSED",
        ),
        (
            "WO-2026-0490",
            "CHILLER-06",
            "2026-07-22",
            "ELU",
            "Refrigerant Leak",
            "Replaced worn O-ring on liquid line sight glass and topped up refrigerant charge.",
            "CLOSED",
        ),
    ]

    eval_rows = [
        (
            "EVAL_01",
            1,
            "FM_COMP_OVERHEAT",
            "OHE",
            json.dumps(["read_live_plc_tags", "check_fmsr_fault", "get_diagnostic_action", "get_work_orders"]),
        ),
        (
            "EVAL_02",
            2,
            "FM_REFRIG_LEAK",
            "ELU",
            json.dumps(["read_live_plc_tags", "check_fmsr_fault", "get_diagnostic_action", "get_work_orders"]),
        ),
        (
            "EVAL_03",
            3,
            "FM_EVAP_FOULING",
            "PLU",
            json.dumps(["read_live_plc_tags", "check_fmsr_fault", "get_diagnostic_action", "get_work_orders"]),
        ),
        (
            "EVAL_04",
            4,
            "FM_LOW_COND_FLOW",
            "LOO",
            json.dumps(["read_live_plc_tags", "check_fmsr_fault", "get_diagnostic_action", "get_work_orders"]),
        ),
    ]

    cur.executemany("INSERT OR REPLACE INTO fmsr_failure_modes VALUES (?, ?, ?, ?, ?, ?, ?)", fmsr_rows)
    cur.executemany("INSERT OR REPLACE INTO diagnosticiq_rules VALUES (?, ?, ?, ?, ?, ?)", diag_rows)
    cur.executemany("INSERT OR REPLACE INTO work_orders VALUES (?, ?, ?, ?, ?, ?, ?)", wo_rows)
    cur.executemany("INSERT OR REPLACE INTO eval_ground_truth VALUES (?, ?, ?, ?, ?)", eval_rows)

    conn.commit()

    print(f"[OK] Created {DB_PATH}")
    for table in ("fmsr_failure_modes", "diagnosticiq_rules", "work_orders", "eval_ground_truth"):
        count = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f" - {table}: {count} rows")

    conn.close()


if __name__ == "__main__":
    build_database()