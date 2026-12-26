"""Put text on the system clipboard.

Textual only sends an escape sequence (OSC 52), which many terminals ignore.
So the platform's own clipboard program gets the text as well.  The program and
its arguments are fixed; the text goes in through stdin and is never executed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import List, Optional, Tuple

from .logging import get_logger

logger = get_logger("clipboard")


def _command() -> Optional[Tuple[List[str], str]]:
    """``(argv, encoding)`` of the clipboard program, or None."""
    if sys.platform == "win32":
        clip = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "clip.exe")
        # clip.exe reads UTF-16 with a byte order mark; other bytes are taken as
        # the old console code page, which breaks most non-English letters.
        return ([clip], "utf-16") if os.path.isfile(clip) else None
    if sys.platform == "darwin":
        return ["/usr/bin/pbcopy"], "utf-8"
    for needed, name, args in (
        ("WAYLAND_DISPLAY", "wl-copy", []),
        ("DISPLAY", "xclip", ["-selection", "clipboard"]),
        ("DISPLAY", "xsel", ["--clipboard", "--input"]),
    ):
        path = shutil.which(name) if os.environ.get(needed) else None
        if path:
            return [path, *args], "utf-8"
    return None


def copy_with_system_tool(text: str) -> bool:
    """True when the platform's clipboard program accepted *text*."""
    found = _command()
    if found is None:
        return False
    argv, encoding = found
    try:
        done = subprocess.run(  # noqa: S603 -- fixed program, text only through stdin
            argv, input=text.encode(encoding, errors="replace"), timeout=5, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("clipboard program failed: %s", type(exc).__name__)
        return False
    return done.returncode == 0


__all__ = ["copy_with_system_tool"]
