"""
Tests for the LangGraph workflow structure.

Validates that the graph is correctly assembled with all nodes and edges.
"""

from src.graph.workflow import build_etl_workflow
from src.graph.nodes import route_after_transform


class TestWorkflowStructure:
    """Tests for graph assembly."""

    def test_workflow_compiles(self):
        """The workflow should compile without errors."""
        workflow = build_etl_workflow()
        assert workflow is not None

    def test_workflow_has_nodes(self):
        """All expected nodes should be registered."""
        workflow = build_etl_workflow()
        graph = workflow.get_graph()
        node_ids = [node.id for node in graph.nodes]
        assert "extract_node" in node_ids
        assert "transform_node" in node_ids
        assert "correction_node" in node_ids
        assert "load_node" in node_ids
        assert "error_node" in node_ids


class TestConditionalRouting:
    """Tests for the routing logic after transform."""

    def test_routes_to_load_on_success(self):
        """Valid extraction routes to load node."""
        state = {
            "extracted_data": "not_none",
            "validation_error": None,
            "retry_count": 0,
        }
        assert route_after_transform(state) == "load_node"

    def test_routes_to_correction_on_error(self):
        """Validation error with retries left routes to correction."""
        state = {
            "extracted_data": None,
            "validation_error": "some error",
            "retry_count": 1,
        }
        assert route_after_transform(state) == "correction_node"

    def test_routes_to_error_on_max_retries(self):
        """Exhausted retries route to error node."""
        state = {
            "extracted_data": None,
            "validation_error": "persistent error",
            "retry_count": 3,
        }
        assert route_after_transform(state) == "error_node"

    def test_routes_to_error_on_exceeded_retries(self):
        """Over max retries also routes to error."""
        state = {
            "extracted_data": None,
            "validation_error": "error",
            "retry_count": 5,
        }
        assert route_after_transform(state) == "error_node"
