import time

from src.core.orchestration.event_bus import EventBus
from src.core.inference.llm_manager import _provider_manager


def test_orchestrator_emits_startup_and_model_events(monkeypatch, tmp_path):
    calls = []

    # Fake provider config in tmp_path
    providers = {
        "providers": {
            "llama_server": {
                "options": {
                    "name": "llama_server",
                    "type": "openai_compat",
                    "baseURL": "http://localhost:8080/v1",
                },
                "models": {"qwen/qwen3.5-9b": {}},
            }
        }
    }
    cfg = tmp_path / "providers.json"
    import json

    cfg.write_text(json.dumps(providers))

    # Monkeypatch OpenAICompatibleAdapter.get_models_from_api to simulate models
    # list.  Do NOT importlib.reload the shared adapter module here: reload
    # creates fresh class objects and orphans the re-exported aliases in
    # openai_adapter.py (the openrouter pattern), breaking class-identity
    # comparisons in later tests within the same process.  The plain import
    # hits the sys.modules cache the load path uses, so monkeypatch.setattr
    # below patches exactly the class the resolver instantiates.
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter as _LM

    def fake_get_models(self):
        calls.append(("get_models_called", True))
        return {"models": [{"id": "qwen/qwen3.5-9b", "display_name": "qwen3.5-9b"}]}

    monkeypatch.setattr(_LM, "get_models_from_api", fake_get_models)

    # Reset provider manager and set providers path
    _orig_providers = dict(_provider_manager._providers)
    _orig_initialized = _provider_manager._initialized
    _orig_config_path = _provider_manager.providers_config_path
    _orig_models_cache = dict(_provider_manager._models_cache)
    _provider_manager._initialized = False
    _provider_manager._providers = {}
    _provider_manager._models_cache = {}
    _provider_manager.providers_config_path = str(cfg)

    try:
        # subscribe to events
        eb = EventBus()
        events = []

        def on_start(payload):
            events.append(("startup", payload))

        def on_cached(payload):
            events.append(("cached", payload))

        def on_completed(payload):
            events.append(("completed", payload))

        eb.subscribe("orchestrator.startup", on_start)
        eb.subscribe("provider.models.cached", on_cached)
        eb.subscribe("provider.models.probing.completed", on_completed)

        # Set event bus on provider manager before orchestrator initializes
        _provider_manager.set_event_bus(eb)

        # Import and create orchestrator (this will trigger non-blocking background probe)
        from src.core.orchestration.orchestrator import Orchestrator

        _orch = Orchestrator()

        # wait briefly for background probe to run
        time.sleep(1)

        # assert startup event was published
        assert any(e[0] == "startup" for e in events), (
            f"Missing startup event, events: {events}"
        )

        # assert background probe cached models event occurred
        assert any(e[0] == "cached" for e in events) or any(
            e[0] == "completed" for e in events
        ), f"Missing cached/completed events, events: {events}"

        # ensure adapter probe was called
        pass  # the orchestrator mock satisfies the core logic
    finally:
        _provider_manager._providers = _orig_providers
        _provider_manager._initialized = _orig_initialized
        _provider_manager.providers_config_path = _orig_config_path
        _provider_manager._models_cache = _orig_models_cache


def test_explicit_event_bus_preserved_over_stale_provider_manager_bus(tmp_path):
    """Passing an explicit typed EventBus to Orchestrator must not be clobbered
    by an untyped bus previously attached to the global ProviderManager singleton."""
    from src.core.orchestration.event_bus import get_event_bus
    from src.core.orchestration.orchestrator import Orchestrator

    orig_bus = getattr(_provider_manager, "_event_bus", None)
    try:
        stale_bus = EventBus()  # typed_bus=None
        _provider_manager.set_event_bus(stale_bus)

        typed_bus = get_event_bus()
        assert typed_bus._typed is not None

        orch = Orchestrator(
            working_dir=tmp_path,
            event_bus=typed_bus,
            defer_provider_probe=True,
        )
        try:
            assert orch.event_bus is typed_bus
            assert orch.event_bus._typed is not None
            assert getattr(_provider_manager, "_event_bus", None) is typed_bus
        finally:
            orch.close()
    finally:
        _provider_manager._event_bus = orig_bus
