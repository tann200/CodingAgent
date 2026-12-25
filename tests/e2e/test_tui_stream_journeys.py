"""Mounted Textual turns over a real, controllable chunked HTTP connection."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from textual.events import Paste

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.orchestration.project_settings import ProjectSettings
from tests.e2e.test_tui_user_journeys import _wait_until, screen_text, workspace as stream_workspace  # noqa: F401
from tui.tui_src.ui.app import AgentApp

pytestmark = pytest.mark.asyncio


@pytest.fixture
def stream_server(monkeypatch, request):
    mode = request.param
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("CODINGAGENT_TUI_STREAM", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")
    requests = []
    release = threading.Event()
    finished = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def frame(self, data):
            self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")

        def delta(self, text):
            body = json.dumps({"choices": [{"index": 0, "delta": {"content": text}}]},
                              ensure_ascii=False).encode()
            data = b"data: " + body + b"\n\n"
            split = data.index(b"\xc3") + 1 if b"\xc3" in data else 9
            self.frame(data[:split])
            self.frame(data[split:])

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            first = len(requests) == 1
            if first and mode == "retry":
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                if mode == "endurance":
                    for part in range(10):
                        self.delta(f"π{len(requests):03}.{part} ")
                elif first:
                    self.delta("Café ")
                    self.delta("東京 [red]literal[/red]")
                    if mode == "malformed":
                        self.frame(b"data: {bad\n\n")
                        return
                    if mode == "disconnect":
                        return
                    if not release.wait(12):
                        return
                    self.delta(" finished" if mode == "normal" else " STALE")
                else:
                    self.delta("Fresh reply")
                self.frame(b"data: [DONE]\n\n")
                self.frame(b"")
            except OSError:
                pass  # client closed a failed/cancelled request
            finally:
                self.close_connection = True
                if first:
                    finished.set()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield mode, f"http://127.0.0.1:{server.server_port}/v1", requests, release, finished
        finally:
            release.set()
            server.shutdown()
            thread.join(timeout=3)


@pytest.mark.parametrize("stream_server", [
    "normal", "malformed", "disconnect", "timeout", "cancel", "retry",
], indirect=True)
async def test_stream_and_recovery(stream_workspace, stream_server, monkeypatch):  # noqa: F811
    mode, endpoint, requests, release, finished = stream_server
    app = AgentApp(working_dir=stream_workspace, trusted=True)
    orch = app._bridge._orchestrator
    orch.adapter = OpenAICompatibleAdapter(base_url=endpoint, default_model="local-chat")
    if mode == "timeout":
        # TG-18: the resolved per-attempt budget (model-call kwargs), not the
        # adapter DEFAULT_TIMEOUT class attribute, is the effective HTTP
        # window.  Simulate the stalled stream against the budget knob: a 1s
        # project-settings override fires the read timeout while the mock
        # server holds the stream open.
        monkeypatch.setattr(
            "src.core.orchestration.project_settings.get_active_settings",
            lambda: ProjectSettings(max_llm_wait_seconds=1),
        )
    orch._provider_name = "openai_compat"
    prompt = "Explain [bold]π[/bold] 東京\n" + "abc " * 120 + "tail"
    partial = "Café 東京 [red]literal[/red]"
    async with app.run_test(size=(150, 58), notifications=True) as pilot:
        area = app.query_one("#user_input")
        app.post_message(Paste(prompt))
        await pilot.pause()
        assert area.text == prompt
        await pilot.press("enter")
        try:
            # Cold-start budget (shared with the sidebar/user journeys):
            # first-prompt bridge warmup + graph lazy-imports can exceed 5s
            # under full-suite load; 12s keeps real-failure detection while
            # removing the observed flake.
            assert await _wait_until(pilot, lambda: bool(requests), timeout=12)
            assert requests[0].get("stream") is True
            # TG-9: the trailing message is the <turn_state> reminder; the
            # task text lives in the user task message.
            assert any(
                prompt in str(m.get("content", ""))
                for m in requests[0]["messages"]
                if m.get("role") == "user"
            )
            assert "You: Explain [bold]π[/bold] 東京" in screen_text(app)
            if mode in {"normal", "cancel"}:
                assert await _wait_until(pilot, lambda: partial in screen_text(app), timeout=4)
                assert screen_text(app).count("Café") == 1
                assert not app.query(".task_receipt_card")
                if mode == "cancel":
                    await pilot.press("escape", "escape")
                else:
                    release.set()
            assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 1
                                     and not app.agent_running, timeout=6)
            outcome = {"normal": "success", "retry": "success", "cancel": "cancelled"}.get(mode, "blocked")
            assert app._latest_receipt["outcome"] == outcome
            assert app._latest_receipt["run_seq"] == 1
            assert not app.is_streaming
            if mode == "normal":
                assert screen_text(app).count(partial + " finished") == 1
                assert app._bridge.history[-1] == ("assistant", partial + " finished")
            elif mode == "retry":
                assert len(requests) == 2 and requests[0] == requests[1]
                assert screen_text(app).count("Fresh reply") == 1
                return
            else:
                assert "Café" not in screen_text(app)
            assert area.has_focus and not area.text
            follow_up = "/continue" if mode == "malformed" else "next"
            await pilot.press(*follow_up, "enter")
            assert await _wait_until(pilot, lambda: len(app.query(".task_receipt_card")) == 2
                                     and not app.agent_running, timeout=6)
            assert app._latest_receipt["outcome"] == "success"
            assert app._latest_receipt["run_seq"] == 2
            expected = prompt if follow_up == "/continue" else follow_up
            # TG-9: the trailing message is the <turn_state> reminder; the
            # follow-up text lives in the user task message.
            assert len(requests) == 2 and any(
                expected in str(m.get("content", ""))
                for m in requests[1]["messages"]
                if m.get("role") == "user"
            )
            release.set()
            assert await _wait_until(pilot, finished.is_set, timeout=2)
            await pilot.pause()
            assert screen_text(app).count("Fresh reply") == 1
            assert "STALE" not in screen_text(app) and "STALE" not in str(app._bridge.history)
            assert not app.is_streaming and len(app.query(".task_receipt_card")) == 2
            if mode == "malformed":
                await pilot.press(*"/new", "enter", *"/continue", "enter")
                assert await _wait_until(pilot, lambda: "No previous task" in screen_text(app), timeout=3)
                assert len(requests) == 2 and not app._bridge.history
        finally:
            release.set()


async def test_diff_outside_repository(stream_workspace):  # noqa: F811
    directory = stream_workspace.parent / "plain"
    directory.mkdir()
    app = AgentApp(working_dir=directory, trusted=True)
    async with app.run_test(size=(140, 45)) as pilot:
        await pilot.press(*"/diff", "enter")
        assert await _wait_until(pilot, lambda: "Git diff unavailable" in screen_text(app), timeout=4)
        assert not app._bridge.history and app.query_one("#user_input").has_focus
