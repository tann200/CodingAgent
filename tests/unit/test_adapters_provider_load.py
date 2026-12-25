import json

# ruff: noqa: E501
import asyncio

from src.core.inference.llm_manager import ProviderManager


def test_provider_manager_loads_adapter_from_config(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    providers_path = cfg_dir / "providers.json"
    providers = {
        "providers": {
            "llama_server": {
                "options": {
                    "name": "llama_server",
                    "type": "openai_compat",
                    "baseURL": "http://localhost:8080/v1",
                    "defaultModel": "qwen3.5:9b",
                },
                "models": {"qwen3.5:9b": {}},
            }
        }
    }
    providers_path.write_text(json.dumps(providers), encoding="utf-8")

    pm = ProviderManager(providers_config_path=str(providers_path))
    # initialize should register provider
    asyncio.run(pm.initialize())
    keys = pm.list_providers()
    assert "llama_server" in keys
    adapter = pm.get_provider("llama_server")
    assert adapter is not None
    # Adapter should have missing_provider attribute (we set it in adapters)
    assert hasattr(adapter, "missing_provider")
    # because provider config exists, missing_provider should be False
    assert adapter.missing_provider is False
    # Adapter models should be present or default_model should be set
    if hasattr(adapter, "models") and adapter.models:
        assert len(adapter.models) >= 1
    if hasattr(adapter, "default_model"):
        assert adapter.default_model is not None

    # Deterministic check: ProviderManager should cache static models from providers.json
    cached_models = pm.get_cached_models("llama_server")
    assert cached_models, f"Expected cached models for 'llama_server', got {cached_models}"

    # Deterministic check: ProviderManager should attach provider metadata to adapter
    assert getattr(adapter, "provider", None) is not None
    assert adapter.provider.get("name") == "llama_server"


def test_provider_manager_loads_strata_adapter_from_config(tmp_path):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    providers_path = cfg_dir / "providers.json"
    providers = {
        "providers": {
            "strata": {
                "options": {
                    "name": "strata",
                    "type": "openai_compat",
                    "baseURL": "http://localhost:8080/v1",
                },
                "models": {"qwen4-35b-a3b": {}},
            }
        }
    }
    providers_path.write_text(json.dumps(providers), encoding="utf-8")

    pm = ProviderManager(providers_config_path=str(providers_path))
    asyncio.run(pm.initialize())
    keys = pm.list_providers()
    assert "strata" in keys
    adapter = pm.get_provider("strata")
    assert adapter is not None
    assert hasattr(adapter, "missing_provider")
    assert adapter.missing_provider is False

    cached_models_strata = pm.get_cached_models("strata")
    assert cached_models_strata, (
        f"Expected cached models for 'strata', got {cached_models_strata}"
    )

    assert getattr(adapter, "provider", None) is not None
    assert adapter.provider.get("name") == "strata"
