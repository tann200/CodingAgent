"""FA26-13: pre-edit baseline access for verification security findings.

The step journal (rollback manager) holds the pre-edit content of every
file written during the step -- preflight captures preimages BEFORE the
write dispatches, and a failed capture blocks the write (fail closed).
This module reads that journal so the security scanner can classify
findings:

  * a SAST finding is *old* when the same rule fired on the same code
    line -- by CONTENT, never by line number -- in the pre-edit content
    with at least as many occurrences (a second identical copy is new);
  * old findings are reported but do not block;
  * secrets always block and never take part in the baseline;
  * a file without usable baseline content (new file, missing snapshot,
    directory entry, unparseable text) blocks everything.

The journal reader is duck-typed on purpose: it reads plain attributes
(``_step_snapshot_id`` / ``_current_snapshot_id`` on the orchestrator,
``snapshots`` / ``snapshot_dir`` on the rollback manager) so the
security layer imports nothing from orchestration.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DIRECTORY_MARKER = "__DIRECTORY__"

LineKey = Tuple[str, str]  # (rule_id, stripped code-line content)


def normalize_rel_key(path: str) -> str:
    """Canonical workspace-relative key: POSIX separators, no leading ./."""
    s = str(path).replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def workspace_key(path: str, workdir: Any) -> Optional[str]:
    """Journal key for *path*; None when it lies outside *workdir*.

    Session files are recorded as resolved ABSOLUTE paths, while the journal
    and the scanner use workspace-relative keys.
    """
    if not Path(path).is_absolute() or workdir is None:
        return normalize_rel_key(path)
    try:
        relative = Path(path).resolve().relative_to(Path(workdir).resolve())
    except (OSError, ValueError):
        return None
    return normalize_rel_key(str(relative))


def line_text(text: str, line_no: int) -> str:
    """Stripped content of 1-based line *line_no*; "" when out of range.

    FA26-13 compares findings by line CONTENT, never by line number.
    """
    try:
        return text.splitlines()[line_no - 1].strip()
    except (IndexError, ValueError):
        return ""


def baseline_counts_for_text(text: str, rel_path: str,
                             suffix: str) -> Optional[Counter]:
    """Rescan pre-edit text with the SAME rules; count (rule, line content).

    Secrets are deliberately not rescanned: they always block and never
    take part in the baseline.  Returns None for unparseable baseline
    text -- the caller then blocks everything (fail closed).
    """
    # Lazy: static_scanner imports this module at top level; importing it
    # back at module load would be a cycle.
    from src.core.security.static_scanner import (
        _scan_polyglot_sast,
        _scan_python_ast,
    )

    try:
        hits = (
            _scan_python_ast(text, rel_path, require_parse=True)
            if suffix == ".py"
            else _scan_polyglot_sast(text, rel_path, suffix)
        )
    except SyntaxError:
        return None
    return Counter(
        (hit.rule_id, line_text(text, hit.line)) for hit in hits
    )


def _entry_field(entry: Any, name: str, default: Any = None) -> Any:
    """Read *name* from a FileSnapshot object or a journal dict entry."""
    if isinstance(entry, dict):
        return entry.get(name, default)
    return getattr(entry, name, default)


def _journal_entries(rb: Any, snap_id: str) -> Optional[List[Any]]:
    """Snapshot entries for *snap_id*: memory first, disk journal second."""
    snapshots = getattr(rb, "snapshots", None)
    entries = snapshots.get(snap_id) if isinstance(snapshots, dict) else None
    if entries is not None:
        return entries if isinstance(entries, list) else None
    snapshot_dir = getattr(rb, "snapshot_dir", None)
    if snapshot_dir is None:
        return None
    try:
        path = Path(snapshot_dir) / f"{snap_id}.json"
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("snapshot_id") != snap_id or not isinstance(data.get("files"), list):
            return None
        return data["files"]
    except (OSError, ValueError, TypeError):
        return None


def _active_entries(orch: Any) -> Optional[List[Any]]:
    """Journal entries of the active step transaction, or None."""
    snap_id = (getattr(orch, "_step_snapshot_id", None)
               or getattr(orch, "_current_snapshot_id", None))
    rb = getattr(orch, "rollback_manager", None)
    if not isinstance(snap_id, str) or not snap_id or rb is None:
        return None
    return _journal_entries(rb, snap_id)


def journal_entries_for_session(orch: Any) -> Dict[str, Dict[str, Any]]:
    """First pre-edit entry per path: ``{key: {exists, content, encoding}}``."""
    out: Dict[str, Dict[str, Any]] = {}
    for entry in _active_entries(orch) or []:
        path = _entry_field(entry, "path")
        if isinstance(path, str):
            out.setdefault(normalize_rel_key(path), {
                "exists": _entry_field(entry, "exists", True) is True,
                "content": _entry_field(entry, "content"),
                "encoding": _entry_field(entry, "encoding", "utf-8"),
            })
    return out


def preimage_texts(orch: Any, paths: Sequence[str]) -> Dict[str, Optional[str]]:
    """Pre-edit content per requested path from the active step journal.

    Returns ``{normalized_rel_path: text_or_None}``.  ``None`` (or a
    missing key) means "no earlier content": the caller must block every
    finding for that file.  No active transaction -> empty dict ->
    everything blocks (fail closed).  Absolute paths inside the workspace are
    mapped to journal keys; paths outside it get no baseline.
    """
    entries = _active_entries(orch)
    if entries is None:
        return {}
    root = getattr(getattr(orch, "rollback_manager", None), "workdir", None)
    keys = (workspace_key(p, root) for p in paths if isinstance(p, str) and p)
    wanted = {key for key in keys if key is not None}
    out: Dict[str, Optional[str]] = {}
    seen: set[str] = set()
    for entry in entries:
        path = _entry_field(entry, "path")
        if not isinstance(path, str):
            continue
        key = normalize_rel_key(path)
        if key not in wanted or key in seen:
            continue  # first preimage wins (capture keeps it; dedupe here too)
        seen.add(key)
        content = _entry_field(entry, "content")
        exists = _entry_field(entry, "exists", True)
        if not exists or not isinstance(content, str) or content == DIRECTORY_MARKER:
            out[key] = None
            continue
        out[key] = content
    for key in wanted - seen:
        out[key] = None  # requested path absent from the journal: no baseline
    return out


__all__ = [
    "DIRECTORY_MARKER",
    "baseline_counts_for_text",
    "journal_entries_for_session",
    "line_text",
    "normalize_rel_key",
    "preimage_texts",
    "workspace_key",
]
