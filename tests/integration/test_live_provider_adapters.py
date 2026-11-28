"""Live provider adapter smoke tests.

These tests deliberately make real provider calls and are excluded from the
offline gate by the ``real_llm`` marker. Run them explicitly with, for example::

    .venv/bin/python -m pytest tests/integration/test_live_provider_adapters.py \
      -m ollama -p no:logging -o addopts='' -q

No credentials are printed and no files outside ``tmp_path`` are written.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.real_llm, pytest.mark.slow]


def _write_providers_config(path: Path, base_url: str) -> Path:
    path.write_text(
        json.dumps(
            [
                {
                    "name": "ollama",
                    "type": "ollama",
                    "base_url": base_url,
                    "models": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    return path


def _response_content(result: Mapping[str, Any]) -> str:
    choices = result.get("choices") or []
    if not choices or not isinstance(choices[0], Mapping):
        return ""
    message = choices[0].get("message") or {}
    if not isinstance(message, Mapping):
        return ""
    for key in ("content", "reasoning_content"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _assert_live_result(result: Mapping[str, Any]) -> None:
    assert result.get("ok") is True, result.get("error") or result.get("raw")
    assert _response_content(result), "live response did not contain assistant text"
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = result.get(key)
        assert isinstance(value, int) and value >= 0, f"{key} was not a token count: {value!r}"


@pytest.mark.ollama
def test_live_ollama_generate_low_tokens(tmp_path: Path) -> None:
    """A real Ollama chat call with a deliberately small token budget."""
    from src.core.inference.adapters.ollama_adapter import OllamaAdapter

    # Prefer the explicit BASE_URL override: the integration conftest derives
    # OLLAMA_URL from bundled config and may point at a hostname that resolves
    # differently under pytest than the local daemon's loopback address.
    base_url = (
        os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_URL")
        or "http://127.0.0.1:11434"
    )
    config_path = _write_providers_config(tmp_path / "providers.json", base_url)
    adapter = OllamaAdapter(config_path=str(config_path), base_url=base_url)

    if not adapter.validate_connection():
        pytest.skip(f"Ollama endpoint is not reachable at {base_url}")

    models = adapter.get_models_from_api().get("models") or []
    available = []
    for model in models:
        if isinstance(model, Mapping):
            name = model.get("id") or model.get("name") or model.get("key")
        else:
            name = model
        if name and str(name).strip():
            available.append(str(name).strip())
    if not available:
        pytest.skip(f"Ollama endpoint at {base_url} exposed no models")

    preferred = os.getenv("CODINGAGENT_OLLAMA_MODEL")
    if not preferred:
        preferred = "qwen3.5:9b" if "qwen3.5:9b" in available else available[0]
    model = preferred
    # Re-create with the selected model so the adapter's internal model list
    # matches the explicit model passed to generate().
    adapter = OllamaAdapter(
        config_path=str(config_path), base_url=base_url, models=[model]
    )
    result = adapter.generate(
        [{"role": "user", "content": "Reply with exactly: OK"}],
        model=model,
        stream=False,
        num_predict=16,
        temperature=0,
        think=False,
    )
    _assert_live_result(result)


@pytest.mark.lmstudio
def test_live_lm_studio_gemma_generate_low_tokens() -> None:
    """A real LM Studio chat call against the loaded Gemma 4 E4B model."""
    from src.core.inference.adapters.lm_studio_adapter import LmStudioAdapter

    base_url = (
        os.getenv("LM_STUDIO_BASE_URL")
        or os.getenv("LMSTUDIO_BASE_URL")
        or "http://127.0.0.1:1234/v1"
    )
    model = os.getenv("CODINGAGENT_LMSTUDIO_MODEL") or "gemma-4-e4b-it"
    adapter = LmStudioAdapter(
        base_url=base_url, default_model=model, models=[model]
    )

    if not adapter.validate_connection():
        pytest.skip(f"LM Studio endpoint is not reachable at {base_url}")

    models = adapter.get_models_from_api().get("models") or []
    available = []
    for entry in models:
        if isinstance(entry, Mapping):
            name = entry.get("id") or entry.get("name")
        else:
            name = entry
        if name and str(name).strip():
            available.append(str(name).strip())
    if model not in available:
        pytest.skip(f"LM Studio did not expose {model}; available: {available}")

    result = adapter.generate(
        [{"role": "user", "content": "Reply with exactly: OK"}],
        model=model,
        max_tokens=16,
        temperature=0,
    )
    _assert_live_result(result)


@pytest.mark.gemini
@pytest.mark.google
def test_live_gemini_generate_low_tokens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A real Gemini chat call with a deliberately small token budget."""
    from src.core.user_prefs import UserPrefs

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        api_key = UserPrefs.load().get_provider_key("gemini")
    if not api_key:
        pytest.skip("Gemini live test requires GEMINI_API_KEY, GOOGLE_API_KEY, or a stored key")

    # The adapter receives the key explicitly; redirect prefs as defence in depth
    # so no live call can persist provider routing to the user's real prefs file.
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))

    from src.core.inference.adapters.gemini_adapter import GeminiAdapter

    model = os.getenv("CODINGAGENT_GEMINI_MODEL") or "gemini-2.5-flash"
    adapter = GeminiAdapter(api_key=api_key, models=[model])

    if not adapter.validate_connection():
        pytest.skip("Gemini endpoint rejected the configured credential")

    result = adapter.generate(
        [{"role": "user", "content": "Reply with exactly: OK"}],
        model=model,
        stream=False,
        timeout=30,
        max_tokens=16,
        temperature=0,
    )
    _assert_live_result(result)
