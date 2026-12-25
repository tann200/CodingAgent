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
