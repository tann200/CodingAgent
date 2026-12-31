"""TUI-34: /undo takes the last prompt back with its files, /redo brings it again."""
from __future__ import annotations

import pytest

from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _submit_chat, _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui._bridge_undo import UndoResult
from tui.tui_src.ui._slash_undo_mixin import undo_words
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ChatTextArea

pytestmark = pytest.mark.asyncio

READ = "```yaml\nname: read_file\narguments:\n  path: calc.py\n```"
EDIT = "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n  old_string: a - b\n  new_string: a + b\n```"


def _box(app) -> ChatTextArea:
    return app.query_one("#user_input", ChatTextArea)


async def _ask(app, pilot, words: str) -> None:
    done = getattr(app, "_latest_receipt_seq", 0)
    box = _box(app)
    box.focus()
    box.load_text(words)
    await pilot.press("enter")
    assert await _wait_until(pilot, lambda: getattr(app, "_latest_receipt_seq", 0) > done and not app.agent_running, timeout=40), screen_text(app)


def _messages(app) -> list[str]:
    return [str(entry.get("content")) for entry in app._bridge._orchestrator.msg_mgr.messages]


async def test_undo_and_redo_with_files(workspace, monkeypatch):  # noqa: F811
    path = workspace / "calc.py"
    before = path.read_bytes()
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Hello there.", READ, EDIT] + ["The operator is right now."] * 6)
    async with app.run_test(size=(130, 60)) as pilot:
        await _ask(app, pilot, "say hello")
        history, messages = list(app._bridge.history), _messages(app)
        await _ask(app, pilot, "fix addition")
        after, history_after, messages_after = path.read_bytes(), list(app._bridge.history), _messages(app)
        assert b"a + b" in after and "calc.py" in screen_text(app)

        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: "Taken back" in screen_text(app), timeout=5), screen_text(app)
        text = screen_text(app)
        assert path.read_bytes() == before and _box(app).text == "fix addition"
        assert app._bridge.history == history and _messages(app) == messages
        assert "The operator is right now." not in text and "Hello there." in text and "as before: calc.py" in text, text
        assert not app._modified_files

        _submit_chat(app, "/redo")
        assert await _wait_until(pilot, lambda: "Done again: calc.py" in screen_text(app), timeout=5), screen_text(app)
        assert path.read_bytes() == after and _box(app).text == ""
        assert app._bridge.history == history_after and _messages(app) == messages_after
        assert "The operator is right now." in screen_text(app) and app._modified_files

        _submit_chat(app, "/redo")
        await pilot.pause(0.3)
        assert path.read_bytes() == after and app._bridge.history == history_after

        # Both prompts, one after the other; then a new prompt ends the way back.
        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: _box(app).text == "fix addition", timeout=5)
        _box(app).load_text("")
        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: _box(app).text == "say hello", timeout=5), _box(app).text
        assert app._bridge.history == [] and path.read_bytes() == before
        await _ask(app, pilot, "something else")
        _submit_chat(app, "/redo")
        await pilot.pause(0.3)
        assert path.read_bytes() == before and "fix addition" not in str(app._bridge.history)


async def test_a_change_by_hand_stays_and_is_named(workspace, monkeypatch):  # noqa: F811
    path = workspace / "calc.py"
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, [READ, EDIT] + ["Done."] * 6)
    async with app.run_test(size=(130, 60)) as pilot:
        await _ask(app, pilot, "fix addition")
        path.write_text("by hand\n")
        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: "somebody changed it since then: calc.py" in screen_text(app), timeout=5), screen_text(app)
        assert path.read_text() == "by hand\n" and app._bridge.history == []


async def test_not_while_the_agent_works_and_only_the_message_after_a_restart(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 45)) as pilot:
        await pilot.press("escape")
        app._bridge.history[:] = [("user", "from yesterday"), ("assistant", "done")]
        app.agent_running = True
        _submit_chat(app, "/undo")
        await pilot.pause(0.3)
        app.agent_running = False
        app._bridge._agent_running = True
        assert not app._bridge.undo_turn().ok and len(app._bridge.history) == 2
        app._bridge._agent_running = False
        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: "no copy from before" in screen_text(app), timeout=5), screen_text(app)
        assert app._bridge.history == [] and _box(app).text == "from yesterday"


async def test_the_words_name_what_was_not_returned():
    said = undo_words(UndoResult(True, run_seq=1, done=["a.py"], left=["b.py"], outside=["c.py"], failed=["d.py"]))
    assert "as before: a.py" in said and "/redo" in said
    assert "since then: b.py" in said and "written: d.py" in said and "by a command, stays as it is now: c.py" in said
    assert "/redo" not in undo_words(UndoResult(True, lost=True))
