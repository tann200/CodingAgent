"""Look at a source file without giving way to other work in between."""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def text_of(path: Path) -> Optional[str]:
    """The text of a small source file, or ``None``. Not awaited on purpose: between looking at a file and telling the
    server about it nothing else may run, or a query is answered from the text of before (seen 2026-12-29)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    except OSError:
        return None


def changed_at(path: Path) -> int:
    return path.stat().st_mtime_ns
