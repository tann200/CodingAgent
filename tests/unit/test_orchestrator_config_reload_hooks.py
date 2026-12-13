class _DummyEventBus:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload=None):
        self.published.append((topic, payload))

    def subscribe(self, topic, fn):
        pass


def test_orchestrator_registers_config_reload_callback(monkeypatch):
    """Ensure bootstrap_orchestrator registers a config reload callback that
    refreshes AgentBrainManager, toolset cache, tool registry, and provider init.
    """

    # Create a minimal orchestrator-like object
    class Orch:
        pass

    orch = Orch()
    orch.event_bus = _DummyEventBus()
    orch.working_dir = None
    orch.tool_registry = object()
    # Provide minimal attributes expected by bootstrap_orchestrator
    orch._compact_messages = lambda *a, **k: None
    orch._ensure_working_dir = lambda: None
    orch._allow_external = False
    orch._current_task_id = None
    orch._current_task = None

    # Monkeypatch AgentBrainManager.reload
    called = {
        "agent_reload": False,
        "clear_cache": False,
        "registry_built": False,
        "provider_init": False,
    }

    class FakeAgentBrain:
        def reload(self):
            called["agent_reload"] = True

    monkeypatch.setattr(
        "src.core.orchestration.agent_brain.get_agent_brain_manager",
        lambda: FakeAgentBrain(),
    )

    # Monkeypatch toolsets.loader.clear_cache
    def fake_clear():
        called["clear_cache"] = True

    monkeypatch.setattr("src.config.toolsets.loader.clear_cache", fake_clear)

    # Monkeypatch registry_builder.example_registry
    class FakeReg:
        pass

    def fake_example_registry():
        called["registry_built"] = True
        return FakeReg()

    monkeypatch.setattr(
        "src.core.orchestration.registry_builder.example_registry",
        fake_example_registry,
    )

    # Monkeypatch provider manager functions
    class FakePM:
        def set_event_bus(self, bus):
            pass

    monkeypatch.setattr(
        "src.core.inference.llm_manager.get_provider_manager", lambda: FakePM()
    )
    monkeypatch.setattr(
        "src.core.inference.llm_manager._ensure_provider_manager_initialized_sync",
        lambda: called.update({"provider_init": True}),
    )

    # Register handlers directly (we avoid running the full bootstrap to keep
    # the test lightweight and focused on the reload handler registration).
    from src.core.orchestration.orchestrator_bootstrap import (
        register_config_reload_handlers,
    )

    register_config_reload_handlers(orch)

    # Trigger reloader callbacks directly
    from src.core.config_hot_reload import get_config_reloader

    loader = get_config_reloader(initial_load=False)
    # Simulate change set
    loader._invoke_callbacks({"/fake/path"})

    assert called["agent_reload"]
    assert called["clear_cache"]
    assert called["registry_built"]
    assert called["provider_init"]


# ---------------------------------------------------------------------------
# DP-1: config callback ownership / unregistration
# ---------------------------------------------------------------------------

def test_unregister_config_reload_removes_callback(monkeypatch):
    """unregister_config_reload_handlers removes the orch's callback from the
    shared ConfigReloader so config changes no longer reach that orchestrator.
    """
    from src.core.orchestration.orchestrator_config_reload import (
        register_config_reload_handlers,
        unregister_config_reload_handlers,
    )
    from src.core.config_hot_reload import get_config_reloader

    # Reset idempotency tracking for this test
    reg = getattr(register_config_reload_handlers, "_registered", None)
    if reg is not None:
        try:
            reg.clear()
        except Exception:
            pass

    class Orch:
        pass

    orch = Orch()
    orch.event_bus = _DummyEventBus()
    orch.working_dir = None
    orch.tool_registry = object()
    orch._closed = False

    register_config_reload_handlers(orch)

    # The callback should be stored on the orch
    assert hasattr(orch, "_config_reload_callback")

    loader = get_config_reloader(initial_load=False)
    callback_count_before = len(loader._callbacks)

    unregister_config_reload_handlers(orch)

    # After unregistration, the callback attribute should be gone
    assert not hasattr(orch, "_config_reload_callback")

    # The reloader should have one fewer callback
    assert len(loader._callbacks) == callback_count_before - 1


def test_closed_orchestrator_callback_rejects_work(monkeypatch):
    """When orch._closed is True, the config reload callback returns without
    invoking _on_config_reloaded (no provider reload, registry rebuild, or
    publish).
    """
    from src.core.orchestration.orchestrator_config_reload import (
        register_config_reload_handlers,
        unregister_config_reload_handlers,
    )
    from src.core.config_hot_reload import ConfigReloader, get_config_reloader

    # Use a fresh reloader so callbacks from other tests don't interfere.
    reloader = ConfigReloader(initial_load=False)

    def fake_get_config_reloader(initial_load=False):
        return reloader

    monkeypatch.setattr(
        "src.core.config_hot_reload.get_config_reloader",
        fake_get_config_reloader,
        raising=True,
    )

    reg = getattr(register_config_reload_handlers, "_registered", None)
    if reg is not None:
        try:
            reg.clear()
        except Exception:
            pass

    called = {"on_reloaded": False}

    class FakeAgentBrain:
        def reload(self):
            called["on_reloaded"] = True

    monkeypatch.setattr(
        "src.core.orchestration.agent_brain.get_agent_brain_manager",
        lambda: FakeAgentBrain(),
    )
    monkeypatch.setattr("src.config.toolsets.loader.clear_cache", lambda: None)
    monkeypatch.setattr(
        "src.core.orchestration.registry_builder.example_registry",
        lambda: object(),
    )
    monkeypatch.setattr(
        "src.core.inference.llm_manager.get_provider_manager",
        lambda: None,
    )

    class Orch:
        pass

    orch = Orch()
    orch.event_bus = _DummyEventBus()
    orch.working_dir = None
    orch.tool_registry = object()
    orch._closed = True  # closed before any reload

    register_config_reload_handlers(orch)

    # Simulate change set
    reloader._invoke_callbacks({"/fake/path"})

    # Closed orchestrator must not trigger reload work
    assert not called["on_reloaded"]

    # Clean up
    reloader.stop()
    unregister_config_reload_handlers(orch)


def test_multiple_orchestrators_independent(monkeypatch):
    """Registering callbacks for two orchestrator instances keeps them
    independent: unregistering one does not remove the other's callback.
    """
    from src.core.orchestration.orchestrator_config_reload import (
        register_config_reload_handlers,
        unregister_config_reload_handlers,
    )
    from src.core.config_hot_reload import get_config_reloader

    reg = getattr(register_config_reload_handlers, "_registered", None)
    if reg is not None:
        try:
            reg.clear()
        except Exception:
            pass

    class Orch:
        pass

    orch_a = Orch()
    orch_a.event_bus = _DummyEventBus()
    orch_a.working_dir = None
    orch_a.tool_registry = object()
    orch_a._closed = False

    orch_b = Orch()
    orch_b.event_bus = _DummyEventBus()
    orch_b.working_dir = None
    orch_b.tool_registry = object()
    orch_b._closed = False

    register_config_reload_handlers(orch_a)
    register_config_reload_handlers(orch_b)

    loader = get_config_reloader(initial_load=False)
    count_before = len(loader._callbacks)

    unregister_config_reload_handlers(orch_a)

    # Only orch_a's callback removed
    assert len(loader._callbacks) == count_before - 1
    assert not hasattr(orch_a, "_config_reload_callback")
    assert hasattr(orch_b, "_config_reload_callback")

    # Clean up
    unregister_config_reload_handlers(orch_b)


def test_close_during_staging_and_provider_io(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from unittest.mock import Mock

    from src.core.orchestration.orchestrator import Orchestrator
    from src.core.orchestration.orchestrator_config_reload import register_config_reload_handlers

    reloader = Mock()
    monkeypatch.setattr("src.core.config_hot_reload.get_config_reloader", lambda **kw: reloader)
    monkeypatch.setattr("src.core.orchestration.agent_brain.get_agent_brain_manager", Mock())
    monkeypatch.setattr("src.config.toolsets.loader.clear_cache", Mock())
    monkeypatch.setattr("src.core.inference.llm_manager.get_provider_manager", Mock())
    for phase in ("registry", "provider"):
        entered, release = Event(), Event()

        def pause():
            entered.set()
            release.wait(5)
            return Mock()

        build = Mock(side_effect=pause if phase == "registry" else None)
        reload = Mock(side_effect=pause if phase == "provider" else None)
        monkeypatch.setattr("src.core.orchestration.registry_builder.example_registry", build)
        monkeypatch.setattr("src.core.inference.llm_manager.reload_provider_manager_sync", reload)
        a, b = (Orchestrator.__new__(Orchestrator) for _ in range(2))
        for owner in (a, b):
            owner._closed = False
            owner.event_bus = Mock()
            owner.tool_registry = object()
            register_config_reload_handlers(owner)
        initial = a.tool_registry
        callback = a._config_reload_callback
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(callback, {"test"})
            try:
                assert entered.wait(3)
                a.close()
                reloader.remove_callback.assert_called_with(callback)
                build.side_effect = reload.side_effect = None
                b._config_reload_callback({"test"})
                b.event_bus.publish_typed.assert_called_once()
            finally:
                release.set()
                b.close()
            future.result(timeout=3)
        if phase == "registry":
            assert a.tool_registry is initial
            reload.assert_called_once()  # only B
        a.event_bus.publish_typed.assert_not_called()


def test_model_probe_finishing_after_close_drops_events_and_timings(monkeypatch):
    from unittest.mock import Mock

    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator.__new__(Orchestrator)
    orch._closed = False
    orch.event_bus = Mock()
    manager = Mock()
    manager.get_cached_models.side_effect = lambda _: (orch.close(), ["model"])[1]
    timing = Mock()
    monkeypatch.setattr("src.core.inference.llm_manager.get_provider_manager", lambda: manager)
    monkeypatch.setattr("src.core.orchestration.orchestrator_helpers._append_timing_entry", timing)
    orch._background_model_check()
    orch.event_bus.publish_typed.assert_not_called()
    orch.event_bus.publish.assert_not_called()
    timing.assert_not_called()
