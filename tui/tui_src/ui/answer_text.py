"""Read code blocks and answer options out of an assistant message."""

from __future__ import annotations

import re
from typing import List

_FENCE = re.compile(r"^(?P<mark>`{3,}|~{3,})[^\n`]*\n(?P<code>.*?)^(?P=mark)[ \t]*$", re.M | re.S)
_OPTION = re.compile(r"^\s{0,3}(?:\*\*)?(\d{1,2})[.)](?:\*\*)?\s+(\S.*)$")
_MAX_OPTIONS = 9
_MAX_LINES_AFTER = 3


def code_blocks(text: str) -> List[str]:
    """Contents of the fenced code blocks, without the fences."""
    return [found["code"].rstrip("\n") for found in _FENCE.finditer(text)]


def answer_options(text: str) -> List[str]:
    """Options of a question at the end of *text*, or an empty list.

    Models often write "1. ... 2. ... Which one?" instead of calling
    ``ask_user``.  Only a list numbered 1, 2, 3 ... near the end counts, and only
    if the line before or after it asks a question; steps and summaries do not.
    """
    lines = [line for line in _FENCE.sub("", text).splitlines() if line.strip()]
    options: List[str] = []
    start = end = -1
    for index, line in enumerate(lines):
        found = _OPTION.match(line)
        if found and int(found[1]) == 1:
            options, start, end = [found[2]], index, index
        elif found and options and int(found[1]) == len(options) + 1 and end >= index - 1:
            options.append(found[2])
            end = index
        elif options and end == index - 1 and line.startswith(("   ", "\t")):
            end = index  # details below an option
    if not 2 <= len(options) <= _MAX_OPTIONS or len(lines) - 1 - end > _MAX_LINES_AFTER:
        return []
    around = ([lines[start - 1]] if start else []) + lines[end + 1:]
    if not any(line.rstrip(" *_").endswith("?") for line in around):
        return []
    return [re.sub(r"\*\*|`", "", option).strip() for option in options]


__all__ = ["answer_options", "code_blocks"]
