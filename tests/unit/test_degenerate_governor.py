"""TG-15 regression tests: patch-spiral escalation + greeting-regression governor.

Named acceptance tests for the TASKLIST TG-15 row:
- synthetic per-file failure sequence triggers spiral injection + patch prohibition
- no-op patch counted as failure
- greeting mid-task with tool calls triggers continuation notice
- existing repetition guard unchanged (pinned in test_validation_authority_and_loop_guards)
"""

import asyncio
from types import SimpleNamespace

from src.core.orchestration.degenerate_governor import (
    PatchSpiralTracker,
    append_incomplete_turn_nudge,
    build_greeting_regression_notice,
    detect_greeting_regression,
    drain_patch_spiral_notices,
    get_or_create_patch_spiral_tracker,
    is_patch_tool,
)
from src.core.orchestration.graph.nodes.frontier_dispatch import execute_raw_tool

_ARGS = {"path": "spiral.py", "old_string": "x", "new_string": "y"}


def _fail() -> dict:
    return {"ok": False, "error": "old_string not found in file"}


def _ok() -> dict:
    return {"ok": True, "status": "ok"}


class TestPatchSpiralTracker:
    def test_consecutive_failures_trigger_spiral(self) -> None:
        t = PatchSpiralTracker()
        for _ in range(3):
            assert t.record("edit_file_atomic", "spiral.py", _ARGS, _fail()) is None
            assert not t.is_path_forbidden("spiral.py")
        notice = t.record("edit_file_atomic", "spiral.py", _ARGS, _fail())
        # 4th consecutive failure crosses the limit.
        assert notice is not None
        assert "spiral.py" in notice
        assert "write_file" in notice
        assert t.is_path_forbidden("spiral.py")
        # The notice is queued exactly once for the loop to drain.
        assert t.drain_notices() == [notice]
        assert t.drain_notices() == []

    def test_total_attempts_trigger_spiral_with_successes_interleaved(self) -> None:
        t = PatchSpiralTracker()
        results = [_fail(), _ok(), _fail(), _ok(), _fail(), _fail()]
        notices = [
            t.record("edit_file_atomic", "spiral.py", _ARGS, r) for r in results
        ]
        # Consecutive never reaches 4 (successes reset it), but the 6th
        # total attempt crosses the attempts limit.
        assert notices[-1] is not None
        assert all(n is None for n in notices[:-1])
        assert t.is_path_forbidden("spiral.py")

    def test_noop_patch_counts_as_failure(self) -> None:
        t = PatchSpiralTracker()
        noop = {"path": "noop.py", "old_string": "same", "new_string": "same"}
        notices = [
            t.record("edit_file_atomic", "noop.py", noop, _ok()) for _ in range(4)
        ]
        # The tool reports success, but old == new is a failed attempt:
        # the 4th consecutive no-op crosses the spiral limit.
        assert notices[-1] is not None
        assert all(n is None for n in notices[:-1])
        assert t.is_path_forbidden("noop.py")

    def test_success_resets_consecutive_but_keeps_attempts(self) -> None:
        t = PatchSpiralTracker()
        for _ in range(2):
            t.record("edit_file_atomic", "spiral.py", _ARGS, _fail())
        t.record("edit_file_atomic", "spiral.py", _ARGS, _ok())
        for _ in range(2):
            assert t.record("edit_file_atomic", "spiral.py", _ARGS, _fail()) is None
        # consecutive=2 < 4 and attempts=3 < 6: no spiral yet.
        assert not t.is_path_forbidden("spiral.py")

    def test_reset_path_clears_spiral(self) -> None:
        t = PatchSpiralTracker()
        for _ in range(4):
            t.record("edit_file_atomic", "spiral.py", _ARGS, _fail())
        assert t.is_path_forbidden("spiral.py")
        t.reset_path("spiral.py")
        assert not t.is_path_forbidden("spiral.py")
        # A fresh spiral requires crossing the threshold again.
        assert t.record("edit_file_atomic", "spiral.py", _ARGS, _fail()) is None

    def test_non_patch_tools_never_tracked(self) -> None:
        t = PatchSpiralTracker()
        for _ in range(10):
            t.record("write_file", "f.py", {"content": "z"}, _fail())
            t.record("bash", "f.py", {"command": "ls"}, _fail())
            t.record("delete_file", "f.py", {}, _fail())
        assert not t.is_path_forbidden("f.py")

    def test_non_dict_result_is_not_a_failure(self) -> None:
        t = PatchSpiralTracker()
        for _ in range(4):
            t.record("edit_file_atomic", "spiral.py", _ARGS, "string result")
        assert not t.is_path_forbidden("spiral.py")

    def test_tracker_bound_to_orchestrator(self) -> None:
        orch = SimpleNamespace()
        assert get_or_create_patch_spiral_tracker(orch) is get_or_create_patch_spiral_tracker(orch)

    def test_is_patch_tool_membership(self) -> None:
        assert is_patch_tool("edit_file_atomic")
        assert is_patch_tool("apply_patch")
        # write_file is the rewrite-from-scratch escape hatch, never blocked.
        assert not is_patch_tool("write_file")
        assert not is_patch_tool("bash")
        assert not is_patch_tool("")


class TestGreetingRegression:
    def test_greeting_mid_task_detected(self) -> None:
        assert detect_greeting_regression(
            "Hello! How can I help you today?", tool_calls_made=True
        )
        assert detect_greeting_regression(
            "how can i help you with that?", tool_calls_made=True
        )

    def test_greeting_before_any_tool_work_not_flagged(self) -> None:
        # First-turn greetings are handled by the generic completion nudge.
        assert not detect_greeting_regression(
            "Hello! How can I help you today?", tool_calls_made=False
        )

    def test_normal_work_text_not_flagged(self) -> None:
        assert not detect_greeting_regression(
            "I fixed the bug in app.py by validating the token expiry.",
            tool_calls_made=True,
        )
        assert not detect_greeting_regression("", tool_calls_made=True)

    def test_notice_is_steering_reminder(self) -> None:
        notice = build_greeting_regression_notice()
        assert notice.startswith("<system_reminder>")
        assert "continue the task" in notice.lower()


class TestSpiralEnforcementThroughDispatch:
    def test_forbidden_after_spiral_blocks_execution(self) -> None:
        calls: list = []

        def _exec(action: dict) -> dict:
            calls.append(action)
            return _fail()

        orch = SimpleNamespace(execute_tool=_exec, working_dir=None)
        action = {
            "name": "edit_file_atomic",
            "arguments": dict(_ARGS),
        }
        for _ in range(4):
            r = asyncio.run(execute_raw_tool(orch, action, "small", False))
            assert r.get("ok") is False
        assert len(calls) == 4
        # Fifth attempt: refused WITHOUT executing the tool.
        r5 = asyncio.run(execute_raw_tool(orch, action, "small", False))
        assert len(calls) == 4
        assert r5.get("error_code") == "patch_spiral_forbidden"
        assert "spiral.py" in str(r5.get("error") or "")

    def test_successful_rewrite_resets_and_allows_patch_again(self) -> None:
        calls: list = []
        state = {"fail": True}

        def _exec(action: dict) -> dict:
            calls.append(action)
            if state["fail"] and action.get("name") == "edit_file_atomic":
                return _fail()
            return _ok()

        orch = SimpleNamespace(execute_tool=_exec, working_dir=None)
        action = {"name": "edit_file_atomic", "arguments": dict(_ARGS)}
        for _ in range(4):
            asyncio.run(execute_raw_tool(orch, action, "small", False))
        # The rewrite-from-scratch escape hatch clears the spiral.
        asyncio.run(
            execute_raw_tool(
                orch,
                {"name": "write_file", "arguments": {"path": "spiral.py", "content": "fresh"}},
                "small",
                False,
            )
        )
        r = asyncio.run(execute_raw_tool(orch, action, "small", False))
        assert r.get("error_code") != "patch_spiral_forbidden"

    def test_spiral_notice_drained_after_dispatch(self) -> None:
        def _exec(action: dict) -> dict:
            return _fail()

        orch = SimpleNamespace(execute_tool=_exec, working_dir=None)
        action = {"name": "edit_file_atomic", "arguments": dict(_ARGS)}
        for _ in range(4):
            asyncio.run(execute_raw_tool(orch, action, "small", False))
        tracker = get_or_create_patch_spiral_tracker(orch)
        notices = tracker.drain_notices()
        assert len(notices) == 1
        assert "Patch-spiral guard" in notices[0]


class TestLoopHistoryHelpers:
    """TG-15 extraction: the history-mutating helpers frontier_loop_node calls.

    These pin the loop-node integration that previously lived inline there
    (greeting-nudge swap + post-dispatch spiral drain) after the module was
    split to respect the 600-LOC node-file ceiling.
    """

    def test_greeting_regression_swaps_generic_nudge(self) -> None:
        history = [{"role": "user", "content": "task"}]
        out = append_incomplete_turn_nudge(
            history,
            "unverified_text_only_completion",
            {"ok": False, "error": "no tool call"},
            content_text="Hello! How can I help you today?",
            tool_calls_made=True,
        )
        assert len(out) == 2
        assert out[-1]["role"] == "user"
        assert "Continue the task exactly where you left off" in out[-1]["content"]
        assert len(history) == 1  # input history is never mutated

    def test_generic_nudge_without_greeting_regression(self) -> None:
        out = append_incomplete_turn_nudge(
            [],
            "empty_response",
            {"ok": False, "error": "boom"},
            content_text="I fixed the bug.",
            tool_calls_made=True,
        )
        assert len(out) == 1
        assert "Incomplete turn (empty_response): boom" in out[0]["content"]

    def test_first_turn_greeting_uses_generic_nudge(self) -> None:
        # tool_calls_made=False: a first-turn greeting is the generic nudge's job.
        out = append_incomplete_turn_nudge(
            [],
            "empty_response",
            {},
            content_text="Hello! How can I help you today?",
            tool_calls_made=False,
        )
        assert "Incomplete turn" in out[0]["content"]

    def test_non_dict_last_result_does_not_crash(self) -> None:
        out = append_incomplete_turn_nudge(
            [], "mutation_failed", None, content_text="", tool_calls_made=True
        )
        assert "Incomplete turn" in out[0]["content"]

    def test_spiral_notices_drained_into_history(self) -> None:
        orch = SimpleNamespace(execute_tool=lambda action: _fail(), working_dir=None)
        action = {"name": "edit_file_atomic", "arguments": dict(_ARGS)}
        for _ in range(4):
            asyncio.run(execute_raw_tool(orch, action, "small", False))
        history = [{"role": "tool", "content": "x"}]
        out = drain_patch_spiral_notices(orch, history)
        assert len(out) == 2
        assert out[-1]["role"] == "user"
        assert "Patch-spiral guard" in out[-1]["content"]
        # Second drain: nothing queued, history is returned unchanged.
        assert drain_patch_spiral_notices(orch, out) is out

    def test_spiral_drain_without_orchestrator_is_identity(self) -> None:
        history = [{"role": "user", "content": "x"}]
        assert drain_patch_spiral_notices(None, history) is history
