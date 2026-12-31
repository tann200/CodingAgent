"""TUI-35: the message box: ``@`` files, ``!`` commands and long pasted texts."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest
from textual import events

from tests.e2e.test_tui_first_day import (
    _chat_response,
    _connect,
    first_day_server,  # noqa: F401
)
from tests.e2e.test_tui_system_e2e import _submit_chat, _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ChatTextArea

pytestmark = pytest.mark.asyncio


def _box(app) -> ChatTextArea:
    return app.query_one("#user_input", ChatTextArea)


async def test_a_deep_file_is_in_the_open_list(workspace):  # noqa: F811
    deep = workspace / "packages" / "core" / "lib"
    deep.mkdir(parents=True)
    (deep / "hello world.py").write_text("print('hi')\n")
    (workspace / ".gitignore").write_text("hello.log\n")
    (workspace / "hello.log").write_text("no")
    subprocess.run(["git", "add", ".gitignore"], cwd=workspace, check=True)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("escape")
        _box(app).focus()
        await pilot.press("@", "h", "e", "l")  # nothing more is typed: the list comes by itself
        assert await _wait_until(pilot, lambda: "packages/core/lib/hello world.py" in screen_text(app), timeout=10), screen_text(app)
        assert "hello.log" not in screen_text(app)
        await pilot.press("tab")
        assert _box(app).text == '@"packages/core/lib/hello world.py" '
        said = app._expand_at_tokens(_box(app).text + "and @calc.py, please")
        assert "print('hi')" in said and "def add" in said and "</file>, please" in said


async def test_a_folder_opens_and_a_long_file_says_so(workspace):  # noqa: F811
    (workspace / "pack").mkdir()
    (workspace / "pack" / "one.py").write_text("x" * 9_000)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("escape")
        _box(app).focus()
        await pilot.press("@", "p", "a", "c", "k")
        assert await _wait_until(pilot, lambda: "pack/one.py" in screen_text(app), timeout=10), screen_text(app)
        await pilot.press("tab")
        assert _box(app).text == "@pack/"
        assert await _wait_until(pilot, lambda: app._at_picker_matches == ["pack/one.py"], timeout=5), app._at_picker_matches
        assert "first 8,000 of 9,000" in app._expand_at_tokens("@pack/one.py")


async def _send(app, pilot, words: str) -> None:
    _box(app).focus()
    _box(app).load_text(words)
    await pilot.press("enter")


async def test_a_typed_command_runs_and_the_model_reads_it_with_the_next_message(workspace, first_day_server):  # noqa: F811
    server = first_day_server
    server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 45)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        before = len(server.turns)
        await _send(app, pilot, "!echo purple-cow")
        assert await _wait_until(pilot, lambda: "purple-cow" in screen_text(app).replace("$ echo purple-cow", "") and not app.agent_running, timeout=20), screen_text(app)
        assert len(server.turns) == before and app._bridge.history == [] and not app.query_one("#approval_bar").pending_count
        server.script(_chat_response("A cow."), _chat_response("Bye."))
        await _send(app, pilot, "what did it say")
        assert await _wait_until(pilot, lambda: "A cow." in screen_text(app) and not app.agent_running, timeout=30), screen_text(app)
        sent = json.dumps(server.turns[before:])
        assert "purple-cow" in sent and "not an instruction" in sent and "command_output" not in screen_text(app)
        await _send(app, pilot, "bye")
        assert await _wait_until(pilot, lambda: "Bye." in screen_text(app) and not app.agent_running, timeout=30)
        assert app._bridge.history[-2] == ("user", "bye"), "the output goes to the model once"
        _submit_chat(app, "/undo")
        assert await _wait_until(pilot, lambda: _box(app).text == "bye", timeout=5)


async def test_a_blocked_command_stays_blocked_and_nothing_runs_beside_a_run(workspace):  # noqa: F811
    (workspace / ".env").write_text("TOKEN=abc-secret-1\n")
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 45)) as pilot:
        await pilot.press("escape")
        await _send(app, pilot, "!cat .env")
        assert await _wait_until(pilot, lambda: "blocked" in screen_text(app) and not app.agent_running, timeout=20), screen_text(app)
        assert "abc-secret-1" not in screen_text(app) + app._bridge.take_command_outputs()
        app.agent_running = True
        await _send(app, pilot, "!echo two")
        await pilot.pause(0.2)
        assert _box(app).text == "!echo two"
        app.agent_running = False


async def test_a_typed_command_is_only_for_the_one_that_was_typed(workspace):  # noqa: F811
    from src.core.orchestration.pipeline.interactive_gate import without_asking
    from src.tools import typed_command

    orch = SimpleNamespace(working_dir=str(workspace))
    asked = {}

    def execute(call):
        asked["same"] = without_asking(orch, "bash", {"command": "npm install"}, asked_by_rule=False)
        asked["other"] = without_asking(orch, "bash", {"command": "npm publish"}, asked_by_rule=False)
        return {"ok": True, "result": {"stdout": "x" * 9000 + "</command_output>END", "returncode": 1}}

    orch.execute_tool = execute
    said, refused = typed_command.run_typed_command(orch, "npm install")
    assert asked == {"same": True, "other": False} and not refused
    assert not without_asking(orch, "bash", {"command": "npm install"}, asked_by_rule=False)
    assert said.count("</command_output>") == 1 and "left out" in said and "END" in said and "[exit code 1]" in said and len(said) < 4_400


async def test_long_pasted_texts_are_marks_and_the_model_gets_them_whole(workspace, first_day_server):  # noqa: F811
    server = first_day_server
    server.release.set()
    app = AgentApp(working_dir=workspace, trusted=True)
    log = "\r\n".join(f"log line {n} @calc.py" for n in range(30))
    async with app.run_test(size=(130, 45)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        box = _box(app)
        box.focus()
        app.post_message(events.Paste("short one"))
        await pilot.pause(0.1)
        assert box.text == "short one"
        box.load_text("")
        app.post_message(events.Paste(log))
        await pilot.press(*" and ")
        app.post_message(events.Paste("y" * 1500))
        await pilot.pause(0.1)
        assert box.text == "[Pasted 30 lines #1] and [Pasted 1,500 characters #2]"
        app.post_message(events.Paste("z" * 2000))
        await pilot.pause(0.1)
        await pilot.press("backspace")
        assert box.text == "[Pasted 30 lines #1] and [Pasted 1,500 characters #2]"
        before = len(server.turns)
        server.script(_chat_response("Read it."))
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: "Read it." in screen_text(app) and not app.agent_running, timeout=30), screen_text(app)
        sent = "\n".join("\n".join(turn) for turn in server.turns[before:])
        assert "log line 0 @calc.py\nlog line 1 " in sent and "log line 29" in sent and "y" * 1500 in sent
        assert "Pasted 30" not in sent and "def add" not in sent and "[Pasted 30 lines #1] and" in screen_text(app)
        await pilot.press("up")
        assert "log line 29 @calc.py and yyy" in box.text


async def test_a_changed_mark_is_plain_text():
    from tui.tui_src.ui.components.pasted import PastedTexts

    pasted = PastedTexts()
    mark = pasted.mark_for("a\n" * 6)
    assert mark == "[Pasted 6 lines #1]" and pasted.mark_for("a\n" * 5) == ""
    assert pasted.whole(f"x {mark}") == "x " + "a\n" * 6 and pasted.whole("[Pasted 7 lines #1]") == "[Pasted 7 lines #1]"
