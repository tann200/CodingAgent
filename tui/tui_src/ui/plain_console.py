"""Clean characters in consoles with a small font.

The classic Windows console and the text console of Linux draw "?" or a box for every character their font lacks, such as
round corners, ticks and arrows. The text is translated on its way to the screen, so no widget has to know about it.
Other terminals stay as they are.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Mapping

_GROUPS = {
    "╭┏": "┌", "╮┓": "┐", "╰┗": "└", "╯┛": "┘", "━╌┄╍▔▁▂▃⎯": "─", "┃▏▎▍▕╏": "│",
    "▊▋▉▖▘▙▛": "▌", "▗▝▜▟": "▐", "▅▆▇": "▄", "▶▸►⏵↳": ">", "◀◂↩": "<", "▼▾↓": "v", "▲▴↑": "^", "△⚠": "!", "●◉": "•", "○⊙⭘": "o",
    "◇◈✱⚙⟳↻": "*", "✓✔": "+", "✗✘×": "x", "…": ".", "—–−": "-", "“”": '"', "‘’": "'",
}
_TABLE: dict[int, str] = {ord(char): plain for chars, plain in _GROUPS.items() for char in chars}
_TABLE.update({code: "*" for code in range(0x2801, 0x2900)})  # the turning wheel
_TABLE[ord("➕")] = "+ "  # two columns wide


def needed(env: Mapping[str, str] | None = None, platform: str = sys.platform) -> bool:
    """True in a classic console. ``CODINGAGENT_PLAIN_CHARS`` (1 or 0) decides otherwise."""
    env = os.environ if env is None else env
    choice = env.get("CODINGAGENT_PLAIN_CHARS", "")
    if choice in ("0", "1"):
        return choice == "1"
    if env.get("TERM", "") in ("linux", "vt100", "vt220", "cons25"):
        return True
    modern = ("WT_SESSION", "TERM_PROGRAM", "ConEmuANSI", "WEZTERM_PANE", "ALACRITTY_WINDOW_ID", "TERM")
    return platform == "win32" and not any(env.get(name) for name in modern)


def plain(text: str) -> str:
    return text if text.isascii() else text.translate(_TABLE)


def driver_for(app_class: Any) -> Any:
    """The driver of Textual that writes plain characters, or None for the usual one."""
    if not needed():
        return None
    base = app_class.get_driver_class(app_class)

    class PlainDriver(base):  # type: ignore[misc, valid-type]
        def write(self, data: str) -> None:
            super().write(plain(data))

    return PlainDriver
