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
from tui.tui_src.ui.components import QuestionPromptBar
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
        # S8 item 4: a bare /project shows the setup; with a folder it opens
        # that project — the screen arrives with the name already typed.
        await pilot.press(*"/project", "space", *"game", "enter")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, ProjectScreen), timeout=5)
        await pilot.press("enter")
        await pilot.pause()
    assert app.return_value == str(places[1])


@pytest.mark.asyncio
async def test_a_running_task_keeps_its_project(workspace, places):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        app.agent_running = True
        await app._slash_project(str(places[0]))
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
        assert "qwen4-35b-a3b  ·  basalt" in text and "12,300 / " in text and "12.3k of" not in text  # once (TUI-33)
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


# ── S8: a project is set up by itself ─────────────────────────────────────


def _make_a_payment_project(workspace) -> None:  # noqa: F811
    """The stripe package means the payment profile to the detection."""
    (workspace / "package.json").write_text(
        '{"dependencies": {"stripe": "^14.0.0"}}\n', encoding="utf-8"
    )


@pytest.mark.asyncio
async def test_the_first_open_shows_one_line_and_the_first_message_ends_it(workspace, monkeypatch):  # noqa: F811
    """S8 item 1: the first open finds the profile and shows one line above
    the input; Enter on the empty input keeps it; the first message ends it
    and it does not come back."""
    _make_a_payment_project(workspace)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        notice = app.query_one("#project_notice")
        assert await _wait_until(pilot, lambda: "F6 changes it" in screen_text(app), timeout=20)
        text = screen_text(app)
        assert notice.display and "payment" in text and "F6 changes it" in text
        await pilot.click("#user_input")
        await pilot.press("enter")  # Enter on the empty input keeps the line
        await pilot.pause()
        assert notice.display
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: True)
        await pilot.press(*"hello", "enter")
        assert await _wait_until(pilot, lambda: not notice.display, timeout=5)
        # The line does not come back: a later detection finds the entry
        # already stored and nothing new, and the first message ended it.
        app._start_project_detection(str(workspace))
        await pilot.pause()
        assert not notice.display


@pytest.mark.asyncio
async def test_an_unclear_project_says_the_defaults_apply(workspace):  # noqa: F811
    """S8 trap: unsure is no profile — the line says the defaults apply, the
    safe setting for a user who never reads it."""
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        notice = app.query_one("#project_notice")
        assert await _wait_until(pilot, lambda: "defaults apply" in screen_text(app), timeout=20)
        text = screen_text(app)
        assert notice.display and "No security profile was found" in text and "defaults apply" in text
        assert "F6 changes it" in text


@pytest.mark.asyncio
async def test_a_stricter_part_appears_with_one_line(workspace):  # noqa: F811
    """S8 item 3: a package that belongs to a stricter profile appears later
    — the points are added by themselves, with one line."""
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        notice = app.query_one("#project_notice")
        # The first open finds nothing: the defaults apply.
        assert await _wait_until(pilot, lambda: "No security profile was found" in screen_text(app), timeout=20)
        # The project changes: a payment package appears.
        _make_a_payment_project(workspace)
        app._start_project_detection(str(workspace))
        assert await _wait_until(pilot, lambda: "stricter part" in screen_text(app), timeout=10)
        text = screen_text(app)
        assert notice.display and "payment" in text and "its points are added" in text


@pytest.mark.asyncio
async def test_f6_opens_the_settings_at_the_security_section(workspace, monkeypatch):  # noqa: F811
    """S8 item 1: F6 changes the profile — the settings screen opens at the
    security section of this project."""
    from tui.tui_src.ui.features.settings.screen import SettingsScreen

    monkeypatch.setattr(SettingsScreen, "_check_copilot_auth", lambda self: False)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.click("#user_input")
        await pilot.press("f6")
        assert await _wait_until(pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5)
        assert app.screen._focus_security
        assert await _wait_until(
            pilot, lambda: app.screen.query_one("#field_security_profile").has_focus, timeout=5
        )


@pytest.mark.asyncio
async def test_the_line_is_silent_when_the_review_is_off(workspace):  # noqa: F811
    """S8: the user turned the review off — no line nags them; the receipt's
    security note already says so.  The found profile is still stored."""
    from src.core.security.change_review import profiles

    profiles.set_project_security(workspace, {"off": True})
    _make_a_payment_project(workspace)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        notice = app.query_one("#project_notice")
        assert await _wait_until(pilot, lambda: bool(profiles.project_entry(workspace).get("detected")), timeout=20)
        await pilot.pause()
        # The review is off: the reserved line stays blank — no security text
        # nags the user — while the found profile is still stored.
        assert notice.content == ""
        assert "payment" in str(profiles.project_entry(workspace))


# ── S8 item 2: an empty folder asks before its first task ───────────────────


def _fresh_folder(tmp_path):  # noqa: F811
    """An empty folder beside the workspace fixture — the fixture isolates
    the environment; the fresh folder is the empty project."""
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    return fresh


async def _wait_for_detection(app, pilot) -> None:  # noqa: F811
    assert await _wait_until(
        pilot, lambda: getattr(app, "_project_detection_done", False), timeout=20
    )


@pytest.mark.asyncio
async def test_an_empty_folder_asks_before_its_first_task(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2: the first task that creates a project is preceded by the
    questions; the answers choose the profile and are stored."""
    import asyncio

    from src.core.security.change_review import profiles

    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        # The task is held and the questions are on the bar.
        assert app._pending_setup is not None and sent == []
        bar = app.query_one("#question_bar", QuestionPromptBar)
        assert bar.pending_count == 3
        await pilot.press("3")  # A command-line tool
        await pilot.pause()
        await pilot.press("1")  # None of these
        await pilot.pause()
        await pilot.press("1")  # Just me
        await pilot.pause()
        await asyncio.sleep(0.2)
        await pilot.pause()
    assert sent == ["build me a todo app"]
    entry = profiles.project_entry(fresh)
    assert entry["profile"] == "command-line"
    assert entry["setup"] == "done"
    assert entry["audience"] == "just me"
    stored = [one for one in entry.get("profiles", []) if isinstance(one, dict)]
    assert any(one["id"] == "command-line" and one["source"] == "chosen" for one in stored)


@pytest.mark.asyncio
async def test_hello_creates_no_project_and_asks_nothing(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: "hello" and a plain question in an empty folder
    ask nothing — no project is created for chat — and the task runs."""
    from src.core.security.change_review import profiles

    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"hello", "enter")
        await pilot.pause()
        assert app._pending_setup is None and sent == ["hello"]
        assert app.query_one("#question_bar", QuestionPromptBar).pending_count == 0
        await pilot.press(*"what is python?", "enter")
        await pilot.pause()
        assert app._pending_setup is None and sent == ["hello", "what is python?"]
    entry = profiles.project_entry(fresh)
    assert entry.get("setup") is None and entry.get("profiles", []) == []


@pytest.mark.asyncio
async def test_a_slash_command_while_a_question_is_open_runs_as_a_command(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: a slash command is a command, not an answer — the
    question stands and the task stays held."""
    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        app.query_one("#user_input").focus()
        await pilot.press(*"/tasks", "enter")
        await pilot.pause()
        assert "no to-do list" in screen_text(app)  # the command ran
        assert app._pending_setup is not None and app._pending_setup["done"] == 0
        assert app.query_one("#question_bar", QuestionPromptBar).pending_count == 3
        assert sent == []  # the task is still held


@pytest.mark.asyncio
async def test_a_command_typed_on_the_question_bar_runs_as_a_command(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: a slash command typed on the bar runs as a
    command; the question goes back and is not answered."""
    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        await pilot.press(*"/tasks", "enter")  # typed on the question bar
        await pilot.pause()
        assert "no to-do list" in screen_text(app)  # the command ran
        bar = app.query_one("#question_bar", QuestionPromptBar)
        assert bar.pending_count == 3  # the question stands
        assert bar.active_item is not None and bar.active_item.request_id == "setup:what"
        assert app._pending_setup is not None and app._pending_setup["done"] == 0
        assert sent == []


@pytest.mark.asyncio
async def test_esc_on_the_first_question_sends_the_task_once(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: one Esc skips the questions and the held task
    still runs — exactly once."""
    import asyncio

    from src.core.security.change_review import profiles

    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        await pilot.press("escape")
        await asyncio.sleep(0.7)  # the first Esc's shadow passes
        await pilot.pause()
        await asyncio.sleep(0.3)
        await pilot.pause()
        assert sent == ["build me a todo app"]  # once, not twice, not zero
        assert app._pending_setup is None
    entry = profiles.project_entry(fresh)
    assert entry["setup"] == "skipped"
    assert entry.get("profiles", []) == [] and entry.get("audience") is None


@pytest.mark.asyncio
async def test_esc_twice_stops_the_task_and_stores_nothing(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: a second Esc inside the first one's shadow — the
    task stops, nothing is stored, and the task text is back in the input."""
    import asyncio

    from src.core.security.change_review import profiles

    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert app._pending_setup is None
        assert app.query_one("#user_input").text == "build me a todo app"
        await asyncio.sleep(0.7)  # past the first Esc's shadow
        await pilot.pause()
        assert sent == []  # the task stopped: it never went
    entry = profiles.project_entry(fresh)
    assert entry.get("setup") is None  # nothing is stored
    assert entry.get("profiles", []) == [] and entry.get("audience") is None


@pytest.mark.asyncio
async def test_the_window_closes_midway_and_the_next_start_is_not_broken(workspace, tmp_path, monkeypatch):  # noqa: F811
    """S8 item 2 break-it: the window closes in the middle of the questions —
    no half answer is stored and the next start works."""
    import asyncio

    from src.core.security.change_review import profiles

    fresh = _fresh_folder(tmp_path)
    sent: list[str] = []
    app = AgentApp(working_dir=fresh, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app, pilot)
        monkeypatch.setattr(app._bridge, "send_prompt", lambda text: sent.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        await pilot.press("3")  # one answer given, then the window closes
        await pilot.pause()
        app._begin_shutdown()
        await asyncio.sleep(0.2)
        await pilot.pause()
    entry = profiles.project_entry(fresh)
    assert entry.get("setup") is None  # the half answer is not stored
    assert entry.get("profiles", []) == [] and entry.get("audience") is None

    # The next start is not broken: the questions come again and work.
    app2 = AgentApp(working_dir=fresh, trusted=True)
    sent2: list[str] = []
    async with app2.run_test(size=(120, 40)) as pilot:
        await _wait_for_detection(app2, pilot)
        monkeypatch.setattr(app2._bridge, "send_prompt", lambda text: sent2.append(text) or True)
        await pilot.press(*"build me a todo app", "enter")
        await pilot.pause()
        assert app2._pending_setup is not None  # asked again, nothing half-stored
        await pilot.press("3", "1", "1")
        await asyncio.sleep(0.2)
        await pilot.pause()
    assert sent2 == ["build me a todo app"]
    assert profiles.project_entry(fresh)["setup"] == "done"


# ── S8 item 4: /project shows where each point comes from ───────────────────


@pytest.mark.asyncio
async def test_project_shows_where_each_point_comes_from(workspace, tmp_path):  # noqa: F811
    """S8 item 4: a bare /project shows the profiles and required points of
    this project — where each comes from (found, chosen, always) and since
    when; an off project says so honestly."""
    from src.core.security.change_review import profiles

    _make_a_payment_project(workspace)
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 40)) as pilot:
        # The first open shows the line; the first message — a command counts
        # — ends it, and /project then shows where each point comes from.
        assert await _wait_until(pilot, lambda: "F6 changes it" in screen_text(app), timeout=20)
        await pilot.press(*"/project", "enter")
        assert await _wait_until(pilot, lambda: "Profile: payment" in screen_text(app), timeout=5)
        text = screen_text(app)
        assert "Profile: payment — found" in text
        assert "Required: payment — found" in text

    # An unclear project: no profile, the defaults apply everywhere.
    unclear = tmp_path / "unclear"
    unclear.mkdir()
    app2 = AgentApp(working_dir=unclear, trusted=True)
    async with app2.run_test(size=(120, 40)) as pilot:
        await pilot.press(*"/project", "enter")
        assert await _wait_until(
            pilot, lambda: "none found — the defaults apply" in screen_text(app2), timeout=20
        )
        text = screen_text(app2)
        assert "Required: rights-on-id — always" in text

    # Off: the honest line, no profile story.
    off = tmp_path / "off"
    off.mkdir()
    profiles.set_project_security(off, {"off": True})
    app3 = AgentApp(working_dir=off, trusted=True)
    async with app3.run_test(size=(120, 40)) as pilot:
        await pilot.press(*"/project", "enter")
        assert await _wait_until(
            pilot, lambda: "Security review is off" in screen_text(app3), timeout=20
        )
