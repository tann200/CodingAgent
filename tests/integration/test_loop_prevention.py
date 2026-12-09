"""Integration test for identical-repeat failure loop prevention inside frontier_loop_node."""

from __future__ import annotations

import json

import pytest

from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

pytestmark = pytest.mark.integration

_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


def test_loop_prevention(tmp_path, monkeypatch):
    """Repeating the exact same failing tool call 3x triggers frontier_loop_node's repeat guard."""
    repeated_failing_call = (
        "```yaml\nname: read_file\narguments:\n  path: does_not_exist.py\n```"
    )
    scenarios = {
        "loop_scenario": [
            repeated_failing_call,
            repeated_failing_call,
            repeated_failing_call,
            repeated_failing_call,
            repeated_failing_call,
            repeated_failing_call,
            "I will stop looping now.",
        ]
    }
    adapter = DeterministicAdapter(scenarios=scenarios)
    adapter.set_scenario("loop_scenario")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for target in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(target, mock_call_model, raising=False)

    orchestrator = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    try:
        orchestrator.run_agent_once(None, [{"role": "user", "content": "Inspect missing file"}], {})
    finally:
        orchestrator.close()

    # Identical failing tool repeats must be blocked before executing all 6 repeats.
    trace_path = tmp_path / ".codingAgent" / "execution_trace.json"
    assert trace_path.exists(), "execution_trace.json not found"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    assert 1 <= len(trace) <= 2, f"Expected identical-repeat guard to block executions at <=2, got {len(trace)}"
