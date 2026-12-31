"""TUI-33: what happens is on the screen once, in as few lines as it needs."""
from __future__ import annotations

import pytest

from tests.e2e.test_tui_shows_the_work import _call
from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import (
    _isolate_autonomy_state,  # noqa: F401
    screen_text,
    workspace,  # noqa: F401
)
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.bus import DiffPreviewEvent, TokenBudgetEvent
from tui.tui_src.ui.calm_view import short_number
from tui.tui_src.ui.components.diff_viewer import _parse_sidebyside, _render_inline
from tui.tui_src.ui.tool_formatting import whole_args

DIFF = "--- a/x.py\n+++ b/x.py\n@@ -9,3 +9,4 @@ def f():\n a\n-b\n+c\n+d\n e\n@@ -120 +121 @@\n-old\n+new\n\\ No newline at end of file\n"


def _plain(lines: list[str]) -> list[str]:
    from rich.text import Text

    return [Text.from_markup(line).plain.rstrip() for line in lines]


def test_a_question_names_the_command_first_and_hides_nothing():
    assert whole_args({"command": "ls"}) == "$ ls"
    said = whole_args({"command": "rm -r x", "description": "Clean up", "workdir": "/p", "timeout": 5})
    assert said == '$ rm -r x\nworkdir="/p"  timeout="5"\n# Clean up'
    assert whole_args({"path": "a.py"}) == 'path="a.py"'


def test_a_change_has_the_numbers_of_its_lines():
    assert _plain(_render_inline(DIFF)) == [
        "  9   a", " 10 - b", " 10 + c", " 11 + d", " 12   e", "⋯", "120 - old", "121 + new",
    ]
    left, right = _parse_sidebyside(DIFF)
    assert _plain(left) == ["  9 a", " 10 b", "", " 11 e", "⋯", "120 old"]
    assert _plain(right) == ["  9 a", " 10 c", " 11 d", " 12 e", "⋯", "121 new"]


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (130, 45)])
async def test_each_thing_is_there_once(workspace, size):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=size) as pilot:
        bus = app._bridge._bus
        await pilot.press("escape")
        _call(bus, 1, "read_file", {"path": "nope.md"}, {"path": "nope.md", "status": "not_found"})
        found = {"output": "a.py:1:x", "matches": [{"line": 1}, {"line": 2}]}
        _call(bus, 2, "grep", {"pattern": "x"}, {"ok": True, "output": found, "error": ""})
        app.post_message(DiffPreviewEvent(path="x.py", diff=DIFF, is_new_file=False))
        app.post_message(TokenBudgetEvent(used=12_300, limit=100_000, percent=12.3, warning=False))
        assert await _wait_until(pilot, lambda: "121" in screen_text(app), timeout=5), screen_text(app)
        text = screen_text(app)
        assert "not found" in text and "(2 matches)" in text, text
        assert not any(word in text for word in ("DIFF:", "OLD", "@@")), text
        used = f"{short_number(12_300)} of"
        beside = app.query_one("#right_sidebar").display
        assert (used in text) is not beside
        await pilot.press("ctrl+b")
        assert await _wait_until(pilot, lambda: (used in screen_text(app)) is beside, timeout=5), "the number moves with the sidebar"
