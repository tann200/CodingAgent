"""UI contract tests; bridge responses are captured without executing commands."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from src.core.orchestration import approval_gate as gates
from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _wait_until
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import BashApprovalEvent, ToolPermissionEvent
from tui.tui_src.ui.components import ApprovalBar


@pytest.fixture(autouse=True)
def _reset_gates():
    yield
    gates.reset_approval_gate()


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["allow", "deny"])
@pytest.mark.parametrize("interaction", ["click", "keyboard"])
@pytest.mark.parametrize("raw_id", ["tool:with/slashes_and_underscores", "123"])
async def test_bash_approval_preserves_identity_and_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    decision: str,
    interaction: str,
    raw_id: str,
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    app = AgentApp(working_dir=ws, trusted=True)
    approved, denied = Mock(), Mock()
    monkeypatch.setattr(app._bridge, "bash_approved", approved)
    monkeypatch.setattr(app._bridge, "bash_denied", denied)
    digest = "test-action-digest"
    safe_id = app._safe_dom_id(raw_id)

    async with app.run_test(size=(120, 40)) as pilot:
        app.post_message(BashApprovalEvent(raw_id, "echo test", digest))
        bar = app.query_one("#approval_bar", ApprovalBar)
        assert await _wait_until(pilot, lambda: bar.has_class("visible"), timeout=5)
        session_id = app._bridge.current_session_id()
        if interaction == "keyboard":
            await pilot.press("alt+y" if decision == "allow" else "alt+n")
        else:
            await pilot.click(f"#approval_bar_{decision}")
        callback = approved if decision == "allow" else denied
        assert await _wait_until(pilot, lambda: callback.called, timeout=5)
        callback.assert_called_once_with(
            raw_id, session_id=session_id, action_digest=digest
        )
        (denied if decision == "allow" else approved).assert_not_called()
        assert await _wait_until(
            pilot, lambda: not bar.has_class("visible"), timeout=5
        )
        assert not list(app.query(f"#bash_approval_{safe_id}"))


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["allow", "deny"])
@pytest.mark.parametrize("kind", ["bash", "tool"])
async def test_approval_ownership_scoped_to_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    decision: str,
    kind: str,
) -> None:
    """Exercise the real owner scope, both app lifecycles and B's UI response."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws_a = tmp_path / "repo_a"
    ws_a.mkdir()
    ws_b = tmp_path / "repo_b"
    ws_b.mkdir()

    app_a = AgentApp(working_dir=ws_a, trusted=True)
    app_b = AgentApp(working_dir=ws_b, trusted=True)

    orch_a = app_a._bridge._orchestrator
    orch_b = app_b._bridge._orchestrator
    assert orch_a is not None and orch_b is not None

    assert app_a._bridge._typed_bus is not app_b._bridge._typed_bus
    register = getattr(gates, f"register_{kind}_gate")
    resolve = getattr(gates, f"resolve_{kind}_gate")
    denied = getattr(gates, f"is_{kind}_denied")

    def request(orch, call):
        return register(call["id"], action_digest=call["digest"])

    monkeypatch.setattr("src.core.orchestration.tool_execution_pipeline.execute_tool_impl", request)
    async with app_b.run_test(size=(120, 40)) as pilot:
        async with app_a.run_test(size=(120, 40)):
            orch_a._current_task_id = "task-a"
            orch_b._current_task_id = "task-b"
            a = orch_a.execute_tool({"id": "a", "digest": "da"})
            b = orch_b.execute_tool({"id": "b", "digest": "db"})
            orch_a._current_task_id = "next-task"
            await app_a.run_action("quit_app")
        assert a.is_set() and denied("a", "task-a", "da")
        app_a._bridge.cleanup()
        assert not resolve("b", True, "task-a", "db")
        assert not resolve("b", True, "task-b", "wrong")
        assert not b.is_set()
        app_b.post_message(
            BashApprovalEvent("b", "echo test", "db") if kind == "bash"
            else ToolPermissionEvent("delete_file", {}, "b", "db")
        )
        bar = app_b.query_one("#approval_bar", ApprovalBar)
        assert await _wait_until(pilot, lambda: bar.has_class("visible"), timeout=5)
        if kind == "bash":  # TUI-26: a deletion can be allowed for the session
            assert not bar.query_one("#approval_bar_always").display
            await pilot.press("alt+a")
        assert not b.is_set() and bar.pending_count == 1
        orch_b._current_task_id = "different-session"
        await pilot.press("alt+y")
        assert not b.is_set() and bar.pending_count == 1
        orch_b._current_task_id = "task-b"
        await pilot.press("alt+y" if decision == "allow" else "alt+n")
        assert await _wait_until(pilot, b.is_set, timeout=5)
        assert denied("b", "task-b", "db") == (decision == "deny")
        assert not resolve("b", True, "task-b", "db")
