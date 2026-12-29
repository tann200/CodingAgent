"""TUI-1: the reviewer's status shows in the sidebar status line, no pop-up.

The test drives the real app: a reviewer event replaces the previous status,
the frontier loop's own status is never shown, and the next status (a new
session, as after a run) clears the reviewer text.
"""

import pytest

from src.core.messaging.event_types import AgentStatus
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.start_view import show_start_view

pytestmark = pytest.mark.asyncio


async def test_reviewer_status_in_the_status_line(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(155, 60)) as pilot:
        show_start_view(app, False)  # the sidebar belongs to a conversation
        bus = app._bridge._bus
        # While the reviewer thinks, the status line says so.
        bus.publish_typed(AgentStatus(status="working", node="reviewer", task="Reviewing the change"))
        assert await _wait_until(pilot, lambda: "Reviewing the change" in screen_text(app), timeout=5)
        # The result replaces the "thinking" text.
        bus.publish_typed(AgentStatus(status="working", node="reviewer", task="Review: 2 points to check"))
        assert await _wait_until(pilot, lambda: "Review: 2 points to check" in screen_text(app), timeout=5)
        assert "Reviewing the change" not in screen_text(app)
        # The frontier loop publishes AgentStatus too; its task text stays hidden.
        bus.publish_typed(AgentStatus(status="working", node="frontier_loop", task="HIDDEN FRONTIER TASK TEXT"))
        await pilot.pause()
        await pilot.pause()
        text = screen_text(app)
        assert "HIDDEN FRONTIER TASK TEXT" not in text
        assert "Review: 2 points to check" in text
        # After the run the next status replaces the reviewer text.
        app._handle_session_new()
        assert await _wait_until(pilot, lambda: "Review: 2 points to check" not in screen_text(app), timeout=5)
        assert "Status: idle" in str(app.query_one("#sb_status").render())
