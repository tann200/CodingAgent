"""Headless TUI smoke tests that drive the Textual app via Pilot."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Static

from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _collect_chat_text, _submit_chat, _wait_until
from tui.tui_src.ui.app import AgentApp


@pytest.mark.asyncio
async def test_tui_help_slash_command_renders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "a.txt").write_text("x\n", encoding="utf-8")

    app = AgentApp(working_dir=ws, trusted=True)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(app, "/help")
        ok = await _wait_until(
            pilot,
            lambda: "/status" in _collect_chat_text(app) and "Available commands" in _collect_chat_text(app),
            timeout=5.0,
        )
        assert ok, _collect_chat_text(app)


@pytest.mark.asyncio
async def test_tui_status_slash_command_renders_runtime_info(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "a.txt").write_text("x\n", encoding="utf-8")

    app = AgentApp(working_dir=ws, trusted=True)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(app, "/status")
        ok = await _wait_until(
            pilot,
            lambda: "CodingAgent Status" in _collect_chat_text(app)
            and "WorkDir:" in _collect_chat_text(app)
            and "History:" in _collect_chat_text(app),
            timeout=5.0,
        )
        assert ok, _collect_chat_text(app)
