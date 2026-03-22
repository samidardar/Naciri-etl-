"""
LangGraph state graph assembly for the ETL pipeline.

Defines the complete workflow:
  START → extract → transform → [conditional routing] → load/correct/error → END
"""

from langgraph.graph import StateGraph, END

from src.graph.state import ETLState
from src.graph.nodes import (
    extract_node,
    transform_node,
    correction_node,
    load_node,
    error_node,
    route_after_transform,
)


def build_etl_workflow() -> StateGraph:
    """Build and compile the LangGraph ETL workflow.

    Returns:
        A compiled StateGraph ready to be invoked.
    """
    graph = StateGraph(ETLState)

    # --- Register nodes ---
    graph.add_node("extract_node", extract_node)
    graph.add_node("transform_node", transform_node)
    graph.add_node("correction_node", correction_node)
    graph.add_node("load_node", load_node)
    graph.add_node("error_node", error_node)

    # --- Define edges ---
    # Entry point
    graph.set_entry_point("extract_node")

    # Extract → Transform (always)
    graph.add_edge("extract_node", "transform_node")

    # Transform → Conditional routing
    graph.add_conditional_edges(
        "transform_node",
        route_after_transform,
        {
            "load_node": "load_node",
            "correction_node": "correction_node",
            "error_node": "error_node",
        },
    )

    # Correction → Transform (retry loop)
    graph.add_edge("correction_node", "transform_node")

    # Load → END
    graph.add_edge("load_node", END)

    # Error → END
    graph.add_edge("error_node", END)

    return graph.compile()
