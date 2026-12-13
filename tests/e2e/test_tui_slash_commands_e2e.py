"""Headless TUI smoke tests that drive the Textual app via Pilot."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from tests.e2e.test_tui_system_e2e import _isolate_tui_env, _collect_chat_text, _submit_chat, _wait_until
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ChatTextArea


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
@pytest.mark.parametrize(
    ("command", "method", "args"),
    [
        ("doctor", "_slash_doctor", None),
        ("fast", "_slash_fast", None),
        ("security", "_slash_security", "diff"),
        ("skills", "_slash_skills", "review"),
        ("skill", "_slash_skills", "review"),
        ("theme", "_slash_theme", "textual-dark"),
        ("queue", "_slash_queue", "list"),
        ("reasoning", "_slash_reasoning", "high"),
        ("effort", "_slash_reasoning", "high"),
        ("thinking", "_slash_reasoning", "high"),
        ("provider", "_slash_provider", "example"),
        ("model", "_slash_model", "example"),
        ("diff", "_slash_diff", None),
        ("fork", "_slash_fork", None),
        ("share", "_slash_share", None),
        ("export", "_slash_share", None),
        ("rename", "_slash_rename", "new title"),
        ("worktree", "_slash_worktree", "list"),
        ("mcp", "_slash_mcp", "status"),
    ],
)
async def test_registered_command_dispatches_once_without_prompt_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    command: str, method: str, args: str | None,
) -> None:
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    app = AgentApp(working_dir=ws, trusted=True)
    handler = AsyncMock()
    send_prompt = Mock()
    monkeypatch.setattr(app, method, handler)
    monkeypatch.setattr(app._bridge, "send_prompt", send_prompt)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.click("#user_input")
        keys = ["slash", *command]
        if args:
            keys.extend(["space", *("space" if char == " " else char for char in args)])
        await pilot.press(*keys, "enter")
        assert await _wait_until(pilot, lambda: handler.await_count > 0, timeout=5)
        await pilot.pause()
        handler.assert_awaited_once_with(*(() if args is None else (args,)))
        send_prompt.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_command_falls_back_to_prompt_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    app = AgentApp(working_dir=ws, trusted=True)
    send_prompt = Mock()
    monkeypatch.setattr(app._bridge, "send_prompt", send_prompt)
    monkeypatch.setattr(BridgeUiServicesMixin, "find_skill", staticmethod(lambda *_: None))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.click("#user_input")
        await pilot.press("slash", *"unknown_test_command", "space", *"some", "space", *"arguments", "enter")
        assert await _wait_until(pilot, lambda: send_prompt.called, timeout=5)
        await pilot.pause()
        send_prompt.assert_called_once_with("/unknown_test_command some arguments")


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(120, 40), (80, 24)])
async def test_tui_keyboard_help_and_resize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: tuple[int, int]
) -> None:
    """Exercise focus, typing, submission and resize through real UI events."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    app = AgentApp(working_dir=ws, trusted=True)

    async with app.run_test(size=size) as pilot:
        await pilot.click("#user_input")
        input_widget = app.query_one("#user_input", ChatTextArea)
        assert input_widget.has_focus
        await pilot.press("/", "h", "e", "l", "p")
        assert input_widget.text == "/help"
        await pilot.press("enter")
        assert await _wait_until(
            pilot,
            lambda: "Available commands" in _collect_chat_text(app),
            timeout=5.0,
        ), _collect_chat_text(app)
        assert input_widget.text == ""
        assert not app.agent_running

        await pilot.resize_terminal(100, 30)
        await pilot.pause()
        assert app.query_one("#user_input", ChatTextArea).region.width > 0
        await pilot.click("#user_input")
        await pilot.press("o", "k")
        assert input_widget.text == "ok"
        assert "Available commands" in _collect_chat_text(app)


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
