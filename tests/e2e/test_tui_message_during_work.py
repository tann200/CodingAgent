"""TUI-29: what the user sends while the agent works always reaches the model, once; after a stop it is in the box."""
from __future__ import annotations

import json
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
from tui.tui_src.ui.components import ChatTextArea

pytestmark = pytest.mark.asyncio


def _with(server, words: str) -> list[int]:
    return [n for n, turn in enumerate(server.turns) if words in json.dumps(turn)]


async def _typed(app, pilot, words: str) -> None:
    box = app.query_one("#user_input", ChatTextArea)
    box.focus()
    box.load_text(words)
    await pilot.press("enter")


@pytest.fixture(autouse=True)
def _no_clipboard(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyperclip", None)


async def test_a_message_during_the_last_call_is_the_next_prompt(workspace, first_day_server):  # noqa: F811
    server = first_day_server
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        before = len(server.turns)
        server.script(_chat_response("First answer."), _chat_response("Second answer."))
        await _submit_task(app, pilot, "say one")
        assert await _wait_until(pilot, lambda: len(server.turns) > before, timeout=20)
        await _typed(app, pilot, "and the blue one")
        await _typed(app, pilot, "and the green one")
        assert await _wait_until(pilot, lambda: visible_text(app).count(" waits ") == 2, timeout=5), screen_text(app)
        server.release.set()
        assert await _wait_until(pilot, lambda: "Second answer." in visible_text(app), timeout=30), screen_text(app)
        assert await _wait_until(pilot, lambda: not app.agent_running, timeout=20)
        last = json.dumps(server.turns[-1])
        assert last.count("and the blue one") == 1 and last.count("and the green one") == 1
        assert last.index("blue one") < last.index("green one")
        assert " waits " not in visible_text(app) and visible_text(app).count("and the blue one") == 1
        assert not app._queued_messages


async def test_a_message_that_the_model_got_in_the_run_is_not_sent_again(workspace, first_day_server):  # noqa: F811
    server = first_day_server
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        before = len(server.turns)
        server.script(_chat_response(None, [_tool_call("list_files", {"path": "."})]), _chat_response("Both done."))
        await _submit_task(app, pilot, "look around")
        assert await _wait_until(pilot, lambda: len(server.turns) > before, timeout=20)
        await _typed(app, pilot, "and the blue one")
        server.release.set()
        assert await _wait_until(pilot, lambda: "Both done." in visible_text(app), timeout=30), screen_text(app)
        assert await _wait_until(pilot, lambda: not app.agent_running, timeout=20)
        await pilot.pause(0.5)
        assert len(_with(server, "and the blue one")) == 1 and " waits " not in visible_text(app)
        assert ("user", "and the blue one") in app._bridge.history, "a saved session has it too"


async def test_after_a_stop_it_is_back_in_the_box(workspace, first_day_server):  # noqa: F811
    server = first_day_server
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        before = len(server.turns)
        server.script(_chat_response("Too late."), _chat_response("Must not come."))
        await _submit_task(app, pilot, "say one")
        assert await _wait_until(pilot, lambda: len(server.turns) > before, timeout=20)
        await _typed(app, pilot, "and the blue one")
        await pilot.pause(0.2)
        box = app.query_one("#user_input", ChatTextArea)
        box.load_text("half a sen")
        app.post_message(ChatTextArea.InterruptSignal())
        await pilot.pause(0.2)
        server.release.set()
        assert await _wait_until(pilot, lambda: not app.agent_running, timeout=30)
        assert await _wait_until(pilot, lambda: box.text == "and the blue one\n\nhalf a sen", timeout=5), box.text
        await pilot.pause(0.5)
        assert not _with(server, "and the blue one") and " waits " not in visible_text(app)
