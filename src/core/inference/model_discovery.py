"""Live model discovery: merge provider-reported models with the bundled catalog.

Trust model
-----------
Provider ``/v1/models`` responses are untrusted input. Model IDs are sanitized
before use: control characters are rejected, IDs are length-capped, the list
is deduplicated and count-capped. API keys never leave the adapter that owns
them — this module only checks credential *presence*, never reads or logs key
material.

Catalog invariant
-----------------
The bundled ``src/config/providers.json`` is read-only. Discovery results are
merged *in memory* (live IDs first, catalog IDs appended) and stored in a TTL
cache only. The catalog file is never rewritten by discovery.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

MAX_MODEL_ID_LEN = 200
MAX_MODELS_PER_PROVIDER = 500
DISCOVERY_CACHE_TTL_SECONDS = 300.0

# Environment variable holding each provider's API key, when the deployment
# supplies credentials via env instead of UserPrefs. Mirrors the doctor
# mapping plus the common hosted providers.
PROVIDER_ENV_KEYS: Dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "xai": "XAI_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "together": "TOGETHER_API_KEY",
    "together_ai": "TOGETHER_API_KEY",
    "fireworks": "FIREWORKS_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "cohere": "COHERE_API_KEY",
}

_lock = threading.Lock()
_discovery_cache: Dict[str, Tuple[float, List[str]]] = {}


def sanitize_model_ids(
    raw: Any,
    *,
    limit: int = MAX_MODELS_PER_PROVIDER,
    max_id_len: int = MAX_MODEL_ID_LEN,
) -> List[str]:
    """Return a safe, deduplicated list of model IDs from untrusted input.

    Accepts a list of strings or of dicts (``id``/``key``/``name`` preferred).
    Rejects entries containing control characters or exceeding ``max_id_len``;
    deduplicates preserving order; caps the result at ``limit`` entries.
    """
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[str] = []
    seen: set = set()
    for item in raw:
        if isinstance(item, dict):
            candidate = item.get("id") or item.get("key") or item.get("name") or ""
        else:
            candidate = item
        text = str(candidate).strip()
        if not text or len(text) > max_id_len:
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            continue
        if text in seen:
            continue
        seen.add(text)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def merge_models(live: Sequence[str], catalog: Sequence[str]) -> List[str]:
    """Merge live-reported IDs with catalog IDs (live first, deduplicated)."""
    out: List[str] = []
    seen: set = set()
    for source in (live, catalog):
        for item in source or []:
            text = str(item).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(text)
    return out


def provider_has_credentials(provider_id: str) -> bool:
    """Return True when a credential for *provider_id* is available.

    Checks the conventional environment variable first, then stored
    credentials (UserPrefs / provider files). Never returns or logs key
    material — only presence is observed.
    """
    pid = str(provider_id or "").strip().lower()
    if not pid:
        return False
    env_name = PROVIDER_ENV_KEYS.get(pid)
    if env_name and os.environ.get(env_name, "").strip():
        return True
    try:
        from src.core.inference.provider_config import load_provider_credentials

        creds = load_provider_credentials(pid)
        if str((creds or {}).get("api_key") or "").strip():
            return True
    except Exception:
        pass
    return False


def remember_discovered_models(
    provider_id: str,
    models: Sequence[str],
    *,
    now: Optional[Callable[[], float]] = None,
    ttl: float = DISCOVERY_CACHE_TTL_SECONDS,
) -> None:
    """Store a freshly probed model list in the in-memory TTL cache."""
    pid = str(provider_id or "").strip().lower()
    if not pid:
        return
    clean = sanitize_model_ids(list(models))
    stamp = float(now() if now else time.time())
    with _lock:
        _discovery_cache[pid] = (stamp, clean)
        # Drop expired entries while we hold the lock to bound growth.
        expired = [
            k for k, (ts, _) in _discovery_cache.items() if stamp - ts > ttl
        ]
        for k in expired:
            _discovery_cache.pop(k, None)


def get_discovered_models(
    provider_id: str,
    *,
    now: Optional[Callable[[], float]] = None,
    ttl: float = DISCOVERY_CACHE_TTL_SECONDS,
) -> List[str]:
    """Return cached discovered models for *provider_id*, or [] when stale."""
    pid = str(provider_id or "").strip().lower()
    if not pid:
        return []
    stamp_now = float(now() if now else time.time())
    with _lock:
        entry = _discovery_cache.get(pid)
        if not entry:
            return []
        ts, models = entry
        if stamp_now - ts > ttl:
            _discovery_cache.pop(pid, None)
            return []
        return list(models)


def clear_discovery_cache() -> None:
    """Reset the discovery cache (test support)."""
    with _lock:
        _discovery_cache.clear()
