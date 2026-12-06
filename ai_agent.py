import asyncio
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path

import ollama
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

MODEL_NAME = "llama3.2"
SERVER_SCRIPT = Path(__file__).parent / "mcp_server.py"
TRAJECTORY_FILE = Path(__file__).parent / "trajectory.json"

TOOL_SYSTEM_PROMPT = (
    "You are a strict industrial tool controller. "
    "Do NOT write explanations or reports. "
    "ONLY invoke the single provided tool using the exact arguments given."
)

REPORT_SYSTEM_PROMPT = """You are an Industrial Chiller Maintenance AI Assistant (Chiller-06).
Write a concise, accurate Draft Maintenance Plan using ONLY the verified JSON evidence provided.
STRICT RULES:
- Copy every sensor number, fault_id, iso_failure_code, rule_id, and wo_id EXACTLY from the JSON.
- NEVER invent numbers, codes, dates, or work orders.
- Units: temperatures are in °C, Cond_Flow is in L/min, Power_kW is in kW, Load_Pct is in %.

Use these exact headings:
- **Live PLC Status** (Supply_Temp, Return_Temp, Evap_Temp, Cond_Flow, Power_kW, Load_Pct, Alarm_Code)
- **Matched Root Cause (FMSR)** (fault_id, failure_mode, iso_failure_code, root_cause)
- **Recommended Action (DiagnosticIQ)** (rule_id, severity, recommended_action, safety_check, verification_step)
- **Past Work Order Evidence** (wo_id, date_logged, summary — or state none found)
- **Safety Note** (State that no automatic PLC command was sent and human approval is required.)
"""


def mcp_tools_to_ollama(mcp_tools) -> dict:
    """Convert MCP tool schemas (v1 or v2) into a name -> Ollama tool dict."""
    tool_map = {}
    for tool in mcp_tools:
        schema = (
            getattr(tool, "input_schema", None)
            or getattr(tool, "inputSchema", None)
            or {"type": "object", "properties": {}}
        )
        tool_map[tool.name] = {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": schema,
            },
        }
    return tool_map


def clean_args(args) -> dict:
    """Ensure tool arguments are a clean Python dict."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return {}
    return dict(args) if isinstance(args, dict) else {}


def save_trajectory(record: dict):
    """Append a diagnostic run record to trajectory.json."""
    history = []
    if TRAJECTORY_FILE.exists():
        try:
            history = json.loads(TRAJECTORY_FILE.read_text(encoding="utf-8"))
            if not isinstance(history, list):
                history = []
        except json.JSONDecodeError:
            history = []

    history.append(record)
    TRAJECTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")


async def execute_mcp_step(
    session: ClientSession,
    tool_obj: dict,
    instruction: str,
    verified_args: dict,
    step_num: int,
    trajectory: dict,
    verbose: bool = True,
) -> dict:
    """Ask Llama 3.2 to invoke one MCP tool; enforce safety guardrail if it skips or alters args."""
    tool_name = tool_obj["function"]["name"]
    caller = "llama3.2"
    final_args = dict(verified_args)

    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": TOOL_SYSTEM_PROMPT},
                {"role": "user", "content": instruction},
            ],
            tools=[tool_obj],
            options={"temperature": 0.0},
        )
        tool_calls = getattr(response.message, "tool_calls", None) or []
    except Exception:
        tool_calls = []

    matched_call = next((c for c in tool_calls if c.function.name == tool_name), None)

    if matched_call is None:
        caller = "safety_guardrail"
    else:
        llm_args = clean_args(matched_call.function.arguments)
        # Verify LLM did not alter critical live sensor numbers or IDs
        if verified_args:
            args_match = True
            for key, expected_val in verified_args.items():
                got_val = llm_args.get(key)
                if isinstance(expected_val, (int, float)):
                    try:
                        if abs(float(got_val) - float(expected_val)) > 0.01:
                            args_match = False
                    except (TypeError, ValueError):
                        args_match = False
                elif str(got_val).strip().upper() != str(expected_val).strip().upper():
                    args_match = False
            if not args_match:
                caller = "llama3.2_args_corrected"

    if verbose:
        print(f"  [Step {step_num}] ({caller}) Calling MCP tool -> {tool_name}({final_args})")

    try:
        mcp_result = await session.call_tool(tool_name, final_args)
        raw_text = mcp_result.content[0].text if mcp_result.content else "{}"
    except Exception as e:
        raw_text = json.dumps({"status": "ERROR", "message": str(e)})

    try:
        parsed_out = json.loads(raw_text)
    except json.JSONDecodeError:
        parsed_out = {"raw": raw_text}

    trajectory["tool_calls"].append({
        "step": step_num,
        "caller": caller,
        "tool_name": tool_name,
        "arguments": final_args,
        "output": parsed_out,
    })
    return parsed_out


async def run_diagnostic_agent(
    user_question: str = "Check live Chiller-06 PLC readings, diagnose any active fault, and draft a maintenance plan.",
    verbose: bool = True,
) -> dict:
    """Run one grounded MCP + Llama 3.2 diagnosis and log it to trajectory.json."""
    run_id = f"RUN-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    trajectory = {
        "run_id": run_id,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "model": MODEL_NAME,
        "user_question": user_question,
        "plc_snapshot": {},
        "tool_calls": [],
        "final_report": "",
        "human_decision": "PENDING",
        "engineer_notes": "",
    }

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_resp = await session.list_tools()
            tool_map = mcp_tools_to_ollama(tools_resp.tools)

            if verbose:
                print(f"\n[AGENT] Starting {run_id} with {MODEL_NAME}...")

            # Step 1: Read live CODESYS PLC tags
            plc_data = await execute_mcp_step(
                session=session,
                tool_obj=tool_map["read_live_plc_tags"],
                instruction="Call read_live_plc_tags now to read live Chiller-06 PLC sensors.",
                verified_args={},
                step_num=1,
                trajectory=trajectory,
                verbose=verbose,
            )
            trajectory["plc_snapshot"] = plc_data

            # Hard stop if PLC could not be read (never allow hallucinated reports)
            if not isinstance(plc_data, dict) or plc_data.get("status") == "ERROR" or "Supply_Temp" not in plc_data:
                err_msg = f"PLC read failed: {plc_data}. Check that CODESYS is in green RUN mode."
                trajectory["final_report"] = err_msg
                save_trajectory(trajectory)
                if verbose:
                    print(f"[ERROR] {err_msg}")
                return trajectory

            # Step 2: Check FMSR fault rules using exact live PLC readings
            fmsr_args = {
                "supply_temp": float(plc_data["Supply_Temp"]),
                "evap_temp": float(plc_data["Evap_Temp"]),
                "cond_flow": float(plc_data["Cond_Flow"]),
                "power_kw": float(plc_data["Power_kW"]),
                "load_pct": float(plc_data["Load_Pct"]),
            }
            fmsr_data = await execute_mcp_step(
                session=session,
                tool_obj=tool_map["check_fmsr_fault"],
                instruction=f"Call check_fmsr_fault with these exact values: {json.dumps(fmsr_args)}",
                verified_args=fmsr_args,
                step_num=2,
                trajectory=trajectory,
                verbose=verbose,
            )

            # Step 3 & 4: Fetch DiagnosticIQ rule and past Work Orders if a fault matched
            diag_data = {"found": False, "message": "No active fault matched."}
            wo_data = {"count": 0, "work_orders": []}

            if fmsr_data.get("matched"):
                fault_id = fmsr_data["fault_id"]
                iso_code = fmsr_data["iso_failure_code"]

                diag_data = await execute_mcp_step(
                    session=session,
                    tool_obj=tool_map["get_diagnostic_action"],
                    instruction=f"Call get_diagnostic_action with fault_id='{fault_id}'.",
                    verified_args={"fault_id": fault_id},
                    step_num=3,
                    trajectory=trajectory,
                    verbose=verbose,
                )

                wo_data = await execute_mcp_step(
                    session=session,
                    tool_obj=tool_map["get_work_orders"],
                    instruction=f"Call get_work_orders with iso_failure_code='{iso_code}'.",
                    verified_args={"iso_failure_code": iso_code},
                    step_num=4,
                    trajectory=trajectory,
                    verbose=verbose,
                )

            # Final Step: Generate the Draft Maintenance Plan strictly from verified MCP outputs
            verified_evidence = {
                "user_question": user_question,
                "live_plc_tags": plc_data,
                "fmsr_diagnosis": fmsr_data,
                "diagnosticiq_action": diag_data,
                "past_work_orders": wo_data,
            }

            try:
                final_resp = ollama.chat(
                    model=MODEL_NAME,
                    messages=[
                        {"role": "system", "content": REPORT_SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                "Write the Draft Maintenance Plan using ONLY this verified JSON evidence:\n\n"
                                f"{json.dumps(verified_evidence, indent=2)}"
                            ),
                        },
                    ],
                    options={"temperature": 0.1},
                )
                trajectory["final_report"] = (final_resp.message.content or "").strip()
            except Exception as e:
                trajectory["final_report"] = f"Ollama report generation failed: {e}"

    save_trajectory(trajectory)

    if verbose:
        print("\n" + "=" * 65)
        print("DRAFT MAINTENANCE PLAN (AWAITING HUMAN APPROVAL)")
        print("=" * 65)
        print(trajectory["final_report"])
        print("=" * 65)
        print(f"[OK] Saved trace to {TRAJECTORY_FILE} (run_id={run_id})")

    return trajectory



if __name__ == "__main__":
    asyncio.run(run_diagnostic_agent())