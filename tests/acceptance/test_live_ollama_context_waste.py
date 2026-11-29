"""Bounded live token-waste measurement against the local Ollama llama.cpp runner.

Excluded from the offline gate by ``real_llm``/``ollama`` markers. Run explicitly
with::

    .venv/bin/python -m pytest tests/acceptance/test_live_ollama_context_waste.py \
      -m ollama -p no:logging -o addopts='' -q -s

The probe sends three small chats to the already-loaded local model: a compact
prompt, the same prompt with stale bulky tool outputs, and the same history after
the production early-condensation helper. It records provider-reported prompt
token counts only. This is a single-host measurement, not a general live waste
ratio or an end-to-end agent benchmark. No credentials are used or printed.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

from src.core.context.tool_output_pruning import condense_stale_large_tool_outputs


pytestmark = [pytest.mark.real_llm, pytest.mark.ollama, pytest.mark.slow]


def _base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434"


def _loaded_model(base_url: str) -> str | None:
    preferred = os.getenv("CODINGAGENT_LIVE_OLLAMA_MODEL")
    try:
        response = httpx.get(f"{base_url}/api/ps", timeout=5.0)
        response.raise_for_status()
        models = response.json().get("models") or []
    except Exception:
        return None
    names = [
        str(model.get("name") or model.get("model") or "")
        for model in models
        if isinstance(model, dict)
    ]
    if preferred:
        return next((name for name in names if name == preferred), None)
    return next((name for name in names if name.startswith("qwen3.5")), None)


def _chat_tokens(base_url: str, model: str, messages: list[dict[str, Any]]) -> dict[str, int]:
    response = httpx.post(
        f"{base_url}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"num_predict": 2, "temperature": 0},
        },
        timeout=60.0,
    )
    response.raise_for_status()
    payload = response.json()
    assert not payload.get("error"), payload
    assert payload.get("done") is True, payload
    result = {
        "input_tokens": int(payload.get("prompt_eval_count") or 0),
        "output_tokens": int(payload.get("eval_count") or 0),
    }
    assert result["input_tokens"] > 0, payload
    assert result["output_tokens"] > 0, payload
    return result


def test_live_ollama_measures_stale_tool_output_token_waste() -> None:
    base_url = _base_url()
    model = _loaded_model(base_url)
    if model is None:
        pytest.skip(f"no usable local Ollama model loaded at {base_url}")

    bulky = "x" * 2_000
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": "Reply with exactly: OK"}
    ]
    messages.extend(
        {"role": "tool", "name": "read_file", "content": bulky} for _ in range(6)
    )
    messages.append({"role": "assistant", "content": "Working"})
    messages.extend(
        {"role": "tool", "name": "read_file", "content": bulky} for _ in range(2)
    )

    condensed = condense_stale_large_tool_outputs(
        messages, token_budget=1_000, stale_after_turns=2
    )
    changed = sum(
        before.get("content") != after.get("content")
        for before, after in zip(messages, condensed)
    )
    assert changed == 6, "the early-condensation helper did not shrink stale outputs"

    compact = _chat_tokens(base_url, model, [messages[0]])
    stale = _chat_tokens(base_url, model, messages)
    pruned = _chat_tokens(base_url, model, condensed)

    assert stale["input_tokens"] > compact["input_tokens"]
    assert pruned["input_tokens"] < stale["input_tokens"]
    saved = stale["input_tokens"] - pruned["input_tokens"]
    reduction_pct = round(100.0 * saved / stale["input_tokens"], 1)
    assert reduction_pct > 10.0

    print(
        json.dumps(
            {
                "model": model,
                "compact_input_tokens": compact["input_tokens"],
                "stale_input_tokens": stale["input_tokens"],
                "pruned_input_tokens": pruned["input_tokens"],
                "saved_input_tokens": saved,
                "reduction_pct": reduction_pct,
            },
            sort_keys=True,
        )
    )
