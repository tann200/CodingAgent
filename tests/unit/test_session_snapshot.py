"""Regression coverage for the single-session-store projection boundary."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from src.core import session_snapshot
from src.core.memory.session_store import NullSessionStore, SessionStore, get_session_store
from src.core.session_snapshot import (
    StoredSession,
    load_session,
    save_session,
)


def _snapshot(session_id: str, message: str = "hello") -> StoredSession:
    return StoredSession(
        version=1,
        session_id=session_id,
        task_name="task",
        working_dir="/tmp/work",
        messages=[{"role": "user", "content": message}],
        message_count=1,
        turn_count=1,
        input_tokens=1,
        output_tokens=1,
        created_at="2026-11-28T00:00:00Z",
    )


def test_projection_write_is_redacted_atomic_and_0600(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    monkeypatch.setattr(session_snapshot, "_SESSIONS_DIR", tmp_path)

    path = save_session(_snapshot("abc123", "password=mysecretpass123"))

    assert path == tmp_path / "session_abc123.json"
    # POSIX-only: Windows synthesizes st_mode and cannot express 0600.
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "mysecretpass123" not in path.read_text(encoding="utf-8")


def test_load_session_requires_exact_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    monkeypatch.setattr(session_snapshot, "_SESSIONS_DIR", tmp_path)
    save_session(_snapshot("abc123"))

    assert load_session("abc123") is not None
    assert load_session("bc") is None
    assert load_session("../abc123") is None


def test_private_mode_never_writes_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    monkeypatch.setattr(session_snapshot, "_SESSIONS_DIR", tmp_path)

    path = save_session(_snapshot("private-1"))

    assert not path.exists()
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


def test_redaction_failure_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)

    def _raise(payload: object) -> object:
        raise RuntimeError("redactor unavailable")

    monkeypatch.setattr("src.core.security.redaction.redact_data", _raise)
    target = tmp_path / "session_unredacted.json"

    with pytest.raises(RuntimeError, match="redaction failed"):
        save_session(_snapshot("unredacted"), path=target)

    assert not target.exists()


def test_canonical_factory_selects_sqlite_or_null(tmp_path: Path) -> None:
    assert isinstance(get_session_store(workdir=str(tmp_path)), SessionStore)
    assert isinstance(
        get_session_store(workdir=str(tmp_path), private=True), NullSessionStore
    )


def test_legacy_duplicate_session_store_module_is_removed() -> None:
    root = Path(__file__).resolve().parents[2]
    assert not (root / "src/core/orchestration/session_store.py").exists()
