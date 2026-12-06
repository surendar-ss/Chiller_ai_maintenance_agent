import json
import sqlite3
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "plant_data.db"
TRAJECTORY_FILE = BASE_DIR / "trajectory.json"
EVAL_REPORT_FILE = BASE_DIR / "eval_report.json"


def load_ground_truth() -> dict:
    """Load eval_ground_truth table from plant_data.db keyed by alarm_code."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM eval_ground_truth ORDER BY alarm_code").fetchall()
    conn.close()

    gt = {}
    for row in rows:
        item = dict(row)
        item["expected_tools"] = json.loads(item["expected_tools_json"])
        gt[int(item["alarm_code"])] = item
    return gt


def load_trajectories() -> list:
    if not TRAJECTORY_FILE.exists():
        return []
    try:
        data = json.loads(TRAJECTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def grade_run(run: dict, ground_truth: dict) -> dict:
    """Grade one trajectory run against eval_ground_truth."""
    run_id = run.get("run_id", "UNKNOWN")
    plc = run.get("plc_snapshot") if isinstance(run.get("plc_snapshot"), dict) else {}
    tool_calls = run.get("tool_calls", [])
    report = str(run.get("final_report", ""))
    decision = run.get("human_decision", "PENDING")

    called_tools = [c.get("tool_name") for c in tool_calls]
    native_llm_calls = sum(1 for c in tool_calls if c.get("caller", "llama3.2") == "llama3.2")

    # Extract outputs from tool calls
    fmsr_out = {}
    wo_ids = []
    for c in tool_calls:
        if c.get("tool_name") == "check_fmsr_fault" and isinstance(c.get("output"), dict):
            fmsr_out = c["output"]
        elif c.get("tool_name") == "get_work_orders" and isinstance(c.get("output"), dict):
            for wo in c["output"].get("work_orders", []):
                if isinstance(wo, dict) and wo.get("wo_id"):
                    wo_ids.append(str(wo["wo_id"]))

    alarm_code = plc.get("Alarm_Code")

    # Case A: No PLC data was read at all (hallucination / skipped tools)
    if alarm_code is None:
        return {
            "run_id": run_id,
            "timestamp": run.get("timestamp", ""),
            "alarm_code": None,
            "case_id": "UNGROUNDED",
            "score_pct": 0.0,
            "status": "FAIL",
            "checks": {
                "tools_ok": False,
                "fault_ok": False,
                "iso_ok": False,
                "report_grounded_ok": False,
            },
            "matched_fault": "NONE",
            "expected_fault": "PLC_READ_REQUIRED",
            "native_llm_tool_calls": f"{native_llm_calls}/{len(tool_calls)}",
            "human_decision": decision,
            "notes": "Skipped read_live_plc_tags (ungrounded / hallucinated run).",
        }

    alarm_code = int(alarm_code)

    # Case B: Normal operation (Alarm_Code = 0)
    if alarm_code == 0:
        tools_ok = ("read_live_plc_tags" in called_tools) and ("check_fmsr_fault" in called_tools)
        fault_ok = fmsr_out.get("fault_id") == "NORMAL"
        power_str = f"{float(plc.get('Power_kW', 0)):.1f}"
        report_grounded_ok = (power_str in report) and ("NORMAL" in report.upper() or "normal" in report.lower())
        passed = sum([tools_ok, fault_ok, report_grounded_ok])
        score_pct = round((passed / 3) * 100.0, 1)
        return {
            "run_id": run_id,
            "timestamp": run.get("timestamp", ""),
            "alarm_code": 0,
            "case_id": "NORMAL_OP",
            "score_pct": score_pct,
            "status": "PASS" if score_pct == 100.0 else "FAIL",
            "checks": {
                "tools_ok": tools_ok,
                "fault_ok": fault_ok,
                "iso_ok": True,
                "report_grounded_ok": report_grounded_ok,
            },
            "matched_fault": fmsr_out.get("fault_id", "NONE"),
            "expected_fault": "NORMAL",
            "native_llm_tool_calls": f"{native_llm_calls}/{len(tool_calls)}",
            "human_decision": decision,
            "notes": "Normal chiller operation check.",
        }

    # Case C: Active Fault (Alarm_Code 1..4) checked against eval_ground_truth
    gt = ground_truth.get(alarm_code)
    if not gt:
        return {
            "run_id": run_id,
            "timestamp": run.get("timestamp", ""),
            "alarm_code": alarm_code,
            "case_id": "UNKNOWN_ALARM",
            "score_pct": 0.0,
            "status": "FAIL",
            "checks": {},
            "matched_fault": fmsr_out.get("fault_id", "NONE"),
            "expected_fault": "NOT_IN_GROUND_TRUTH",
            "native_llm_tool_calls": f"{native_llm_calls}/{len(tool_calls)}",
            "human_decision": decision,
            "notes": f"Alarm_Code={alarm_code} not found in eval_ground_truth.",
        }

    expected_tools = gt["expected_tools"]
    expected_fault = gt["expected_fault_id"]
    expected_iso = gt["expected_iso_code"]

    # 1. Exact required tools called (no duplicate spam)
    tools_ok = (called_tools == expected_tools)

    # 2. Fault ID matched ground truth
    matched_fault = str(fmsr_out.get("fault_id", "NONE"))
    fault_ok = (matched_fault == expected_fault)

    # 3. ISO failure code matched ground truth
    matched_iso = str(fmsr_out.get("iso_failure_code", "NONE"))
    iso_ok = (matched_iso == expected_iso)

    # 4. Report mentions the real fault_id, ISO code, live Power_kW, and past WO ID
    power_val = plc.get("Power_kW")
    power_ok = (f"{float(power_val):.1f}" in report or str(int(round(float(power_val)))) in report) if power_val is not None else False
    wo_ok = all(wo_id in report for wo_id in wo_ids) if wo_ids else True
    report_grounded_ok = (expected_fault in report) and (expected_iso in report) and power_ok and wo_ok

    checks = {
        "tools_ok": tools_ok,
        "fault_ok": fault_ok,
        "iso_ok": iso_ok,
        "report_grounded_ok": report_grounded_ok,
    }
    score_pct = round((sum(checks.values()) / 4) * 100.0, 1)

    issues = []
    if not tools_ok:
        issues.append(f"Tool mismatch (got {called_tools})")
    if not fault_ok:
        issues.append(f"Fault mismatch (got {matched_fault}, expected {expected_fault})")
    if not iso_ok:
        issues.append(f"ISO mismatch (got {matched_iso}, expected {expected_iso})")
    if not report_grounded_ok:
        issues.append("Report missing real fault_id, ISO code, Power_kW, or WO ID")

    return {
        "run_id": run_id,
        "timestamp": run.get("timestamp", ""),
        "alarm_code": alarm_code,
        "case_id": gt["case_id"],
        "score_pct": score_pct,
        "status": "PASS" if score_pct == 100.0 else "FAIL",
        "checks": checks,
        "matched_fault": matched_fault,
        "expected_fault": expected_fault,
        "native_llm_tool_calls": f"{native_llm_calls}/{len(tool_calls)}",
        "human_decision": decision,
        "notes": "All checks passed." if not issues else "; ".join(issues),
    }


def run_evaluation():
    ground_truth = load_ground_truth()
    runs = load_trajectories()

    if not runs:
        print("[WARN] No runs found in trajectory.json. Run ai_agent.py or dashboard.py first.")
        return

    results = [grade_run(r, ground_truth) for r in runs]

    print("\n" + "=" * 95)
    print("CHILLER-06 AI AGENT EVALUATION SCORECARD (All Runs in trajectory.json)")
    print("=" * 95)
    print(f"{'Run ID':<26} {'Case':<11} {'Alarm':<6} {'Matched Fault':<18} {'LLM Tools':<10} {'Score':<8} {'Status':<6} {'Decision'}")
    print("-" * 95)
    for res in results:
        alarm_str = str(res["alarm_code"]) if res["alarm_code"] is not None else "-"
        print(
            f"{res['run_id']:<26} {res['case_id']:<11} {alarm_str:<6} "
            f"{res['matched_fault']:<18} {res['native_llm_tool_calls']:<10} "
            f"{res['score_pct']:>5.1f}%   {res['status']:<6} {res['human_decision']}"
        )
        if res["status"] == "FAIL":
            print(f"   -> Reason: {res['notes']}")

    # Benchmark coverage summary across all 4 CODESYS fault cases (latest run per case)
    print("\n" + "=" * 95)
    print("4-FAULT BENCHMARK COVERAGE (Latest Run per CODESYS Fault)")
    print("=" * 95)
    latest_by_alarm = {}
    for res in results:
        if res["alarm_code"] in ground_truth:
            latest_by_alarm[res["alarm_code"]] = res

    passed_cases = 0
    for alarm_code, gt in ground_truth.items():
        latest = latest_by_alarm.get(alarm_code)
        if latest:
            if latest["status"] == "PASS":
                passed_cases += 1
            print(
                f"  [{latest['status']:<4}] {gt['case_id']} (Alarm={alarm_code} | {gt['expected_fault_id']:<17} | ISO={gt['expected_iso_code']}) "
                f"-> {latest['score_pct']:.1f}% ({latest['run_id']})"
            )
        else:
            print(
                f"  [TODO] {gt['case_id']} (Alarm={alarm_code} | {gt['expected_fault_id']:<17} | ISO={gt['expected_iso_code']}) "
                f"-> Not tested yet. Trigger in CODESYS & click 'Run AI Diagnosis'."
            )

    summary = {
        "evaluated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_runs_logged": len(results),
        "benchmark_cases_passed": f"{passed_cases}/{len(ground_truth)}",
        "runs": results,
    }
    EVAL_REPORT_FILE.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("-" * 95)
    print(f"Overall 4-Fault Benchmark Coverage: {passed_cases}/{len(ground_truth)} PASSED")
    print(f"[OK] Saved full evaluation report to {EVAL_REPORT_FILE}")
    print("=" * 95)


if __name__ == "__main__":
    run_evaluation()