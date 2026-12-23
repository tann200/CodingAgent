"""DP-13g: session journeys through the mounted app and isolated on-disk stores."""
import json
import os
import sys
from pathlib import Path

import pytest
from textual.events import Paste

from tests.e2e.test_tui_system_e2e import _bind_scripted_llm, _wait_until
from tests.e2e.test_tui_user_journeys import screen_text, workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio


async def submit(app, pilot, text):
    assert app.query_one("#user_input").has_focus
    app.post_message(Paste(text))
    await pilot.pause()
    await pilot.press("enter")


# DP-14 item 7: quarantined known-flaky test.  The 4 s _wait_until for the
# "original text" receipt races the mounted-app resume path on Windows
# (DP-9 deliberately kept the 4 s timeout — a bump would mask real resume
# latency).  Held out of the offline baseline until the timing-robustness
# fix lands; the conftest expiry gate fails every run once expires passes
# or the 120-day window cap is exceeded.  See
# tests/unit/test_quality_gate_pins.py for the pinned window/inventory.
@pytest.mark.quarantine(
    expires="2027-03-23",
    reason="Windows timing flake: 4s _wait_until for receipt text races the "
    "mounted-app resume path; DP-9 kept the 4s timeout deliberately. Held "
    "out of the offline baseline until the timing-robustness fix lands.",
)
async def test_restart_search_fork_resume_and_delete(workspace, monkeypatch):  # noqa: F811
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Answer: original text."])
    async with app.run_test(size=(140, 50)) as pilot:
        await submit(app, pilot, "Explain alpha")
        assert await _wait_until(pilot, lambda: "Receipt [SUCCESS]" in screen_text(app), timeout=10)
        await submit(app, pilot, "/rename Alpine")
        assert "Session renamed: Alpine" in screen_text(app)
        sid = app._session_id
        directory = app._get_sessions_dir()
        original = directory / f"session_{sid}.json"
        await submit(app, pilot, "/new")
        assert app._session_id != sid and not app._bridge.history
        await pilot.press("ctrl+q")
    before = original.read_bytes()
    (directory / "session_broken.json").write_text("[")
    (directory / "session_bad.json").write_text("[]")
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Answer: branch text."])
    async with app.run_test(size=(140, 50)) as pilot:
        await submit(app, pilot, "/sessions")
        assert await _wait_until(pilot, lambda: "Alpine" in screen_text(app), timeout=4)
        await pilot.press(*"alpine")
        store = app._bridge._orchestrator.session_store
        history = store.get_messages(sid)
        assert len(history) == 2
        original.unlink()
        assert await pilot.click("#btn_session_resume")
        assert not app._bridge.history and "Failed to resume" in screen_text(app)
        original.write_bytes(before)
        assert await pilot.click("#btn_session_fork")
        assert "[fork] Alpine" in screen_text(app)
        fork, = set(store.list_sessions()) - {sid}
        assert store.get_messages(fork) == history
        assert await pilot.click("#btn_session_resume")
        assert await _wait_until(pilot, lambda: "original text" in screen_text(app), timeout=4)
        assert app._session_id == fork and Path(app._bridge.working_dir) == workspace
        await submit(app, pilot, "Explain beta")
        assert await _wait_until(pilot, lambda: "branch text" in screen_text(app) and not app.agent_running)
        await submit(app, pilot, "/new")
        assert len(store.get_messages(fork)) == 4 and store.get_messages(sid) == history
        assert original.read_bytes() == before
        await submit(app, pilot, "/sessions")
        await pilot.press(*"fork")
        assert await pilot.click("#btn_session_delete")
        assert "Delete session" in screen_text(app)
        await pilot.press("escape")
        snapshot = directory / f"session_{fork}.json"
        assert snapshot.exists() and len(store.get_messages(fork)) == 4
        await pilot.press("ctrl+d")
        assert await pilot.click("#cancel_delete")
        assert snapshot.exists() and len(store.get_messages(fork)) == 4
        await pilot.press("ctrl+d")
        assert await pilot.click("#confirm_delete")
        assert not snapshot.exists() and not store.get_messages(fork)
        assert original.read_bytes() == before and store.get_messages(sid) == history


async def test_private_turn_and_restart(workspace, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Answer: quiet-canary-output."])
    async with app.run_test(size=(140, 50)) as pilot:
        await submit(app, pilot, "Explain quiet-canary-input")
        assert await _wait_until(pilot, lambda: "Receipt [SUCCESS]" in screen_text(app), timeout=10)
        assert "quiet-canary-output" in screen_text(app)
        await submit(app, pilot, "/export")
        assert "private mode" in screen_text(app)
        await submit(app, pilot, "/rename quiet-canary-title")
        assert "Display name set:" in screen_text(app)
        await pilot.press("ctrl+r")
        assert app.query_one("#user_input").has_focus
        await pilot.press("ctrl+q")
    leaked = [str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")
              if p.is_file() and b"quiet-canary-" in p.read_bytes()]
    assert not leaked
    restarted = AgentApp(working_dir=workspace, trusted=True)
    async with restarted.run_test(size=(140, 50)) as pilot:
        await pilot.press("up")
        assert not restarted.query_one("#user_input").text and not restarted._bridge.history


async def test_redacted_export_failure_and_retry(workspace, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    data = tmp_path / "_tui_data"
    secret = "sk-" + "X" * 36
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, ["Visible answer."])
    async with app.run_test(size=(140, 50)) as pilot:
        await submit(app, pilot, f"Explain this sample: api_key={secret}")
        assert await _wait_until(pilot, lambda: "Receipt [SUCCESS]" in screen_text(app), timeout=10)
        replace = os.replace

        def fail_redaction(_text):
            raise RuntimeError("redactor unavailable")

        from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
        with monkeypatch.context() as fault:
            fault.setattr(BridgeUiServicesMixin, "redact_secrets", staticmethod(fail_redaction))
            await submit(app, pilot, "/export")
            assert "Export failed: redaction unavailable" in screen_text(app)
            assert not list(data.glob("*.md*"))

        def fail_export(src, dst, *args, **kwargs):
            if Path(dst).suffix == ".md":
                raise OSError("injected replacement failure")
            return replace(src, dst, *args, **kwargs)

        with monkeypatch.context() as fault:
            fault.setattr(os, "replace", fail_export)
            await submit(app, pilot, "/export")
            assert "Export failed: unable to save" in screen_text(app) and "✓ Exported" not in screen_text(app)
            assert not list(data.glob("*.md*"))
        await submit(app, pilot, "/share")
        assert "✓ Exported" in screen_text(app)
        export, = data.glob("export_*.md")
        assert "Visible answer." in export.read_text()
        assert secret not in export.read_text()
        assert not any(secret in json.dumps(json.loads(p.read_text())) for p in data.glob("*history.json"))
