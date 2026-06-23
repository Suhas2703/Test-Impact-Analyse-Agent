from typing import TypedDict

try:
    from langgraph.graph import END, StateGraph
except Exception:  # pragma: no cover - lets docs/tests run without optional runtime quirks
    END = "END"
    StateGraph = None


class ImpactWorkflowState(TypedDict, total=False):
    repository_path: str
    changed_files: list[dict[str, object]]
    tests: list[dict[str, object]]
    recommendations: dict[str, object]


def build_impact_workflow():
    if StateGraph is None:
        return None

    graph = StateGraph(ImpactWorkflowState)
    graph.add_node("scm", lambda state: state)
    graph.add_node("analyze_code", lambda state: state)
    graph.add_node("discover_tests", lambda state: state)
    graph.add_node("rank", lambda state: state)
    graph.set_entry_point("scm")
    graph.add_edge("scm", "analyze_code")
    graph.add_edge("analyze_code", "discover_tests")
    graph.add_edge("discover_tests", "rank")
    graph.add_edge("rank", END)
    return graph.compile()

