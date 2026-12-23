"""Session-scoped prompt-injection watch (SEC23-M2).

``sanitize_tool_result`` sets ``_prompt_injection_detected`` on tool
results whose output matches the injection heuristics.  Historically the
flag was advisory-only — no reader consumed it, so a model that ignored
the textual warning proceeded unimpeded.  This module gives the flag
teeth: the detection is recorded per-session (tool name and timestamp
only — never tool output content), and while a detection is recent the
permission stage forces an approval gate for mutating/bash tools.

Bounded and thread-safe: tool dispatch runs on worker threads, so the
registry is lock-guarded; it keeps at most ``_MAX_WATCH_SESSIONS``
sessions with ``_MAX_NOTES_PER_SESSION`` notes each, and notes expire
after ``_INJECTION_WATCH_TTL_SECONDS``.  Enforcement helpers fail
closed: if the registry itself misbehaves, the gate is forced.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from src.core.orchestration.tool_constants import _LETHAL_TRIFECTA_MUTATING_TOOLS

logger = logging.getLogger(__name__)

_INJECTION_FLAG_KEY = "_prompt_injection_detected"
_INJECTION_WATCH_TTL_SECONDS = 300.0
_MAX_WATCH_SESSIONS = 64
_MAX_NOTES_PER_SESSION = 32

_WATCH_LOCK = threading.Lock()
_WATCH: Dict[str, List[Tuple[float, str]]] = {}


def reset_injection_watch() -> None:
    """Drop every recorded detection (test seam; not for production use)."""
    with _WATCH_LOCK:
        _WATCH.clear()


def _session_key(orchestrator: Any) -> Optional[str]:
    """Derive the watch key the same way the approval gate does.

    Mirrors the ``_gate_sid`` derivation in ``pipeline/permissions.py``:
    the active task id wins over the session id; neither present means
    there is no session to associate the detection with.
    """
    sid = str(
        getattr(orchestrator, "_current_task_id", None)
        or getattr(orchestrator, "session_id", None)
        or ""
    )
    return sid or None


def _prune_locked(now: float) -> None:
    """Drop expired notes, over-capacity sessions, and stale sessions.

    The caller must hold ``_WATCH_LOCK``.  Every surviving session has at
    least one note, so ``notes[-1]`` is always safe for ordering.
    """
    for sid in list(_WATCH.keys()):
        alive = [
            note
            for note in _WATCH[sid]
            if now - note[0] <= _INJECTION_WATCH_TTL_SECONDS
        ]
        if alive:
            _WATCH[sid] = alive[-_MAX_NOTES_PER_SESSION:]
        else:
            del _WATCH[sid]
    overflow = len(_WATCH) - _MAX_WATCH_SESSIONS
    if overflow > 0:
        ordered = sorted(_WATCH.items(), key=lambda item: item[1][-1][0])
        for sid, _notes in ordered[:overflow]:
            del _WATCH[sid]


def note_injection_detection(
    orchestrator: Any, tool_name: str, tool_result: Any
) -> None:
    """Record a sanitiser injection detection for this session.

    Called right after the frontier loop sanitises a tool result.  Never
    raises — the watch is an enforcement aid, not a failure point.  Only
    the tool name and a timestamp are stored; tool output content is
    never copied into the registry.
    """
    try:
        if not isinstance(tool_result, dict):
            return
        if tool_result.get(_INJECTION_FLAG_KEY) is not True:
            return
        sid = _session_key(orchestrator)
        if sid is None:
            return
        now = time.monotonic()
        with _WATCH_LOCK:
            _WATCH.setdefault(sid, []).append((now, str(tool_name)))
            # Prune *after* the append so the caps bind exactly: a fresh
            # note survives the TTL pass, and the per-session/session
            # caps trim the list this append may have just grown.
            _prune_locked(now)
    except Exception as exc:
        logger.debug("injection watch: record failed for '%s': %s", tool_name, exc)


def injection_watch_forces_gate(orchestrator: Any, tool_name: str) -> bool:
    """True when a recent injection detection must gate ``tool_name``.

    Fail-closed: if the registry itself raises, the answer is True (gate
    the mutating tool) rather than an unimpeded pass.  A missing session
    key is *not* a registry failure — nothing could have been recorded
    for it, so the honest answer there is False.
    """
    try:
        if tool_name not in _LETHAL_TRIFECTA_MUTATING_TOOLS:
            return False
        sid = _session_key(orchestrator)
        if sid is None:
            return False
        now = time.monotonic()
        with _WATCH_LOCK:
            _prune_locked(now)
            return bool(_WATCH.get(sid))
    except Exception as exc:
        logger.warning(
            "injection watch: registry error for '%s' — forcing gate (fail-closed): %s",
            tool_name,
            exc,
        )
        return True
