"""Redacted JSON projection format for CLI/TUI session snapshots.

This module is deliberately not a session store. Canonical session state lives
in ``src.core.memory.session_store`` / ``SqliteSessionStore``. The JSON files
written here are a portable, redacted projection used by ``session list/show``,
TUI resume, and subagent detail views. Keeping the serializer separate avoids a
second source of truth while preserving the existing on-disk format.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.core.paths import get_sessions_dir

# Kept as a module-level path so callers/tests can redirect the projection
# directory without changing the public API.
_SESSIONS_DIR = get_sessions_dir()
_INITIAL_SESSIONS_DIR = _SESSIONS_DIR
_SCHEMA_VERSION = 1
_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
logger = logging.getLogger(__name__)


def _validate_session_id(session_id: str) -> str:
    value = str(session_id or "").strip()
    if not value or ".." in value or not _SAFE_SESSION_ID_RE.match(value):
        raise ValueError(f"Unsafe session_id: {session_id!r}")
    return value


@dataclass
class StoredSession:
    """Version 1 conversation snapshot projection."""

    version: int
    session_id: str
    task_name: str
    working_dir: str
    messages: list[dict]
    message_count: int
    turn_count: int
    input_tokens: int
    output_tokens: int
    created_at: str
    timestamp: float = field(default_factory=time.time)
    git_sha: str | None = None
    forked_from: str | None = None


def _resolve_sessions_dir() -> Path:
    """Resolve sessions dir lazily (honoring CODINGAGENT_DATA_DIR) unless monkeypatched."""
    if _SESSIONS_DIR != _INITIAL_SESSIONS_DIR:
        return _SESSIONS_DIR
    return get_sessions_dir()


def _sessions_dir() -> Path:
    d = _resolve_sessions_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_session(session: StoredSession, path: Path | None = None) -> Path:
    """Atomically write a redacted projection; never write in private mode."""
    from src.core.io_utils import atomic_write_json, is_private_mode
    from src.core.security.redaction import redact_data

    safe_sid = _validate_session_id(session.session_id)
    if path is None:
        target = _resolve_sessions_dir() / f"session_{safe_sid}.json"
    else:
        target = Path(path)

    if is_private_mode():
        return target

    payload = asdict(session)
    # Absent optional metadata stays absent in the JSON so older readers see
    # the same shape they always did.
    payload = {key: value for key, value in payload.items() if value is not None}
    try:
        payload = redact_data(payload)
    except Exception as exc:
        # Fail closed: never persist a snapshot that could not be redacted.
        raise RuntimeError("session snapshot redaction failed; nothing was written") from exc

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if atomic_write_json(target, payload, logger=logger, mode=0o600):
            return target
        logger.warning("session_snapshot: atomic_write_json returned False; using fallback")
    except Exception:
        logger.debug("session_snapshot: atomic_write_json unavailable; using fallback", exc_info=True)

    fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            try:
                handle.flush()
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.chmod(tmp, 0o600)
        os.replace(tmp, str(target))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def load_session(session_id: str) -> StoredSession | None:
    """Load one projection by exact validated ID; never guess by substring."""
    try:
        safe_sid = _validate_session_id(session_id)
    except ValueError:
        return None
    candidate = _resolve_sessions_dir() / f"session_{safe_sid}.json"
    if not candidate.exists():
        return None
    try:
        return _from_dict(json.loads(candidate.read_text(encoding="utf-8")))
    except Exception:
        logger.debug("session_snapshot: failed to load %s", candidate, exc_info=True)
        return None


def list_sessions(limit: int = 50) -> list[StoredSession]:
    """Return up to *limit* snapshots, newest first."""
    if limit <= 0:
        return []
    sessions: list[StoredSession] = []
    paths = sorted(
        _resolve_sessions_dir().glob("session_*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths[: limit * 2]:
        try:
            sessions.append(_from_dict(json.loads(path.read_text(encoding="utf-8"))))
        except Exception:
            continue
        if len(sessions) >= limit:
            break
    return sessions


def make_session_id() -> str:
    """Generate a stable UUID for a session projection."""
    return str(uuid.uuid4())


def _from_dict(data: dict) -> StoredSession:
    """Deserialize a snapshot, tolerating legacy field and marker formats."""
    from src.core.memory.compaction_marker import migrate_history

    messages = migrate_history(list(data.get("messages") or []))
    return StoredSession(
        version=int(data.get("version", _SCHEMA_VERSION)),
        session_id=str(data.get("session_id") or make_session_id()),
        task_name=str(data.get("task_name") or data.get("task") or ""),
        working_dir=str(data.get("working_dir") or ""),
        messages=messages,
        message_count=int(data.get("message_count") or len(data.get("messages") or [])),
        turn_count=int(data.get("turn_count") or 0),
        input_tokens=int(data.get("input_tokens") or 0),
        output_tokens=int(data.get("output_tokens") or 0),
        created_at=str(data.get("created_at") or data.get("timestamp") or ""),
        timestamp=float(data.get("timestamp") or time.time()),
        git_sha=data.get("git_sha"),
        forked_from=data.get("forked_from"),
    )
