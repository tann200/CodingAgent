"""FA26-63: unfinished work can be listed and sent off from the TUI."""

import json

import pytest

from tests.e2e.test_tui_system_e2e import _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio


def _note(root):
    folder = root / ".codingAgent" / "unfinished"
    folder.mkdir(parents=True)
    item = {"number": 1, "task": "Make addition right", "files": ["calc.py"], "attempts": 1, "when": "2026-12-28T02:00", "failures": [{"check": "tests", "details": "3 != 4"}]}
    (folder / "1.json").write_text(json.dumps(item))


async def test_list_and_go_on(workspace, monkeypatch):  # noqa: F811
    _note(workspace)
    app = AgentApp(working_dir=workspace, trusted=True)
    sent = []
    monkeypatch.setattr(app._bridge, "send_prompt", sent.append)
    async with app.run_test(size=(155, 60)) as pilot:
        await app._slash_unfinished("")
        assert await _wait_until(pilot, lambda: "Make addition right" in screen_text(app), timeout=5)
        assert not sent
        await app._slash_unfinished("1")
        assert sent[0].startswith("Continue unfinished work 1 of this project.") and "3 != 4" in sent[0]


async def test_unknown_number_shows_the_list(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    sent = []
    monkeypatch.setattr(app._bridge, "send_prompt", sent.append)
    async with app.run_test(size=(155, 60)) as pilot:
        await app._slash_unfinished("9")
        assert await _wait_until(pilot, lambda: "no unfinished work" in screen_text(app), timeout=5)
        assert not sent
