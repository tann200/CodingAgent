"""NVIDIA NIM OpenAI-compatible provider adapter.

Endpoint: ``https://integrate.api.nvidia.com/v1`` (OpenAI Chat Completions API).
API key precedence: explicit constructor ``api_key`` > ``UserPrefs``
(``~/.coding_agent/prefs.json``) > ``NVIDIA_API_KEY`` env var, matching
``effective_route.py`` and ``GeminiAdapter``. Keys are never stored in
``providers.json`` or logged.
"""

from __future__ import annotations

import logging
import os
from typing import Any, List, Optional

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.utils.strings import valid_str as _valid_str

_logger = logging.getLogger(__name__)


class NvidiaAdapter(OpenAICompatibleAdapter):
    """Adapter for NVIDIA NIM hosted models (OpenAI-compatible API)."""

    BASE_URL = "https://integrate.api.nvidia.com/v1"
    DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    REQUIRES_API_KEY = True
    supports_native_tools = True

    #: The base 120 s default times out before the first byte arrives on
    #: hosted models (glm-5.3-flash first byte ~250 s, 2027-01-01: the
    #: GLM bench's whole CA side ended blocked/llm_call_failed after
    #: 3×120 s ReadTimeout retries).  500 s is the owner's (2027-01-01),
    #: more headroom than opencode parity (its headerTimeout/chunkTimeout
    #: default to 300000 ms; its whole-request timeout is unset).  The
    #: window is a ceiling, not a wait: fast models pay nothing (pinned
    #: by tests/unit/test_nvidia_adapter.py).
    DEFAULT_TIMEOUT: float = 500.0

    def __init__(
        self,
        api_key: Optional[str] = None,
        models: Optional[List[Any]] = None,
        name: str = "nvidia",
        base_url: Optional[str] = None,
        config_path: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        resolved_key = api_key
        if not resolved_key:
            try:
                from src.core.user_prefs import UserPrefs

                resolved_key = UserPrefs.load().get_provider_key("nvidia")
            except Exception:
                resolved_key = None
        if not resolved_key:
            resolved_key = os.getenv("NVIDIA_API_KEY")

        resolved_models: List[str] = []
        if models:
            for item in models:
                if isinstance(item, dict):
                    fid = item.get("id") or item.get("key") or item.get("name") or item.get("model")
                else:
                    fid = item
                if fid and _valid_str(fid):
                    resolved_models.append(str(fid).strip())
        if not resolved_models:
            resolved_models = [self.DEFAULT_MODEL]

        effective_url = (
            base_url.strip()
            if isinstance(base_url, str) and base_url.strip()
            else self.BASE_URL
        )

        super().__init__(
            base_url=effective_url,
            api_key=resolved_key,
            default_model=resolved_models[0],
            models=resolved_models,
            name=name or "nvidia",
            **{k: v for k, v in kwargs.items() if k != "model"},
        )
        # Strict OpenAI-compatible payload hygiene (omit legacy `functions` mirror).
        self._skip_functions_compat = True
        self.skip_functions_compat = True


Adapter = NvidiaAdapter
