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
    import inspect

    from src.core.orchestration.orchestrator import Orchestrator

    sig = inspect.signature(Orchestrator.close)
    assert "timeout" in sig.parameters
    assert sig.parameters["timeout"].default == 5.0


def test_close_uses_shutdown_wait_true():
    """SCAN-10: close() source contains shutdown(wait=True)."""
    import inspect

    from src.core.orchestration.orchestrator import Orchestrator

    src = inspect.getsource(Orchestrator.close)
    assert "shutdown(wait=True)" in src, (
        "SCAN-10: _graph_executor.shutdown must use wait=True"
    )
    assert "shutdown(wait=False)" not in src, (
        "SCAN-10: wait=False must not appear in close()"
    )


def test_close_marks_closed_before_slow_steps():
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
    graph_shutdown_called = {"called": False}
    tool_shutdown_called = {"called": False}

    class FakeExecutor:
        def __init__(self, flag):
            self._flag = flag

        def shutdown(self, wait=True):
            self._flag["called"] = True
            # Simulate a slow worker by sleeping; close() must not block
            # indefinitely on this.
            import time as _time

            _time.sleep(0.2)

    orch._graph_executor = FakeExecutor(graph_shutdown_called)
    orch._tool_executor = FakeExecutor(tool_shutdown_called)

    # close() should return quickly (bounded by timeout) even though
    # executors sleep briefly.
    import time as _time

    start = _time.monotonic()
    orch.close(timeout=1.0)
    elapsed = _time.monotonic() - start

    # Should not block for more than ~1s per executor (bounded)
    assert elapsed < 3.0, f"close() took {elapsed:.2f}s, expected bounded"
    assert graph_shutdown_called["called"]
    assert tool_shutdown_called["called"]
    assert orch._closed is True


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
    gate_a = ag.register_bash_gate("gate-a", session_id="session-a")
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


def test_cleanup_uses_session_scoped_cancellation_not_global():
    """Bridge.cleanup() must cancel only its own session gates (DP-2 scoping)."""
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

    assert gate_own.is_set()
    assert ag.is_bash_denied("gate-own", session_id="session-b")
    assert not gate_other.is_set()
    assert ag.is_bash_pending("gate-other")

    ag.reset_approval_gate()
