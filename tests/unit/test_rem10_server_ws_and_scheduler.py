"""REM-10 regression tests: HTTP/WS server hardening (SEC-13), session_id
validation, per-session locking, model override precedence, single auth
counting, WS events= cap & strict Origin allowlist, and non-blocking
cancellable persistent scheduler.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# 1. SEC-13: /metrics auth & direct uvicorn --host exposure guard
# ---------------------------------------------------------------------------


def test_metrics_requires_admin_auth_when_admin_token_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.server.app import app

    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "admin-sec13")
    monkeypatch.delenv("CODINGAGENT_METRICS_AUTH", raising=False)
    monkeypatch.delenv("CODING_AGENT_METRICS_AUTH", raising=False)
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")

    with TestClient(app) as client:
        r_unauth = client.get("/metrics")
        assert r_unauth.status_code == 401
        assert 'session_id="' not in r_unauth.text
        assert "codingagent_" not in r_unauth.text

        r_ok = client.get("/metrics", headers={"Authorization": "Bearer admin-sec13"})
        assert r_ok.status_code == 200
        assert "codingagent_admin_auth_total" in r_ok.text


def test_metrics_allows_admin_bearer_when_basic_auth_is_also_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.server.app import app

    monkeypatch.setenv("CODINGAGENT_METRICS_AUTH", "user:pass")
    monkeypatch.delenv("CODING_AGENT_METRICS_AUTH", raising=False)
    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "admin-sec13")
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")

    with TestClient(app) as client:
        r_unauth = client.get("/metrics")
        assert r_unauth.status_code == 401

        r_ok = client.get("/metrics", headers={"Authorization": "Bearer admin-sec13"})
        assert r_ok.status_code == 200
        assert "codingagent_admin_auth_total" in r_ok.text


def test_resolve_effective_bind_host_detects_direct_uvicorn_flags_and_env() -> None:
    from src.server.server_config import resolve_effective_bind_host, validate_server_exposure

    assert (
        resolve_effective_bind_host(
            argv=["uvicorn", "src.server.app:app", "--host", "0.0.0.0", "--port", "8000"],
            environ={},
        )
        == "0.0.0.0"
    )
    assert (
        resolve_effective_bind_host(
            argv=["/venv/bin/uvicorn", "src.server.app:app", "--host=0.0.0.0"],
            environ={},
        )
        == "0.0.0.0"
    )
    assert (
        resolve_effective_bind_host(
            argv=["python", "-m", "uvicorn", "src.server.app:app"],
            environ={"UVICORN_HOST": "::"},
        )
        == "::"
    )
    with pytest.raises(RuntimeError, match="non-loopback"):
        validate_server_exposure("0.0.0.0", None)


def test_lifespan_preserves_preregistered_event_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    import src.server.app as server_app
    from src.core.orchestration.event_bus import EventBus

    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)

    custom_bus = EventBus()
    server_app.register_event_bus(custom_bus)
    with TestClient(server_app.app):
        assert server_app.event_bus is custom_bus


# ---------------------------------------------------------------------------
# 2. Single admin auth counting (no double counting from Depends + body call)
# ---------------------------------------------------------------------------


def test_admin_auth_counted_exactly_once_per_request(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.server import metrics as server_metrics
    from src.server.app import app

    monkeypatch.setenv("CODINGAGENT_ADMIN_TOKEN", "once-token")
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")

    with TestClient(app) as client:
        with server_metrics._METRICS_LOCK:
            before_attempts = server_metrics._ADMIN_AUTH_COUNTERS["attempts"]
            before_successes = server_metrics._ADMIN_AUTH_COUNTERS["successes"]
            before_failures = server_metrics._ADMIN_AUTH_COUNTERS["failures"]

        r_ok = client.post(
            "/session",
            json={"session_id": "auth-once-1"},
            headers={"Authorization": "Bearer once-token"},
        )
        assert r_ok.status_code == 200

        r_bad = client.post(
            "/session",
            json={"session_id": "auth-once-2"},
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert r_bad.status_code == 401

        with server_metrics._METRICS_LOCK:
            assert server_metrics._ADMIN_AUTH_COUNTERS["attempts"] == before_attempts + 2
            assert server_metrics._ADMIN_AUTH_COUNTERS["successes"] == before_successes + 1
            assert server_metrics._ADMIN_AUTH_COUNTERS["failures"] == before_failures + 1


# ---------------------------------------------------------------------------
# 3. session_id validation across HTTP & WS + WS events= cap & strict Origin
# ---------------------------------------------------------------------------


def test_session_id_validation_rejects_traversal_and_bad_chars(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from src.server import task_endpoints
    from src.server.app import app

    monkeypatch.delenv("CODINGAGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CODING_AGENT_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("CODINGAGENT_SERVER_HOST", "127.0.0.1")
    task_endpoints.set_allowed_workspace_roots([tmp_path])
    try:
        with TestClient(app) as client:
            r_sess = client.post("/session", json={"session_id": "../evil"})
            assert r_sess.status_code == 422

            r_task = client.post(
                "/task",
                json={"task": "hello", "session_id": "bad session/id", "working_dir": str(tmp_path)},
            )
            assert r_task.status_code == 422

            r_sse = client.get("/session/bad$id/events")
            assert r_sse.status_code == 400

            with pytest.raises(Exception):
                with client.websocket_connect("/ws/session/bad$id"):
                    pass
    finally:
        task_endpoints.set_allowed_workspace_roots(None)


def test_ws_events_cap_and_strict_origin_allowlist() -> None:
    from src.server.event_subscriptions import resolve_initial_websocket_events
    from src.server.server_config import validate_websocket_origin

    many = ",".join(f"ev.{i}" for i in range(100)) + "," + ("x" * 80)
    resolved = resolve_initial_websocket_events(many)
    assert len(resolved) == 32
    assert all(len(e) <= 64 for e in resolved)

    # Strict allowlist: when explicitly configured, only listed origins pass
    assert (
        validate_websocket_origin(
            {"Origin": "https://app.example.com"},
            allowed_origins_env="https://app.example.com",
        )
        is True
    )
    assert (
        validate_websocket_origin(
            {"Origin": "http://localhost:3000"},
            allowed_origins_env="https://app.example.com",
        )
        is False
    )
    assert (
        validate_websocket_origin(
            {"Origin": "https://app.example.com/path"},
            allowed_origins_env="https://app.example.com",
        )
        is False
    )


# ---------------------------------------------------------------------------
# 4. Per-session task lock & POST /task model override precedence
# ---------------------------------------------------------------------------


def test_task_per_session_lock_serializes_concurrent_runs_and_applies_model_override(
    tmp_path: Path,
) -> None:
    from src.core.orchestration.event_bus import EventBus
    from src.server import task_endpoints

    bus = EventBus()
    routed_models: List[str] = []
    bus.subscribe("model.routing", lambda p: routed_models.append(str(p.get("selected") or "")))

    active_count = 0
    max_concurrent = 0
    count_lock = threading.Lock()
    observed_adapter_models: List[str] = []

    class _FakeOrch:
        def __init__(self, event_bus: Any) -> None:
            self.event_bus = event_bus
            self.adapter = SimpleNamespace(default_model="default-small")
            self.model = "default-small"

        def get_tools_for_role(self, _r: str) -> dict[str, Any]:
            return {}

        def run_agent_once(self, **_kw: Any) -> dict[str, Any]:
            nonlocal active_count, max_concurrent
            with count_lock:
                active_count += 1
                max_concurrent = max(max_concurrent, active_count)
            observed_adapter_models.append(self.adapter.default_model)
            time.sleep(0.08)
            with count_lock:
                active_count -= 1
            return {"ok": True, "assistant_message": "ok"}

        def close(self) -> None:
            pass

    task_endpoints.register_task_endpoints(event_bus=bus)
    with patch(
        "src.server.app._get_or_create_orchestrator",
        side_effect=lambda _wd, _m, event_bus=None: _FakeOrch(event_bus),
    ):
        evs = [threading.Event(), threading.Event()]
        tids = ["t-ser-1", "t-ser-2"]
        with task_endpoints._TASK_REGISTRY_LOCK:
            for tid, ev in zip(tids, evs):
                task_endpoints._TASK_REGISTRY[tid] = {
                    "task_id": tid,
                    "session_id": "shared-sess-1",
                    "status": task_endpoints.TaskStatus.ACCEPTED,
                    "cancel_event": ev,
                }
        threads = [
            threading.Thread(
                target=task_endpoints._run_task_thread,
                args=(tid, "shared-sess-1", "do work", str(tmp_path), "custom-model-x", ev),
            )
            for tid, ev in zip(tids, evs)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

    assert max_concurrent == 1
    assert observed_adapter_models == ["custom-model-x", "custom-model-x"]
    assert "custom-model-x" in routed_models
    # Session lock entry cleaned up once idle
    assert "shared-sess-1" not in task_endpoints._SESSION_LOCKS


# ---------------------------------------------------------------------------
# 5. Non-blocking cancellable persistent scheduler
# ---------------------------------------------------------------------------


def test_scheduler_non_blocking_dispatch_and_fast_stop() -> None:
    from src.core.orchestration.event_bus import EventBus
    from src.core.scheduler import worker as sched

    sched.stop_scheduler()
    sched.clear_jobs()
    bus = EventBus()

    release_slow = threading.Event()
    fast_runs = 0
    fast_done = threading.Event()

    def _slow_job() -> None:
        release_slow.wait(timeout=5.0)

    def _fast_job() -> None:
        nonlocal fast_runs
        fast_runs += 1
        fast_done.set()

    try:
        sched.register_job("slow_job", _slow_job, interval_seconds=1)
        sched.register_job("fast_job", _fast_job, interval_seconds=1)
        sched.start_scheduler(bus, heartbeat_interval=1)

        # Fast job must execute promptly even while slow_job is still sleeping
        assert fast_done.wait(timeout=2.5), "fast_job was blocked by slow_job"
        assert fast_runs >= 1

        # stop_scheduler() must return promptly without waiting 5s for slow_job
        t0 = time.monotonic()
        sched.stop_scheduler()
        elapsed = time.monotonic() - t0
        assert elapsed < 1.5
    finally:
        release_slow.set()
        sched.stop_scheduler()
        sched.clear_jobs()


def test_orchestrator_scheduler_wires_persistence_and_factory_and_respects_private(
    tmp_path: Path,
) -> None:
    from src.core.orchestration.event_bus import EventBus
    from src.core.orchestration.orchestrator_scheduler import _init_scheduler
    from src.core.scheduler import worker as sched

    sched.stop_scheduler()
    sched.clear_jobs()
    sched.set_state_path(None)
    try:
        # Non-private workspace persists scheduler_state.json and registers factory
        ws_pub = tmp_path / "pub_ws"
        ws_pub.mkdir()
        orch_pub = SimpleNamespace(
            event_bus=EventBus(),
            working_dir=ws_pub,
            private=False,
            lifecycle_manager=SimpleNamespace(on_shutdown=lambda *_a: None),
        )
        _init_scheduler(orch_pub)
        assert "periodic_distill_request" in sched.list_job_factories()
        assert (ws_pub / ".codingAgent" / "scheduler_state.json").exists()
        sched.stop_scheduler()
        assert sched.update_job_interval("periodic_distill_request", 719)
        assert sched.disable_job("periodic_distill_request")
        _init_scheduler(orch_pub)
        assert "periodic_distill_request" not in sched.list_jobs()
        assert sched.enable_job("periodic_distill_request")
        assert sched.list_jobs()["periodic_distill_request"]["interval"] == 719
        sched.stop_scheduler()
        sched.clear_jobs()

        # Private workspace must NOT create scheduler_state.json
        ws_priv = tmp_path / "priv_ws"
        ws_priv.mkdir()
        orch_priv = SimpleNamespace(
            event_bus=EventBus(),
            working_dir=ws_priv,
            private=True,
            lifecycle_manager=SimpleNamespace(on_shutdown=lambda *_a: None),
        )
        _init_scheduler(orch_priv)
        assert not (ws_priv / ".codingAgent" / "scheduler_state.json").exists()
    finally:
        sched.stop_scheduler()
        sched.clear_jobs()
        sched.set_state_path(None)


def test_new_periodic_job_waits_for_its_first_interval():
    from src.core.orchestration.event_bus import EventBus
    from src.core.scheduler import worker as sched

    bus = EventBus()
    tick, ran = threading.Event(), threading.Event()
    bus.subscribe("scheduler.heartbeat", lambda _: tick.set())
    sched.stop_scheduler()
    sched.set_state_path(None)
    sched.clear_jobs()
    try:
        sched.register_job_factory("periodic", ran.set, 600, restore=True)
        sched.start_scheduler(bus, heartbeat_interval=1)
        assert tick.wait(4)
        assert not ran.is_set()
        assert sched.update_job_interval("periodic", 1)
        assert ran.wait(4)
    finally:
        sched.stop_scheduler()
        sched.clear_jobs()
