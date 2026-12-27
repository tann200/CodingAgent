"""Canonical schema boundary for ``providers.json``.

On disk the file uses the OpenCode-style nested shape::

    {
      "providers": {
        "strata": {
          "options": {"type": "strata", "baseURL": "http://127.0.0.1:8080/v1", ...},
          "models": {"qwen4-35b-a3b": {}, "qwen3.5-9b": {}}
        },
        ...
      }
    }

Internally, every consumer (adapters, ProviderManager, routing, doctor, TUI)
works with a flat snake_case provider dict::

    {"name": "strata", "type": "strata", "base_url": "...", "models": ["..."], ...}

This module is the single place that knows both shapes:

* :func:`normalize_providers_payload` converts an on-disk payload into the
  internal flat list.  The nested shape is canonical; legacy top-level arrays
  are rejected (fail closed with an empty list plus a debug log).  A bare
  single-provider dict (no ``providers`` wrapper) is still accepted as a
  one-entry list for single-config files used by tests/tools.
* :func:`serialize_providers_payload` converts internal entries back into the
  nested on-disk shape.  Every writer MUST go through it.

Option keys inside ``options`` use OpenCode camelCase naming (``baseURL``,
``apiKey``, ``defaultModel``, ...); unknown keys pass through unchanged in
both directions so provider-specific fields survive a round trip.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

_logger = logging.getLogger(__name__)

# internal snake_case key -> nested camelCase key (inside ``options``)
_INTERNAL_TO_NESTED: Dict[str, str] = {
    "base_url": "baseURL",
    "api_key": "apiKey",
    "default_model": "defaultModel",
    "small_model": "smallModel",
    "context_length": "contextLength",
    "supports_native_tools": "supportsNativeTools",
    "skip_functions_compat": "skipFunctionsCompat",
    "provider_supports_parallel_tools": "providerSupportsParallelTools",
    "disable_thinking": "disableThinking",
    "thinking_budget_tokens": "thinkingBudgetTokens",
    "keep_thinking": "keepThinking",
    "temperature_structured": "temperatureStructured",
    "temperature_creative": "temperatureCreative",
    "wire_session_id": "wireSessionId",
    "policy_tier": "policyTier",
    "model_policy_tiers": "modelPolicyTiers",
    "model_context_limits": "modelContextLimits",
    "image_models": "imageModels",
}

_NESTED_TO_INTERNAL: Dict[str, str] = {v: k for k, v in _INTERNAL_TO_NESTED.items()}

# Keys that live at the entry level (not under ``options``) in the nested shape.
_ENTRY_LEVEL_KEYS = ("models",)


def provider_key(entry: Mapping[str, Any]) -> str:
    """Return the stable nested-map key for a flat provider entry."""
    raw = str(entry.get("name") or entry.get("type") or "").strip()
    return raw.lower().replace(" ", "_") if raw else ""


def _flatten_options(options: Mapping[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for key, value in options.items():
        internal = _NESTED_TO_INTERNAL.get(str(key), str(key))
        flat[internal] = value
    return flat


def _options_from_entry(entry: Mapping[str, Any]) -> Dict[str, Any]:
    options: Dict[str, Any] = {}
    for key, value in entry.items():
        if key in _ENTRY_LEVEL_KEYS:
            continue
        if key == "name":
            # Keep the display name inside options so the round trip is lossless.
            options["name"] = value
            continue
        options[_INTERNAL_TO_NESTED.get(str(key), str(key))] = value
    return options


def _models_from_entry(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """Convert the internal ``models`` list (str or dict entries) to a map."""
    models_field = entry.get("models")
    out: Dict[str, Any] = {}
    if not isinstance(models_field, list):
        return out
    for item in models_field:
        if isinstance(item, dict):
            model_id = item.get("id") or item.get("key") or item.get("name") or item.get("model")
        else:
            model_id = item
        if model_id is None:
            continue
        model_str = str(model_id).strip()
        if model_str:
            out[model_str] = {}
    return out


def entry_to_nested(entry: Mapping[str, Any], provider_id: Optional[str] = None) -> Dict[str, Any]:
    """Serialize one flat provider entry into the nested on-disk shape."""
    key = (provider_id or provider_key(entry)).strip()
    if not key:
        key = "provider"
    return {
        "options": _options_from_entry(entry),
        "models": _models_from_entry(entry),
    }


def nested_to_entry(nested: Mapping[str, Any], provider_id: str) -> Dict[str, Any]:
    """Deserialize one nested provider entry into the flat internal shape."""
    options = nested.get("options")
    flat: Dict[str, Any] = _flatten_options(options) if isinstance(options, Mapping) else {}
    if not flat.get("name"):
        flat["name"] = provider_id
    if not flat.get("type"):
        flat["type"] = flat.get("name") or provider_id
    models_map = nested.get("models")
    models: List[Any] = []
    if isinstance(models_map, Mapping):
        models = [str(k) for k in models_map.keys() if str(k).strip()]
    elif isinstance(models_map, list):
        models = list(models_map)
    flat["models"] = models
    return flat


def serialize_providers_payload(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert internal flat entries into the nested on-disk payload."""
    providers: Dict[str, Any] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = provider_key(entry) or "provider"
        providers[key] = entry_to_nested(entry, provider_id=key)
    return {"providers": providers}


def normalize_providers_payload(raw: Any) -> List[Dict[str, Any]]:
    """Convert an on-disk payload into the internal flat provider list.

    The nested ``{"providers": {...}}`` shape is canonical.  Legacy flat
    top-level arrays and legacy ``{"providers": [...]}`` wrapped lists are
    rejected (fail closed).  A bare provider dict is accepted as a
    single-entry list.
    """
    if isinstance(raw, Mapping):
        inner = raw.get("providers")
        if isinstance(inner, Mapping):
            out: List[Dict[str, Any]] = []
            for provider_id, nested in inner.items():
                if not isinstance(nested, Mapping):
                    continue
                out.append(nested_to_entry(nested, str(provider_id)))
            return out
        if isinstance(inner, list):
            # Legacy wrapped-list shape is also rejected: nested only.
            _logger.debug(
                "provider_schema: rejecting legacy 'providers' list payload; "
                "the nested {providers: {<id>: {...}}} shape is canonical"
            )
            return []
        # Bare single-provider dict (no wrapper): accept for single-config files.
        if raw.get("type") or raw.get("name"):
            entry = dict(raw)
            if not entry.get("name"):
                entry["name"] = entry.get("type") or ""
            return [entry]
        return []
    if isinstance(raw, list):
        _logger.debug(
            "provider_schema: rejecting legacy flat-array providers.json payload; "
            "the nested {providers: {<id>: {...}}} shape is canonical"
        )
        return []
    return []


def normalize_file_or_none(path: Path | str) -> Optional[List[Dict[str, Any]]]:
    """Read and normalize a providers.json file, or None on failure."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not text.strip():
        return None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        _logger.debug("provider_schema: invalid JSON in %s", path)
        return None
    return normalize_providers_payload(raw)


def load_providers_file(path: Path | str) -> List[Dict[str, Any]]:
    """Read and normalize a providers.json file.  Returns [] on any failure."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    if not text.strip():
        return []
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        _logger.debug("provider_schema: invalid JSON in %s", path)
        return []
    return normalize_providers_payload(raw)


def write_providers_file(path: Path | str, entries: List[Dict[str, Any]]) -> bool:
    """Atomically write internal flat entries as the nested on-disk payload."""
    target = Path(path)
    payload = serialize_providers_payload(entries)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        from src.core.io_utils import atomic_write_json

        if atomic_write_json(target, payload):
            return True
    except Exception:
        pass
    fd = None
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = None
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            try:
                handle.flush()
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, str(target))
        return True
    except Exception:
        try:
            if fd is not None:
                os.close(fd)
        except OSError:
            pass
        try:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        raise


def merge_provider_entry(
    entries: List[Dict[str, Any]], entry: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Replace the entry whose ``name`` matches, or append it (save_provider semantics)."""
    name = str(entry.get("name") or "")
    merged = False
    out: List[Dict[str, Any]] = []
    for item in entries:
        if (
            not merged
            and isinstance(item, dict)
            and str(item.get("name") or "") == name
            and name
        ):
            out.append(entry)
            merged = True
        else:
            out.append(item)
    if not merged:
        out.append(entry)
    return out
