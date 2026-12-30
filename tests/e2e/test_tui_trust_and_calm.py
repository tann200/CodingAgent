"""TUI-26/27: what the owner met on his first real day with the window (2026-12-30)."""
from __future__ import annotations

import sys

import pytest

from src.tools import session_approvals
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
from tui.tui_src.ui.components.bash_block import BashBlock

pytestmark = pytest.mark.asyncio


@pytest.fixture
def day(workspace, first_day_server, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    monkeypatch.setenv("CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "1")
    first_day_server.release.set()
    (workspace / "say.py").write_text("import sys\nprint('\\n'.join(f'line {n} of {sys.argv[1]}' for n in range(60)))\n")
    return AgentApp(working_dir=workspace, trusted=True), first_day_server


def _run(number: int) -> dict:
    return _chat_response(None, [_tool_call("bash", {"command": f"python say.py run{number}"}, f"call{number}")])


async def _asked(app, pilot) -> ApprovalBar:
    bar = app.query_one("#approval_bar", ApprovalBar)
    assert await _wait_until(pilot, lambda: bar.pending_count == 1, timeout=20), screen_text(app)
    await pilot.pause(0.1)
    return bar


@pytest.mark.parametrize("size", [(80, 24), (155, 60)])
async def test_a_yes_for_the_session_is_asked_once_and_long_output_stays_folded(day, size):
    app, server = day
    async with app.run_test(size=size) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_run(1), _run(2), _chat_response("Both ran."))
        await _submit_task(app, pilot, "run it twice")
        bar = await _asked(app, pilot)
        assert "This session" in screen_text(app) and "every `python say.py`" in visible_text(app)
        await pilot.press("alt+a")
        assert await _wait_until(pilot, lambda: "Both ran." in visible_text(app) and not app.agent_running, timeout=40), screen_text(app)
        assert bar.pending_count == 0 and session_approvals.allowed_kinds() == ["python say.py"]
        blocks = list(app.query(BashBlock))
        assert len(blocks) == 2 and all(block.collapsed for block in blocks)
        for block in blocks:
            shown = str(block.query_one(".bash-output").render())
            assert "57 earlier lines" in shown and shown.count("line ") == 3, "one look says that it worked"
            assert block.region.height <= 8
        blocks[-1].on_click()
        await pilot.pause()
        assert "line 0 of run2" in str(blocks[-1].query_one(".bash-output").render())


async def test_turbo_asks_nothing_shows_itself_and_ends(day):
    app, server = day
    async with app.run_test(size=(155, 60)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_run(1), _chat_response("First ran."), _run(2), _chat_response("Second ran."))
        await _submit_task(app, pilot, "run it")
        await _asked(app, pilot)
        await pilot.press("ctrl+t")  # also answers the question that waits
        assert await _wait_until(pilot, lambda: "First ran." in visible_text(app) and not app.agent_running, timeout=40)
        assert "TURBO" in str(app.query_one("#mode_line").render())
        await pilot.press("slash", *"turbo", "space", *"off", "enter")
        assert await _wait_until(pilot, lambda: "BUILD" in str(app.query_one("#mode_line").render()), timeout=5)
        await _submit_task(app, pilot, "again")
        await _asked(app, pilot)
        await pilot.press("alt+n")


async def test_a_look_into_the_project_is_not_asked_for(day):
    app, server = day
    async with app.run_test(size=(120, 40)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_chat_response(None, [_tool_call("bash", {"command": "ls"}, "l")]), _chat_response("I looked."))
        await _submit_task(app, pilot, "look")
        assert await _wait_until(pilot, lambda: "I looked." in visible_text(app) and not app.agent_running, timeout=30), screen_text(app)


async def test_a_stop_without_a_change_says_so_and_offers_nothing_to_copy(day):
    app, server = day
    async with app.run_test(size=(120, 40)) as pilot:
        await _connect(app, pilot, server.endpoint)
        await pilot.press("escape")
        server.script(_run(1), _chat_response("Never."))
        await _submit_task(app, pilot, "run it")
        await _asked(app, pilot)
        await pilot.press("escape", "escape")
        assert await _wait_until(pilot, lambda: "Stopped" in visible_text(app), timeout=30), screen_text(app)
        await pilot.pause(0.3)
        text = visible_text(app)
        assert "changes undone" not in text and "Task canceled" not in text and "Copy answer" not in text, screen_text(app)
        assert not app._answers()
        await pilot.press("alt+c")


async def test_a_server_on_this_computer_wants_no_key_whatever_its_name_is():
    from tui.tui_src.ui.features.settings.screen import ProviderConfigScreen, _is_local_provider

    entry = {"name": "basalt_qwen_abliterated", "type": "basalt_qwen_abliterated", "base_url": "http://127.0.0.1:8081/v1"}
    assert _is_local_provider(entry) and not _is_local_provider({"type": "openai", "base_url": "https://api.openai.com/v1"})
    assert ProviderConfigScreen("basalt_qwen_abliterated", "Basalt", "http://127.0.0.1:8081/v1")._is_local
    assert not ProviderConfigScreen("groq", "Groq", "https://api.groq.com/openai/v1")._is_local


async def test_the_size_can_change_and_all_is_drawn_again(day, monkeypatch):
    app, _ = day
    async with app.run_test(size=(120, 30)) as pilot:
        written = []
        monkeypatch.setattr(app._driver, "write", written.append)
        await pilot.resize_terminal(317, 115)
        await pilot.pause(0.2)
        assert any("\x1b[2J" in text and "\x1b[?25l" in text for text in written)
        assert app.query_one("#start_title").region.y > 40
