"""Servers that the user added: any program or service that speaks the OpenAI protocol.

They stand in the preferences of the user beside the changes to the known servers, marked with ``own``, and never in a
project or in the list that comes with CodingAgent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

_TIMEOUT_S = 6
_MOST_MODELS = 500
_NAME = re.compile(r"[a-z0-9][a-z0-9_.]{0,39}")


def own_entries(overrides: Mapping[str, Any], known: set[str]) -> list[dict[str, Any]]:
    """The added servers in the form of the provider list; one that hides a known server is left out."""
    entries = []
    for key, value in overrides.items():
        if not isinstance(value, dict) or value.get("own") is not True or key in known or not value.get("base_url"):
            continue
        models = [str(name) for name in value.get("models") or [] if str(name).strip()]
        entry: dict[str, Any] = {
            "name": key, "type": "openai_compat", "base_url": value["base_url"], "models": models, "own": True, "active": False,
            "supports_native_tools": True, "skip_functions_compat": True,
        }
        if models:
            entry["default_model"] = models[0]
        for extra in ("api_key", "model_context_limits", "policy_tier", "model_policy_tiers"):
            if value.get(extra):
                entry[extra] = value[extra]
        entries.append(entry)
    return entries


def key_for(name: str) -> str:
    """The key of a server called *name*; empty when the name cannot be used."""
    from src.core.inference.provider_config import canonical_provider_name

    key = canonical_provider_name(name)
    return key if _NAME.fullmatch(key) else ""


def known_providers() -> set[str]:
    from src.core.inference.provider_config import canonical_provider_name, load_provider_file

    return {canonical_provider_name(str(entry.get("name") or entry.get("type") or "")) for entry in load_provider_file()}


def save_own(name: str, base_url: str, api_key: str, models: list[str], *, replaces: str = "") -> str:
    """Store a server and answer with its key. ``api_key`` empty keeps the one of *replaces*. Raises ValueError with words for the user.
    S8 review, point 2: through the one locked read-modify-write — the
    server, key and address are applied to the file's fresh content."""
    from src.core.user_prefs import update_prefs

    key = key_for(name)
    if not key:
        raise ValueError("Choose a name with letters, digits, - or _ (at most 40).")
    if key in known_providers():
        raise ValueError(f"{key} is a known server already. Change its address in the settings, or choose another name.")

    def _apply(data: dict) -> dict:
        providers = data.setdefault("providers", {})
        if key != replaces and isinstance(providers.get(key), dict) and providers[key].get("own"):
            raise ValueError(f"You have a server called {key} already.")
        entry = dict(providers.pop(replaces, None) or {}) if replaces else {}
        if not same_server(base_url, str(entry.get("base_url") or base_url)):
            entry.pop("api_key", None)  # a key belongs to its server and is not sent to another one
        entry.update(own=True, base_url=base_url, models=models[:_MOST_MODELS])
        if api_key:
            entry["api_key"] = api_key
        providers[key] = entry
        if replaces and data.get("selected_model_provider") == replaces:
            data["selected_model_provider"] = key
        return data

    update_prefs(_apply, strict=True)
    return key


def own_server(key: str) -> dict[str, Any]:
    """Address of a server that the user added, and whether a key is stored; never the key."""
    from src.core.user_prefs import UserPrefs

    entry = UserPrefs.load().data.get("providers", {}).get(key)
    if not isinstance(entry, dict) or entry.get("own") is not True:
        return {}
    return {"base_url": str(entry.get("base_url") or ""), "has_key": bool(entry.get("api_key"))}


def remove_own(key: str) -> None:
    from src.core.user_prefs import update_prefs

    def _apply(data: dict) -> dict:
        entry = (data.get("providers") or {}).get(key)
        if not isinstance(entry, dict) or entry.get("own") is not True:
            raise ValueError(f"{key} comes with CodingAgent and cannot be removed.")
        del data["providers"][key]
        if data.get("selected_model_provider") == key:
            data["selected_model_provider"] = None
            data["selected_model_name"] = None
        return data

    update_prefs(_apply, strict=True)


def context_limits(provider: str) -> dict[str, int]:
    from src.core.user_prefs import UserPrefs

    entry = UserPrefs.load().data.get("providers", {}).get(provider)
    limits = entry.get("model_context_limits") if isinstance(entry, dict) else None
    return {str(name): size for name, size in (limits or {}).items() if isinstance(size, int) and size > 0}


def save_context_limit(provider: str, model: str, limit: int) -> None:
    """Use at most *limit* tokens of the context of *model*; 0 means all that the server has.
    S8 review, point 2: through the one locked read-modify-write."""
    from src.core.user_prefs import update_prefs

    def _apply(data: dict) -> dict:
        entry = data.setdefault("providers", {}).setdefault(provider, {})
        limits = {
            name: size
            for name, size in (entry.get("model_context_limits") or {}).items()
            if name != model
        }
        if limit > 0:
            limits[model] = limit
        entry["model_context_limits"] = limits
        return data

    update_prefs(_apply, strict=True)


@dataclass(frozen=True)
class ServerAnswer:
    """What a server said when it was asked for its models; *words* are for the user."""

    ok: bool
    words: str
    base_url: str = ""
    models: list[str] = field(default_factory=list)
    sizes: dict[str, int] = field(default_factory=dict)  # context of a loaded model, where the server says it
    can_wait: bool = False  # the address is right, so it can be stored before a model is loaded


def _addresses(address: str) -> list[str]:
    """What the user may have meant: with and without ``http://`` and ``/v1``."""
    address = address.strip().rstrip("/")
    for end in ("/chat/completions", "/models"):
        address = address.removesuffix(end)
    if "://" not in address:
        address = f"http://{address}"
    try:
        url = urlsplit(address)
        if url.scheme not in ("http", "https") or not url.hostname or url.port == 0 or url.username or url.query or url.fragment:
            return []
    except ValueError:
        return []
    if re.search(r"[\s\\\x00-\x1f]", address):
        return []
    return [address] if address.endswith("/v1") else [f"{address}/v1", address]


def same_server(one: str, other: str) -> bool:
    """True for the same scheme, host and port, so that a stored key may be sent there."""
    first, second = _addresses(one), _addresses(other)
    return bool(first and second) and urlsplit(first[0])[:2] == urlsplit(second[0])[:2]


def ask_server(address: str, api_key: str = "", get: Callable[..., Any] | None = None) -> ServerAnswer:
    """Ask for the list of models. Sends nothing but the key, and follows no redirect with it."""
    import requests

    from src.core.inference.model_discovery import sanitize_model_ids
    from src.core.inference.server_context import size_from_row

    fetch = get or requests.get
    tried = _addresses(address)
    if not tried:
        return ServerAnswer(False, "This is no address of a server. Example: http://127.0.0.1:8080/v1")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    words = ""
    for base in tried:
        try:
            answer = fetch(f"{base}/models", headers=headers, timeout=_TIMEOUT_S, allow_redirects=False)
        except requests.exceptions.SSLError:
            return ServerAnswer(False, "The certificate of the server is not trusted by this computer.")
        except requests.exceptions.Timeout:
            return ServerAnswer(False, f"No answer from {base} in {_TIMEOUT_S} seconds. Is the server running?")
        except requests.exceptions.RequestException:
            return ServerAnswer(False, f"Nothing answers at {base}. Is it running?")
        if answer.status_code in (401, 403):
            return ServerAnswer(False, "The server refused the key." if api_key else "The server wants an API key.", base)
        if answer.status_code != 200:
            words = words or f"The server answers, but has no list of models there (HTTP {answer.status_code}). Check the address."
            continue
        try:
            body = answer.json()
            rows = body.get("data") if isinstance(body, dict) else body
            rows = [row for row in list(rows or []) if isinstance(row, dict)]
            models = sanitize_model_ids([str(row.get("id") or "") for row in rows], limit=_MOST_MODELS)
        except (ValueError, TypeError, AttributeError):
            words = "Something answers there, but it does not speak the OpenAI protocol."
            continue
        if not models:
            return ServerAnswer(False, "The server works, but no model is loaded.", base, can_wait=True)
        named = ", ".join(models[:3]) + (f" and {len(models) - 3} more" if len(models) > 3 else "")
        sizes = {str(row.get("id") or "").strip(): size_from_row(row) for row in rows}
        return ServerAnswer(True, f"It works. Models: {named}", base, models, sizes)
    return ServerAnswer(False, words)
