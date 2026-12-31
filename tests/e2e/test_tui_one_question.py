"""TUI-21: a question for permission stands once on the screen, whole, and leaves one line."""
from __future__ import annotations

import sys

import pytest

from tests.e2e.test_tui_first_day import (
    _chat_response,
    _connect,
    _submit_task,
    _tool_call,
    first_day_server,  # noqa: F401
)
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    visible_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ApprovalBar

pytestmark = pytest.mark.asyncio
_LONG = "python -m pytest " + " ".join(f"tests/test_number_{n}.py" for n in range(12)) + " --the-end"


@pytest.mark.parametrize("size", [(80, 24), (155, 60)])
@pytest.mark.parametrize("key, words", [("alt+y", "Allowed"), ("alt+n", "Denied")])
async def test_one_question_and_one_line(workspace, first_day_server, monkeypatch, size, key, words):  # noqa: F811
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    first_day_server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, first_day_server.endpoint)
        await pilot.press("escape")
        first_day_server.script(_chat_response(None, [_tool_call("bash", {"command": _LONG})]), _chat_response("Done."))
        await _submit_task(app, pilot, "run them")
        bar = app.query_one("#approval_bar", ApprovalBar)
        assert await _wait_until(pilot, lambda: bar.pending_count == 1, timeout=20)
        await pilot.pause(0.2)
        shown = screen_text(app)
        assert shown.count("Approval required") == 1 and shown.count("Allow (Alt+Y)") == 1
        assert "--the-end" in str(bar.query_one("#approval_bar_title").render()), "nobody allows what he cannot read"
        assert bar.region.height <= 12 and app.query_one("#user_input").region.bottom <= size[1]
        assert not app.query("#chat_log Button")
        assert "$ python -m pytest" in str(bar.query_one("#approval_bar_title").render())
        await pilot.press(key)
        assert await _wait_until(pilot, lambda: "Done." in visible_text(app), timeout=20), screen_text(app)
        assert not bar.has_class("visible")
        # After a no one line says so; after a yes the row of the command is enough (TUI-33).
        assert await _wait_until(pilot, lambda: visible_text(app).count("Denied:") == (words == "Denied"), timeout=20), visible_text(app)
        assert "Allowed:" not in visible_text(app)


async def test_a_long_question_can_be_read_with_the_keys(workspace):  # noqa: F811
    from tui.tui_src.ui.components import PendingApproval

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(80, 24)) as pilot:
        bar = app.query_one("#approval_bar", ApprovalBar)
        bar.enqueue(PendingApproval("bash", "a", "a", "bash", "\n".join(f"line {n}" for n in range(40)), False))
        await pilot.pause()
        assert "line 0" in screen_text(app) and "line 39" not in screen_text(app)
        assert "reads on" in screen_text(app)
        bar.focus()
        await pilot.press(*["down"] * 40)
        assert await _wait_until(pilot, lambda: "line 39" in screen_text(app), timeout=5)
        bar.enqueue(PendingApproval("tool", "b", "b", "web_search", 'query="x"', True))
        assert "1 of 2" in str(bar.query_one("#approval_bar_title").render())
        bar.remove_by_tid("a")
        await pilot.pause()
        assert "web_search" in screen_text(app) and bar.query_one("#approval_bar_asked").scroll_offset.y == 0


async def test_what_is_not_shown_is_named():
    from src.core.orchestration.pipeline.interactive_gate import _whole

    assert _whole("x" * 500) == "x" * 500
    assert "NOT SHOWN: 1000 more characters" in _whole("x" * 9000)
