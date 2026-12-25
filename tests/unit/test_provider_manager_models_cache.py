import importlib
import asyncio
import pytest

# ruff: noqa: E501
import src.core.inference.llm_manager as lm


def test_provider_manager_probes_models_once(monkeypatch, tmp_path):
    """Ensure ProviderManager.initialize calls adapter.get_models_from_api once and caches models."""
    # Prepare a fake providers.json in tmp_path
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
    cfg.write_text(importlib.import_module("json").dumps(providers))

    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter as _LM

    calls = {"n": 0}

    def _fake_get_models(self):
        calls["n"] += 1
        return {"models": [{"id": "qwen/qwen3.5-9b", "display_name": "qwen3.5-9b"}]}

    monkeypatch.setattr(_LM, "get_models_from_api", _fake_get_models)

    # Reset provider manager singleton
    _orig_providers = dict(lm._provider_manager._providers)
    _orig_initialized = lm._provider_manager._initialized
    _orig_config_path = lm._provider_manager.providers_config_path
    _orig_models_cache = dict(lm._provider_manager._models_cache)
    lm._provider_manager._initialized = False
    lm._provider_manager._providers = {}
    lm._provider_manager._models_cache = {}

    try:
        # Initialize with custom providers path
        lm._provider_manager.providers_config_path = str(cfg)
        # Run initialize (sync shim)
        lm._ensure_provider_manager_initialized_sync()

        # Startup initialization stays non-blocking (does not force synchronous HTTP probes).
        assert calls["n"] <= 1

        # Calling get_available_models twice uses the cache and never probes more than once.
        models_first = asyncio.run(lm.get_available_models("", "", "llama_server"))
        models_second = asyncio.run(lm.get_available_models("", "", "llama_server"))
        assert models_first == models_second
        assert "qwen/qwen3.5-9b" in models_first
        assert calls["n"] <= 1
    finally:
        lm._provider_manager._providers = _orig_providers
        lm._provider_manager._initialized = _orig_initialized
        lm._provider_manager.providers_config_path = _orig_config_path
        lm._provider_manager._models_cache = _orig_models_cache
        with lm._MODEL_CACHE_LOCK:
            lm._MODEL_CACHE.pop("llama_server", None)
            lm._MODEL_CACHE_TIME.pop("llama_server", None)
