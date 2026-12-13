"""tests/unit/test_dp3_bounded_shutdown.py — DP-3 bounded async shutdown.

Covers:
- Orchestrator.close() accepts a bounded timeout parameter.
- Orchestrator.close() uses shutdown(wait=True) on executors (SCAN-10).
- Orchestrator.close() marks _closed = True before slow shutdown steps.
- Orchestrator.close() cancels only its own session gates (DP-2 scoping).
- Bridge.publish() returns early when bridge is closed.
- Bridge.publish_typed() returns early when bridge is closed.
- Bridge.cleanup() uses session-scoped gate cancellation (not global).
- Bridge.cleanup() shuts down thread pool with bounded wait.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# DP-3: Orchestrator.close() bounded shutdown
# ---------------------------------------------------------------------------


def test_close_accepts_timeout_parameter():
    """Orchestrator.close() accepts a timeout keyword argument."""
    from src.core.orchestration.orchestrator import Orchestrator

    sig = inspect.signature(Orchestrator.close)
    assert "timeout" in sig.parameters
    assert sig.parameters["timeout"].default == 5.0


def test_close_uses_shutdown_wait_true():
    """SCAN-10: close() source contains shutdown(wait=True)."""
    from src.core.orchestration.orchestrator import Orchestrator

    src = inspect.getsource(Orchestrator.close)
    assert "shutdown(wait=True)" in src, (
        "SCAN-10: _graph_executor.shutdown must use wait=True"
    )
    assert "shutdown(wait=False)" not in src, (
        "SCAN-10: wait=False must not appear in close()"
    )


@pytest.mark.parametrize("timeout", [0.0, 0.1])
def test_close_marks_closed_before_slow_steps(timeout):
    """close() sets _closed = True before shutting down executors."""
    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator.__new__(Orchestrator)
    orch._closed = False
    orch._current_task_id = None
    orch.cancel_event = threading.Event()
    orch.event_bus = SimpleNamespace()
    orch._event_bus_subscriptions = []
    orch._atexit_shutdown_fn = None
    orch.mcp_manager = None
    orch._deferred_loop = None
    orch._deferred_loop_thread = None
    orch._session_title_thread = None

    # Fake executors that record whether shutdown was called and block.
    graph_shutdown_called = threading.Event()
    tool_shutdown_called = threading.Event()
    release = threading.Event()

    class FakeExecutor:
        def __init__(self, flag):
            self._flag = flag

        def shutdown(self, wait=True):
            assert orch._closed and wait
            self._flag.set()
            release.wait(3)

    orch._graph_executor = FakeExecutor(graph_shutdown_called)
    orch._tool_executor = FakeExecutor(tool_shutdown_called)

    import time as _time

    start = _time.monotonic()
    try:
        orch.close(timeout=timeout)
        elapsed = _time.monotonic() - start
        assert elapsed < timeout + 0.08  # scheduler tolerance, not per worker
        assert graph_shutdown_called.wait(1)
        assert tool_shutdown_called.wait(1)
        assert set(orch._shutdown_incomplete) == {"_graph_executor", "_tool_executor"}
    finally:
        release.set()


def test_shared_deadline_continues_after_failure(monkeypatch):
    from src.core import shutdown
    from src.core.orchestration.orchestrator import Orchestrator

    now = [0.0]
    monkeypatch.setattr(shutdown, "time", SimpleNamespace(monotonic=lambda: now[0]))
    calls = []

    def fail(wait):
        calls.append("graph")
        now[0] += 2
        raise RuntimeError("test")

    def stop(timeout):
        calls.append(timeout)
        now[0] += 4

    orch = Orchestrator.__new__(Orchestrator)
    orch._graph_executor = SimpleNamespace(shutdown=fail)
    orch.mcp_manager = SimpleNamespace(stop_sync=stop)
    orch._deferred_loop_thread = SimpleNamespace(is_alive=lambda: True, join=stop)
    orch.close(timeout=5)
    orch.close(timeout=5)
    assert calls == ["graph", 3, 0]
    assert orch._shutdown_incomplete == ["_graph_executor", "deferred-loop"]


def test_close_cancels_only_own_session_gates():
    """close() cancels only its own session's pending gates, not others."""
    import src.core.orchestration.approval_gate as ag

    ag.reset_approval_gate()

    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator.__new__(Orchestrator)
    orch._closed = False
    orch._current_task_id = "session-a"
    orch.cancel_event = threading.Event()
    orch.event_bus = SimpleNamespace()
    orch._event_bus_subscriptions = []
    orch._atexit_shutdown_fn = None
    orch.mcp_manager = None
    orch._deferred_loop = None
    orch._deferred_loop_thread = None
    orch._session_title_thread = None

    # No executors to keep the test fast
    # (close() will try getattr and skip if missing)

    # Register gates for both sessions
    orch._gate_closed = threading.Event()
    with ag.gate_scope(orch):
        gate_a = ag.register_bash_gate("gate-a")
    orch._current_task_id = "another-task"
    gate_b = ag.register_bash_gate("gate-b", session_id="session-b")

    orch.close(timeout=1.0)

    assert gate_a.is_set()
    assert ag.is_bash_denied("gate-a", session_id="session-a")
    assert not gate_b.is_set()
    assert ag.is_bash_pending("gate-b")

    ag.reset_approval_gate()


# ---------------------------------------------------------------------------
# DP-3: Bridge publish guards (post-close rejection)
# ---------------------------------------------------------------------------


class _DummyBus:
    """Minimal event bus that records publishes."""

    def __init__(self):
        self.published = []

    def publish(self, event, payload=None):
        self.published.append((event, payload))

    def publish_typed(self, event):
        self.published.append(("typed", event))


def test_bridge_publish_rejects_after_closed():
    """Bridge.publish() must return early when _closed is True (DP-3)."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._closed = True
    bridge._bus = _DummyBus()
    bridge._typed_bus = None

    bridge.publish("some.event", {"key": "val"})
    assert bridge._bus.published == [], (
        "publish() must not publish after bridge is closed"
    )


def test_bridge_publish_typed_rejects_after_closed():
    """Bridge.publish_typed() must return early when _closed is True (DP-3)."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._closed = True
    bridge._bus = _DummyBus()
    bridge._typed_bus = None

    class _FakeEvent:
        pass

    bridge.publish_typed(_FakeEvent())
    assert bridge._bus.published == [], (
        "publish_typed() must not publish after bridge is closed"
    )


def test_bridge_publish_allows_before_closed():
    """Bridge.publish() works normally when _closed is False."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._closed = False
    bridge._bus = _DummyBus()
    bridge._typed_bus = None

    bridge.publish("some.event", {"key": "val"})
    assert len(bridge._bus.published) == 1
    assert bridge._bus.published[0] == ("some.event", {"key": "val"})


# ---------------------------------------------------------------------------
# DP-3: Bridge.cleanup() session-scoped cancellation
# ---------------------------------------------------------------------------


def test_cleanup_without_owner_never_guesses_app_session():
    """An app ID alone is not proof of ownership."""
    import src.core.orchestration.approval_gate as ag

    ag.reset_approval_gate()

    from tui.tui_src.ui._bridge_subscriptions import BridgeSubscriptionsMixin

    class FakeApp:
        _session_id = "session-b"

    class FakeBridge(BridgeSubscriptionsMixin):
        def __init__(self):
            self.app = FakeApp()
            self._closed = False
            self._cancel_event = threading.Event()
            self._thread_pool = ThreadPoolExecutor(max_workers=2)
            self._typed_bus = None
            self._typed_subscriptions = []
            self._owns_typed_bus = False
            self._orchestrator = None

    bridge = FakeBridge()

    # Register gates for both sessions
    gate_own = ag.register_bash_gate("gate-own", session_id="session-b")
    gate_other = ag.register_bash_gate("gate-other", session_id="session-a")

    bridge.cleanup()

    assert not gate_own.is_set()
    assert ag.is_bash_pending("gate-own")
    assert not gate_other.is_set()
    assert ag.is_bash_pending("gate-other")

    ag.reset_approval_gate()


def test_gate_scope_rejects_missing_and_closed_owner():
    import src.core.orchestration.approval_gate as ag

    orch = SimpleNamespace(_gate_closed=threading.Event(), _current_task_id=None)
    with ag.gate_scope(orch), pytest.raises(RuntimeError, match="owner"):
        ag.register_bash_gate("missing")
    orch.session_id = "fallback"
    with ag.gate_scope(orch):
        gate = ag.register_tool_gate("fallback-gate")
        ag.close_gate_owner(orch._gate_closed)
        assert gate.is_set() and ag.is_tool_denied("fallback-gate")
        ag.discard_tool_denied("fallback-gate")
        with pytest.raises(RuntimeError, match="closed"):
            ag.register_bash_gate("late")


def test_embedded_run_restores_outer_session_on_failure(monkeypatch):
    from src.core.orchestration.event_bus import get_session_id, reset_session_id, set_session_id
    from src.core.orchestration.orchestrator import Orchestrator

    def fail(orch, *args):
        assert get_session_id() == orch._current_task_id
        assert get_session_id() not in ("outer", "", None)
        raise RuntimeError("interrupted run")

    monkeypatch.setattr("src.core.orchestration.inference_loop.run_agent_once_impl", fail)
    token = set_session_id("outer")
    orch = Orchestrator.__new__(Orchestrator)
    orch._gate_closed = threading.Event()
    try:
        with pytest.raises(RuntimeError, match="interrupted"):
            orch.run_agent_once(None, [], {})
        assert get_session_id() == "outer"
    finally:
        orch.close()
        reset_session_id(token)


def test_submission_racing_close_cannot_reopen_bridge():
    from unittest.mock import Mock
    from tui.tui_src.ui.core_bridge import AgentBridge

    waiting = threading.Event()
    resume = threading.Event()

    class AdmissionLock:
        def __enter__(self):
            if threading.current_thread().name == "submitter":
                waiting.set()
                assert resume.wait(3)

        def __exit__(self, *args):
            pass

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._agent_lock = AdmissionLock()
    bridge._agent_running = False
    bridge._cancel_event = threading.Event()
    bridge._history_lock = threading.Lock()
    bridge.history = []
    bridge._pending_injections = []
    bridge._typed_bus = Mock()
    bridge._typed_subscriptions = []
    bridge._owns_typed_bus = False
    bridge._thread_pool = Mock()
    accepted = []
    worker = threading.Thread(name="submitter", target=lambda: accepted.append(bridge.send_prompt("late")))
    worker.start()
    try:
        assert waiting.wait(2)
        bridge.cleanup()
        bridge.cleanup()
    finally:
        resume.set()
        worker.join(timeout=3)
    assert accepted == [False]
    assert bridge._cancel_event.is_set() and not bridge.history
    bridge._thread_pool.submit.assert_not_called()
    bridge._thread_pool.shutdown.assert_called_once_with(wait=True, cancel_futures=True)
    bridge._typed_bus.shutdown.assert_not_called()
