import json
from src.core.inference.adapters.lm_studio_adapter import LmStudioAdapter
from src.core.inference.adapters.ollama_adapter import OllamaAdapter


def test_lm_studio_adapter_fallback(tmp_path):
    # write a temporary providers.json and pass its path explicitly to the adapter
    mock_providers = {
        "providers": {
            "lm_studio": {
                "options": {
                    "type": "lm_studio",
                    "name": "lm_studio",
                    "baseURL": "http://mock-lm-studio:1234",
                    "apiKey": "mock-key",
                },
                "models": {"mock/model": {}},
            }
        }
    }
    providers_path = tmp_path / "providers.json"
    providers_path.write_text(json.dumps(mock_providers), encoding="utf-8")

    adapter = LmStudioAdapter(providers_config_path=str(providers_path))
    assert adapter.base_url == "http://mock-lm-studio:1234"
    assert adapter.api_key == "mock-key"
    assert adapter.default_model == "mock/model"


def test_ollama_adapter_fallback(tmp_path):
    # write a temporary providers.json and pass its path to the OllamaAdapter
    mock_providers = {
        "providers": {
            "ollama": {
                "options": {
                    "type": "ollama",
                    "name": "ollama",
                    "baseURL": "http://mock-ollama:11434",
                },
                "models": {"mock-ollama-model": {}},
            }
        }
    }
    providers_path = tmp_path / "providers.json"
    providers_path.write_text(json.dumps(mock_providers), encoding="utf-8")

    adapter = OllamaAdapter(config_path=str(providers_path))
    # base_url may be normalized by the adapter; check startswith to be tolerant
    assert adapter.base_url.startswith("http://mock-ollama") # type: ignore[union-attr]
    assert adapter.models == ["mock-ollama-model"]
