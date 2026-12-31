"""The unenforced-sandbox warning: what it says must be true of the machine.

The warning fires when the environment asks for a sandbox (the level is
not ``off``) but no backend that confines is present.  A warning that
overstates or understates the confinement misinforms the one person who
can act on it:

- Linux without bwrap, macOS without an enforcing sandbox-exec: nothing
  confines the command — full user privileges, and bwrap is the way in.
- Windows: the Win32 Job Object backend confines the process tree (kill
  on close, UI/clipboard isolation, private temp, scrubbed environment)
  but not filesystem writes or the network.  The old text named only the
  Linux/macOS backends, advised "install bwrap", and claimed full user
  privileges for everything — the process tree is confined, and the
  Windows way to filesystem/network confinement is WSL2 bwrap delegation
  or a container, not bwrap on Windows itself.
- Windows with WSL2 bwrap delegation requested and runnable: the sandbox
  the operator asked for is in effect; there is nothing to warn about.
"""
from __future__ import annotations

import logging
import platform
from typing import Optional

logger = logging.getLogger(__name__)

_NO_BACKEND_TEXT = (
    "WARNING: CodingAgent sandbox requested but neither bwrap (Linux) nor "
    "sandbox-exec (macOS) is available. Shell commands will run with FULL "
    "USER PRIVILEGES. Set CODINGAGENT_SANDBOX_LEVEL=off to suppress this "
    "warning, or install bwrap to enable sandboxing."
)

_WINDOWS_JOB_OBJECT_TEXT = (
    "WARNING: CodingAgent sandbox requested; on Windows the Win32 Job "
    "Object backend confines the process tree (kill-on-close, "
    "UI/clipboard isolation, private temp, scrubbed environment) but NOT "
    "filesystem writes or the network — those run with FULL USER "
    "PRIVILEGES. For filesystem and network confinement set \"sandbox\": "
    "\"wsl\" in the user config (WSL2 with bubblewrap) or "
    "CODINGAGENT_WINDOWS_WSL_SANDBOX=1, or run inside WSL2/a container. "
    "Set CODINGAGENT_SANDBOX_LEVEL=off to suppress this warning."
)

_WINDOWS_NO_BACKEND_TEXT = (
    "WARNING: CodingAgent sandbox requested but no sandbox backend is "
    "available on this Windows host. Shell commands will run with FULL "
    "USER PRIVILEGES. Set CODINGAGENT_SANDBOX_LEVEL=off to suppress this "
    "warning, or install WSL2 with bubblewrap and set \"sandbox\": \"wsl\" "
    "to sandbox them."
)


def unenforced_sandbox_warning() -> Optional[str]:
    """The warning text true of this machine's backends, or None for silence.

    Fail-closed like the rest of the sandbox code: when a backend probe
    fails, the weaker state (nothing confines) is what the text claims.
    """
    if platform.system() != "Windows":
        return _NO_BACKEND_TEXT
    try:
        from src.tools._sandbox_windows import (
            windows_sandbox_available,
            windows_wsl_bwrap_available,
            windows_wsl_sandbox_requested,
        )

        if windows_wsl_sandbox_requested() and windows_wsl_bwrap_available():
            return None
        if windows_sandbox_available():
            return _WINDOWS_JOB_OBJECT_TEXT
        return _WINDOWS_NO_BACKEND_TEXT
    except Exception as exc:
        logger.debug(
            "sandbox_warning: Windows backend probe failed: %s", type(exc).__name__
        )
        return _WINDOWS_NO_BACKEND_TEXT


__all__ = ["unenforced_sandbox_warning"]
