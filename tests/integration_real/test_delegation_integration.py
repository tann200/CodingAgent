"""Real integration coverage for single-level delegation.

``delegate_task_async`` is not mocked: the parent frontier loop really dispatches
the registered tool, which spawns a child graph against a real ``Orchestrator``.
Only the LLM boundary is scripted, with separate parent/child
``DeterministicAdapter`` scenarios selected by the live delegation-depth
context variable. Nested delegation remains deferred.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests.integration.mocks.deterministic_adapter import DeterministicAdapter


pytestmark = pytest.mark.integration_real

_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]

_PARENT_DELEGATE = [
    "```yaml\nname: delegate_task\narguments:\n"
    "  role: scout\n"
    "  subtask_description: Read REPORT.md and report the marker\n"
    "  mode: scout\n"
    "  task_id: delegation_probe\n"
    "```",
    "Done — the delegated scout reported the marker.",
]

_CHILD_SCOUT = [
    "SCOUT_MARKER_FOUND: the report contains the expected marker.",
]


def _trace_tools(workdir: Path) -> list[str]:
    trace_path = workdir / ".codingAgent" / "execution_trace.json"
    try:
        trace = json.loads(trace_path.read_text()) if trace_path.exists() else []
    except Exception:
        return []
    return [str(step.get("tool") or "") for step in trace if isinstance(step, dict)]


def _make_delegation_loop(monkeypatch, tmp_path: Path):
    from src.core.orchestration.orchestrator import Orchestrator

    monkeypatch.setattr("src.tools.tools_config._AUTONOMOUS_MODE", True)
    monkeypatch.setattr(
        "src.tools.tools_config._AUTONOMOUS_APPROVE", frozenset({"*"})
    )
    # The production policy disables delegation on compact/nano tiers; this
    # fixture is explicitly exercising the opt-in full delegation path.
    monkeypatch.setenv("CODINGAGENT_ALLOW_COMPACT_DELEGATION", "1")
    try:
        monkeypatch.setattr(
            "src.core.memory.distiller.generate_session_title",
            lambda msg: "Test Session",
        )
    except AttributeError:
        pass

    parent_adapter = DeterministicAdapter(
        scenarios={"parent_delegate": _PARENT_DELEGATE}
    )
    child_adapter = DeterministicAdapter(scenarios={"child_scout": _CHILD_SCOUT})
    parent_adapter.set_scenario("parent_delegate")
    child_adapter.set_scenario("child_scout")

    async def mock_call_model(messages, model=None, provider=None, *args, **kwargs):
        from src.tools.subagent_tools import _DELEGATION_DEPTH_VAR

        adapter = (
            child_adapter if _DELEGATION_DEPTH_VAR.get() > 0 else parent_adapter
        )
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, mock_call_model)
        except AttributeError:
            pass

    monkeypatch.setattr(
        "src.tools.subagent_tools.get_sessions_dir",
        lambda: tmp_path / ".codingAgent" / "sessions",
    )

    # Capture real final graph states without replacing any production logic.
    from src.core.orchestration import inference_loop

    states: list[dict] = []
    original_save = inference_loop._try_save_thread_state

    def capture_state(orch, state):
        states.append(state)
        return original_save(orch, state)

    monkeypatch.setattr(inference_loop, "_try_save_thread_state", capture_state)

    orch = Orchestrator(adapter=parent_adapter, working_dir=str(tmp_path))
    return orch, parent_adapter, child_adapter, states


def test_subagent_spawns_executes_and_merges_result(tmp_path: Path, monkeypatch) -> None:
    """A real delegated scout runs and its result reaches the parent transcript."""
    (tmp_path / "REPORT.md").write_text("SCOUT_MARKER_FOUND\n")
    orch, _, child_adapter, states = _make_delegation_loop(monkeypatch, tmp_path)

    messages = [{"role": "user", "content": "Delegate a scout to inspect REPORT.md"}]
    results = []
    for _ in range(12):
        results.append(orch.run_agent_once(None, messages, {}))
        time.sleep(0.05)
        if child_adapter.step_index >= len(_CHILD_SCOUT):
            break

    assert "delegate_task" in _trace_tools(tmp_path), _trace_tools(tmp_path)
    assert child_adapter.step_index > 0, "child graph did not consume a scripted turn"

    session_path = (
        tmp_path
        / ".codingAgent"
        / "sessions"
        / "session_delegation_probe.json"
    )
    assert session_path.exists(), "real child session was not persisted"
    child_payload = json.loads(session_path.read_text())
    assert "SCOUT_MARKER_FOUND" in json.dumps(child_payload)

    merged = [
        str(msg.get("content") or "")
        for state in states
        for msg in (state.get("history") or [])
        if isinstance(msg, dict)
        and "Subagent [scout] Execution Complete" in str(msg.get("content") or "")
    ]
    assert merged, "delegation result was not merged into the parent graph history"
    assert "SCOUT_MARKER_FOUND" in merged[-1], merged[-1][:500]
    assert results[-1]["status"] == "completed", results[-1]


@pytest.mark.skip(reason="nested delegation needs per-level scripted adapters")
def test_nested_delegation_depth_limit(tmp_path: Path, monkeypatch) -> None:
    """Deferred until single-level delegation is stable across providers."""
    pytest.skip("Requires per-level scripted adapters")
