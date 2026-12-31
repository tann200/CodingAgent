"""DP-13h: inspect terminal cells and control geometry at supported sizes."""
import pytest
from textual.events import Paste
from textual.geometry import Size

from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui import calm_view
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio


def check_controls(app, *ids):
    seen = []
    for name in ids:
        widget = app.screen.query_one("#" + name)
        region = widget.region
        assert region and app.screen.region.contains_region(region), (name, region)
        assert not any(region.overlaps(other) for other in seen), (name, region, seen)
        seen.append(region)
        hit, _ = app.screen.get_widget_at(*region.center)
        assert widget in hit.ancestors_with_self, (name, hit)


@pytest.mark.parametrize("theme", ["textual-light", "textual-dark"])
@pytest.mark.parametrize("size", [(80, 24), (110, 32), (160, 50)])
async def test_responsive_controls_and_unicode(workspace, theme, size):  # noqa: F811
    directory = workspace / ("long-directory-" * 6) / "東京"
    directory.mkdir(parents=True)
    app = AgentApp(working_dir=directory, trusted=True)
    async with app.run_test(size=size) as pilot:
        app.post_message(Paste(f"/theme {theme}"))
        await pilot.pause()
        await pilot.press("enter")
        draft = "Café 東京 π"
        app.post_message(Paste(draft))
        await pilot.pause()
        assert draft in screen_text(app) and app.theme == theme
        sidebar = app.query_one("#right_sidebar")
        assert sidebar.display == (size[0] >= 120)
        check_controls(app, "chat_log", "user_input", *(["right_sidebar"] if sidebar.display else []))
        await pilot.press("ctrl+s")
        check_controls(app, "save_btn", "cancel_btn")
        assert "Save" in screen_text(app) and "Cancel" in screen_text(app)
        assert await pilot.click("#cancel_btn")
        await pilot.press("ctrl+r")
        check_controls(app, "sessions_search", *("btn_session_" + key for key in
                                                ("resume", "fork", "revert", "delete", "new")))
        assert "No sessions found" in screen_text(app)
        await pilot.press("escape", "ctrl+p", *"setup")
        assert await _wait_until(pilot, lambda: "Local Setup" in screen_text(app), timeout=3)
        await pilot.press("escape")
        area = app.query_one("#user_input")
        assert area.has_focus and area.text == draft and draft in screen_text(app)


async def test_scroll_anchor_and_jump(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Answer: latest marker."])
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press(*"/help", "enter")
        log = app.query_one("#chat_log")
        assert log.max_scroll_y > 5
        await pilot.click("#chat_log", offset=(1, 1))
        await pilot.press("home")
        await pilot.wait_for_scheduled_animations()
        assert log.scroll_y == 0
        assert await pilot.click("#user_input")
        await pilot.press(*"explain", "enter")
        assert await _wait_until(pilot, lambda: not app.agent_running and bool(app.query(".task_receipt_card")))
        assert log.scroll_y == 0 and "Jump to latest" in screen_text(app)
        assert await pilot.click("#jump_to_latest_btn")
        assert await _wait_until(pilot, lambda: log.is_vertical_scroll_end and "Copy answer" in screen_text(app), timeout=3)
        assert "Jump to latest" not in screen_text(app)


@pytest.mark.asyncio
async def test_a_lost_size_signal_is_made_good(workspace, monkeypatch):  # noqa: F811
    """While the edge is dragged the last signal can get lost: the terminal is asked when it has settled."""
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.press("escape")
        monkeypatch.setattr(calm_view, "_terminal_size", lambda _app: Size(130, 40))
        await pilot.resize_terminal(90, 28)
        assert await _wait_until(pilot, lambda: (app.size.width, app.screen.size.height) == (130, 40), timeout=5), app.size
