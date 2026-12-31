"""TUI-19: a newer version is one line of the start page."""
from __future__ import annotations

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui import _bridge_tools
from tui.tui_src.ui.app import AgentApp


@pytest.mark.asyncio
@pytest.mark.parametrize("words", ["CodingAgent 0.2.0 is out (this is 0.1.0): codingagent upgrade", ""])
async def test_the_start_page_says_it(workspace, monkeypatch, words):  # noqa: F811
    asked: list[int] = []
    monkeypatch.setattr(_bridge_tools, "update_words", lambda: asked.append(1) or words)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(100, 30)) as pilot:
        assert await _wait_until(pilot, lambda: bool(asked) and "/project other project" in screen_text(app), timeout=25), (asked, screen_text(app))
        await pilot.pause(0.3)
        assert ("is out" in screen_text(app)) is bool(words) and len(asked) == 1
