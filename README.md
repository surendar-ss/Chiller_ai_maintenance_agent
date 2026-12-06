# Chiller-06 | Local AI Maintenance Agent

**An Offline Industrial Maintenance Assistant using CODESYS, OPC-UA, Python, MCP and Ollama**

## Project Overview

Chiller-06 Local AI Maintenance Agent is a project I developed to explore how local AI can be used in industrial maintenance.

The system collects live chiller data from a CODESYS Soft PLC through OPC-UA. It then checks the collected readings against a local SQLite database containing failure information, diagnostic rules and historical maintenance work orders.

Based on this verified information, a locally running Llama 3.2 model uses MCP (Model Context Protocol) tools to prepare a draft maintenance plan.

The complete application runs locally on my Windows laptop with 16 GB RAM. It does not depend on cloud AI services or external APIs.

One important design decision is that the AI has read-only access to PLC data. It cannot modify PLC tags or control machine operations. The final maintenance decision always remains with the engineer.

## Why I Built This Project

I wanted to understand how AI could support industrial maintenance without allowing the language model to make decisions based on assumptions.

During my exploration of industrial AI, I identified three important requirements:

1. **Reliable data:** The AI should use actual PLC readings instead of inventing sensor values.
2. **Verified diagnosis:** Fault identification should be supported by physical rules, diagnostic procedures and previous maintenance records.
3. **Engineer control:** AI-generated maintenance recommendations should be reviewed by an engineer before approval.

These requirements became the foundation of this project.

## How the System Works

The system follows this workflow:

1. CODESYS simulates the operation of Chiller-06 and generates live sensor readings.
2. Python connects to the OPC-UA server and collects the PLC tags in read-only mode.
3. The MCP server provides access to PLC telemetry and the local maintenance database.
4. The AI agent retrieves information through a controlled sequence of MCP tool calls.
5. Ollama runs Llama 3.2 locally and prepares a maintenance report using the retrieved evidence.
6. Streamlit displays the live readings, diagnosis, maintenance recommendation and tool execution history.
7. The engineer reviews the recommendation and approves or rejects it.
8. Every diagnosis and approval decision is recorded in `trajectory.json`.

## System Architecture

```mermaid
flowchart TD
    PLC["CODESYS Soft PLC<br/>Chiller-06 Simulator"]
    BRIDGE["plc_bridge.py<br/>Read-Only OPC-UA Client"]
    DB["plant_data.db<br/>SQLite Maintenance Database"]
    MCP["mcp_server.py<br/>4 MCP Tools"]
    AI["ai_agent.py<br/>Ollama - Llama 3.2"]
    UI["dashboard.py<br/>Streamlit Dashboard"]
    LOG["trajectory.json<br/>Audit Trail"]
    EVAL["evaluate_agent.py<br/>Automated Evaluation"]

    PLC --> BRIDGE
    BRIDGE --> MCP
    DB --> MCP
    MCP <--> AI
    AI --> UI
    AI --> LOG
    UI --> LOG
    LOG --> EVAL
    DB --> EVAL
```

## Technologies Used

| Technology | Purpose |
|---|---|
| CODESYS V3.5 | Chiller simulation using PLC logic |
| OPC-UA | Communication between PLC and Python |
| Python | Main application and integration |
| asyncua | OPC-UA client communication |
| SQLite | Local maintenance knowledge database |
| MCP Python SDK | Connects the AI agent with industrial tools |
| Ollama | Runs the local language model |
| Llama 3.2 (3B) | Generates maintenance recommendations |
| Streamlit | Engineer monitoring and approval dashboard |
| JSON | Stores diagnostic and approval history |

## Chiller-06 Fault Scenarios

I implemented four fault scenarios in the CODESYS simulation to test how the agent responds to different operating conditions.

| Alarm | Fault Scenario | Fault ID | Physical Trigger |
|---|---|---|---|
| 1 | Compressor Overheating | FM_COMP_OVERHEAT | Power ≥ 180 kW and Load ≥ 90% |
| 2 | Refrigerant Leakage | FM_REFRIG_LEAK | Evap Temp ≤ 1.5°C and Supply Temp ≥ 10.5°C |
| 3 | Evaporator Fouling | FM_EVAP_FOULING | Supply Temp ≥ 10°C, Evap Temp ≥ 2.5°C and Power ≥ 150 kW |
| 4 | Low Condenser Flow | FM_LOW_COND_FLOW | Condenser Flow ≤ 150 L/min and Power ≥ 165 kW |

The fault scenarios are associated with ISO 14224 failure codes and corresponding historical work order records in the local database.

## Engineering Challenge: Controlling Small-Model Hallucinations

One of the most interesting parts of this project was testing the system with a small local language model.

During testing with Llama 3.2 (3B), I noticed two problems.

**1. Incorrect tool arguments**

When all MCP tools were available at the same time, the model sometimes attempted to call tools before receiving the actual PLC readings. It also generated incorrect sensor values and fault IDs.

**2. Skipping tool execution**

When I included the complete report format in the tool-calling instructions, the model sometimes skipped the required tools and generated a report using made-up information.

### How I Addressed These Problems

I made changes to the agent execution logic:

- Separated the tool execution instructions from the final report generation instructions.
- Implemented stage-gated tool execution so each tool is called only after the previous stage is completed.
- Added Python-side argument verification to check whether the model's arguments match the actual outputs from previous tools.
- Added a fail-safe condition to stop diagnosis when the PLC is unavailable or required tags are missing.
- Recorded tool calls, argument corrections and safety checks in the audit log.

The tool execution sequence is:

`read_live_plc_tags` → `check_fmsr_fault` → `get_diagnostic_action` → `get_work_orders`

This approach helped make the diagnostic workflow more controlled and traceable.

## Human-in-the-Loop Maintenance Approval

I included a Streamlit dashboard so that an engineer can review the AI's output instead of automatically accepting its recommendation.

The dashboard provides:

- Live chiller telemetry.
- Current alarm and fault information.
- AI-generated draft maintenance plans.
- MCP tool execution traces.
- Engineer notes.
- Approve and Reject options.

The AI only prepares a recommendation. The engineer remains responsible for the final decision.

## Automated Evaluation

I developed a separate evaluation script called `evaluate_agent.py` to test the four fault scenarios.

The evaluation checks four areas:

1. **Tool Coverage:** Whether all four MCP tools were called in the required sequence.
2. **Fault Identification:** Whether the detected fault matches the expected fault.
3. **ISO 14224 Mapping:** Whether the correct failure code was identified.
4. **Report Grounding:** Whether the report contains the actual PLC readings and retrieved work order information.

### Evaluation Results

The following is the expected benchmark output from the completed four-fault test run.

| Test Scenario | Expected Fault | Result |
|---|---|---|
| EVAL_01 | Compressor Overheating | PASS |
| EVAL_02 | Refrigerant Leakage | PASS |
| EVAL_03 | Evaporator Fouling | PASS |
| EVAL_04 | Low Condenser Flow | PASS |

**Overall benchmark coverage: 4/4 scenarios passed (100%).**

These results represent the four implemented test scenarios, not validation on a physical industrial chiller.

## Project Structure

```text
chiller-ai-maintenance-agent/
│
├── assets/
│   └── Screenshots and project evidence
│
├── plc_bridge.py
├── build_ibm_db.py
├── mcp_server.py
├── test_mcp.py
├── ai_agent.py
├── dashboard.py
├── evaluate_agent.py
├── requirements.txt
├── .gitignore
└── README.md
```

The SQLite database, diagnostic logs and evaluation reports are generated locally when the application runs.

## Installation and Setup

### 1. Requirements

- Windows 10/11
- Python 3.12 or later
- CODESYS Development System V3.5
- CODESYS Control Win V3 x64
- Ollama

### 2. Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/chiller-ai-maintenance-agent.git

cd chiller-ai-maintenance-agent
```

### 3. Create a Virtual Environment

```bash
python -m venv .venv

.venv\Scripts\activate
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

### 5. Download the Local AI Model

```bash
ollama pull llama3.2
```

### 6. Build the Local Database

```bash
python build_ibm_db.py
```

This creates `plant_data.db` with the failure modes, diagnostic rules, work orders and evaluation ground truth.

### 7. Start and Verify CODESYS

Open the Chiller-06 PLC project, enable the required OPC-UA symbols and start the Soft PLC in RUN mode.

For this local lab setup, anonymous OPC-UA access is used. This configuration is intended only for localhost testing.

### 8. Test the MCP Tools

```bash
python test_mcp.py
```

This checks whether the PLC connection and the four MCP tools are working.

### 9. Start the Dashboard

```bash
streamlit run dashboard.py
```

Open the dashboard in your browser:

http://localhost:8501

Refresh the live telemetry, activate one fault scenario in CODESYS and run the AI diagnosis.

Review the generated maintenance plan and test the engineer approval or rejection workflow.

### 10. Run the Evaluation

After testing each fault scenario separately, execute:

```bash
python evaluate_agent.py
```

The evaluation results are saved in `eval_report.json`.

## Security and Current Limitations

This project is currently a local simulation and research prototype.

- PLC communication is read-only from the Python agent.
- No AI-generated command is written back to the PLC.
- The language model runs locally through Ollama.
- The database and diagnostic logs remain on the local machine.
- Anonymous OPC-UA access is used only for localhost lab testing.
- A real industrial deployment would require certificate-based OPC-UA security, proper authentication, network segmentation and additional validation.
- The current database contains four failure scenarios and four historical work order records.
- Chiller behaviour is simulated in CODESYS; it has not been validated against a physical chiller.

## Future Improvements

I would like to extend this project with:

- More industrial failure modes and maintenance records.
- OPC-UA certificate-based authentication and encryption.
- Improved fault detection and condition monitoring.
- Larger industrial maintenance datasets.
- More detailed evaluation of diagnostic accuracy and reliability.
- Integration with additional industrial assets.

## What I Learned

Working on this project helped me understand how different technologies can work together in an industrial environment.

Some of the important areas I explored were:

- PLC programming and industrial automation using CODESYS.
- OPC-UA communication between industrial systems and Python.
- Building local MCP servers and connecting them with an AI agent.
- Using SQLite for structured industrial maintenance information.
- Running local language models using Ollama.
- Designing controlled AI workflows with Python safety checks.
- Developing monitoring dashboards and human approval workflows.
- Evaluating AI-generated maintenance recommendations against known test scenarios.

## Author

**Surendar S**

LinkedIn: https://www.linkedin.com/in/surendar-srinivasan26

---

*This project is an independent engineering learning project developed to explore the practical use of local AI in industrial maintenance.*
