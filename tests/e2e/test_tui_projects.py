"""TUI-11 to TUI-13: the project is chosen in the TUI, work is visible at once, the classic console shows no "?"."""

import os
import subprocess

import pytest
from textual.widgets import Input

from src.cli import project_loop
from src.core import recent_projects as store
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui import plain_console
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components.task_receipt import short_receipt, went_quietly
from tui.tui_src.ui.screens.projects import ProjectApp, ProjectScreen, folders_for, typed_folder


@pytest.fixture
def places(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "_file", lambda: tmp_path / "data" / "recent.json")
    monkeypatch.setattr(store, "nearby_projects", lambda: [])
    folders = [tmp_path / "work" / name for name in ("shop", "game", "my tests")]
    for folder in folders:
        folder.mkdir(parents=True)
        store.remember_project(folder)
    return folders


def test_the_list_is_newest_first_and_leaves_out_what_is_no_project(places, tmp_path, monkeypatch):
    shop, game, tests = places
    store.remember_project(shop)
    assert store.recent_projects() == [str(shop), str(tests), str(game)]
    monkeypatch.setattr(store.Path, "home", lambda: tmp_path)
    store.remember_project(tmp_path)
    store.remember_project(tmp_path / "missing")
    game.rmdir()
    assert store.recent_projects() == [str(shop), str(tests)]
    (tmp_path / "data" / "recent.json").write_text("{broken")
    assert store.recent_projects() == []


def test_typed_and_dragged_paths(places):
    shop, _, tests = places
    assert typed_folder(f'"{tests}"') == tests == typed_folder(f"& '{tests}'")
    assert typed_folder("shop") is None and typed_folder("") is None
    assert folders_for("SHOP", [str(p) for p in places]) == [str(shop)]
    assert folders_for(str(shop.parent / "my"), []) == [str(tests)]
    assert folders_for(str(shop.parent), [])[0] == str(shop.parent)


@pytest.mark.asyncio
async def test_first_start_shows_the_projects(places):
    app = ProjectApp()
    async with app.run_test(size=(80, 24)) as pilot:
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ProjectScreen), timeout=3)
        await pilot.pause()
        assert "my tests" in screen_text(app)
        await pilot.press("down", "enter")
        await pilot.pause()
    assert app.return_value == str(places[1])


@pytest.mark.asyncio
async def test_a_wrong_folder_is_explained(places):
    app = ProjectApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.screen.query_one(Input).value = "nothing like this"
        await pilot.press("enter")
        await pilot.pause()
        assert "There is no such folder." in screen_text(app)
        app.screen.query_one(Input).value = os.path.abspath(os.sep)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert "whole drive" in screen_text(app)
        await pilot.press("escape")
        await pilot.pause()
    assert app.return_value is None


@pytest.mark.asyncio
async def test_another_project_is_opened(workspace, places):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press(*"/project", "enter")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ProjectScreen), timeout=5)
        await pilot.press(*"game", "enter")
        await pilot.pause()
    assert app.return_value == str(places[1])


@pytest.mark.asyncio
async def test_a_running_task_keeps_its_project(workspace, places):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        app.agent_running = True
        app._slash_project(str(places[0]))
        await pilot.pause()
        assert not isinstance(app.screen, ProjectScreen) and app.return_value is None


def test_each_project_gets_its_own_process(places, monkeypatch):
    shop, game, _ = places
    seen = []

    def run(command, cwd, env):
        seen.append((command[command.index("--workdir") :], "--trusted" in command, cwd, env.get("LEAK")))
        if len(seen) == 1:
            project_loop.Path(env[project_loop.NEXT_PROJECT]).write_text(str(game), encoding="utf-8")
        return 0

    monkeypatch.setattr(project_loop.subprocess, "call", run)
    assert project_loop.open_projects(str(shop), ["--trusted", "--debug"], {"PATH": "x"}) == 0
    assert seen == [(["--workdir", str(shop)], True, str(shop), None), (["--workdir", str(game)], False, str(game), None)]
    assert project_loop.options_for_next(["--plugin-dir", "a", "--workdir=b", "--untrusted", "--private"]) == ["--untrusted", "--private"]


def test_code_of_the_project_is_not_taken_for_ours(tmp_path):
    (tmp_path / "src").mkdir()
    for name in ("src/__init__.py", "src/main.py", "json.py"):
        (tmp_path / name).write_text("raise SystemExit('the project was imported')")
    command = project_loop.command_for(str(tmp_path), ["--help"])
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "--last-project" in done.stdout, done.stderr


@pytest.mark.asyncio
async def test_work_is_visible_as_soon_as_the_message_is_sent(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(100, 30)) as pilot:
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: True)
        await pilot.press(*"hello", "enter")
        await pilot.pause()
        assert "hello" in screen_text(app) and "Working 0 s" in screen_text(app)
        from tui.tui_src.ui.bus import AgentRunningEvent

        app.post_message(AgentRunningEvent(running=False))
        assert await _wait_until(pilot, lambda: "Working" not in screen_text(app), timeout=3)


def test_plain_characters_only_in_the_classic_console():
    assert plain_console.needed({}, "win32")
    assert not plain_console.needed({"WT_SESSION": "1"}, "win32") and not plain_console.needed({}, "linux")
    assert plain_console.needed({"CODINGAGENT_PLAIN_CHARS": "1"}, "linux")
    assert plain_console.needed({"TERM": "linux"}, "linux") and not plain_console.needed({"TERM": "xterm-256color"}, "darwin")
    from textual._border import BORDER_CHARS

    drawn = {c for rows in BORDER_CHARS.values() for row in rows for c in row} | set("▶▼✓✗●○…⚠⠿→•↓")
    left = {c for c in drawn if not plain_console.plain(c).isascii()}
    assert all(plain_console.plain(c) in "─│┌┐└┘═║╔╗╚╝█▀▄▌▐→•" for c in left)
    assert plain_console.plain("õäöü \x1b[1m") == "õäöü \x1b[1m"


def test_the_end_of_a_task_in_few_words():
    done = {"outcome": "success", "settlement": "no_open_snapshot", "files": [], "timings": {"total_ms": 101000}}
    assert went_quietly(done)
    assert not went_quietly({**done, "files": ["a.py"]}) and not went_quietly({**done, "outcome": "blocked"})
    changed = {**done, "files": ["a.py"], "settlement": "committed", "checks_passed": ["tests"], "tests_not_run": ["syntax"]}
    assert short_receipt(changed, "BUILD") == "✓ Done  ·  BUILD\n  Changed     a.py\n  Checked     tests"
    failed = short_receipt({"outcome": "blocked", "settlement": "rolled_back", "checks_failed": ["tests"], "reason": "no luck"})
    assert "✗ Not finished" in failed and "changes undone" in failed and "Failed      tests" in failed and "no luck" in failed


def test_a_new_session_knows_the_size_of_the_server():
    from src.core.inference import provider_context
    from src.core.inference.effective_route import build_effective_route
    from src.core.orchestration.token_budget import TokenBudgetMonitor

    before = provider_context._live_context_length, provider_context._live_context_provider
    try:
        provider_context.set_active_context_length(100_000, "basalt")
        assert TokenBudgetMonitor().get_budget("new").max_tokens == 100_000
        provider_context.set_active_context_length(0)
        # TUI-23: without a word from the server, the size that a run uses and the window shows.
        assert TokenBudgetMonitor().get_budget("new").max_tokens == int(build_effective_route().context.value)
    finally:
        provider_context.set_active_context_length(*before)


@pytest.mark.asyncio
async def test_the_start_is_calm_and_the_conversation_has_the_overview(workspace):  # noqa: F811
    (workspace / ".git").mkdir(exist_ok=True)
    (workspace / ".git" / "HEAD").write_text("ref: refs/heads/feature/x\n")
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        await pilot.pause()
        text = screen_text(app)
        assert "CodingAgent" in text and "BUILD" in text and "(feature/x)" in text and "CONTEXT" not in text
        rows = text.splitlines()
        assert 8 < next(n for n, row in enumerate(rows) if "Type a message" in row) < 32
        await pilot.press("shift+tab")
        assert await _wait_until(pilot, lambda: "PLAN (reads only)  ·" in screen_text(app), timeout=3) or not app.query_one("#main_workspace").has_class("start")
        await pilot.press(*"/help", "enter")
        assert await _wait_until(pilot, lambda: "CONTEXT" in screen_text(app), timeout=3)
        assert "● feature/x" in screen_text(app)
        await pilot.press(*"/clear", "enter")
        assert await _wait_until(pilot, lambda: "CONTEXT" not in screen_text(app), timeout=3)
        assert app.query_one("#user_input").has_focus


def test_branch_of_a_worktree_and_of_no_repository(tmp_path):
    from tui.tui_src.ui.start_view import branch_of

    git = tmp_path / "main" / ".git" / "worktrees" / "w"
    git.mkdir(parents=True)
    (git / "HEAD").write_text("0123456789abcdef\n")
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / ".git").write_text(f"gitdir: {git}\n")
    assert branch_of(tmp_path / "w") == "01234567"
    assert branch_of(tmp_path / "missing") == ""


@pytest.mark.asyncio
async def test_a_calm_conversation(workspace):  # noqa: F811
    from tui.tui_src.ui.bus import AgentFinalResponse, ProviderStatusChangeEvent, TaskReceiptEvent, TokenBudgetEvent

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        app._bridge.send_prompt = lambda text: True
        app._update_provider_status_widgets("basalt", "connected", "qwen4-35b-a3b")
        await pilot.press(*"what is this", "enter")
        app.post_message(TokenBudgetEvent(used=12_300, limit=100_000, percent=12.3, warning=False))
        app.post_message(AgentFinalResponse(content="A **small** project."))
        app.post_message(TaskReceiptEvent(receipt={"outcome": "success", "settlement": "no_open_snapshot", "timings": {"total_ms": 2900}}, run_seq=0))
        assert await _wait_until(pilot, lambda: "2.9 s" in screen_text(app), timeout=5)
        text = screen_text(app)
        assert "BUILD  ·  qwen4-35b-a3b  ·  2.9 s    Copy answer" in text
        assert "qwen4-35b-a3b  ·  basalt" in text and "12.3k of" in text
        assert text.count("what is this") == 2  # the message and the name of the conversation
        for noise in ("Response", "You:", "Receipt", "Settlement", "Phase:", "Pending:", "Est. cost", "CHANGED FILES", "AgentApp", "MCP"):
            assert noise not in text, noise
        app.post_message(ProviderStatusChangeEvent(provider="basalt", old_status="connected", new_status="disconnected"))
        assert await _wait_until(pilot, lambda: "basalt (not connected)" in screen_text(app), timeout=3)


@pytest.mark.asyncio
async def test_streamed_parts_stay_in_their_order(workspace):  # noqa: F811
    from src.core.messaging.event_types import ResponseStreamChunk, ToolExecuteStart
    from tui.tui_src.ui.bus import AgentFinalResponse
    from tui.tui_src.ui.components.thinking import ThinkingProcess

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 50)) as pilot:
        bus = app._bridge._bus

        async def write(*words, thought=False):
            for word in words:
                bus.publish_typed(ResponseStreamChunk(chunk=word, is_reasoning=thought))
            await pilot.pause(0.4)

        await write("I look ", "at it.", thought=True)
        await write("First ", "the file.")
        assert "First the file." in screen_text(app)  # visible before the answer is complete
        bus.publish_typed(ToolExecuteStart(tool="read_file", args={"path": "calc.py"}, tool_call_id="c1"))
        await pilot.pause(0.3)
        await write("Now I know.", thought=True)
        await write("It ", "adds.")
        app.post_message(AgentFinalResponse(content="It adds numbers."))
        assert await _wait_until(pilot, lambda: "It adds numbers." in screen_text(app), timeout=3)
        text = screen_text(app)
        order = ["I look at it.", "First the file.", "Read calc.py", "Now I know.", "It adds numbers."]
        assert [word for word in order if word not in text] == [], text
        assert [text.index(word) for word in order] == sorted(text.index(word) for word in order), text
        assert len(app.query(ThinkingProcess)) == 2 and text.count("It adds") == 1


@pytest.mark.asyncio
async def test_a_new_line_in_every_terminal(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(100, 30)) as pilot:
        area = app.query_one("#user_input")
        await pilot.press(*"one", "ctrl+j", *"two", "backslash", "enter", *"three")
        assert area.text == "one\ntwo\nthree"


@pytest.mark.asyncio
async def test_an_approval_without_the_alt_key(workspace):  # noqa: F811
    """On a Mac the Option key types letters, so Alt+Y may never arrive."""
    from tui.tui_src.ui.components import ApprovalBar, PendingApproval

    app = AgentApp(working_dir=workspace, trusted=True)
    decided = []
    async with app.run_test(size=(120, 40)) as pilot:
        bar = app.query_one("#approval_bar", ApprovalBar)
        bar.decide_active = decided.append
        bar.enqueue(PendingApproval(kind="tool", safe_tid="1", raw_tid="1", tool_name="edit_file", summary="a.py", allow_always=False, session_id="s", action_digest="d"))
        await pilot.pause()
        assert "or Tab, then Y or N" in screen_text(app)
        await pilot.press("tab")
        assert app.focused is not None and bar in app.focused.ancestors_with_self
        await pilot.press("n")
        assert decided == ["deny"]
