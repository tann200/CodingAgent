"""TUI-9: plan mode may write plan documents, and only those.

Plan mode blocks every write tool until the plan is approved --
including the write of the plan document itself.  The rule now:
a write whose ``path`` is a markdown file under a ``plans`` directory
is not blocked; everything else stays blocked pending approval.
Both gates carry the rule (the loop gate in ``frontier_completion``
and the pipeline gate in ``pipeline/permissions``), so a plan document
write can never pass one gate and be refused by the other.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from src.core.orchestration.plan_mode import PlanMode


def _enabled_orch() -> SimpleNamespace:
    pm = PlanMode()
    pm.enable()
    return SimpleNamespace(plan_mode=pm, _plan_mode_approved=False)


# ---------------------------------------------------------------------------
# The rule itself
# ---------------------------------------------------------------------------


def test_a_plan_document_is_a_markdown_file_under_a_plans_directory() -> None:
    from src.core.orchestration.plan_mode import is_plan_document

    assert is_plan_document("plans/night.md")
    assert is_plan_document("docs/plans/quality/PLAN.md")
    assert is_plan_document("src/plans/deep/report.markdown")
    assert is_plan_document(r"plans\windows-style.md")
    assert not is_plan_document("plans/../src/a.py"), "traversal lands outside"
    assert not is_plan_document("src/a.py")
    assert not is_plan_document("plans/notes.txt"), "a document, not a note"
    assert not is_plan_document("myplans.md"), "the file name is not a directory"
    assert not is_plan_document("")
    assert not is_plan_document("plans")


def test_only_the_path_writing_tools_take_the_exception() -> None:
    from src.core.orchestration.plan_mode import writes_only_plan_document

    assert writes_only_plan_document("write_file", {"path": "plans/a.md"})
    assert writes_only_plan_document("edit_file_atomic", {"path": "plans/a.md"})
    assert not writes_only_plan_document("bash", {"path": "plans/a.md"}), "bash can write anywhere"
    assert not writes_only_plan_document("write_file", {"path": "src/a.py"})
    assert not writes_only_plan_document("write_file", None)
    assert not writes_only_plan_document("write_file", {"command": "x"})


def test_is_blocked_keeps_everything_else_blocked() -> None:
    pm = PlanMode()
    pm.enable()
    assert not pm.is_blocked("write_file", {"path": "plans/a.md"})
    assert pm.is_blocked("write_file", {"path": "src/a.py"})
    assert pm.is_blocked("bash", {"command": "echo hi > src/a.py"})
    assert pm.is_blocked("write_file"), "no arguments: blocked as before"
    pm.disable()
    assert not pm.is_blocked("write_file", {"path": "src/a.py"})


# ---------------------------------------------------------------------------
# Both gates carry the rule
# ---------------------------------------------------------------------------


def test_the_pipeline_gate_lets_a_plan_document_write_through() -> None:
    from src.core.orchestration.pipeline.permissions import _check_plan_mode_guard

    orch = _enabled_orch()
    assert _check_plan_mode_guard(orch, "write_file", {"path": "plans/a.md"}) is None
    blocked = _check_plan_mode_guard(orch, "write_file", {"path": "src/a.py"})
    assert blocked and blocked["ok"] is False and "not been" in blocked["error"]
    assert _check_plan_mode_guard(orch, "write_file") is not None, "no arguments: blocked"
    orch._plan_mode_approved = True
    assert _check_plan_mode_guard(orch, "write_file", {"path": "src/a.py"}) is None


def test_the_loop_gate_lets_a_plan_document_write_through() -> None:
    from src.core.orchestration.graph.nodes.frontier_completion import _plan_mode_blocks

    orch = _enabled_orch()
    assert not _plan_mode_blocks(orch, "write_file", {"path": "plans/a.md"})
    assert _plan_mode_blocks(orch, "write_file", {"path": "src/a.py"})
    assert _plan_mode_blocks(orch, "write_file"), "no arguments: blocked"
    orch._plan_mode_approved = True
    assert not _plan_mode_blocks(orch, "write_file", {"path": "src/a.py"})


# ---------------------------------------------------------------------------
# The loop behaves accordingly
# ---------------------------------------------------------------------------


def _drive(state: Any, responses: List[Dict[str, Any]]) -> Dict[str, Any]:
    from src.core.orchestration.graph.nodes.frontier_loop_node import frontier_loop_node

    orch = _enabled_orch()
    orch.working_dir = None
    orch.llm_client = None
    orch.tool_registry = SimpleNamespace(get_openai_functions=lambda: [])
    orch.event_bus = None
    orch._session_modified_files = set()
    with (
        patch(
            "src.core.orchestration.graph.nodes.frontier_loop_node._resolve_orchestrator",
            return_value=orch,
        ),
        patch(
            "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
            new=AsyncMock(side_effect=responses),
        ),
    ):
        return asyncio.run(frontier_loop_node(state, config={}))


def _write_call(path: str, call_id: str = "c1") -> Dict[str, Any]:
    import json

    return {
        "choices": [{"message": {"content": "", "tool_calls": [
            {"id": call_id, "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": path, "content": "# Plan\n"}),
            }}]}}],
    }


def test_a_plan_document_write_is_not_blocked_in_the_loop() -> None:
    state = {
        "task": "write the plan",
        "history": [],
        "tool_call_count": 0,
        "max_tool_calls": 5,
        "max_turns": 2,
        "model_tier": "frontier",
    }
    result = _drive(state, [
        _write_call("plans/plan.md"),
        {"choices": [{"message": {"content": "The plan is written."}}]},
    ])
    assert result.get("awaiting_plan_approval") is not True, "a plan document is not held back"


def test_a_code_write_is_still_blocked_in_the_loop() -> None:
    state = {
        "task": "write the plan",
        "history": [],
        "tool_call_count": 0,
        "max_tool_calls": 5,
        "max_turns": 2,
        "model_tier": "frontier",
    }
    result = _drive(state, [_write_call("src/calc.py")])
    assert result["awaiting_plan_approval"] is True
    assert result["plan_mode_blocked_tool"] == "write_file"
    assert result["run"]["status"] == "awaiting_approval"
