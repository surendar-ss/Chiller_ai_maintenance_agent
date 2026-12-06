import asyncio
from datetime import datetime
from asyncua import Client

# CODESYS Control Win V3 default OPC-UA address
OPCUA_URL = "opc.tcp://localhost:4840"

# Leave empty first. If CODESYS rejects anonymous access, fill in your Device User:
PLC_USER = ""        # e.g. "your_name"
PLC_PASS = ""        # your CODESYS device password

TARGET_TAGS = {
    "Chiller_Run",
    "Safety_Trip",
    "Alarm_Code",
    "Supply_Temp",
    "Return_Temp",
    "Evap_Temp",
    "Cond_Flow",
    "Power_kW",
    "Load_Pct",
    "Fault_CompressorOverheat",
    "Fault_RefrigerantLeak",
    "Fault_EvapFouling",
    "Fault_LowCondenserFlow",
}


async def find_plc_prg_node(node, depth=0, max_depth=7):
    """Automatically locate the PLC_PRG node inside CODESYS OPC-UA."""
    if depth > max_depth:
        return None
    try:
        children = await node.get_children()
    except Exception:
        return None

    for child in children:
        try:
            name = (await child.read_browse_name()).Name
        except Exception:
            continue

        # Skip the big OPC-UA Server metadata branch to keep discovery fast
        if depth == 0 and name == "Server":
            continue

        if name == "PLC_PRG":
            return child

        found = await find_plc_prg_node(child, depth + 1, max_depth)
        if found is not None:
            return found

    return None


async def read_live_plc_tags() -> dict:
    """Connect to CODESYS via OPC-UA and return all live chiller tags."""
    client = Client(url=OPCUA_URL, timeout=5)
    if PLC_USER:
        client.set_user(PLC_USER)
        client.set_password(PLC_PASS)

    async with client:
        plc_prg = await find_plc_prg_node(client.nodes.objects)
        if plc_prg is None:
            raise RuntimeError(
                "Connected to OPC-UA, but PLC_PRG was not found. "
                "Check that Symbol Configuration was built and downloaded."
            )

        data = {"timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        for child in await plc_prg.get_children():
            tag_name = (await child.read_browse_name()).Name
            if tag_name in TARGET_TAGS:
                val = await child.read_value()
                data[tag_name] = round(val, 2) if isinstance(val, float) else val

        return data


async def main():
    print(f"Connecting to CODESYS OPC-UA at {OPCUA_URL} ...")
    while True:
        try:
            tags = await read_live_plc_tags()
            print(
                f"[{tags['timestamp']}] "
                f"Run={tags.get('Chiller_Run')} | "
                f"Alarm={tags.get('Alarm_Code')} | "
                f"Supply={tags.get('Supply_Temp')}°C | "
                f"Evap={tags.get('Evap_Temp')}°C | "
                f"Flow={tags.get('Cond_Flow')} L/m | "
                f"Power={tags.get('Power_kW')} kW | "
                f"Load={tags.get('Load_Pct')}%"
            )
        except Exception as e:
            print(f"[ERROR] {e}")
            print("Tip: If this is a login/security error, paste the exact error message here.")
            break
        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())