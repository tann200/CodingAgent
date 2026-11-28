"""Live LM Studio smoke tests.

By default these use the loaded Gemma 4 E4B Instruct model. Override the
endpoint with ``LM_STUDIO_BASE_URL`` / ``LMSTUDIO_BASE_URL`` and the model with
``CODINGAGENT_LMSTUDIO_MODEL``. Run explicitly with::

    pytest tests/e2e/test_crud_lm_studio.py -m lmstudio -v -s
"""

from __future__ import annotations

import os
from typing import Any, Mapping

import pytest

pytestmark = pytest.mark.lmstudio

DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"
DEFAULT_MODEL = "gemma-4-e4b-it"


def _base_url() -> str:
    return (
        os.getenv("LM_STUDIO_BASE_URL")
        or os.getenv("LMSTUDIO_BASE_URL")
        or DEFAULT_BASE_URL
    )


def _model() -> str:
    return os.getenv("CODINGAGENT_LMSTUDIO_MODEL") or DEFAULT_MODEL


def _make_adapter() -> Any:
    from src.core.inference.adapters.lm_studio_adapter import LmStudioAdapter

    model = _model()
    return LmStudioAdapter(base_url=_base_url(), default_model=model, models=[model])


def check_lm_studio() -> bool:
    """Return True when LM Studio is reachable with the configured model."""
    return bool(_make_adapter().validate_connection())


def _available_models(adapter: Any) -> list[str]:
    names: list[str] = []
    for entry in adapter.get_models_from_api().get("models") or []:
        candidates = (
            (entry.get("id"), entry.get("name"), entry.get("key"))
            if isinstance(entry, Mapping)
            else (entry,)
        )
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                name = candidate.strip()
                if name not in names:
                    names.append(name)
    return names


def skip_if_no_lm_studio() -> tuple[Any, str]:
    """Return a validated adapter/model or skip when the live model is absent."""
    adapter = _make_adapter()
    if not adapter.validate_connection():
        pytest.skip(f"LM Studio is not reachable at {_base_url()}")

    model = _model()
    available = _available_models(adapter)
    if available and model not in available:
        pytest.skip(f"LM Studio did not expose {model}; available: {available}")
    return adapter, model


class TestLMStudioAdapter:
    """Live LM Studio generation checks against the loaded local model."""

    def test_adapter_works(self) -> None:
        adapter, model = skip_if_no_lm_studio()

        result = adapter.generate(
            messages=[{"role": "user", "content": "Say hi in 3 words"}],
            max_tokens=20,
            model=model,
        )

        assert result.get("ok") is True
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        assert len(content) > 0
        print(f"[PASS] {model} response: {content[:50]}")

    def test_generation_low_tokens(self) -> None:
        """A second small call catches per-request model-loading regressions."""
        adapter, model = skip_if_no_lm_studio()

        result = adapter.generate(
            messages=[{"role": "user", "content": "What is 2+2?"}],
            max_tokens=50,
            model=model,
        )

        assert result.get("ok") is True
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        assert len(content) > 0
        print(f"[PASS] {model} response: {content[:50]}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
