from __future__ import annotations

import json
import os
import shutil
import tempfile
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from src.core.inference._protocols import LockProtocol, LoggerProtocol
from src.core.inference.provider_schema import (
    normalize_providers_payload,
    serialize_providers_payload,
)


def canonical_provider_name(name: Optional[str]) -> str:
    if not name:
        return ""
    normalized = str(name).strip().lower().replace(" ", "_").replace("-", "_")
    if normalized in {
        "copilot",
        "github_copilot",
        "github-copilot",
        "ghcopilot",
        "github copilot",
    }:
        return "github_copilot"
    if normalized in {"nvidia", "nvidia_nim", "nim"}:
        return "nvidia"
    return normalized


_BUNDLED_PROVIDERS_CONFIG = (
    Path(__file__).resolve().parents[2] / "config" / "providers.json"
).resolve()


def is_bundled_providers_config(path: Path) -> bool:
    """Return True if *path* points to the tracked bundled ``src/config/providers.json``."""
    try:
        return path.resolve() == _BUNDLED_PROVIDERS_CONFIG
    except Exception:
        return False


def resolve_providers_config_path(path: Optional[str], module_file: str) -> Path:
    if path:
        return Path(path)
    return Path(module_file).parents[2] / "config" / "providers.json"


def apply_user_prefs_to_providers(
    providers: list[dict],
    canonical_provider: Callable[[Optional[str]], str],
    prefs: Any = None,
) -> list[dict]:
    """Layer user-scoped ``UserPrefs`` overrides over bundled provider defaults in memory.

    Never mutates ``src/config/providers.json`` on disk. Callers that already
    loaded preferences (for example the read-only route projection) can pass
    them in so both views resolve the same saved selection.
    """
    if prefs is None:
        try:
            from src.core.user_prefs import UserPrefs

            prefs = UserPrefs.load()
        except Exception:
            return providers

    selected_provider = canonical_provider(prefs.selected_model_provider)
    selected_model = prefs.selected_model_name
    provider_overrides = prefs.data.get("providers")
    if not isinstance(provider_overrides, dict):
        provider_overrides = {}

    from src.core.inference.own_providers import own_entries

    known = {canonical_provider(p.get("name") or p.get("type") or "") for p in providers if isinstance(p, dict)}
    layered: list[dict] = []
    for entry in [*providers, *own_entries(provider_overrides, known)]:
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        pkey = canonical_provider(item.get("name") or item.get("type") or "")
        if selected_provider:
            item["active"] = pkey == selected_provider
        if pkey:
            ov = provider_overrides.get(pkey)
            if not isinstance(ov, dict):
                # Also allow raw lowercase keys stored by legacy callers
                ov = provider_overrides.get(str(item.get("type") or "").lower())
            if isinstance(ov, dict):
                if ov.get("base_url"):
                    item["base_url"] = ov["base_url"]
                if ov.get("policy_tier"):
                    item["policy_tier"] = ov["policy_tier"]
                if isinstance(ov.get("model_policy_tiers"), dict):
                    item["model_policy_tiers"] = dict(ov["model_policy_tiers"])
                if isinstance(ov.get("model_context_limits"), dict):
                    item["model_context_limits"] = dict(ov["model_context_limits"])
                if not selected_provider and "active" in ov and isinstance(ov["active"], bool):
                    item["active"] = ov["active"]
        if selected_provider and pkey == selected_provider and selected_model:
            item["default_model"] = selected_model
        layered.append(item)
    return layered


def set_provider_active_flag(
    *,
    provider_type: str,
    active: bool,
    resolve_config_path: Callable[[Optional[str]], Path],
    canonical_provider: Callable[[Optional[str]], str],
    lock: LockProtocol,
    logger: LoggerProtocol,
    traceback_formatter: Callable[[], str] = traceback.format_exc,
) -> None:
    cfg_path = resolve_config_path(None)
    target_key = canonical_provider(provider_type)
    if is_bundled_providers_config(cfg_path):
        # TASK-21: Keep tracked src/config/providers.json read-only; persist
        # runtime active-provider state in UserPrefs instead.
        # S8 review, point 2: one locked read-modify-write — the active flag
        # and the selection are applied to the file's fresh content in one
        # save, never over a concurrent save.
        with lock:
            from src.core.user_prefs import update_prefs

            def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
                entry = data.setdefault("providers", {}).setdefault(target_key, {})
                entry["active"] = bool(active)
                if active:
                    data["selected_model_provider"] = target_key
                elif canonical_provider(data.get("selected_model_provider")) == target_key:
                    data["selected_model_provider"] = None
                return data

            update_prefs(_apply)
        return
    with lock:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        providers = normalize_providers_payload(raw)
        for provider in providers:
            provider_key = canonical_provider(
                provider.get("type") or provider.get("name") or ""
            )
            if provider_key == target_key:
                provider["active"] = active
                break

        payload = serialize_providers_payload(providers)
        try:
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            from src.core.io_utils import atomic_write_json

            logger.debug("llm_manager: attempting atomic_write_json for %s", cfg_path)
            ok = atomic_write_json(cfg_path, payload, logger=logger)
            if ok:
                logger.debug("llm_manager: atomic_write_json succeeded for %s", cfg_path)
                return
            logger.warning(
                "llm_manager: atomic_write_json returned False for %s; falling back",
                cfg_path,
            )
        except Exception:
            logger.debug(
                "llm_manager: atomic_write_json unavailable or failed for %s; falling back\n%s",
                cfg_path,
                traceback_formatter(),
            )

        fd = None
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(dir=str(cfg_path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    fd = None
                    json.dump(payload, handle, indent=2)
                    try:
                        handle.flush()
                        os.fsync(handle.fileno())
                    except Exception:
                        pass
                try:
                    os.replace(tmp, str(cfg_path))
                except Exception:
                    shutil.move(tmp, str(cfg_path))
            except Exception:
                try:
                    if fd is not None:
                        os.close(fd)
                except Exception:
                    pass
                raise
        except Exception:
            try:
                if tmp and os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            raise


def get_active_provider_name(
    *,
    providers_config_path: Optional[str],
    resolve_config_path: Callable[[Optional[str]], Path],
    canonical_provider: Callable[[Optional[str]], str],
    lock: LockProtocol,
) -> Optional[str]:
    try:
        cfg_path = resolve_config_path(providers_config_path)
        bundled = is_bundled_providers_config(cfg_path)
        provider_overrides: dict[str, Any] = {}
        if bundled:
            try:
                from src.core.user_prefs import UserPrefs

                prefs = UserPrefs.load()
                selected = canonical_provider(prefs.selected_model_provider)
                if selected:
                    return selected
                raw_ov = prefs.data.get("providers")
                if isinstance(raw_ov, dict):
                    provider_overrides = raw_ov
            except Exception:
                pass
        with lock:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        providers: list[Any] = normalize_providers_payload(raw)
        for provider in providers:
            if not isinstance(provider, dict):
                continue
            key = canonical_provider(provider.get("name") or provider.get("type") or "")
            if bundled and key:
                ov = provider_overrides.get(key)
                if isinstance(ov, dict) and ov.get("active") is False:
                    continue
                if isinstance(ov, dict) and ov.get("active") is True:
                    return key
            if provider.get("active") is True and key:
                return key
    except Exception:
        pass
    return None


def normalize_provider_models(
    provider: Mapping[str, object],
    *,
    valid_str: Callable[[object], bool],
    canonical_provider: Callable[[Optional[str]], str],
) -> list[str]:
    out: list[str] = []
    if not provider or not isinstance(provider, dict):
        return out

    models_field = provider.get("models") or []
    if not isinstance(models_field, list):
        return out

    for model in models_field:
        if isinstance(model, dict):
            model_id = model.get("id") or model.get("key") or model.get("name") or model.get("model")
        elif isinstance(model, str):
            model_id = model
        else:
            continue

        if not model_id or not valid_str(model_id):
            continue

        out.append(str(model_id).strip())
    return out


def _provider_matches(entry: dict[str, Any], provider_id: str) -> bool:
    pid = provider_id.lower()
    name = str(entry.get("name") or "").lower()
    ptype = str(entry.get("type") or "").lower()
    return (
        name.replace(" ", "_") == pid
        or ptype.replace(" ", "_") == pid
        or name == pid
        or ptype == pid
    )


def load_provider_file(config_path: Optional[Path] = None) -> list[dict[str, Any]]:
    """Read a providers.json file and return flat internal entries.

    Only the nested ``{"providers": {<id>: {...}}}`` on-disk shape is
    accepted; legacy flat arrays are rejected via
    :func:`src.core.inference.provider_schema.normalize_providers_payload`.
    """
    from src.core.inference.provider_schema import load_providers_file

    path = Path(config_path) if config_path is not None else _BUNDLED_PROVIDERS_CONFIG
    if not path.exists():
        return []
    return load_providers_file(path)


def load_provider_credentials(
    provider_id: str, config_path: Optional[Path] = None
) -> dict[str, Any]:
    """Return stored credentials (api_key/base_url) for *provider_id*."""
    result: dict[str, Any] = {}
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        entry = prefs.data.get("providers", {}).get(provider_id.lower(), {})
        if isinstance(entry, dict):
            result.update(
                {k: entry[k] for k in ("api_key", "base_url") if k in entry and entry[k]}
            )
    except Exception:
        pass

    for entry in load_provider_file(config_path):
        if _provider_matches(entry, provider_id):
            for key in ("api_key", "base_url"):
                if key in entry and entry[key] and key not in result:
                    result[key] = entry[key]
            break
    return result


def load_all_credentials(config_path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Return all stored provider credentials keyed by normalised provider id."""
    result: dict[str, dict[str, Any]] = {}
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        for pid, entry in prefs.data.get("providers", {}).items():
            if not isinstance(entry, dict):
                continue
            creds = {
                k: entry[k] for k in ("api_key", "base_url") if k in entry and entry[k]
            }
            if creds:
                result[str(pid).lower()] = creds
    except Exception:
        pass

    for entry in load_provider_file(config_path):
        pid = str(entry.get("name") or entry.get("type") or "").lower().replace(" ", "_")
        creds = {k: entry[k] for k in ("api_key", "base_url") if k in entry and entry[k]}
        if pid and creds:
            result.setdefault(pid, {}).update(
                {k: v for k, v in creds.items() if k not in result[pid]}
            )
    return result
