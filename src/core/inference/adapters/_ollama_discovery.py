"""Ollama model-discovery, metadata, and ``/api/ps`` context-probing helpers.

Extracted from ``src/core/inference/adapters/ollama_adapter.py`` to keep the
adapter concise while preserving exact endpoint probing and test monkeypatch
boundaries (all HTTP calls flow through the adapter's ``_request_with_retry`` /
``_call_requests`` callbacks).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List

import requests

_logger = logging.getLogger(__name__)


def fetch_models_from_api(
    *,
    base_url: str,
    request_with_retry: Callable[..., Any],
) -> Dict[str, List[str]]:
    """Query Ollama ``/api/tags`` endpoint variants and return normalized model names."""
    base = (base_url or "").rstrip("/")
    candidates = []
    if base.endswith("/api"):
        candidates.append(base + "/tags")
        candidates.append(base[:-4] + "/tags")
    else:
        candidates.append(base + "/api/tags")
        candidates.append(base + "/tags")
    candidates.append(base + "/v1/tags")
    tried = []
    for url in candidates:
        try:
            tried.append(url)
            response = request_with_retry("get", url, timeout=10, max_retries=1)
            if response is None:
                continue
            try:
                data = response.json()
            except Exception:
                data = None
            if response.status_code >= 400:
                if isinstance(data, dict) and data.get("error"):
                    continue
                response.raise_for_status()
            models_raw = None
            if isinstance(data, dict):
                if "models" in data and isinstance(data["models"], list):
                    models_raw = data["models"]
                elif "tags" in data and isinstance(data["tags"], list):
                    models_raw = data["tags"]
                else:
                    for v in data.values():
                        if isinstance(v, list):
                            models_raw = v
                            break
            elif isinstance(data, list):
                models_raw = data
            if not models_raw:
                continue
            models_out: List[str] = []
            for item in models_raw:
                if isinstance(item, dict):
                    raw_key = (
                        item.get("name")
                        or item.get("model")
                        or item.get("id")
                        or item.get("key")
                    )
                    name = str(raw_key).split("/")[-1] if raw_key is not None else None
                    if name:
                        models_out.append(name)
                elif isinstance(item, str):
                    models_out.append(str(item).split("/")[-1])
            if models_out:
                return {"models": models_out}
        except requests.exceptions.ConnectionError:
            break
        except Exception as e:
            _logger.debug("get_models_from_api failed for %s: %s", url, e)
            continue
    _logger.warning("Ollama service not reachable; tried endpoints: %s", tried)
    return {"models": []}


def fetch_model_info(
    *,
    model_name: str,
    endpoints: List[str],
    call_requests: Callable[..., Any],
) -> Dict[str, Any]:
    """Query Ollama ``/api/show`` endpoint variants for model metadata."""
    payload = {"model": model_name}
    for url in endpoints:
        try:
            resp = call_requests("post", url, json=payload, timeout=20)
            if isinstance(resp, dict) and resp.get("meta"):
                return resp
            try:
                if hasattr(resp, "status_code"):
                    if resp.status_code >= 400:
                        continue
                    return resp.json()
            except Exception as exc:
                _logger.debug("ollama_adapter: get_model_info response parse failed: %s", exc)
            if isinstance(resp, dict):
                return resp
        except Exception:
            continue
    _logger.debug("get_model_info: no show endpoint succeeded")
    return {}


def fetch_loaded_context_length(
    *,
    base_url: str,
    target_model: str,
    call_requests: Callable[..., Any],
) -> int:
    """Best-effort live context length from Ollama's ``/api/ps`` endpoint."""
    base = (base_url or "").rstrip("/")
    if not base:
        return 0
    if base.endswith("/api"):
        urls = [f"{base}/ps", f"{base[:-4]}/api/ps"]
    else:
        urls = [f"{base}/api/ps", f"{base}/ps"]

    target = str(target_model or "").lower()
    best_ctx = 0
    for url in urls:
        try:
            resp = call_requests("get", url, timeout=5)
            if hasattr(resp, "status_code") and int(resp.status_code) >= 400:
                continue
            data = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            loaded_name = str(
                item.get("name") or item.get("model") or item.get("id") or ""
            ).lower()
            if target and target not in loaded_name and loaded_name not in target:
                continue
            for key in ("context_length", "num_ctx", "n_ctx", "context"):
                value = item.get(key)
                if isinstance(value, (int, float)) and int(value) > best_ctx:
                    best_ctx = int(value)
                    break
            details = item.get("details") or {}
            if isinstance(details, dict):
                value = details.get("num_ctx")
                if isinstance(value, (int, float)) and int(value) > best_ctx:
                    best_ctx = int(value)
    return best_ctx
