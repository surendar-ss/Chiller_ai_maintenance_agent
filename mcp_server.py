import sqlite3
import sys
from pathlib import Path

# Make sure Python finds sibling files inside chiller_ai_agent
sys.path.insert(0, str(Path(__file__).parent))

# Support both MCP SDK v2 (MCPServer) and v1 (FastMCP)
try:
    from mcp.server import MCPServer
    mcp = MCPServer("Chiller-Maintenance-MCP")
except ImportError:
    try:
        from mcp.server.mcpserver import MCPServer
        mcp = MCPServer("Chiller-Maintenance-MCP")
    except ImportError:
        from mcp.server.fastmcp import FastMCP
        mcp = FastMCP("Chiller-Maintenance-MCP")

# Import your working OPC-UA reader (supports either plc_bridge.py or chiller_ai_agent_.py)
try:
    from plc_bridge import read_live_plc_tags as fetch_plc_tags
except ImportError:
    from chiller_ai_agent_ import read_live_plc_tags as fetch_plc_tags

DB_PATH = Path(__file__).parent / "plant_data.db"


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@mcp.tool()
async def read_live_plc_tags() -> dict:
    """Read live Chiller-06 sensor readings and alarm status from CODESYS over OPC-UA."""
    try:
        tags = await fetch_plc_tags()
    except Exception as e:
        return {"status": "ERROR", "message": f"Failed to read CODESYS OPC-UA: {e}"}

    # Flag missing or suspicious zero sensor values while the chiller is running
    warnings = []
    required_sensors = ["Supply_Temp", "Return_Temp", "Evap_Temp", "Cond_Flow", "Power_kW", "Load_Pct"]
    for sensor in required_sensors:
        val = tags.get(sensor)
        if val is None:
            warnings.append(f"Missing sensor tag: {sensor}")
        elif tags.get("Chiller_Run") and val == 0:
            warnings.append(f"Zero reading while running: {sensor}")

    tags["data_quality_warnings"] = warnings
    return tags


@mcp.tool()
def check_fmsr_fault(
    supply_temp: float,
    evap_temp: float,
    cond_flow: float,
    power_kw: float,
    load_pct: float,
) -> dict:
    """Match live chiller sensor values against IBM FMSR failure modes in plant_data.db."""
    # Guard against dead/zero sensor feeds
    if power_kw <= 0 and cond_flow <= 0:
        return {
            "matched": False,
            "fault_id": "CHILLER_OFF_OR_NO_DATA",
            "message": "Power and condenser flow are zero. Verify Chiller_Run or sensor health.",
        }

    # Evaluate physical sensor rules matched to CODESYS Chiller-06
    fault_id = None
    if cond_flow <= 150.0 and power_kw >= 165.0:
        fault_id = "FM_LOW_COND_FLOW"
    elif power_kw >= 180.0 and load_pct >= 90.0:
        fault_id = "FM_COMP_OVERHEAT"
    elif evap_temp <= 1.5 and supply_temp >= 10.5:
        fault_id = "FM_REFRIG_LEAK"
    elif supply_temp >= 10.0 and evap_temp >= 2.5 and power_kw >= 150.0:
        fault_id = "FM_EVAP_FOULING"

    if fault_id is None:
        return {
            "matched": False,
            "fault_id": "NORMAL",
            "message": "All sensor readings are within normal operating limits.",
        }

    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM fmsr_failure_modes WHERE fault_id = ?",
            (fault_id,),
        ).fetchone()

    if not row:
        return {"matched": False, "fault_id": fault_id, "message": "Fault ID not found in FMSR table."}

    result = dict(row)
    result["matched"] = True
    return result


@mcp.tool()
def get_diagnostic_action(fault_id: str) -> dict:
    """Fetch the verified DiagnosticIQ maintenance action and safety checks for a fault_id."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT * FROM diagnosticiq_rules WHERE fault_id = ?",
            (fault_id.strip().upper(),),
        ).fetchone()

    if not row:
        return {"found": False, "message": f"No DiagnosticIQ rule found for fault_id '{fault_id}'."}

    result = dict(row)
    result["found"] = True
    return result


@mcp.tool()
def get_work_orders(iso_failure_code: str = "") -> dict:
    """Fetch past Chiller-06 maintenance work orders, optionally filtered by ISO failure code."""
    code = iso_failure_code.strip().upper()
    with get_db_connection() as conn:
        if code:
            rows = conn.execute(
                "SELECT * FROM work_orders WHERE iso_failure_code = ? ORDER BY date_logged DESC",
                (code,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM work_orders ORDER BY date_logged DESC"
            ).fetchall()

    return {
        "count": len(rows),
        "work_orders": [dict(r) for r in rows],
    }


if __name__ == "__main__":
    mcp.run()