"""UI contract tests; bridge responses are captured without executing commands."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _wait_until
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import BashApprovalEvent
from tui.tui_src.ui.components import ApprovalBar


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
            await pilot.click(f"#btn_bash_{decision}_{safe_id}")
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
