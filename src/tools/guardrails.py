"""
Guardrails module for file safety.

Provides read-before-write enforcement to prevent the agent from
writing to files it has never read, which would cause hallucinated
edits and corrupted files.
"""

import contextvars
import logging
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


def mark_file_read(path: str) -> None:
    """Mark a file as read. Called by read_file/read_file_chunk on success.

    Updates both the ContextVar set and the global session set so that
    subsequent write calls from any thread can verify the read.

    Args:
        path: The resolved absolute path of the file that was read.
    """
    p = str(path)
    _get_ctx_read_files().add(p)
    with _global_lock:
        _global_read_files.add(p)


def check_read_before_write(path: str, workdir: Optional[str] = None) -> Dict[str, Any]:
    """Check that a file was read before allowing a write.

    Checks both the ContextVar set and the global session set so that
    cross-thread tool calls are handled correctly on Python 3.11+.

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
    in_context = p in _get_ctx_read_files()
    # LOW-1 fix: perform the existence check and global-set membership test
    # together inside the lock so a concurrent write_file call cannot sneak
    # through between the two reads.
    with _global_lock:
        in_global = p in _global_read_files
        file_exists = Path(p).exists()
    # Allow new files (doesn't exist yet — no read possible)
    if file_exists and not (in_context or in_global):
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
    with _global_lock:
        _read_files_var.set(set())
        _global_read_files.clear()
