"""
Guardrails module for file safety.

Provides read-before-write enforcement to prevent the agent from
writing to files it has never read, which would cause hallucinated
edits and corrupted files.
"""

import contextvars
import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Dict, Set, Any, Optional

logger = logging.getLogger(__name__)

# Two-level read tracking for correctness across threading models:
#
# 1. ContextVar — works correctly in same-context async chains and in Python 3.12+
#    run_in_executor (which copies context to executor threads).
# 2. Global session set (Lock-protected) — visible from ANY thread, ensuring that
#    a read_file call in one executor thread is always visible to a write_file call
#    in another executor thread (relevant in Python 3.11 where run_in_executor does
#    NOT propagate ContextVar state).
#
# Both are reset by reset_guardrail_state() on each new task.

_read_files_var: contextvars.ContextVar[Set[str]] = contextvars.ContextVar(
    "guardrail_read_files"
)
_ACTIVE_ORCHESTRATOR_VAR: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "_active_orchestrator", default=None
)
_global_read_files: Set[str] = set()
_global_lock = threading.Lock()


def _get_ctx_read_files() -> Set[str]:
    """Return the ContextVar-backed set, creating it if needed."""
    try:
        return _read_files_var.get()
    except LookupError:
        s: Set[str] = set()
        _read_files_var.set(s)
        return s


def _file_version(path: str) -> tuple[int, ...] | None:
    try:
        info = Path(path).stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _content_id(path: str) -> str | None:
    """Digest of a file's bytes; ``None`` for folders and files over 8 MiB."""
    target = Path(path)
    try:
        if not target.is_file() or target.stat().st_size > 8 * 1024 * 1024:
            return None
        return hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError:
        return None


def remember_file_version(orch: Any, path: str, *, written: bool = False) -> None:
    """Tie session knowledge to the version seen at a successful read or mutation.

    A write into a file with changes the model has not seen does not make them known.
    A successful write also credits the file as authored (D2): the pipeline
    calls this with ``written=True`` at the one place it records a
    successful file-tool write, and only those paths count as known
    content — a command's touch of a file does not.
    """
    if written:
        authored = getattr(orch, "_session_authored_files", None)
        if isinstance(authored, set):
            authored.add(path)
    unseen = getattr(orch, "_unseen_changes", None)
    if isinstance(unseen, set) and path in unseen:
        if written and Path(path).exists():
            return
        unseen.discard(path)
    if not isinstance(getattr(orch, "_known_file_versions", None), dict):
        orch._known_file_versions = {}
    try:
        orch._known_file_versions[path] = (_file_version(path), _content_id(path))
    except OSError:
        orch._known_file_versions[path] = (None, None)


def version_matches(orch: Any, path: str) -> bool:
    versions = getattr(orch, "_known_file_versions", None)
    if not isinstance(versions, dict) or path not in versions:
        # Older session state may contain only the read/written path sets.
        remember_file_version(orch, path)
    version, content = orch._known_file_versions[path]
    try:
        if version == _file_version(path):
            return True
    except OSError:
        return False
    # A file that was only touched or written again with the same bytes is still known.
    return content is not None and content == _content_id(path)


def note_unseen_change(orch: Any, path: str) -> None:
    """*path* changed outside the session; only a read makes the new content known."""
    if not isinstance(getattr(orch, "_unseen_changes", None), set):
        orch._unseen_changes = set()
    orch._unseen_changes.add(path)


def known_in_session(orch: Any, path: str) -> bool:
    """The session read or made *path*, whatever happened to the file since.

    Made means a successful file tool wrote it (D2): a command's touch of
    the file is in ``_session_modified_files`` but not here.  An
    orchestrator without the authored set (old state, stubs) falls back to
    the modified set, as before.
    """
    if path in (getattr(orch, "_session_read_files", None) or ()):
        return True
    authored = getattr(orch, "_session_authored_files", None)
    if authored is None:
        authored = getattr(orch, "_session_modified_files", None)
    return path in (authored or ())


def mark_file_read(path: str) -> None:
    """Mark a file as read. Called by read_file/read_file_chunk on success.

    When running inside an Orchestrator (``_ACTIVE_ORCHESTRATOR_VAR`` set),
    tracks reads strictly on that orchestrator's ``_session_read_files`` set
    to prevent cross-session bleed. Falls back to the ContextVar + global set
    for standalone direct tool invocations.

    Args:
        path: The resolved absolute path of the file that was read.
    """
    p = str(path)
    active_orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
    orch_reads = getattr(active_orch, "_session_read_files", None) if active_orch is not None else None
    with _global_lock:
        if isinstance(orch_reads, set):
            remember_file_version(active_orch, p)
            orch_reads.add(p)
        else:
            _get_ctx_read_files().add(p)
            _global_read_files.add(p)


def check_read_before_write(path: str, workdir: Optional[str] = None) -> Dict[str, Any]:
    """Check that a file was read before allowing a write.

    When running inside an Orchestrator, checks only that orchestrator's
    ``_session_read_files`` (no cross-session bleed).  Files the session
    itself made — its file tools wrote them (``_session_authored_files``,
    D2) — count as known content: the agent produced the current bytes, so
    a prior read cannot add knowledge (faceoff evidence 2026-12-26,
    click-3362 CA cell).  Otherwise checks the ContextVar and global sets
    under ``_global_lock``.

    A folder is known by its files: every file inside it must have been
    read or made by the session, under the same knowledge and version
    rules as a file (FA26-55 — a folder itself can never be read, so
    answering "you must read it first" on a folder blocked forever).  An
    empty folder is known; on a violation the error says the path is a
    folder and names up to ten files the session does not know.

    Args:
        path: The path of the file to write (resolved or relative).
        workdir: Optional working directory anchor for resolving relative paths.

    Returns:
        Empty dict if OK, or {"error": "...", "requires_read_first": True} on violation.
    """
    if workdir and not Path(path).is_absolute():
        p = str((Path(workdir) / path).resolve())
    else:
        p = str(Path(path).resolve())

    active_orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
    orch_reads = getattr(active_orch, "_session_read_files", None) if active_orch is not None else None
    orch_writes = (
        getattr(active_orch, "_session_authored_files", None)
        if active_orch is not None
        else None
    )
    if active_orch is not None and orch_writes is None:
        # An orchestrator without the authored set (old state, stubs) keeps
        # the old behaviour: every modified file counts.
        orch_writes = getattr(active_orch, "_session_modified_files", None)
    # Perform existence check and set membership together inside _global_lock.
    with _global_lock:
        if isinstance(orch_reads, set):
            known_written = (
                orch_writes
                if isinstance(orch_writes, (set, frozenset, list, tuple))
                else ()
            )
        else:
            known_written = ()
        if Path(p).is_dir():
            # FA26-55: a folder can never be read; it is known by its files.
            unknown: list[str] = []
            for current, folders, names in os.walk(p):
                folders[:] = sorted(folders)
                for fname in sorted(names):
                    cp = str((Path(current) / fname).resolve())
                    if isinstance(orch_reads, set):
                        known = (
                            (cp in orch_reads)
                            or (cp in _get_ctx_read_files())
                            or (cp in known_written)
                        ) and version_matches(active_orch, cp)
                    else:
                        known = (cp in _get_ctx_read_files()) or (cp in _global_read_files)
                    if not known:
                        unknown.append(cp)
            if unknown:
                shown = ", ".join(unknown[:10])
                if len(unknown) > 10:
                    shown = f"{shown}, and {len(unknown) - 10} more"
                return {
                    "error": (
                        f"'{p}' is a folder, not a file. The session has not read "
                        f"or made {len(unknown)} of its files: {shown}. Read or make "
                        "them first, or delete the files one at a time."
                    ),
                    "requires_read_first": True,
                }
            return {}
        if isinstance(orch_reads, set):
            was_read = (
                (p in orch_reads)
                or (p in _get_ctx_read_files())
                or (p in known_written)
            ) and version_matches(active_orch, p)
        else:
            was_read = (p in _get_ctx_read_files()) or (p in _global_read_files)
        file_exists = Path(p).exists()
    # Allow new files (doesn't exist yet — no read possible)
    if file_exists and not was_read:
        return {
            "error": (
                f"File '{p}' has not been read in this session. "
                "Read the file first (read_file) before making changes."
            ),
            "requires_read_first": True,
        }
    return {}


def reset_guardrail_state() -> None:
    """Reset read-tracking state. Called by Orchestrator.start_new_task()."""
    # BUG-FIX: acquire lock before clearing to prevent race with mark_file_read
    active_orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
    orch_reads = getattr(active_orch, "_session_read_files", None) if active_orch is not None else None
    with _global_lock:
        _read_files_var.set(set())
        if isinstance(orch_reads, set):
            orch_reads.clear()
        else:
            _global_read_files.clear()
