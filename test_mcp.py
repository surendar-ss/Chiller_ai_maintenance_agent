import asyncio
import json
import sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_SCRIPT = Path(__file__).parent / "mcp_server.py"


async def run_test():
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # 1. Verify all 4 MCP tools are registered
            tools_resp = await session.list_tools()
            tool_names = [t.name for t in tools_resp.tools]
            print("[1] MCP Tools Ready:", tool_names)

            # 2. Call Tool 1: Live PLC readings
            plc_res = await session.call_tool("read_live_plc_tags", {})
            plc_data = json.loads(plc_res.content[0].text)
            print("\n[2] Live PLC Tags:\n", json.dumps(plc_data, indent=2))

            if plc_data.get("status") == "ERROR":
                return

            # 3. Call Tool 2: FMSR Fault Match
            fmsr_res = await session.call_tool(
                "check_fmsr_fault",
                {
                    "supply_temp": plc_data["Supply_Temp"],
                    "evap_temp": plc_data["Evap_Temp"],
                    "cond_flow": plc_data["Cond_Flow"],
                    "power_kw": plc_data["Power_kW"],
                    "load_pct": plc_data["Load_Pct"],
                },
            )
            fmsr_data = json.loads(fmsr_res.content[0].text)
            print("\n[3] FMSR Diagnosis:\n", json.dumps(fmsr_data, indent=2))

            if not fmsr_data.get("matched"):
                print("\n[INFO] Chiller is NORMAL. Flip any fault switch to TRUE in CODESYS and re-run.")
                return

            # 4. Call Tool 3: DiagnosticIQ Repair Action
            diag_res = await session.call_tool(
                "get_diagnostic_action",
                {"fault_id": fmsr_data["fault_id"]},
            )
            print("\n[4] DiagnosticIQ Action:\n", json.dumps(json.loads(diag_res.content[0].text), indent=2))

            # 5. Call Tool 4: Past Work Orders
            wo_res = await session.call_tool(
                "get_work_orders",
                {"iso_failure_code": fmsr_data["iso_failure_code"]},
            )
            print("\n[5] Past Work Orders:\n", json.dumps(json.loads(wo_res.content[0].text), indent=2))


if __name__ == "__main__":
    asyncio.run(run_test())