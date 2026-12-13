"""tests/unit/test_dp4_init_failure.py — DP-4 distinguish mock/dev from production init failure.

Covers:
- _make_orchestrator returns (None, "mock") on ImportError (src.core unavailable).
- _make_orchestrator returns (None, error) when Orchestrator construction fails.
- Bridge.send_prompt() rejects submission when _init_failed is True.
- Bridge.send_prompt() works normally when _init_failed is False.
- Bridge._publish_init_failure() posts SessionHealthEvent and NotificationEvent.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# DP-4: _make_orchestrator distinguishes mock mode from production failure
# ---------------------------------------------------------------------------


def test_make_orchestrator_import_error_returns_mock(monkeypatch):
    """When src.core is unavailable (ImportError), returns (None, "mock")."""
    from tui.tui_src.ui.core_bridge import _make_orchestrator

    # Force ImportError by blocking the import
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "src.core.orchestration.orchestrator":
            raise ImportError("No module named 'src.core'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    orch, error = _make_orchestrator(None, None)
    assert orch is None
    assert error == "mock"


def test_make_orchestrator_construction_error(monkeypatch):
    """When Orchestrator construction fails, returns (None, error_string)."""
    from tui.tui_src.ui.core_bridge import _make_orchestrator

    # Allow the import but make the constructor fail
    import src.core.orchestration.orchestrator as orch_mod

    real_orchestrator = orch_mod.Orchestrator

    class FailingOrchestrator:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("provider config invalid")

    monkeypatch.setattr(orch_mod, "Orchestrator", FailingOrchestrator)

    try:
        orch, error = _make_orchestrator(None, None)
        assert orch is None
        assert error is not None
        assert error != "mock"
        assert "provider config invalid" in error
    finally:
        monkeypatch.setattr(orch_mod, "Orchestrator", real_orchestrator)


def test_make_orchestrator_success(monkeypatch):
    """When Orchestrator construction succeeds, returns (orch, None)."""
    from tui.tui_src.ui.core_bridge import _make_orchestrator

    import src.core.orchestration.orchestrator as orch_mod

    real_orchestrator = orch_mod.Orchestrator

    class FakeOrchestrator:
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(orch_mod, "Orchestrator", FakeOrchestrator)

    try:
        orch, error = _make_orchestrator(None, None)
        assert orch is not None
        assert error is None
    finally:
        monkeypatch.setattr(orch_mod, "Orchestrator", real_orchestrator)


# ---------------------------------------------------------------------------
# DP-4: Bridge.send_prompt() rejects when init failed
# ---------------------------------------------------------------------------


def test_send_prompt_rejected_when_init_failed():
    """send_prompt() returns False when _init_failed is True."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._init_failed = True
    bridge._init_error = "provider config invalid"

    result = bridge.send_prompt("hello")
    assert result is False


def test_send_prompt_allowed_when_not_init_failed():
    """send_prompt() proceeds normally when _init_failed is False."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._init_failed = False
    bridge._init_error = None
    bridge._agent_running = False
    bridge._agent_lock = __import__("threading").Lock()
    bridge._cancel_event = __import__("threading").Event()
    bridge._history_lock = __import__("threading").Lock()
    bridge.history = []
    bridge._pending_injections = []
    bridge._run_seq = 0
    bridge._thread_pool = None
    bridge._orchestrator = None
    bridge.app = SimpleNamespace(_session_id="test-session")
    bridge._schedule_callback = lambda fn, *a: None

    # Should not reject - returns True (agent starts running)
    result = bridge.send_prompt("hello")
    assert result is True


# ---------------------------------------------------------------------------
# DP-4: Bridge._publish_init_failure() posts visible events
# ---------------------------------------------------------------------------


def test_publish_init_failure_posts_events():
    """_publish_init_failure() posts SessionHealthEvent and NotificationEvent."""
    from tui.tui_src.ui.core_bridge import AgentBridge

    bridge = AgentBridge.__new__(AgentBridge)
    bridge._closed = False
    bridge._bus = SimpleNamespace()
    bridge._bus.published = []

    def capture_publish(event, payload=None):
        bridge._bus.published.append((event, payload))

    bridge._bus.publish_typed = capture_publish
    bridge._post = lambda msg: bridge._bus.published.append(("typed", msg))

    bridge._publish_init_failure("test error")

    # Should have posted at least 2 events (SessionHealthEvent + NotificationEvent)
    assert len(bridge._bus.published) >= 2
    # Check that error-level events were posted
    posted_types = [type(e).__name__ for _, e in bridge._bus.published]
    assert "SessionHealthEvent" in posted_types
    assert "NotificationEvent" in posted_types
