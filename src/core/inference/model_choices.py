"""The models that can be used now, for one list: loaded ones first, and what cannot be used last, with the reason."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from src.core.inference.own_providers import ServerAnswer, ask_server


@dataclass(frozen=True)
class ModelChoice:
    """One row. Without a *model* the provider cannot be used, and *note* says why."""

    provider: str
    label: str
    model: str
    note: str = ""
    own: bool = False


def _place(url: str) -> str:
    """The same for two addresses of one server."""
    parts = urlsplit(url if "://" in url else f"http://{url}")
    host = (parts.hostname or "").replace("localhost", "127.0.0.1")
    return f"{host}:{parts.port}{parts.path.rstrip('/').removesuffix('/v1')}"


def _entries() -> list[dict[str, Any]]:
    from src.core.inference.provider_config import apply_user_prefs_to_providers, canonical_provider_name, load_provider_file

    entries = apply_user_prefs_to_providers(load_provider_file(), canonical_provider_name)
    return [{**entry, "key": canonical_provider_name(str(entry.get("name") or entry.get("type") or ""))} for entry in entries]


def _asks(entry: dict[str, Any]) -> bool:
    """True for a server of the user: what it has is asked, not looked up in a list."""
    return bool(entry.get("base_url")) and str(entry.get("type") or "openai_compat") == "openai_compat"


def _one_per_place(entries: list[dict[str, Any]], current: str) -> list[dict[str, Any]]:
    """Several known names stand for the same address. The one in use counts, then one that the user added."""
    places: dict[str, dict[str, Any]] = {}
    for entry in sorted(entries, key=lambda e: (e["key"] != current, not e.get("own"), not e.get("active"))):
        places.setdefault(_place(str(entry["base_url"])), entry)
    return list(places.values())


def _why_not(key: str) -> str:
    """Why a service on the internet cannot be used; empty when it can."""
    from src.core.inference.model_discovery import provider_has_credentials

    if key == "github_copilot":
        from src.core.inference.adapters import github_copilot_auth

        return "" if github_copilot_auth.is_authenticated() else "needs a login"
    return "" if provider_has_credentials(key) else "needs an API key"


def _listed(entry: dict[str, Any]) -> list[str]:
    from src.core.inference.model_discovery import get_discovered_models, merge_models

    models = [str(name) for name in entry.get("models") or []]
    found = get_discovered_models(entry["key"])
    return merge_models(found, models) if found else models


def model_choices(current: str = "", *, ask: Callable[..., ServerAnswer] | None = ask_server) -> list[ModelChoice]:
    """Rows for the list. *ask* None answers at once, from what is stored; the servers are not asked then."""
    from src.core.inference.provider_config import load_provider_credentials

    entries = _entries()
    servers = _one_per_place([entry for entry in entries if _asks(entry)], current)
    usable: list[ModelChoice] = []
    rest: list[ModelChoice] = []

    def answer_of(entry: dict[str, Any]) -> ServerAnswer | None:
        key = str(load_provider_credentials(entry["key"]).get("api_key") or "")
        return ask(str(entry["base_url"]), key) if ask else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(answer_of, servers))
    for entry, answer in zip(servers, answers, strict=True):
        key, label, own = entry["key"], str(entry.get("name") or entry["key"]), bool(entry.get("own"))
        if answer is None:
            rest.append(ModelChoice(key, label, "", "asking the server ...", own))
        elif not answer.ok:
            rest.append(ModelChoice(key, label, "", answer.words, own))
        else:
            for model in sorted(answer.models, key=lambda name: not answer.sizes.get(name)):
                size = answer.sizes.get(model, 0)
                usable.append(ModelChoice(key, label, model, f"{size:,} tokens of context" if size else "", own))
    for entry in sorted((e for e in entries if not _asks(e)), key=lambda e: e["key"] != current):
        key, label = entry["key"], str(entry.get("name") or entry["key"])
        why = _why_not(key)
        if why:
            rest.append(ModelChoice(key, label, "", why))
        else:
            usable.extend(ModelChoice(key, label, model) for model in _listed(entry))
    return usable + rest
