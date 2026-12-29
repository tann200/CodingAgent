"""D10 / FA26-85: the Context-Aware Read Guard's whole-line cut.

When a blind whole-file read does not fit the room the read guard allows
(``_resolve_read_guard_limits`` in ``src/tools/_file_io.py``), the file
comes up to that room at whole lines — never as a fixed preview — and
the answer says which lines are there, how many there are and how to get
the next ones.  Extracted from ``_file_io.py`` so that module stays
within its size ratchet (935-line legacy ceiling).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

_READ_FILE_MAX_LINE = 2_000


def build_read_guard_cut(
    p: Path,
    path: str,
    all_lines: List[str],
    total_lines: int,
    total_chars: int,
    char_limit: int | None,
    line_limit: int | None,
) -> Dict[str, Any]:
    """The whole-line cut result for a file that does not fit the room.

    The content is a prefix of whole lines within the char room (and the
    line limit where there is one).  At least the first line always
    comes — a read that returns nothing is useless — truncated when a
    single line alone is wider than the room.  The caller must NOT mark
    the file read: a cut is not the file, and must not unlock a blind
    full-file overwrite.
    """
    room = char_limit if char_limit is not None else total_chars
    head = all_lines[: line_limit or total_lines]
    shown: List[str] = []
    used = 0
    for ln in head:
        if len(ln) > _READ_FILE_MAX_LINE:
            ln = ln[:_READ_FILE_MAX_LINE] + "… [line truncated]\n"
        if shown and used + len(ln) > room:
            break
        shown.append(ln)
        used += len(ln)
    k = len(shown)
    if k >= total_lines:
        # Every line came — the file only exceeded the room because long
        # lines were truncated.  Do not promise a next line that may not
        # exist; point at the raw-byte tool instead.
        hint = (
            f"All {total_lines} line(s) are shown; lines longer than "
            f"{_READ_FILE_MAX_LINE} characters are truncated ({total_chars} "
            f"chars total). Use grep to find text, or "
            f"read_file_chunk(path={path!r}, offset=...) for raw bytes."
        )
    else:
        hint = (
            f"File is large ({total_lines} lines, {total_chars} chars). "
            f"Lines 1-{k} are shown; the next lines start at {k + 1}: "
            f"read_file(path={path!r}, start_line={k + 1}, "
            f"end_line={min(total_lines, 2 * k)}). Or use grep."
        )
    return {
        "path": str(p),
        "status": "ok",
        "truncated_by_read_guard": True,
        "start_line": 1,
        "end_line": k,
        "total_lines": total_lines,
        "total_chars": total_chars,
        "content": "".join(shown),
        "hint": hint,
    }
