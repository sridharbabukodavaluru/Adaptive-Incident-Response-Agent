# Adaptive Incident Response Agent

This repository now includes a starter Python framework for a stateful AIOps agent in [adaptive_incident_response_agent.py](/Users/sridharbabu/Documents/Code/SSC/cec-lcm-tools/marketplace-content/adaptive_incident_response_agent.py).

The goal is to move from one-off remediation scripts to a closed-loop incident workflow that:

- tracks incident state across steps
- retrieves similar historical resolutions
- avoids repeating failed fixes
- applies remediation actions
- stores successful outcomes back into long-term memory

## What is included

The starter implementation provides:

- `IncidentState`: a `TypedDict` for active incident context
- `MockVectorStore`: a stand-in for Pinecone, Milvus, or another vector database
- `KubernetesRemediationTool`: a mock action layer for restart and rollback operations
- `analyze_incident`: retrieves similar past incidents
- `determine_action`: chooses the next remediation strategy
- `apply_remediation`: executes the action and updates state
- `run_incident_response`: runs the workflow through LangGraph when available, with a local fallback loop otherwise

## State Model

The agent tracks the following core fields:

- `incident_id`: unique identifier for the active incident
- `telemetry_data`: normalized signals, metrics, and hints
- `past_resolutions`: retrieved historical incidents and winning actions
- `attempted_fixes`: remediation steps already tried in this session
- `current_status`: current lifecycle state
- `selected_action`: next action chosen by the planner
- `last_action_result`: latest tool execution result
- `resolution_summary`: final or escalation summary

Supported statuses:

- `investigating`
- `planning`
- `remediating`
- `resolved`
- `escalated`

## Workflow

The workflow follows this loop:

1. `analyze_incident`
2. `determine_action`
3. `apply_remediation`
4. If remediation fails, return to `determine_action`
5. If remediation succeeds, persist the resolution and end
6. If no safe action remains, escalate

This lets the agent behave like a state machine instead of a linear script.

## File Overview

- [adaptive_incident_response_agent.py](/Users/sridharbabu/Documents/Code/SSC/cec-lcm-tools/marketplace-content/adaptive_incident_response_agent.py): main stateful agent framework
- [requirements.txt](/Users/sridharbabu/Documents/Code/SSC/cec-lcm-tools/marketplace-content/requirements.txt): Python dependencies, including `langgraph`
- [binary_number_check.py](/Users/sridharbabu/Documents/Code/SSC/cec-lcm-tools/marketplace-content/binary_number_check.py): unrelated utility created earlier

## Installation

Create a virtual environment if you want an isolated setup, then install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running the Demo

Run the sample incident flow:

```bash
python3 adaptive_incident_response_agent.py
```

Expected behavior in the included demo:

- a deployment-related incident is loaded
- similar historical incidents are retrieved
- `image_rollback` is selected
- the remediation succeeds
- the resolution is written back into mock long-term memory

## LangGraph Behavior

The code supports two execution modes:

- If `langgraph` is installed, `build_incident_response_graph()` compiles and runs the workflow as a LangGraph state machine
- If `langgraph` is not installed, the code falls back to a local Python loop that mirrors the same transitions

This keeps the module runnable during early development while still aligning with the intended production architecture.

## How to Replace the Mocks

### Vector database

Replace `MockVectorStore` with a real implementation that:

- generates embeddings from incident telemetry and summaries
- stores vectors and metadata in Pinecone, Milvus, Weaviate, or another vector store
- retrieves top-k similar incidents for the current event
- upserts successful incident resolutions after closure

### Remediation tool

Replace `KubernetesRemediationTool.execute()` with real action handlers such as:

- Kubernetes Python client
- secure `kubectl` wrappers
- MCP tools
- AWS Lambda or internal automation APIs

Typical production safety controls include:

- namespace scoping
- workload allowlists
- dry-run support
- action budgets and rate limits
- approval gates for high-risk changes

## Example State Input

```python
demo_state = {
    "incident_id": "inc-2026-04-09-001",
    "telemetry_data": {
        "service": "checkout-api",
        "recent_deploy": True,
        "error_rate": 0.23,
        "latency_ms": 1800,
        "root_cause_hint": "bad_image",
        "signals": ["CrashLoopBackOff"],
    },
    "past_resolutions": [],
    "attempted_fixes": [],
    "current_status": "investigating",
}
```

## Suggested Next Steps

- connect telemetry ingestion from Prometheus, CloudWatch, or your logging pipeline
- swap in a real vector database for incident memory
- add human approval gates before high-risk actions
- persist short-term workflow state in Redis
- connect remediation to real Kubernetes or cloud tooling
- add tests for retry, escalation, and success paths

## Verification

The current implementation was verified with:

```bash
python3 adaptive_incident_response_agent.py
python3 -m py_compile adaptive_incident_response_agent.py
```
