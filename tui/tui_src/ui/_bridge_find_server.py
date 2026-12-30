"""The chosen server on this computer does not answer: find the one that runs, use it, and say so (TUI-25)."""

from __future__ import annotations

import os
from typing import Any

from .logging import get_logger

logger = get_logger("bridge")


def look_for_a_server(bridge: Any) -> None:
    """On the thread pool. Changes nothing while the chosen server answers, or when it is not on this computer."""
    if os.getenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES") == "1":
        return
    from src.core.inference.find_server import find_servers, model_on, the_one
    from src.core.inference.llm_manager import get_provider_manager
    from src.core.inference.local_setup import is_loopback_url
    from src.core.inference.own_providers import ask_server, same_server
    from src.core.user_prefs import UserPrefs

    manager = get_provider_manager()
    adapter, provider = manager.get_active_adapter(), str(manager.get_active_provider_name() or "")
    entry = getattr(adapter, "provider", None)
    address = str((entry if isinstance(entry, dict) else {}).get("base_url") or "")
    if not is_loopback_url(address):
        return
    answer = ask_server(address)
    if answer.ok or answer.can_wait or answer.base_url:
        return  # it answers; a missing key or model is another matter
    wanted = str(getattr(adapter, "default_model", "") or "")
    found = [server for server in find_servers() if not same_server(server.base_url, address)]
    bridge._schedule_callback(_silent, bridge, provider)
    where = f"{provider} does not answer at {address}."
    if not found:
        return bridge._schedule_callback(_tell, bridge, f"{where} No other model server runs on this computer. Start it, or press F2.")
    server = the_one(found, wanted)
    model = model_on(server, wanted) if server else ""
    key = (server.provider or provider) if server else ""
    stored = UserPrefs.load().data.get("providers", {}).get(key)
    has_key = isinstance(stored, dict) and bool(stored.get("api_key"))  # a key stays with its server
    if server is None or not model or has_key or manager.get_provider(key) is None:
        there = ", ".join(f"{one.base_url} ({', '.join(one.models[:3])})" for one in found)
        return bridge._schedule_callback(_tell, bridge, f"{where} Found on this computer: {there}. Press F2 to choose or add one.")
    bridge._schedule_callback(_use, bridge, key, model, server.base_url, address, provider)


def _silent(bridge: Any, provider: str) -> None:
    from .calm_view import is_in_use

    if is_in_use(bridge.app, provider):
        bridge.app._update_provider_status_widgets(provider, "disconnected")


def _tell(bridge: Any, words: str) -> None:
    bridge.app.notify(words, severity="warning", timeout=20, markup=False)


def _use(bridge: Any, key: str, model: str, address: str, before: str, provider: str) -> None:
    from src.core.inference.llm_manager import get_provider_manager

    if getattr(bridge, "_agent_running", False) or str(get_provider_manager().get_active_provider_name() or "") != provider:
        return  # a task runs, or the user chose another server while this one was looked for
    try:
        bridge.save_provider_edits([(key, "", address)])
    except Exception as exc:  # noqa: BLE001 -- a broken settings file: say what was found
        logger.warning("the found server could not be saved: %s", type(exc).__name__)
        return _tell(bridge, f"Found {key} at {address}, but the settings could not be saved.")
    bridge.apply_provider_runtime_settings([(key, "", address)])
    app = bridge.app
    app._settings.remember_endpoint(key, address)
    app._use_model(key, model)
    app._update_provider_status_widgets(key, "model_ready")
    _tell(bridge, f"{provider} does not answer at {before}. Found {key} with {model} at {address} and use it now. F2 changes it.")
