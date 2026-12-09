import pytest
from src.core.orchestration.orchestrator import Orchestrator
from unittest.mock import patch

# ruff: noqa: E501
import itertools

pytestmark = pytest.mark.integration


def test_orchestrator_instantiation(tmp_path):
    """Test that the orchestrator can be instantiated."""
    orch = Orchestrator(working_dir=str(tmp_path))
    assert orch is not None
    assert orch.msg_mgr is not None


def test_orchestrator_graph_compiles(tmp_path):
    """Test that the canonical AgentRunner graph can be compiled."""
    from src.core.orchestration.graph.builder import compile_agent_graph

    graph = compile_agent_graph()
    assert graph is not None


def test_orchestrator_run_with_mocked_llm(tmp_path):
    """Test that orchestrator completes cleanly with a mocked LLM response."""
    orch = Orchestrator(working_dir=str(tmp_path), allow_external_working_dir=True)

    simple_response = {
        "choices": [{"message": {"content": "Task completed successfully."}}]
    }
    response_iter = itertools.cycle([simple_response])

    async def mock_call(*args, **kwargs):
        return next(response_iter)

    try:
        with patch(
            "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
            side_effect=mock_call,
        ):
            with patch(
                "src.core.inference.llm_manager.call_model",
                side_effect=mock_call,
            ):
                res = orch.run_agent_once(
                    None, [{"role": "user", "content": "hello"}], {}
                )
    finally:
        orch.close()

    assert isinstance(res, dict)
    assert not res.get("error"), f"Unexpected error: {res.get('error')}"
    assert "Task completed successfully." in str(res.get("assistant_message") or "")
