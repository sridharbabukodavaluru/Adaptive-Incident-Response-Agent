from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Protocol, TypedDict

try:
    from langgraph.graph import END, START, StateGraph
except ImportError:
    END = "__end__"
    START = "__start__"
    StateGraph = None


IncidentStatus = Literal["investigating", "planning", "remediating", "resolved", "escalated"]


class IncidentState(TypedDict, total=False):
    incident_id: str
    telemetry_data: dict[str, Any]
    past_resolutions: list[dict[str, Any]]
    attempted_fixes: list[str]
    current_status: IncidentStatus
    selected_action: Optional[str]
    last_action_result: Optional[str]
    resolution_summary: Optional[str]


class VectorStore(Protocol):
    def search_similar_incidents(
        self,
        telemetry_data: dict[str, Any],
        top_k: int = 3,
    ) -> list[dict[str, Any]]:
        """Return the most similar historical incidents."""

    def upsert_resolution(
        self,
        incident_id: str,
        telemetry_data: dict[str, Any],
        action: str,
        resolution_summary: str,
    ) -> None:
        """Persist the successful incident pattern for later retrieval."""


@dataclass
class IncidentRecord:
    incident_id: str
    symptoms: set[str]
    successful_action: str
    resolution_summary: str
    metadata: dict[str, Any] = field(default_factory=dict)


class MockVectorStore:
    """In-memory stand-in for Pinecone/Milvus backed incident embeddings."""

    def __init__(self) -> None:
        self._records: list[IncidentRecord] = [
            IncidentRecord(
                incident_id="hist-001",
                symptoms={"crashloopbackoff", "oomkilled", "memory"},
                successful_action="service_restart",
                resolution_summary="Restarted the overloaded service after memory pressure cleared.",
            ),
            IncidentRecord(
                incident_id="hist-002",
                symptoms={"5xx", "recent_deploy", "bad_image", "latency"},
                successful_action="image_rollback",
                resolution_summary="Rolled back the last image after a faulty deployment introduced 5xx errors.",
            ),
        ]

    def search_similar_incidents(
        self,
        telemetry_data: dict[str, Any],
        top_k: int = 3,
    ) -> list[dict[str, Any]]:
        current_symptoms = _telemetry_to_symptoms(telemetry_data)
        ranked_records = sorted(
            self._records,
            key=lambda record: len(record.symptoms & current_symptoms),
            reverse=True,
        )

        matches: list[dict[str, Any]] = []
        for record in ranked_records[:top_k]:
            similarity_score = len(record.symptoms & current_symptoms)
            if similarity_score == 0:
                continue
            matches.append(
                {
                    "incident_id": record.incident_id,
                    "successful_action": record.successful_action,
                    "resolution_summary": record.resolution_summary,
                    "similarity_score": similarity_score,
                }
            )
        return matches

    def upsert_resolution(
        self,
        incident_id: str,
        telemetry_data: dict[str, Any],
        action: str,
        resolution_summary: str,
    ) -> None:
        self._records.append(
            IncidentRecord(
                incident_id=incident_id,
                symptoms=_telemetry_to_symptoms(telemetry_data),
                successful_action=action,
                resolution_summary=resolution_summary,
            )
        )


@dataclass
class RemediationResult:
    success: bool
    details: str


class KubernetesRemediationTool:
    """Mock action layer that would later call kubectl, MCP, or cloud APIs."""

    def execute(self, action: str, telemetry_data: dict[str, Any]) -> RemediationResult:
        recent_deploy = bool(telemetry_data.get("recent_deploy"))
        root_cause_hint = telemetry_data.get("root_cause_hint", "")

        if action == "service_restart":
            if recent_deploy or root_cause_hint == "bad_image":
                return RemediationResult(
                    success=False,
                    details="Restart failed because the current image appears unhealthy.",
                )
            return RemediationResult(
                success=True,
                details="Deployment restarted successfully and pods returned to Ready state.",
            )

        if action == "image_rollback":
            if recent_deploy or root_cause_hint == "bad_image":
                return RemediationResult(
                    success=True,
                    details="Rolled back to the previous image and error rates normalized.",
                )
            return RemediationResult(
                success=False,
                details="Rollback was skipped because no recent deployment anomaly was detected.",
            )

        return RemediationResult(success=False, details=f"Unsupported action: {action}")


def analyze_incident(
    state: IncidentState,
    vector_store: VectorStore,
) -> IncidentState:
    """Investigating -> Planning: pull similar incidents into working memory."""
    similar_incidents = vector_store.search_similar_incidents(state["telemetry_data"])
    return {
        "past_resolutions": similar_incidents,
        "current_status": "planning",
    }


def determine_action(state: IncidentState) -> IncidentState:
    """Planning -> Remediating/Escalated: pick the next action without repeating failures."""
    attempted_fixes = set(state.get("attempted_fixes", []))

    for incident in state.get("past_resolutions", []):
        candidate = incident["successful_action"]
        if candidate not in attempted_fixes:
            return {
                "selected_action": candidate,
                "current_status": "remediating",
            }

    fallback_actions = _default_actions_for_telemetry(state["telemetry_data"])
    for candidate in fallback_actions:
        if candidate not in attempted_fixes:
            return {
                "selected_action": candidate,
                "current_status": "remediating",
            }

    return {
        "selected_action": None,
        "current_status": "escalated",
        "resolution_summary": "All automated remediation strategies were exhausted.",
    }


def apply_remediation(
    state: IncidentState,
    remediation_tool: KubernetesRemediationTool,
    vector_store: VectorStore,
) -> IncidentState:
    """
    Remediating -> Resolved/Planning/Escalated.

    On failure we append the attempted fix and loop back to determine_action.
    On success we append the fix, persist the outcome into long-term memory, and finish.
    """
    selected_action = state.get("selected_action")
    attempted_fixes = list(state.get("attempted_fixes", []))

    if not selected_action:
        return {
            "current_status": "escalated",
            "resolution_summary": "No remediation action was available for execution.",
        }

    if selected_action not in attempted_fixes:
        attempted_fixes.append(selected_action)

    result = remediation_tool.execute(selected_action, state["telemetry_data"])

    if result.success:
        resolution_summary = (
            f"Incident {state['incident_id']} resolved with {selected_action}: {result.details}"
        )
        vector_store.upsert_resolution(
            incident_id=state["incident_id"],
            telemetry_data=state["telemetry_data"],
            action=selected_action,
            resolution_summary=resolution_summary,
        )
        return {
            "attempted_fixes": attempted_fixes,
            "last_action_result": result.details,
            "resolution_summary": resolution_summary,
            "current_status": "resolved",
        }

    return {
        "attempted_fixes": attempted_fixes,
        "last_action_result": result.details,
        "current_status": "planning",
    }


def build_incident_response_graph(
    vector_store: VectorStore,
    remediation_tool: KubernetesRemediationTool,
):
    """Create the LangGraph workflow when the dependency is installed."""
    if StateGraph is None:
        raise ImportError(
            "langgraph is not installed. Install requirements.txt to compile the workflow."
        )

    workflow = StateGraph(IncidentState)

    workflow.add_node(
        "analyze_incident",
        lambda state: analyze_incident(state, vector_store),
    )
    workflow.add_node("determine_action", determine_action)
    workflow.add_node(
        "apply_remediation",
        lambda state: apply_remediation(state, remediation_tool, vector_store),
    )

    workflow.add_edge(START, "analyze_incident")
    workflow.add_edge("analyze_incident", "determine_action")
    workflow.add_edge("determine_action", "apply_remediation")
    workflow.add_conditional_edges(
        "apply_remediation",
        route_after_remediation,
        {
            "retry": "determine_action",
            "resolved": END,
            "escalated": END,
        },
    )

    return workflow.compile()


def run_incident_response(
    initial_state: IncidentState,
    vector_store: Optional[VectorStore] = None,
    remediation_tool: Optional[KubernetesRemediationTool] = None,
) -> IncidentState:
    """
    Run the incident workflow.

    If LangGraph is installed we execute the compiled graph.
    Otherwise we fall back to a simple local loop so the starter code remains runnable.
    """
    vector_store = vector_store or MockVectorStore()
    remediation_tool = remediation_tool or KubernetesRemediationTool()

    if StateGraph is not None:
        graph = build_incident_response_graph(vector_store, remediation_tool)
        return graph.invoke(initial_state)

    return _run_without_langgraph(initial_state, vector_store, remediation_tool)


def route_after_remediation(state: IncidentState) -> str:
    if state["current_status"] == "resolved":
        return "resolved"
    if state["current_status"] == "escalated":
        return "escalated"
    return "retry"


def _default_actions_for_telemetry(telemetry_data: dict[str, Any]) -> list[str]:
    if telemetry_data.get("recent_deploy") or telemetry_data.get("root_cause_hint") == "bad_image":
        return ["image_rollback", "service_restart"]
    return ["service_restart", "image_rollback"]


def _telemetry_to_symptoms(telemetry_data: dict[str, Any]) -> set[str]:
    symptoms: set[str] = set()

    if telemetry_data.get("recent_deploy"):
        symptoms.add("recent_deploy")
    if telemetry_data.get("error_rate", 0) > 0.05:
        symptoms.add("5xx")
    if telemetry_data.get("latency_ms", 0) > 1000:
        symptoms.add("latency")

    root_cause_hint = telemetry_data.get("root_cause_hint")
    if isinstance(root_cause_hint, str) and root_cause_hint:
        symptoms.add(root_cause_hint)

    for raw_signal in telemetry_data.get("signals", []):
        if isinstance(raw_signal, str):
            symptoms.add(raw_signal.lower())

    return symptoms


def _run_without_langgraph(
    initial_state: IncidentState,
    vector_store: VectorStore,
    remediation_tool: KubernetesRemediationTool,
) -> IncidentState:
    """Fallback runner that mirrors the same state-machine transitions."""
    state: IncidentState = dict(initial_state)
    state.setdefault("attempted_fixes", [])
    state.update(analyze_incident(state, vector_store))

    while True:
        state.update(determine_action(state))
        if state["current_status"] == "escalated":
            return state

        state.update(apply_remediation(state, remediation_tool, vector_store))
        if state["current_status"] in {"resolved", "escalated"}:
            return state


if __name__ == "__main__":
    demo_state: IncidentState = {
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

    final_state = run_incident_response(demo_state)
    print("Final state:")
    for key, value in final_state.items():
        print(f"{key}: {value}")
