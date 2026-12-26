"""Output that works in every terminal, pipe and file."""

from __future__ import annotations

import contextlib
import os
import sys
from typing import Dict, Optional
from urllib.parse import urlsplit

_CODES = {
    "reset": "0", "bold": "1", "dim": "2", "red": "31", "green": "32",
    "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36",
}


def prepare_output() -> None:
    """Never crash on a character that the output encoding does not have.

    On Windows, piped output uses the old code page (for example cp1257), which
    has no check mark or arrow.  Pipes and files get UTF-8 there, unless
    PYTHONIOENCODING says otherwise; what still does not fit becomes "?".
    """
    for stream in (sys.stdout, sys.stderr):
        change = getattr(stream, "reconfigure", None)
        if change is None:
            continue
        with contextlib.suppress(OSError, ValueError):
            if sys.platform == "win32" and not stream.isatty() and not os.environ.get("PYTHONIOENCODING"):
                change(encoding="utf-8")
            change(errors="replace")


def use_color() -> bool:
    """Colors only for a person looking at a terminal (https://no-color.org)."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    try:
        return bool(sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def colors() -> Dict[str, str]:
    """ANSI codes by name; empty strings when colors are off."""
    enabled = use_color()
    return {name: f"\033[{code}m" if enabled else "" for name, code in _CODES.items()}


def unreachable_server(base_url: object, provider: object = "") -> Optional[str]:
    """A message when nothing listens at *base_url*, else None."""
    import socket

    try:
        parts = urlsplit(str(base_url or ""))
        host = parts.hostname
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return None
    if not host:
        return None
    try:
        with socket.create_connection((host, port), timeout=2):
            return None
    except OSError:
        name = f" ({provider})" if provider else ""
        return (
            f"Cannot reach the model server{name} at {parts.scheme}://{host}:{port}. "
            "Start it, or check your setup with: codingagent doctor"
        )


__all__ = ["colors", "prepare_output", "unreachable_server", "use_color"]
