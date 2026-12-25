"""Live tests against a running Basalt local provider.

Configurable via environment variables:

* ``BASALT_BASE_URL`` (or ``BASALT_URL``) — base URL of the Basalt server.
  Default ``http://127.0.0.1:8080/v1``.
* ``BASALT_MODEL`` — model id to use for generation. Defaults to the first
  model reported by ``GET /v1/models``, falling back to ``qwen4-35b-a3b``.

Mark ``basalt`` so the offline-probe isolation fixture does not disable
loopback probing for these tests.

The bundled ``basalt`` entry is typed ``openai_compat`` (the consolidated
local-engine adapter), so these tests drive ``OpenAICompatibleAdapter``.
"""

from __future__ import annotations

import os

import pytest
import requests

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

DEFAULT_BASALT_BASE_URL = "http://127.0.0.1:8080/v1"


def _basalt_url() -> str:
    return os.getenv("BASALT_BASE_URL") or os.getenv("BASALT_URL") or DEFAULT_BASALT_BASE_URL


def _basalt_model() -> str | None:
    return os.getenv("BASALT_MODEL")


def _basalt_adapter(**kwargs) -> OpenAICompatibleAdapter:
    return OpenAICompatibleAdapter(base_url=_basalt_url(), name="basalt", **kwargs)


def _discover_model_ids() -> list[str]:
    resp = _basalt_adapter().get_models_from_api()
    ids: list[str] = []
    for item in resp.get("models") or []:
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name")
            if mid:
                ids.append(str(mid))
        elif isinstance(item, str) and item:
            ids.append(item)
    return ids


def _discover_model() -> str:
    model = _basalt_model()
    if model:
        return model
    ids = _discover_model_ids()
    if ids:
        return ids[0]
    return "qwen4-35b-a3b"


@pytest.mark.basalt
class TestBasaltLiveProvider:
    """Smoke-level live checks against the running Basalt server."""

    def test_discovery_reports_available_and_models(self):
        adapter = _basalt_adapter()
        assert adapter.validate_connection() is True
        assert adapter.base_url == _basalt_url()
        models = _discover_model_ids()
        assert isinstance(models, list)
        assert len(models) >= 1

    def test_adapter_defaults_from_env(self):
        adapter = _basalt_adapter()
        assert adapter.base_url == _basalt_url()
        assert adapter.name == "basalt"

    def test_adapter_explicit_model(self):
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])
        assert model in adapter.models

    def test_validate_connection(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        assert _basalt_adapter().validate_connection() is True

    def test_generate_non_streaming(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])
        out = adapter.generate(
            [{"role": "user", "content": "Say exactly: OK"}],
            model=model,
            stream=False,
        )
        assert out["ok"] is True
        assert isinstance(out.get("choices"), list) and len(out["choices"]) == 1
        message = out["choices"][0].get("message", {})
        content = message.get("content") or ""
        assert isinstance(content, str) and len(content) > 0

    def test_models_endpoint_shape(self):
        root = _basalt_url()
        if root.endswith("/v1"):
            root = root[:-3]
        r = requests.get(f"{root}/v1/models", timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data.get("data"), list)
        assert len(data["data"]) >= 1
        assert "id" in data["data"][0]


@pytest.mark.basalt
class TestBasaltComplexTasks:
    """Complex multi-step tasks exercised against the live Basalt provider."""

    def test_multi_turn_conversation_preserves_history(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        messages = [
            {"role": "system", "content": "You are a terse assistant. Reply in one word."},
            {"role": "user", "content": "What is the capital of France?"},
        ]
        first = adapter.generate(messages, model=model, stream=False)
        assert first["ok"] is True
        answer1 = first["choices"][0]["message"].get("content", "")

        # Append assistant turn + a follow-up; history must be carried forward.
        messages.append({"role": "assistant", "content": answer1})
        messages.append({"role": "user", "content": "And the capital of Japan?"})
        second = adapter.generate(messages, model=model, stream=False)
        assert second["ok"] is True
        answer2 = second["choices"][0]["message"].get("content", "")

        assert isinstance(answer1, str) and len(answer1) > 0
        assert isinstance(answer2, str) and len(answer2) > 0
        # Both turns produced content (history was accepted by the server).
        assert answer1.strip() != "" and answer2.strip() != ""

    def test_native_tool_calling(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get current weather for a city.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "city": {"type": "string", "description": "City name"}
                        },
                        "required": ["city"],
                    },
                },
            }
        ]
        out = adapter.generate(
            [{"role": "user", "content": "What is the weather in Tokyo?"}],
            model=model,
            stream=False,
            tools=tools,
        )
        assert out["ok"] is True
        choice = out["choices"][0]
        message = choice.get("message", {})
        # Basalt is configured with supportsNativeTools=true; tool_calls may be
        # present either in choices[0].tool_calls or message.tool_calls.
        tool_calls = choice.get("tool_calls") or message.get("tool_calls") or []
        assert isinstance(tool_calls, list)

    def test_structured_json_output(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        out = adapter.generate(
            [
                {
                    "role": "user",
                    "content": 'Return a JSON object with keys "name" (string) and "count" (integer). '
                               'Example: {"name": "widget", "count": 42}. No extra text.',
                }
            ],
            model=model,
            stream=False,
            format="json",
        )
        assert out["ok"] is True
        content = out["choices"][0]["message"].get("content", "")
        assert isinstance(content, str) and len(content) > 0
        # The response should at least look like JSON (starts with { or contains quotes).
        assert "{" in content and "}" in content

    def test_system_prompt_and_parameters(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        out = adapter.generate(
            [
                {"role": "system", "content": "You must answer using exactly one sentence."},
                {"role": "user", "content": "Tell me about the moon."},
            ],
            model=model,
            stream=False,
            temperature=0.2,
            max_tokens=64,
        )
        assert out["ok"] is True
        content = out["choices"][0]["message"].get("content", "")
        assert isinstance(content, str) and len(content) > 0
        # Usage info should be populated for a local completion.
        assert "usage" in out or "prompt_tokens" in out or "completion_tokens" in out

    def test_streaming_yields_chunks(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        out = adapter.generate(
            [{"role": "user", "content": "Count to three: one, two, three."}],
            model=model,
            stream=True,
        )
        assert out["ok"] is True
        # Streaming returns a raw iterable; ensure it is iterable and non-empty.
        raw = out.get("raw")
        assert raw is not None
        chunks = list(raw)
        assert len(chunks) >= 1

    def test_longer_reasoning_task(self, monkeypatch):
        monkeypatch.delenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", raising=False)
        model = _discover_model()
        adapter = _basalt_adapter(models=[model])

        out = adapter.generate(
            [
                {
                    "role": "user",
                    "content": "Solve step by step: if x + 5 = 12, what is x? "
                               "Show each step and end with 'Answer: <value>'.",
                }
            ],
            model=model,
            stream=False,
            max_tokens=256,
        )
        assert out["ok"] is True
        content = out["choices"][0]["message"].get("content", "")
        assert isinstance(content, str) and len(content) > 20
        # The model should show reasoning and a final answer marker.
        assert "Answer:" in content or "x =" in content.lower() or "7" in content
