"""Compatibility wrappers around the bridge-owned core path resolver.

The real import and shadow handling live in ``_bridge_ui_services``; this
module keeps the historical helper names used by older TUI modules and tests.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType
from typing import Optional

from ._bridge_ui_services import BridgeUiServicesMixin

def load_core_paths_module() -> Optional[ModuleType]:
    """Load and return the real src.core.paths module, or None on failure.

    The module is registered in sys.modules under a stable fake name so
    repeated callers reuse the same module object.
    """
    try:
        return BridgeUiServicesMixin.load_core_paths_module()
    except Exception:
        return None


# Convenience wrappers that mirror the behaviour callers expect.  These
# prefer the real core.paths helpers when the module can be loaded and
# otherwise fall back to TUI-friendly legacy locations.


def get_data_dir() -> Path:
    mod = load_core_paths_module()
    if mod is not None:
        fn = getattr(mod, "get_data_dir", None)
        if callable(fn):
            return Path(fn())

    if os.name == "nt":
        return Path.home() / "AppData" / "Local" / "CodingAgent"
    return Path.home() / ".coding_agent"


def get_sessions_dir() -> Path:
    mod = load_core_paths_module()
    if mod is not None:
        fn = getattr(mod, "get_sessions_dir", None)
        if callable(fn):
            return Path(fn())

    if os.name == "nt":
        return Path.home() / "AppData" / "Local" / "CodingAgent" / "sessions"
    return Path.home() / ".coding_agent" / "sessions"


def get_config_dir() -> Path:
    # TUI config historically fell back to ~/.agent_tui when core was
    # unavailable; preserve that behaviour.
    mod = load_core_paths_module()
    if mod is not None:
        fn = getattr(mod, "get_config_dir", None)
        if callable(fn):
            return Path(fn())

    if os.name == "nt":
        return Path.home() / "AppData" / "Local" / "CodingAgent"
    return Path.home() / ".agent_tui"


def get_log_dir() -> Path:
    mod = load_core_paths_module()
    if mod is not None:
        fn = getattr(mod, "get_data_dir", None)
        if callable(fn):
            return Path(fn()) / "logs"

    if os.name == "nt":
        return Path.home() / "AppData" / "Local" / "CodingAgent" / "logs"
    return Path.home() / ".agent_tui" / "logs"
