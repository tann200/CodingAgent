"""The user's choice of a sandbox: ``"sandbox"`` in the user ``config.json`` (FA26-57).

``required``  the default: results count only from an enforcing sandbox.
``optional``  a computer without one, such as Windows, does without: checks run with the
              user's own rights and their results count.  A sandbox that exists is still used.
``wsl``       on Windows: run commands in WSL2 with bubblewrap.

Receipts stay honest: a result without a sandbox keeps ``sandbox_enforced: false``.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

KEY = "sandbox"
_CHOICES = ("required", "optional", "wsl")


def _user_value() -> Any:
    """Read from the user file only: a project has no say, also not a trusted one."""
    from src.core import config_loader

    config = config_loader._load_config_file(config_loader._resolve_user_config_path())
    return config.get(KEY) if isinstance(config, dict) else None


def sandbox_choice() -> str:
    """One of ``required``, ``optional`` and ``wsl``; anything unclear means ``required``."""
    try:
        value = _user_value()
    except Exception as exc:
        logger.debug("sandbox_setting: user config not readable: %s", type(exc).__name__)
        return "required"
    if value is None:
        return "required"
    if value in _CHOICES:
        return str(value)
    logger.warning('"sandbox" in the user config.json must be one of %s; using "required"', ", ".join(_CHOICES))
    return "required"


def counts_without_sandbox() -> bool:
    return sandbox_choice() == "optional"


__all__ = ["KEY", "counts_without_sandbox", "sandbox_choice"]
