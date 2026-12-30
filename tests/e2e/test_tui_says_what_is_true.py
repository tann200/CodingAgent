"""What the screen says about this message is about this message, and about what goes on now.

Found on 2026-12-30 by working in the TUI: the server stopped, and the answer of the message before
was shown as the new one; a question after a change said "Changed calc.py"; "Working: the model
thinks" while the TUI waited for the user; a red "checking…" beside a server that had answered.
"""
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
from tui.tui_src.ui.components.task_receipt import TaskReceiptCard

pytestmark = pytest.mark.asyncio


@pytest.fixture
def server(first_day_server, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    first_day_server.release.set()
    return first_day_server


def _line(app, name: str) -> str:
    return str(app.query_one(name).render())


async def test_a_failed_message_does_not_show_the_answer_before_it(workspace, server):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(110, 50)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_chat_response("The capital is Tallinn."))
        await _submit_task(app, pilot, "which capital")
        assert await _wait_until(pilot, lambda: "Tallinn" in visible_text(app), timeout=20)
        assert await _wait_until(pilot, lambda: "checking" not in _line(app, "#mode_line"), timeout=10)

        def gone():
            raise ConnectionResetError

        server._next = gone
        await _submit_task(app, pilot, "and the river")
        assert await _wait_until(pilot, lambda: "There is no answer" in visible_text(app), timeout=60), screen_text(app)
        assert visible_text(app).count("The capital is Tallinn") == 1
        assert "llm_call_failed" not in visible_text(app)
        assert await _wait_until(pilot, lambda: "not connected" in _line(app, "#mode_line"), timeout=10)


async def test_a_question_after_a_change_did_not_change_anything(workspace, server):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(110, 50)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(
            _chat_response(None, [_tool_call("write_file", {"path": "notes.txt", "content": "one"})]),
            _chat_response("I wrote the notes."),
        )
        await _submit_task(app, pilot, "write notes")
        assert await _wait_until(pilot, lambda: len(app.query(TaskReceiptCard)) == 1, timeout=30), screen_text(app)
        assert any("notes.txt" in name for name in app._latest_receipt["files"])
        server.script(_chat_response("It is a text file."))
        await _submit_task(app, pilot, "what is it")
        assert await _wait_until(pilot, lambda: "It is a text file" in visible_text(app), timeout=20)
        assert await _wait_until(pilot, lambda: app._latest_receipt.get("files") == [], timeout=10), app._latest_receipt
        assert app._latest_receipt["checks_passed"] == []
        # The same file again: that is a change of this message.
        server.script(
            _chat_response(None, [_tool_call("write_file", {"path": "notes.txt", "content": "one and two"}, "call_again")]),
            _chat_response("I added two."),
        )
        await _submit_task(app, pilot, "add two")
        assert await _wait_until(
            pilot, lambda: any("notes.txt" in name for name in app._latest_receipt.get("files") or []), timeout=30
        ), app._latest_receipt


async def test_the_clock_says_that_it_waits_for_the_user(workspace, server):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(110, 50)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_chat_response(None, [_tool_call("bash", {"command": "python -m pytest -q"})]), _chat_response("Done."))
        await _submit_task(app, pilot, "run the tests")
        bar = app.query_one("#approval_bar", ApprovalBar)
        assert await _wait_until(pilot, lambda: bar.pending_count == 1, timeout=20)
        assert await _wait_until(pilot, lambda: "waits for your Allow or Deny" in _line(app, "#working_line"), timeout=5)
        await pilot.press("alt+n")
        assert await _wait_until(pilot, lambda: not app.query_one("#working_line").display or "waits for your" not in _line(app, "#working_line"), timeout=20)
