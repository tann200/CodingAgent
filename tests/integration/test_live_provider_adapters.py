"""Live provider adapter smoke tests.

These tests deliberately make real provider calls and are excluded from the
offline gate by the ``real_llm`` marker. Run them explicitly with, for example::

    .venv/bin/python -m pytest tests/integration/test_live_provider_adapters.py \
      -m gemini -p no:logging -o addopts='' -q

No credentials are printed and no files outside ``tmp_path`` are written.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.real_llm, pytest.mark.slow]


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
