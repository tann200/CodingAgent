"""Unit + real-stack tests for SPEC-P1.5: TUI session resumption conversation history preservation."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _init_git_repo(ws: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=ws, check=True)
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=ws, check=True)


@pytest.mark.asyncio
async def test_resume_session_hydrates_real_bridge_orchestrator_and_chat_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC-P1.5: Real AgentBridge.resume_session hydrates Orchestrator.msg_mgr,
    publishes typed SessionHydrated through EventBus/MessageBus, and mounts
    restored user + assistant widgets into the real AgentApp #chat_log."""
    from tui.tui_src.ui import _bridge_session as _bs_mod
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.components.artifact import AgentArtifact

    data_dir = tmp_path / "_tui_data"
    sessions_dir = data_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CODINGAGENT_PREFS", str(data_dir / "prefs.json"))
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    monkeypatch.setattr(BridgeUiServicesMixin, "get_data_dir", staticmethod(lambda: data_dir))
    monkeypatch.setattr(BridgeUiServicesMixin, "get_sessions_dir", staticmethod(lambda: sessions_dir))
    monkeypatch.setattr(_bs_mod, "_AGENT_DIR", data_dir)
    monkeypatch.setattr(_bs_mod, "HISTORY_PATH", data_dir / "tui_conversation_history.json")

    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "demo.py").write_text("X = 1\n", encoding="utf-8")
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    orch = app._bridge._orchestrator
    assert orch is not None

    messages = [
        {"role": "user", "content": "Initial prompt about demo.py"},
        {"role": "assistant", "content": "Assistant answer explaining X = 1"},
    ]

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)

        app._bridge.resume_session(
            session_id="sess-real-123",
            messages=messages,
            working_dir=str(ws),
        )

        # Wait for the real EventBus -> MessageBus -> AgentBridge -> AgentApp hydration
        for _ in range(40):
            await pilot.pause(0.05)
            if app._session_id == "sess-real-123" and list(app.query(AgentArtifact)):
                break

        # Real bridge history preserved
        assert app._bridge.history == [
            ("user", "Initial prompt about demo.py"),
            ("assistant", "Assistant answer explaining X = 1"),
        ]
        assert app._bridge.working_dir == str(ws)

        # Real Orchestrator.msg_mgr hydrated with both messages
        assert len(orch.msg_mgr.messages) == 2
        assert orch.msg_mgr.messages[0] == {"role": "user", "content": "Initial prompt about demo.py"}
        assert orch.msg_mgr.messages[1] == {"role": "assistant", "content": "Assistant answer explaining X = 1"}

        # Real AgentApp UI updated session_id and mounted both user & assistant widgets
        assert app._session_id == "sess-real-123"
        user_widgets = [w for w in app.query_one("#chat_log").children if w.has_class("user_msg")]
        assert len(user_widgets) >= 1
        assert "Initial prompt about demo.py" in str(user_widgets[0].render())
        artifacts = list(app.query(AgentArtifact))
        assert len(artifacts) >= 1
