"""An announced step or an empty answer does not end a run (FA26-41).

pytest-440, 2026-12-27: two runs in a row ended with a sentence like "Now run the
repository's relevant test suites:" and no tool call.  One counted as a success.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict

import pytest

from src.core.orchestration.graph.nodes.frontier_completion import handle_no_tool_completion
from src.core.orchestration.graph.unfinished_answer import answer_without_text, unfinished_reason
from src.core.orchestration.loop_guards import build_incomplete_turn_nudge


@pytest.mark.parametrize("text", [
    "Scratch files cleaned up. Now run the repository's relevant test suites:",
    "Let me run the repo's existing test suite to find failing tests — the bug may break existing tests.",
    "The fix is in place.\n\nNow I'll run the tests.",
    "Next, I will check the callers.",
    "I'm going to look at fixtures.py.",
    "<think>done?</think>Now let me verify the fix",
])
def test_an_announced_step_is_unfinished(text: str) -> None:
    assert unfinished_reason(text, tool_calls=5) == "announced_next_step"


@pytest.mark.parametrize("text", [
    "Fixed the crash in skipping.py. All 249 tests pass.",
    "Done. Let me know if you want a changelog entry.",
    "I changed `a.py`:\n- line 3 now returns 0\n- the test runs again",
    "The value is now checked before use.",
    "I'll be honest: this only fixes the first case. The second needs a new API.",
])
def test_a_summary_is_finished(text: str) -> None:
    assert unfinished_reason(text, tool_calls=5) is None


def test_empty_answer_and_plain_chat() -> None:
    assert unfinished_reason("", tool_calls=5) == "no_final_answer"
    assert unfinished_reason("<think>all good</think>", tool_calls=5) == "no_final_answer"
    assert unfinished_reason("Let me explain this", tool_calls=0) is None


def _finish(text: str, may_nudge: bool, nudged: int = 0) -> Dict[str, Any]:
    orch: Any = SimpleNamespace(working_dir=None, _session_modified_files={"a.py"}, _incomplete_nudge_retries=nudged)
    return handle_no_tool_completion(
        task="Fix the bug in a.py", content_text=text, turns_taken=9, tool_call_count=8,
        state={"modified_files": ["a.py"]}, orchestrator=orch, last_result={"ok": True},
        last_tool_name="edit_file_atomic", mutating_tool_calls_count=1, may_nudge=may_nudge)


def test_the_run_asks_for_the_step_but_never_fails_because_of_it() -> None:
    asked = _finish("Now run the tests:", may_nudge=True)
    assert (asked["ok"], asked["error_code"]) == (False, "announced_next_step")
    assert _finish("Now run the tests:", may_nudge=True, nudged=2)["ok"] is True
    assert _finish("Now run the tests:", may_nudge=False)["ok"] is True
    assert _finish("", may_nudge=True)["error_code"] == "no_final_answer"
    assert _finish("", may_nudge=True, nudged=1)["ok"] is True


def test_the_reminder_fits_the_case() -> None:
    step = build_incomplete_turn_nudge("announced_next_step", "x")
    assert "tool call" in step and "write_file" not in step
    assert "what you changed" in build_incomplete_turn_nudge("no_final_answer", "x")


def test_a_run_without_final_text_says_what_changed(tmp_path: Any) -> None:
    (tmp_path / "a.py").write_text("x")
    text = answer_without_text([str(tmp_path / "a.py"), str(tmp_path / "gone.py")], str(tmp_path))
    assert "a.py" in text and "gone.py" not in text and len(text) < 300
    assert answer_without_text([], str(tmp_path)) == ""


@pytest.mark.parametrize(("command", "allowed"), [
    ("python -m pytest -rs --version", True),
    ("python -m pytest -r s --version", True),
    ("python -m pytest -c x", False),
    ("python -r x", False),
    ("python -m pytestx -r x", False),
    ("ruby -r x", False),
])
def test_pytest_report_option_is_no_inline_code(command: str, allowed: bool, tmp_path: Any) -> None:
    from src.tools import _bash_safety

    result = _bash_safety._validate_bash_segment(command.split(), command, workdir=tmp_path, sandbox_enforced=False)
    assert ("inline code" not in str(result)) if allowed else result


@pytest.mark.asyncio
async def test_a_repeated_announcement_does_not_undo_a_good_edit(tmp_path: Any) -> None:
    """The reminder once replaced the last tool result and counted as a failed edit."""
    from unittest.mock import AsyncMock, patch

    from src.core.orchestration.graph.nodes import frontier_loop_node as loop

    orch: Any = SimpleNamespace(working_dir=str(tmp_path), _session_modified_files={"a.py"}, tool_registry=None,
                                msg_mgr=None, cancel_event=None, _incomplete_nudge_retries=0)
    seen = []

    def verdict(**kw: Any) -> Dict[str, Any]:
        seen.append(kw["last_result"])
        if len(seen) < 3:
            return {"ok": False, "error": "x", "error_code": "announced_next_step"}
        return {"ok": True, "_completion_detected": True}

    state = {"task": "Fix a.py", "history": [], "last_result": {"ok": True, "status": "ok"}, "working_dir": str(tmp_path)}
    reply = ({"choices": [{"message": {"content": "Now run it:"}}]}, "Now run it:", [])
    with patch.object(loop, "_prepare_turn_messages", new=AsyncMock(return_value=[{"role": "user", "content": "x"}])), \
            patch.object(loop, "_call_llm_for_turn", new=AsyncMock(return_value=reply)), \
            patch.object(loop, "handle_no_tool_completion", side_effect=verdict):
        result = await loop.frontier_loop_node(state, {"configurable": {"orchestrator": orch}})
    assert len(seen) == 3 and not any(isinstance(r, dict) and r.get("ok") is False for r in seen)
    assert not result.get("errors")
