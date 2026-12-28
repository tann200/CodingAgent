"""FA26-72: defects of the TUI, found by the bug hunt of 2026-12-28; each in the real app."""

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import WorkerError
from tui.tui_src.ui.components.diff_viewer import _parse_sidebyside, _render_inline

pytestmark = pytest.mark.asyncio
SECRET = "ghp_" + "a1B2" * 9


async def test_an_error_shows_no_secret(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(155, 60)) as pilot:
        app.post_message(WorkerError(f"login with {SECRET} failed"))
        assert await _wait_until(pilot, lambda: "Error:" in screen_text(app), timeout=5)
        assert SECRET not in screen_text(app) and "login with" in screen_text(app)


async def test_the_bridge_posts_no_secret(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    posted = []
    async with app.run_test(size=(155, 60)) as pilot:
        def fail(*_, **__):
            raise RuntimeError(f"login with {SECRET} failed")

        post = app._bridge._post
        monkeypatch.setattr(app._bridge, "_post", lambda message: (posted.append(message), post(message))[1])
        monkeypatch.setattr(app._bridge._orchestrator, "run_agent_once", fail, raising=False)
        app._bridge.send_prompt("hello")
        assert await _wait_until(pilot, lambda: any(isinstance(m, WorkerError) for m in posted), timeout=10)
        assert SECRET not in next(m.message for m in posted if isinstance(m, WorkerError))


@pytest.mark.parametrize("size", [(155, 60), (80, 24)])
async def test_the_state_is_in_the_footer(workspace, monkeypatch, size):  # noqa: F811
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        app.agent_running = True
        app._update_status_bar()
        assert await _wait_until(pilot, lambda: "[running]" in screen_text(app), timeout=5)
        monkeypatch.setattr(BridgeUiServicesMixin, "get_autonomy_state", staticmethod(lambda: (True, True)))
        app._update_status_bar()
        assert await _wait_until(pilot, lambda: "[auto] [permissive]" in screen_text(app), timeout=5)


async def test_the_file_picker(workspace):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(155, 60)) as pilot:
        await pilot.pause()
        app._at_picker_matches = [f"src\\new\\1{n}.py" for n in range(12)]
        app._at_picker_index = 0
        for _ in range(9):
            app._at_picker_navigate("down")
        await pilot.pause()
        text = str(app._at_picker_widget.render())
        assert "19.py" in text and "10.py" not in text and len(text.splitlines()) == 8
        box = app.query_one("#user_input")
        box.load_text("look at @s")
        app._at_picker_matches, app._at_picker_index = ["src\\new\\1.py"], 0
        app._at_picker_complete()
        assert box.text == "look at @src\\new\\1.py "


async def test_the_queue_says_when_it_moves(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    sent = []
    monkeypatch.setattr(app._bridge, "send_prompt", sent.append)
    async with app.run_test(size=(155, 60)) as pilot:
        await pilot.pause()
        await app._slash_queue("first")
        assert await _wait_until(pilot, lambda: "after the next run ends" in screen_text(app), timeout=5)
        assert not sent and list(app._queued_messages) == ["first"]


async def test_removed_comments_stay_in_the_diff():
    diff = "--- a/q.sql\n+++ b/q.sql\n@@ -1,3 +1,3 @@\n--- old note\n+++ new note\n a\n-b\n--- a/r.sql\n+++ b/r.sql\n@@ -1 +1 @@\n-x\n+y\n"
    left, right = _parse_sidebyside(diff)
    assert any("-- old note" in line for line in left) and any("++ new note" in line for line in right)
    text = "\n".join(_render_inline(diff))
    assert "-- old note" in text and "++ new note" in text and "q.sql" not in text and "r.sql" not in text
    assert "y" in _render_inline("--- a\n+++ b\n-x\n+y")[-1]
