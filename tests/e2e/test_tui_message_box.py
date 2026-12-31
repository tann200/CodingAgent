"""TUI-35: the message box: ``@`` files, ``!`` commands and long pasted texts."""
from __future__ import annotations

import subprocess

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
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
