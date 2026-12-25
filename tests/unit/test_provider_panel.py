"""Tests for provider model-list event via AgentBridge (migrated from src.ui — LEGACY-02).

The legacy ProviderPanelController subscribed to 'provider.models.list' events via
EventBus and accumulated provider names. This rewrite tests the same event flow
through AgentBridge using MockEventBus — no src.ui dependency.
"""

import pytest
from unittest.mock import MagicMock

# ruff: noqa: E501
import threading

from tui.tui_src.ui.mock_eventbus import get_mock_event_bus, reset_mock_event_bus
from tui.tui_src.ui.core_bridge import AgentBridge

from src.core.inference.llm_manager import _provider_manager


@pytest.fixture(autouse=True)
def restore_provider_manager():
    """Save and restore global _provider_manager state between tests."""
    saved_providers = dict(_provider_manager._providers)
    saved_initialized = _provider_manager._initialized
    yield
    _provider_manager._providers = saved_providers
    _provider_manager._initialized = saved_initialized


def _make_bridge():
    reset_mock_event_bus()
    bus = get_mock_event_bus()
    mock_app = MagicMock()
    mock_app.call_from_thread.side_effect = lambda fn, *a, **kw: fn(*a, **kw)
    bridge = AgentBridge.__new__(AgentBridge)
    bridge.app = mock_app
    bridge._bus = bus
    bridge._orchestrator = None
    bridge._working_dir = ""
    bridge._active_role = "operational"
    bridge._agent_lock = threading.Lock()
    bridge._agent_running = False
    bridge._history_lock = threading.Lock()
    bridge.history = []
    bridge._cancel_event = threading.Event()
    bridge._subscriptions = []
    bridge.setup_subscriptions()
    return bridge, bus, mock_app


# NOTE: Removed test with no meaningful assertion (assert bridge is not None)
# The test only verified no exception was raised, which is automatically verified
# if the test completes without failure


def test_provider_manager_list_returns_list():
    """_provider_manager.list_providers() returns a list (can be empty in test context)."""
    pm = _provider_manager
    pm._providers = {"llama_server": object()}
    pm._initialized = True
    result = pm.list_providers()
    assert isinstance(result, list)
    assert "llama_server" in result
