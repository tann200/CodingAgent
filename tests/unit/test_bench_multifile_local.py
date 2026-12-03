"""Unit tests for multi-peer local benchmark harness & stream-json tool_end telemetry."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import scripts.bench_multifile_local as bench
from src.cli.headless_stream import StreamJsonEmitter
from src.core.messaging.event_types import ToolExecuteError, ToolExecuteFinish
from src.core.orchestration.event_bus import EventBus


def test_resolve_harnesses_variants(monkeypatch) -> None:
    assert bench.resolve_harnesses("codingagent") == ["codingagent"]
    assert bench.resolve_harnesses("both") == ["codingagent", "opencode"]
    assert bench.resolve_harnesses("codingagent,aider,goose") == [
        "codingagent",
        "aider",
        "goose",
    ]
    monkeypatch.setattr(
        bench.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in ("aider", "opencode") else None,
    )
    assert bench.resolve_harnesses("all") == ["codingagent", "aider", "opencode"]


def test_check_ollama_context_fairness_warns_below_threshold(monkeypatch) -> None:
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)
    # Single-harness codingagent run does not emit peer fairness warning
    assert (
        bench.check_ollama_context_fairness(
            harnesses=["codingagent"], provider="ollama", model="qwen3.5:9b"
        )
        is None
    )
    # Non-ollama provider does not warn
    assert (
        bench.check_ollama_context_fairness(
            harnesses=["codingagent", "aider"], provider="nvidia", model="qwen3"
        )
        is None
    )

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return json.dumps(
                {"models": [{"name": "qwen3.5:9b", "context_length": 4096}]}
            ).encode("utf-8")

    with patch("urllib.request.urlopen", return_value=_FakeResp()):
        warn = bench.check_ollama_context_fairness(
            harnesses=["codingagent", "opencode"], provider="ollama", model="qwen3.5:9b"
        )
    assert warn is not None
    assert "4096" in warn
    assert "OLLAMA_CONTEXT_LENGTH=32768" in warn

    # Equalized via env suppresses warning
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "32768")
    assert (
        bench.check_ollama_context_fairness(
            harnesses=["codingagent", "opencode"], provider="ollama", model="qwen3.5:9b"
        )
        is None
    )


def test_grade_workspace_handles_pytest_timeout(tmp_path: Path, monkeypatch) -> None:
    ws = bench._setup_workspace(bench.TASKS[0], tmp_path)
    (ws / "billing" / "pricing.py").write_text("# edited\n", encoding="utf-8")
    monkeypatch.setattr(
        bench.subprocess,
        "run",
        lambda cmd, **kw: (
            (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, 60))
            if "pytest" in cmd
            else subprocess.CompletedProcess(cmd, 0, stdout=" M billing/pricing.py\n", stderr="")
        ),
    )
    grade = bench._grade_workspace(bench.TASKS[0], ws)
    assert grade["passed"] is False
    assert grade["returncode"] == 124
    assert "GRADE_TIMEOUT" in grade["pytest_tail"]


def test_stream_json_emitter_extracts_title_from_tool_execute_finish_and_error() -> None:
    buf = io.StringIO()
    emitter = StreamJsonEmitter(stream=buf)
    bus = EventBus()
    emitter.attach(bus)

    bus.publish_typed(
        ToolExecuteFinish(
            session_update="tool_call_update",
            tool_call_id="tc_1",
            title="edit_file_atomic",
            status="completed",
            content=[],
            raw_output={"ok": True, "status": "ok"},
            workdir="/tmp",
        )
    )
    bus.publish_typed(
        ToolExecuteFinish(
            session_update="tool_call_update",
            tool_call_id="tc_2",
            title="read_file",
            status="completed",
            content=[],
            raw_output={"status": "error", "error": "blocked"},
            workdir="/tmp",
        )
    )
    bus.publish_typed(
        ToolExecuteError(
            session_update="tool_call_update",
            tool_call_id="tc_3",
            title="bash",
            status="failed",
            content=[],
            error="denied",
            workdir="/tmp",
        )
    )
    emitter.detach()

    events = [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]
    assert len(events) == 3
    assert events[0]["type"] == "tool_end" and events[0]["tool"] == "edit_file_atomic" and events[0]["ok"] is True
    assert events[1]["type"] == "tool_end" and events[1]["tool"] == "read_file" and events[1]["ok"] is False
    assert events[2]["type"] == "tool_end" and events[2]["tool"] == "bash" and events[2]["ok"] is False
