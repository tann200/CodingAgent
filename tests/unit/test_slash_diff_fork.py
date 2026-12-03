"""tests/unit/test_slash_diff_fork.py — S5-C

Behavioral tests for /diff and /fork TUI slash commands using real headless
AgentApp.run_test(), real git repos, real AgentBridge, and real SqliteSessionStore.
"""

from __future__ import annotations

import asyncio
import inspect
import subprocess
from pathlib import Path

import pytest


def _init_git_repo(ws: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=ws, check=True)
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=ws, check=True)


def _isolate_data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    data_dir = tmp_path / "_tui_data"
    sessions_dir = data_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CODINGAGENT_PREFS", str(data_dir / "prefs.json"))
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    from tui.tui_src.ui import _bridge_session as _bs_mod
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    monkeypatch.setattr(BridgeUiServicesMixin, "get_data_dir", staticmethod(lambda: data_dir))
    monkeypatch.setattr(BridgeUiServicesMixin, "get_sessions_dir", staticmethod(lambda: sessions_dir))
    monkeypatch.setattr(_bs_mod, "_AGENT_DIR", data_dir)
    monkeypatch.setattr(_bs_mod, "HISTORY_PATH", data_dir / "tui_conversation_history.json")
    return data_dir, sessions_dir


# ---------------------------------------------------------------------------
# SC-1 – SC-4: Chat input slash command registry
# ---------------------------------------------------------------------------


class TestSlashCommandRegistry:
    def test_sc1_diff_in_slash_commands(self) -> None:
        """SC-1: /diff appears in SLASH_COMMANDS list."""
        from tui.tui_src.ui.components.chat_input import SLASH_COMMANDS

        assert "/diff" in SLASH_COMMANDS

    def test_sc2_fork_in_slash_commands(self) -> None:
        """SC-2: /fork appears in SLASH_COMMANDS list."""
        from tui.tui_src.ui.components.chat_input import SLASH_COMMANDS

        assert "/fork" in SLASH_COMMANDS

    def test_sc3_diff_has_description(self) -> None:
        """SC-3: /diff has a non-empty description."""
        from tui.tui_src.ui.components.chat_input import SLASH_COMMAND_DESCRIPTIONS

        desc = SLASH_COMMAND_DESCRIPTIONS.get("/diff", "")
        assert desc and len(desc) > 5

    def test_sc4_fork_has_description(self) -> None:
        """SC-4: /fork has a non-empty description."""
        from tui.tui_src.ui.components.chat_input import SLASH_COMMAND_DESCRIPTIONS

        desc = SLASH_COMMAND_DESCRIPTIONS.get("/fork", "")
        assert desc and len(desc) > 5


# ---------------------------------------------------------------------------
# SC-5 – SC-6: Real AgentApp handler contracts
# ---------------------------------------------------------------------------


class TestAgentAppHandlers:
    def test_sc5_slash_diff_method_exists(self) -> None:
        """SC-5: AgentApp exposes async _slash_diff."""
        from tui.tui_src.ui.app import AgentApp

        assert hasattr(AgentApp, "_slash_diff")
        assert inspect.iscoroutinefunction(AgentApp._slash_diff)

    def test_sc6_slash_fork_method_exists(self) -> None:
        """SC-6: AgentApp exposes async _slash_fork."""
        from tui.tui_src.ui.app import AgentApp

        assert hasattr(AgentApp, "_slash_fork")
        assert inspect.iscoroutinefunction(AgentApp._slash_fork)


# ---------------------------------------------------------------------------
# SC-7 – SC-8: Real end-to-end /diff and /fork execution in headless AgentApp
# ---------------------------------------------------------------------------


class TestRealSlashDiffAndFork:
    @pytest.mark.asyncio
    async def test_sc7_real_slash_diff_renders_git_hunk(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SC-7: Submitting /diff in a real git repo renders the actual diff in #chat_log."""
        from tui.tui_src.ui.app import AgentApp
        from tui.tui_src.ui.components import ChatTextArea

        _isolate_data(monkeypatch, tmp_path)
        ws = tmp_path / "repo"
        ws.mkdir()
        target = ws / "module.py"
        target.write_text("VALUE = 1\n", encoding="utf-8")
        _init_git_repo(ws)
        target.write_text("VALUE = 999\n", encoding="utf-8")

        app = AgentApp(working_dir=ws, trusted=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.1)
            ta = app.query_one("#user_input", ChatTextArea)
            ta.post_message(ChatTextArea.Submitted("/diff", ta))
            for _ in range(40):
                await pilot.pause(0.05)
                chat_text = "\n".join(
                    str(getattr(w, "render", lambda: "")())
                    for w in app.query_one("#chat_log").children
                )
                if "VALUE = 999" in chat_text or "module.py" in chat_text:
                    break
            chat_text = "\n".join(
                str(getattr(w, "render", lambda: "")())
                for w in app.query_one("#chat_log").children
            )
            assert "module.py" in chat_text and "999" in chat_text

    @pytest.mark.asyncio
    async def test_sc8_real_slash_fork_creates_canonical_sqlite_fork_and_snapshot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SC-8: Submitting /fork creates a real forked session in SQLite and sessions_dir."""
        from tui.tui_src.ui.app import AgentApp
        from tui.tui_src.ui.components import ChatTextArea

        _, sessions_dir = _isolate_data(monkeypatch, tmp_path)
        ws = tmp_path / "repo"
        ws.mkdir()
        (ws / "a.txt").write_text("hello\n", encoding="utf-8")
        _init_git_repo(ws)

        app = AgentApp(working_dir=ws, trusted=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.1)
            with app._bridge._history_lock:
                app._bridge.history = [
                    ("user", "Initial question"),
                    ("assistant", "Initial response"),
                ]
            ta = app.query_one("#user_input", ChatTextArea)
            ta.post_message(ChatTextArea.Submitted("/fork", ta))
            for _ in range(40):
                await pilot.pause(0.05)
                if list(sessions_dir.glob("*.json")):
                    break
            await asyncio.sleep(0.05)

            orch = app._bridge._orchestrator
            assert orch is not None and orch.session_store is not None
            sessions = orch.session_store.list_sessions()
            assert len(sessions) >= 2, f"Expected source + forked session in SQLite, got {sessions}"
            assert list(sessions_dir.glob("*.json")), "Expected forked snapshot file in sessions_dir"
            chat_text = "\n".join(
                str(getattr(w, "render", lambda: "")())
                for w in app.query_one("#chat_log").children
            )
            assert "Session forked" in chat_text
