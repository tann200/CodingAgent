"""Keyboard and mouse journeys through the real Python/Textual application."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from textual.command import CommandPalette

from tests.e2e.test_tui_system_e2e import (
    _bind_scripted_llm, _init_git_repo, _isolate_tui_env, _wait_until,
)
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    _isolate_tui_env(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "test_calc.py").write_text("from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    _init_git_repo(repo)
    return repo


def screen_text(app):
    """Read the visible terminal cells, not message payloads or widget buffers."""
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


@pytest.fixture
def chat_endpoint(monkeypatch):
    """Only the remote service is simulated; the client sends real HTTP."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    turns = []
    release = threading.Event()

    class ChatHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            turns.append([m["content"] for m in payload["messages"] if m["role"] == "user"])
            if len(turns) == 1 and not release.wait(15):
                self.send_error(504)
                return
            answer = "The answer is **forty two**." if len(turns) == 1 else "The next number is 43."
            body = json.dumps({
                "model": "local-chat", "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": answer}}],
                "usage": {"prompt_tokens": 23, "completion_tokens": 7, "total_tokens": 30},
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", turns, release
        finally:
            release.set()
            server.shutdown()
            worker.join(timeout=3)


async def test_settings_save_cancel_restart(workspace, tmp_path):
    settings = tmp_path / "_tui_data" / "settings.json"
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        assert "Diff style" in screen_text(app)
        await pilot.click("#field_theme", offset=(2, 1))
        await pilot.press("home", "down", "enter")
        assert app.screen.query_one("#field_theme").value == "textual-light"
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "8")
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: app.theme == "textual-light", timeout=3)
        saved = json.loads(settings.read_text())
        assert saved["theme"] == "textual-light" and saved["scroll_speed"] == 8
        await pilot.press("ctrl+s")
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "2")
        assert app.screen.query_one("#field_scroll_speed").value == "2"
        assert await pilot.click("#cancel_btn")
        assert json.loads(settings.read_text()) == saved

    restarted = AgentApp(working_dir=workspace, trusted=True)
    async with restarted.run_test(size=(140, 50)) as pilot:
        await pilot.pause()
        assert restarted.theme == "textual-light"
        await pilot.press("ctrl+s")
        assert restarted.screen.query_one("#field_scroll_speed").value == "8"
        await pilot.press("escape")
        assert restarted.query_one("#user_input").is_on_screen


async def test_menu_navigation_and_responsive_sidebar(workspace):
    app = AgentApp(working_dir=workspace, trusted=True)
    async with app.run_test(size=(130, 44)) as pilot:
        await pilot.pause()
        assert "MODEL & BUDGET" in screen_text(app)
        await pilot.resize_terminal(95, 36)
        assert not app.query_one("#right_sidebar").display
        assert "MODEL & BUDGET" not in screen_text(app)
        await pilot.resize_terminal(130, 44)
        assert app.query_one("#right_sidebar").display
        await pilot.press("ctrl+p")
        assert isinstance(app.screen, CommandPalette)
        await pilot.press(*"sidebar")
        assert await _wait_until(pilot, lambda: "Toggle Sidebar" in screen_text(app), timeout=3)
        await pilot.press("enter")
        assert await _wait_until(pilot, lambda: not app.query_one("#right_sidebar").display, timeout=3)
        await pilot.resize_terminal(145, 46)
        assert not app.query_one("#right_sidebar").display
        await pilot.press("ctrl+b")
        assert "FILES MODIFIED" in screen_text(app)
        await pilot.press("ctrl+r")
        assert app.screen.query_one("#sessions_search").is_on_screen
        assert "Sessions" in screen_text(app)
        await pilot.press("escape")
        assert await pilot.click("#user_input")
        await pilot.press("slash", *"setup", "enter")
        assert app.screen.query_one("#setup_endpoint_input").is_on_screen
        assert await pilot.click("#setup_skip_btn")
        assert app.query_one("#user_input").is_on_screen
        assert await pilot.click("#user_input")
        await pilot.press("slash", *"model", "enter")
        assert await _wait_until(pilot, lambda: bool(app.query(".system_msg")), timeout=3)
        app.query_one("#chat_log").scroll_home(animate=False)
        assert await _wait_until(
            pilot, lambda: "All models:" in screen_text(app) or "Current model:" in screen_text(app), timeout=3
        )
        await pilot.press("ctrl+l")
        assert app.query_one("#console_panel").display
        await pilot.press("ctrl+l")
        assert not app.query_one("#console_panel").display
        assert not app._bridge.history


async def test_settings_write_failure_cancel_and_retry(workspace, tmp_path):
    app = AgentApp(working_dir=workspace, trusted=True)
    settings = tmp_path / "_tui_data" / "settings.json"
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.press("ctrl+s")
        original = app.screen.query_one("#field_scroll_speed").value
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "6")
        # A directory at the destination produces a real write failure on all platforms.
        settings.mkdir()
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, lambda: "Could not save display" in screen_text(app), timeout=3)
        assert app.screen.query_one("#field_scroll_speed").value == "6"
        await pilot.press("escape")
        await pilot.press("ctrl+s")
        assert app.screen.query_one("#field_scroll_speed").value == original
        assert await pilot.click("#field_scroll_speed")
        await pilot.press("end", "ctrl+u", "7")
        assert await pilot.click("#save_btn")
        assert app.screen.query_one("#field_scroll_speed").value == "7"
        assert await _wait_until(
            pilot, lambda: not app.screen.query_one("#save_btn").has_class("-active"), timeout=3
        )
        settings.rmdir()
        assert await pilot.click("#save_btn")
        assert await _wait_until(pilot, settings.is_file, timeout=3)
        assert json.loads(settings.read_text())["scroll_speed"] == 7


async def test_typed_prompt_response_receipt_and_history(workspace, chat_endpoint):
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

    endpoint, turns, release = chat_endpoint
    app = AgentApp(working_dir=workspace, trusted=True)
    orch = app._bridge._orchestrator
    orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
    orch._provider_name = "openai_compat"
    async with app.run_test(size=(144, 55)) as pilot:
        area = app.query_one("#user_input")
        assert await pilot.click("#user_input")
        try:
            await pilot.press(*"what", "shift+enter", *"number")
            assert area.text == "what\nnumber" and not turns
            await pilot.press("enter")
            assert await _wait_until(pilot, lambda: bool(turns), timeout=5)
            assert "what\nnumber" in turns[0][-1]
            assert area.text == ""
            assert app._bridge.history == [("user", "what\nnumber")]
            assert "You: what" in screen_text(app)
            assert "Phase:" in screen_text(app)
        finally:
            release.set()
        assert await _wait_until(pilot, lambda: "forty two" in screen_text(app), timeout=8)
        assert await _wait_until(pilot, lambda: "Receipt [SUCCESS]" in screen_text(app), timeout=5)
        assert screen_text(app).count("forty two") == 1
        assert "Phase: success" in screen_text(app)
        assert await pilot.click("#user_input")
        await pilot.press(*"next", "enter")
        assert await _wait_until(pilot, lambda: "next number is 43" in screen_text(app), timeout=8)
        assert len(app.query(".user_msg")) == 2
        assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 2, timeout=3)
        await pilot.press("up")
        assert area.text == "next"
        await pilot.press("down")
        assert area.text == ""
        assert [role for role, _ in app._bridge.history] == ["user", "assistant"] * 2
        assert len(turns) == 2 and "next" in turns[1][-1]
        assert any("what\nnumber" in message for message in turns[1][:-1])


async def test_edit_updates_sidebar_and_expandable_evidence(workspace, monkeypatch):
    app = AgentApp(working_dir=workspace, trusted=True)
    _bind_scripted_llm(monkeypatch, app, [
        "```yaml\nname: read_file\narguments:\n  path: calc.py\n```",
        "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n"
        "  old_string: a - b\n  new_string: a + b\n```",
        "Fixed addition in calc.py.",
    ])
    async with app.run_test(size=(150, 60)) as pilot:
        await pilot.press("shift+tab")
        assert "STRATEGIC" in str(app.query_one("#sb_role").render())
        await pilot.press("shift+tab")
        assert "OPERATIONAL" in str(app.query_one("#sb_role").render())
        assert await pilot.click("#user_input")
        await pilot.press(*"fix", "space", *"addition", "enter")
        assert await _wait_until(pilot, lambda: bool(app.query(".task_receipt_summary")), timeout=15)
        jump = app.query_one("#jump_to_latest_btn")
        assert await _wait_until(
            pilot, lambda: jump.display or "Receipt [" in screen_text(app), timeout=3
        )
        if jump.display:
            assert await pilot.click(jump)
            assert not jump.display
        assert await _wait_until(pilot, lambda: "Receipt [SUCCESS]" in screen_text(app), timeout=3), (
            app._latest_receipt["outcome"], app._latest_receipt["checks_failed"],
            app._latest_receipt["settlement"], len(app.query(".user_msg")),
        )
        assert "return a + b" in (workspace / "calc.py").read_text()
        assert "Fixed addition" in screen_text(app)
        assert "calc.py" in str(app.query_one("#sb_files").render())
        assert int(str(app.query_one("#sb_tool_count").render())) >= 2
        evidence_title = app.query_one(".task_receipt_evidence CollapsibleTitle")
        evidence_title.scroll_visible(animate=False)
        await pilot.pause(0.05)
        assert await pilot.click(evidence_title)
        assert await _wait_until(pilot, lambda: "Checks & Evidence:" in screen_text(app), timeout=3)
        assert "tests: ok" in screen_text(app)
