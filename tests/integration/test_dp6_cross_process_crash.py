"""DP-6 cross-process crash durability tests.

Each test kills a real OS child process (``os._exit(137)``, no cleanup, no
``close()``) at one settlement boundary, then verifies recovery from the parent
process: committed state survives WAL replay, stale evidence is rejected after
the workspace changes, residual state is preserved, and private mode leaves no
disk record at all.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from src.core.memory.sqlite_session_store import SqliteSessionStore
from src.core.orchestration.durable_step_state import inspect_session_recovery

CHILD = Path(__file__).resolve().parent / "dp6_crash_child.py"
SECRET = "sk-9876543210zyxwvutsrqponmlkjihgfe"
STEP_RE = re.compile(r"^step_id=(\S+)$", re.MULTILINE)


def _run_child(
    tmp_path: Path, boundary: str, session_id: str, *, private: bool = False
) -> str:
    env = {k: v for k, v in os.environ.items() if k != "CODINGAGENT_PRIVATE"}
    env["CODINGAGENT_ON_FAILURE"] = "undo"  # the strict mode; "keep" is the default (FA26-63)
    if private:
        env["CODINGAGENT_PRIVATE"] = "1"
    proc = subprocess.run(
        [sys.executable, str(CHILD), boundary, str(tmp_path), session_id]
        + (["private"] if private else []),
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 137, (
        f"child boundary={boundary} exited with {proc.returncode}, expected 137; "
        f"stderr:\n{proc.stderr[-4000:]}"
    )
    return proc.stdout


def _step_id(stdout: str) -> str:
    match = STEP_RE.search(stdout)
    assert match is not None, f"child did not report a step id; stdout:\n{stdout[-2000:]}"
    return match.group(1)


def _integrity_ok(tmp_path: Path) -> bool:
    db = tmp_path / ".codingAgent" / "session.db"
    assert db.exists(), "child process left no SQLite database on disk"
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def test_cross_process_crash_before_edit_leaves_open_disposition(tmp_path: Path) -> None:
    stdout = _run_child(tmp_path, "before_edit", "xproc-before-edit")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-before-edit", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["requires_manual_recovery"] is False
        assert len(rec["unresolved_steps"]) == 1
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "open"
        assert rec["unresolved_steps"][0]["modified_files"] == []
        assert rec["valid_evidence"] == []
        assert rec["valid_receipt"] is None
    finally:
        store.close()


def test_cross_process_crash_after_edit_records_revision_and_rejects_missing_evidence(
    tmp_path: Path,
) -> None:
    stdout = _run_child(tmp_path, "after_edit", "xproc-after-edit")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-after-edit", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["latest_revision"] == 1
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "edited"
        assert rec["unresolved_steps"][0]["modified_files"] == ["app.py"]
        assert rec["valid_evidence"] == []
        assert rec["valid_receipt"] is None
        revisions = store.list_action_revisions("xproc-after-edit", step_id=step_id)
        assert len(revisions) == 1
        assert revisions[0]["action_type"] == "mutation"
        assert revisions[0]["tool_name"] == "edit_file_atomic"
        assert (tmp_path / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    finally:
        store.close()


def test_cross_process_crash_after_check_rejects_stale_evidence_after_disk_change(
    tmp_path: Path,
) -> None:
    stdout = _run_child(tmp_path, "after_check", "xproc-after-check")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-after-check", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["unresolved_steps"][0]["step_id"] == step_id
        assert rec["unresolved_steps"][0]["status"] == "verified"
        assert len(rec["valid_evidence"]) == 1
        assert rec["valid_evidence"][0]["check_name"] == "tests"

        (tmp_path / "calc.py").write_text("X = 999\n", encoding="utf-8")
        rec_after = inspect_session_recovery(store, "xproc-after-check", tmp_path)
        assert rec_after["valid_evidence"] == []
        assert rec_after["valid_receipt"] is None
    finally:
        store.close()


def test_cross_process_commit_settlement_survives_process_death(tmp_path: Path) -> None:
    stdout = _run_child(tmp_path, "commit", "xproc-commit")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-commit", tmp_path)
        assert rec["has_unsettled_work"] is False
        assert rec["requires_manual_recovery"] is False
        disposition = store.get_step_disposition(step_id)
        assert disposition is not None
        assert disposition["status"] == "committed"
        assert (tmp_path / "committed.py").read_text(encoding="utf-8") == "A = 2\n"
    finally:
        store.close()


def test_cross_process_rollback_settlement_survives_process_death(tmp_path: Path) -> None:
    stdout = _run_child(tmp_path, "rollback", "xproc-rollback")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-rollback", tmp_path)
        assert rec["has_unsettled_work"] is False
        assert rec["requires_manual_recovery"] is False
        disposition = store.get_step_disposition(step_id)
        assert disposition is not None
        assert disposition["status"] == "rolled_back"
        assert (tmp_path / "rolled.py").read_text(encoding="utf-8") == "B = 1\n"
    finally:
        store.close()


def test_cross_process_rollback_failed_preserves_residual_state_and_redacts(
    tmp_path: Path,
) -> None:
    stdout = _run_child(tmp_path, "rollback_failed", "xproc-rb-fail")
    step_id = _step_id(stdout)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert _integrity_ok(tmp_path)
        rec = inspect_session_recovery(store, "xproc-rb-fail", tmp_path)
        assert rec["has_unsettled_work"] is True
        assert rec["requires_manual_recovery"] is True
        assert len(rec["failed_recoveries"]) == 1
        failed = rec["failed_recoveries"][0]
        assert failed["step_id"] == step_id
        assert failed["snapshot_id"] == step_id
        assert failed["status"] == "rollback_failed"
        assert "residual.py" in failed["residual_files"]
        assert SECRET not in str(failed)
        assert store.get_errors("xproc-rb-fail")
    finally:
        store.close()


def test_cross_process_private_mode_writes_no_disk_record(tmp_path: Path) -> None:
    stdout = _run_child(tmp_path, "private", "xproc-private", private=True)
    assert _step_id(stdout)

    assert not list(tmp_path.rglob("*.db"))
    assert not list(tmp_path.rglob("*.sqlite*"))
    assert not list(tmp_path.rglob("*.db-wal"))
    assert not list(tmp_path.rglob("*.db-shm"))
    assert not (tmp_path / ".codingAgent" / "snapshots").exists()
    assert not (tmp_path / ".codingAgent" / "timings.json").exists()
    assert not (tmp_path / ".codingAgent" / "execution_trace.json").exists()
