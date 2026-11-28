"""Acceptance coverage for POST /task with a real in-process Orchestrator.

The model boundary is scripted so the test stays deterministic and offline, but
the HTTP app, task executor, EventBus, and Orchestrator are the production
objects. This closes the gap between pure TestClient mocks and a live provider
run without authorizing external calls.
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.core.inference.adapters.mock_adapter import MockAdapter
from src.core.orchestration.event_bus import EventBus
from src.server.app import app, register_event_bus


_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


def _patch_scripted_model(monkeypatch: pytest.MonkeyPatch, adapter: MockAdapter) -> None:
    async def _call_model(messages, model=None, provider=None, *args, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, _call_model)
        except AttributeError:
            pass

    monkeypatch.setattr(
        "src.core.orchestration.orchestrator._ensure_provider_manager_initialized_sync",
        lambda: None,
    )
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator._background_model_check",
        lambda self: None,
    )
    for target, value in (
        ("src.core.memory.distiller.generate_session_title", lambda _msg: "Acceptance Session"),
        ("src.core.memory.distiller.compact_messages_to_prose", lambda *a, **kw: "Summary"),
    ):
        try:
            monkeypatch.setattr(target, value)
        except AttributeError:
            pass

    try:
        import src.core.orchestration.graph.builder as _builder

        _builder._reset_compiled_graph()
    except Exception:
        pass

    def _fake_run_subprocess(cmd, *args, **kwargs):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "pytest" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="1 passed in 0.01s\n", stderr=""
            )
        if "ruff" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="All checks passed!\n", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", _fake_run_subprocess)


def _make_orchestrator_factory(
    monkeypatch: pytest.MonkeyPatch,
    workdir: Path,
    bus: EventBus,
    responses: list[str],
) -> Any:
    adapter = MockAdapter(responses=responses, strict=False)
    _patch_scripted_model(monkeypatch, adapter)

    from src.core.orchestration.orchestrator import Orchestrator

    def _factory(_working_dir, _model, event_bus=None):
        orch = Orchestrator(
            adapter=adapter,
            working_dir=str(workdir),
            event_bus=event_bus or bus,
            allow_external_working_dir=True,
        )
        orch._session_title = "Acceptance Session"
        return orch

    return _factory


def _wait_for_task(
    client: TestClient,
    task_id: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/task/{task_id}", headers=headers)
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} did not terminate; last status={last}")


def test_server_task_with_real_orchestrator_completes_and_publishes_agent_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "approved"
    workdir.mkdir()
    (workdir / "notes.txt").write_text("hello\n", encoding="utf-8")
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "local-acceptance-token")
    monkeypatch.setenv("CODINGAGENT_ALLOWED_WORKSPACE_ROOTS", str(workdir))

    bus = EventBus()
    ended: list[dict] = []
    bus.subscribe("agent.end", lambda payload: ended.append(dict(payload)))
    register_event_bus(bus)
    monkeypatch.setattr(
        "src.server.app._get_or_create_orchestrator",
        _make_orchestrator_factory(monkeypatch, workdir, bus, ["DONE"]),
    )

    headers = {"Authorization": "Bearer local-acceptance-token"}
    with TestClient(app) as client:
        accepted = client.post(
            "/task",
            json={
                "task": "Reply with the exact text DONE.",
                "session_id": "live-orch-acceptance-1",
                "working_dir": str(workdir),
            },
            headers=headers,
        )
        assert accepted.status_code == 202
        final = _wait_for_task(client, accepted.json()["task_id"], headers=headers)

    assert final["status"] == "completed", final
    assert final["error"] is None
    assert isinstance(final["result"], str)
    assert ended and ended[-1]["status"] == "completed"

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    denied = TestClient(app)
    with denied:
        outside = denied.post(
            "/task",
            json={
                "task": "should be rejected",
                "session_id": "live-orch-acceptance-2",
                "working_dir": str(outside_dir),
            },
            headers=headers,
        )
    assert outside.status_code == 403


def test_server_task_cancelled_before_start_has_cancelled_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "approved"
    workdir.mkdir()
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("CODINGAGENT_ALLOWED_WORKSPACE_ROOTS", str(workdir))

    bus = EventBus()
    register_event_bus(bus)
    blocking = threading.Event()
    factory = _make_orchestrator_factory(monkeypatch, workdir, bus, ["DONE"])

    def _blocking_factory(*args, **kwargs):
        blocking.wait(timeout=5.0)
        return factory(*args, **kwargs)

    monkeypatch.setattr("src.server.app._get_or_create_orchestrator", _blocking_factory)
    try:
        with TestClient(app) as client:
            accepted = client.post(
                "/task",
                json={
                    "task": "Reply with the exact text DONE.",
                    "session_id": "live-orch-cancel-1",
                    "working_dir": str(workdir),
                },
            )
            assert accepted.status_code == 202
            task_id = accepted.json()["task_id"]
            cancelled = client.post(f"/task/{task_id}/cancel")
            assert cancelled.status_code == 200
            final = _wait_for_task(client, task_id)
            blocking.set()
    finally:
        blocking.set()

    assert final["status"] == "cancelled", final
