"""TUI-4 to TUI-6: the chat shows thoughts, tools, changes and tasks once and in words."""

import json

import pytest

from src.core.messaging.event_types import AgentThought, FileDiffPreview, FileModified, ToolExecuteFinish, ToolExecuteStart, ToolResult
from src.core.orchestration.graph.thought_event import thought_of
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components.thinking import ThinkingProcess
from tui.tui_src.ui.tool_view import command_lines, command_state, short_path, view_of


def _call(bus, number, tool, args, result):
    bus.publish_typed(ToolExecuteStart(tool=tool, args=args, tool_call_id=f"c{number}"))
    if "diff" in result:
        bus.publish_typed(FileDiffPreview(path=result["path"], diff=result["diff"]))
        bus.publish_typed(FileModified(path=result["path"], tool=tool, workdir=""))
    bus.publish_typed(ToolExecuteFinish(session_update="tool_call_update", tool_call_id=f"c{number}", title=tool, status="completed",
                                        content=[{"type": "text", "text": str(result)}], raw_output={"ok": True, "result": result}, workdir=""))
    bus.publish_typed(ToolResult(tool=tool, result={"ok": True, "result": result}, turn=number))


@pytest.mark.asyncio
async def test_thinking_tools_files_and_tasks_are_shown(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(155, 60)) as pilot:
        bus, path = app._bridge._bus, str(workspace / "pkg" / "a.py")
        bus.publish_typed(AgentThought(text="First I look at the file."))
        _call(bus, 1, "read_file", {"path": path}, {"path": path, "status": "ok", "content": "x = 1\ny = 2\n"})
        bus.publish_typed(AgentThought(text="Now I change it."))
        _call(bus, 2, "edit_file_atomic", {"path": path}, {"path": path, "status": "ok", "lines_added": 2, "lines_removed": 1,
                                                        "diff": "@@ -1 +1,2 @@\n-x = 1\n+x = [2]\n+z = 3\n"})
        _call(bus, 3, "bash", {"command": "npm test"}, {"status": "ok", "returncode": 1, "stdout": "\n".join(f"line {n}" for n in range(30)) + "\n1 failed"})
        steps = [{"description": "Read [all]", "done": True}, {"description": "Fix it", "status": "in_progress"}, {"description": "Test"}]
        _call(bus, 4, "manage_todo", {"action": "check"}, {"status": "ok", "steps": steps})
        assert await _wait_until(pilot, lambda: "TASKS 1/3" in screen_text(app), timeout=5)
        await pilot.pause(0.3)
        text = screen_text(app)
        order = ["First I look at the file.", "Read pkg/a.py", "Now I change it.", "Edit pkg/a.py", "z = 3", "exit 1", "1 failed", "1 of 3 done"]
        chat = text[text.index(order[0]):]
        assert [chat.index(word) for word in order] == sorted(chat.index(word) for word in order), text
        assert chat.count("Edit pkg/a.py") == 1 and chat.count("npm test") == 1 and "'status'" not in text and "'ok'" not in text
        assert "earlier lines" in text and "line 3 " not in text and "line 29" in text
        assert "pkg/a.py  +2 −1" in text and "[✓] Read [all]" in text and "[•] Fix it" in text and "[ ] Test" in text

        await pilot.press(*"/thoughts", "enter")
        assert await _wait_until(pilot, lambda: not any(w.display for w in app.query(ThinkingProcess)), timeout=3)
        await pilot.press(*"/thoughts", "enter")
        assert await _wait_until(pilot, lambda: all(w.display for w in app.query(ThinkingProcess)), timeout=3)
        await pilot.press(*"/tasks", "enter")
        assert await _wait_until(pilot, lambda: "now] Fix it" in screen_text(app), timeout=3)
        app._reset_sidebar()
        await pilot.pause()
        assert "TASKS" not in screen_text(app)


@pytest.mark.asyncio
async def test_new_command_names(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    seen = []
    async with app.run_test(size=(120, 40)) as pilot:
        monkeypatch.setattr(app, "action_quit_app", lambda: seen.append("quit"))
        await pilot.press(*"/models", "enter")
        assert await _wait_until(pilot, lambda: "Which model" in screen_text(app), timeout=5)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press(*"/exit", "enter")
        assert await _wait_until(pilot, lambda: seen == ["quit"], timeout=3)


@pytest.mark.asyncio
async def test_the_chat_follows_until_the_user_scrolls_up(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 30)) as pilot:
        chat, bus = app.query_one("#chat_log"), app._bridge._bus
        for number in range(30):
            _call(bus, number, "bash", {"command": f"echo {number}"}, {"status": "ok", "returncode": 0, "stdout": "a\nb"})
        assert await _wait_until(pilot, lambda: "echo 29" in screen_text(app), timeout=8)
        await pilot.pause(0.3)
        assert chat.scroll_y == chat.max_scroll_y
        chat.release_anchor()
        chat.scroll_to(y=5, animate=False)
        await pilot.pause()
        _call(bus, 31, "bash", {"command": "echo last"}, {"status": "ok", "returncode": 0, "stdout": "a"})
        await pilot.pause(0.5)
        assert chat.scroll_y < chat.max_scroll_y and app.query_one("#jump_to_latest_btn").display
        await pilot.click("#jump_to_latest_btn")
        await pilot.pause(0.3)
        assert chat.scroll_y == chat.max_scroll_y


def test_words_for_failures_and_paths(tmp_path):
    view = view_of("edit_file", {"path": "a.py"}, {"ok": True, "result": {"status": "error", "error": "old_string not found\nLine 3"}}, "")
    assert (view.title, view.note, view.body) == ("Edit a.py", "failed", ["old_string not found", "Line 3"])
    assert view_of("grep", {"pattern": "x"}, {"ok": True, "result": {"matches": [1]}}, "").note == "1 match"
    assert view_of("some_mcp_tool", {}, {"ok": True, "result": {"a": 1}}, "text") is None
    refused = {"ok": False, "error": "Command contains dangerous pattern 'rm -f'."}
    assert command_lines(refused, "") == [refused["error"]] and command_state(refused, True) == "✗"
    assert short_path(str(tmp_path / "x" / "b.py"), str(tmp_path)) == "x/b.py"
    assert short_path("/other/b.py", str(tmp_path)) == "/other/b.py"


def test_what_counts_as_a_thought():
    def answer(**message):
        return {"choices": [{"message": message}]}

    assert thought_of(answer(reasoning_content="I think"), "Done.", False) == "I think"
    assert thought_of(answer(), "<think>why</think>Now I run it.", True) == "why\n\nNow I run it."
    assert thought_of(answer(), "Done.", False) == ""
    assert thought_of(answer(reasoning_content="Done."), "Done.", False) == ""


def _tools(app):
    from src.core.orchestration.graph.runtime_policy import _is_tool_permitted_for_context
    from tui.tui_src.ui._bridge_agent import TUI_ROLE_TO_PROMPT

    role = TUI_ROLE_TO_PROMPT[app._bridge.active_role]
    return {name for name in ("read_file", "edit_file", "write_file", "bash") if _is_tool_permitted_for_context(name, None, None, role)}


@pytest.mark.asyncio
async def test_a_fresh_start_can_change_files_and_plan_mode_only_reads(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        assert "BUILD" in screen_text(app) and _tools(app) == {"read_file", "edit_file", "write_file", "bash"}
        await pilot.press("shift+tab")
        await pilot.pause()
        assert "PLAN (reads only)" in screen_text(app) and _tools(app) == {"read_file"}
        await pilot.press("shift+tab")
        await pilot.pause()
        assert "BUILD" in screen_text(app) and "bash" in _tools(app)


@pytest.mark.asyncio
async def test_plan_mode_uses_its_own_model_when_one_is_set(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    seen = []
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        monkeypatch.setattr(app._bridge, "update_role_model", lambda model, provider_id="": seen.append((model, provider_id)))
        await pilot.press("shift+tab", "shift+tab")
        assert seen == []
        app._settings._data.update(operational_model="small", operational_provider="basalt", strategic_model="large", strategic_provider="none")
        await pilot.press("shift+tab", "shift+tab")
        assert await _wait_until(pilot, lambda: seen == [("large", ""), ("small", "basalt")], timeout=3), seen


def test_the_model_of_the_old_role_is_kept(tmp_path):
    from tui.tui_src.ui.settings import SettingsStore

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"lead_architect_model": "qwen4", "lead_architect_provider": "basalt", "qa_lead_model": "x"}))
    store = SettingsStore(path)
    assert (store.get("operational_model"), store.get("operational_provider")) == ("qwen4", "basalt")
    assert store.get("qa_lead_model") is None


@pytest.mark.asyncio
async def test_what_happened_first_stands_first(workspace):  # noqa: F811
    """On a busy computer many events wait at once; a thought came before the tool that ran before it (macOS, 2026-12-29)."""
    from tui.tui_src.ui.bus import AgentFinalResponse, DisplayReasoning, ToolCallStartEvent

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        for event in (
            ToolCallStartEvent("bash", {"command": "echo one"}, "c1"), DisplayReasoning("Thought two", 0.0, complete=True),
            ToolCallStartEvent("bash", {"command": "echo three"}, "c2"), AgentFinalResponse("Answer four"),
        ):
            app.post_message(event)
        assert await _wait_until(pilot, lambda: "Answer four" in screen_text(app), timeout=5)
        text = screen_text(app)
        places = [text.index(word) for word in ("echo one", "Thought two", "$ echo three", "Answer four")]
        assert places == sorted(places), text
