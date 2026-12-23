"""Basalt local AI adapter.

Connects to a locally running Basalt server (default
``http://127.0.0.1:8080/v1``), which exposes an OpenAI-compatible chat and
models API.  All HTTP/inference logic lives in ``OpenAICompatibleAdapter``;
this class only owns Basalt-specific config loading (providers.json +
``BASALT_*`` env vars).

Basalt is a local provider: no remote API key is required by default, and the
default base URL is loopback.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import requests

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.utils.strings import valid_str as _valid_str

_logger = logging.getLogger(__name__)

DEFAULT_BASALT_BASE_URL = "http://127.0.0.1:8080/v1"


def discover_basalt_server(
    base_url: str = DEFAULT_BASALT_BASE_URL, timeout: float = 2.0
) -> Dict[str, Any]:
    """Probe a running Basalt server and return availability + models.

    Tries ``/health`` first (Basalt's readiness endpoint) then ``/v1/models``
    for the model list.
    """
    root = str(base_url).rstrip("/")
    root_no_v1 = root[:-3] if root.endswith("/v1") else root
    available = False
    models: List[str] = []

    try:
        r = requests.get(f"{root_no_v1}/health", timeout=timeout)
        if r.status_code == 200:
            available = True
    except Exception as exc:
        _logger.debug("discover_basalt_server /health failed for %s: %s", base_url, exc)

    try:
        m_resp = requests.get(f"{root_no_v1}/v1/models", timeout=timeout)
        if m_resp.status_code == 200:
            available = True
            m_data = m_resp.json() if hasattr(m_resp, "json") else {}
            for entry in (m_data.get("data") or []) if isinstance(m_data, dict) else []:
                if isinstance(entry, dict) and entry.get("id"):
                    models.append(str(entry["id"]))
    except Exception as exc:
        _logger.debug(
            "discover_basalt_server /v1/models failed for %s: %s", base_url, exc
        )

    return {
        "available": available,
        "base_url": base_url,
        "models": models,
    }


class BasaltAdapter(OpenAICompatibleAdapter):
    """Adapter for Basalt's local OpenAI-compatible endpoint."""

    DEFAULT_TIMEOUT: float = 120.0
    supports_native_tools: bool = True

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        default_model: Optional[str] = None,
        models: Optional[List[str]] = None,
        name: Optional[str] = None,
        config_path: Optional[str] = None,
        **kwargs: Any,
    ):
        _base_url = (
            base_url
            or os.getenv("BASALT_BASE_URL")
            or os.getenv("BASALT_URL")
            or DEFAULT_BASALT_BASE_URL
        )
        _api_key = api_key or os.getenv("BASALT_API_KEY") or None
        _default_model = default_model or os.getenv("BASALT_MODEL") or None

        _models: List[str] = []
        if models:
            for m in models:
                if isinstance(m, dict):
                    fid = m.get("id") or m.get("key") or m.get("name") or m.get("model")
                else:
                    fid = m
                if fid and _valid_str(fid):
                    _models.append(str(fid).strip())

        super().__init__(
            base_url=_base_url,
            api_key=_api_key,
            default_model=_default_model,
            models=_models,
            name=name or "basalt",
            **kwargs,
        )
        self.config_path = config_path
