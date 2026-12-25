"""
Atomic read/write for src/config/providers.json (§13).
Stores user-configured API keys and base URLs per provider.
Writes via tempfile + os.replace so the file is never in a half-written state.

providers.json format
---------------------
The file is a **top-level list** of provider dicts, e.g.::

    [
      {"name": "llama_server", "type": "openai_compat", "base_url": "...", ...},
      {"name": "GitHub Copilot", "type": "github_copilot", ...}
    ]

Credentials (api_key, base_url) are merged directly into each provider's dict
entry.  Provider lookup is done by matching ``provider_id`` against
``name.lower().replace(" ", "_")`` **or** ``type`` (both normalised).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Optional

try:
    from ._bridge_ui_services import BridgeUiServicesMixin as _BridgeServices
except Exception:
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin as _BridgeServices

try:
    from tui.tui_src.ui.logging import get_logger
except Exception:
    try:
        from .logging import get_logger
    except Exception:
        import logging

        def get_logger(name: str = "app") -> logging.Logger:
            return logging.getLogger(name)


logger = get_logger("config_writer")

# __file__ = tui/src/ui/config_writer.py → parents[3] = project root
CONFIG_PATH = Path(__file__).resolve().parents[3] / "src" / "config" / "providers.json"


def _load() -> list:
    """Return providers.json contents as a list of dicts."""
    return _BridgeServices.load_provider_file(CONFIG_PATH)


def _atomic_write(data: list) -> None:
    """Atomically persist the providers file through the bridge boundary."""
    _BridgeServices.write_provider_file(CONFIG_PATH, data)
    logger.info("providers.json written atomically (%s)", CONFIG_PATH)


def save_provider_credentials(
    provider_id: str,
    api_key: str,
    base_url: Optional[str] = None,
) -> None:
    """Persist API key (and optional base_url) through the bridge boundary."""
    _BridgeServices.save_provider_credentials(provider_id, api_key, base_url)


def load_provider_credentials(provider_id: str) -> dict:
    """Return stored credentials for provider_id, or empty dict."""
    return _BridgeServices.load_provider_credentials(provider_id, CONFIG_PATH)


def load_all_credentials() -> dict[str, dict]:
    """Return all stored provider credentials keyed by normalised provider id."""
    return _BridgeServices.load_all_credentials(CONFIG_PATH)


def _user_config_path() -> Path:
    """Resolve the user-level config.json (the core config chain's user layer).

    Goes through the bridge boundary (``BridgeUiServicesMixin.get_config_dir``
    → core ``src.core.paths``); direct ``src.*`` imports are forbidden in TUI
    presentation modules (boundary guard).
    """
    return _BridgeServices.get_config_dir() / "config.json"


def save_user_config_updates(updates: dict) -> bool:
    """Atomically merge *updates* into the user-level config.json.

    TG-8: canonical persistence for runtime-behavior keys the core config
    chain reads (``load_merged_config`` → bridge AUTO-02 applies them before
    each run). The TUI settings.json (SettingsStore) keeps the display mirror
    for prefills. Write-through via tempfile + ``os.replace``, matching this
    module's never-half-written-state guarantee. Returns True on success;
    failures are logged and reported as False (callers fail the save).
    """
    pending: Optional[Path] = None
    try:
        path = _user_config_path()
        data: dict = {}
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as f:
            pending = Path(f.name)
            json.dump({**data, **updates}, f, indent=2)
        pending.replace(path)
        pending = None
        logger.info("user config.json updated atomically (%s)", path)
        return True
    except Exception:
        logger.error("failed to persist user config updates", exc_info=True)
        return False
    finally:
        if pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                pass
