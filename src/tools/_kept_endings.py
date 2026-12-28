"""Rewriting a whole file keeps its line endings and its last line break (FA26-67).

A model does not see either.  The last line break is often lost on the way through a tool
call, and a file with CRLF came back with LF, so every line of it counted as changed.
"""

from __future__ import annotations

from pathlib import Path


def with_endings_of(path: Path, content: str) -> str:
    """*content* with the endings that the file at *path* has now."""
    try:
        old = path.read_bytes()
    except OSError:
        return content
    if not old or not content or b"\0" in old:
        return content
    if not content.endswith(("\n", "\r")) and old.endswith(b"\n"):
        content += "\n"
    # A file with mixed endings, or content that brings its own, is left alone.
    if "\r" not in content and old.count(b"\n") == old.count(b"\r\n") > 0:
        content = content.replace("\n", "\r\n")
    return content


__all__ = ["with_endings_of"]
