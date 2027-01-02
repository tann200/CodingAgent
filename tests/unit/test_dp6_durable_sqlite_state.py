"""DP-6a unit tests: SQLite v5 migrations, durable disposition/revision/evidence API,
stale-evidence rejection, fail-closed corruption handling, secret redaction, and private mode.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.core.memory.session_store import NullSessionStore, get_session_store
from src.core.memory.sqlite_session_store import SqliteSessionStore

SECRET = "sk-1234567890abcdefghijklmnopqrstuv"


def _create_legacy_v4_db(db_path: Path) -> None:
    """Create a realistic v4 SQLite database before opening it with the current schema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE errors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                error_type TEXT,
                error_message TEXT,
                context TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE session_plans (
                session_id TEXT PRIMARY KEY,
                plan_json TEXT NOT NULL,
                task TEXT,
                current_step INTEGER DEFAULT 0,
                saved_at TEXT
            );
            INSERT INTO schema_meta (key, value) VALUES ('schema_version', '4');
            INSERT INTO messages (session_id, role, content) VALUES ('legacy-s1', 'user', 'keep me');
            INSERT INTO session_plans (session_id, plan_json, task, current_step, saved_at)
                VALUES ('legacy-s1', '[{"description": "step1"}]', 'legacy task', 0, '2026-12-01');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_fresh_store_creates_v6_schema_and_tables(tmp_path: Path) -> None:
    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert store.get_schema_version() == 6
        conn = store._get_connection()
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"step_dispositions", "action_revisions", "verification_evidence"} <= tables
        cols = {r[1] for r in conn.execute("PRAGMA table_info(decisions)").fetchall()}
        assert "details_json" in cols  # AU-10 grill decision schema
        meta = conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()
        assert meta is not None and int(meta["value"]) == 6
    finally:
        store.close()


def test_migrate_v4_to_v6_preserves_existing_rows_and_survives_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / ".codingAgent" / "session.db"
    _create_legacy_v4_db(db_path)

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert store.get_schema_version() == 6
        # Legacy data survived intact
        msgs = store.get_messages("legacy-s1")
        assert msgs == [{"role": "user", "content": "keep me"}]
        plan = store.load_plan("legacy-s1")
        assert plan is not None and plan["task"] == "legacy task"

        # New v5 tables work immediately after migration
        store.record_step_disposition(
            "legacy-s1", "step_1", "step_1", "open", revision=0
        )
        store.record_action_revision(
            "legacy-s1",
            step_id="step_1",
            revision=1,
            action_type="mutation",
            tool_name="edit_file_atomic",
            target_paths=["foo.py"],
            workspace_fingerprint="fp-1",
        )
        # AU-10: the v6 migration made the grill decision column available.
        cols = {
            r[1]
            for r in store._get_connection().execute("PRAGMA table_info(decisions)").fetchall()
        }
        assert "details_json" in cols
    finally:
        store.close()

    # Reopen (simulated restart) is idempotent and retains v5 rows
    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert reopened.get_schema_version() == 6
        disp = reopened.get_step_disposition("step_1")
        assert disp is not None and disp["status"] == "open"
        assert reopened.get_latest_revision("legacy-s1") == 1
    finally:
        reopened.close()


def test_migrate_v1_through_v6(tmp_path: Path) -> None:
    db_path = tmp_path / ".codingAgent" / "session.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO schema_meta (key, value) VALUES ('schema_version', '1');
            """
        )
        conn.commit()
    finally:
        conn.close()

    store = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert store.get_schema_version() == 6
        row = store._get_connection().execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()
        assert row is not None and int(row["value"]) == 6
        store.record_step_disposition("s-v1", "st-1", "st-1", "committed", revision=2)
        assert store.get_step_disposition("st-1")["status"] == "committed"
    finally:
        store.close()


def test_stale_evidence_and_receipts_rejected_on_revision_or_fingerprint_mismatch(tmp_path: Path) -> None:
    writer = SqliteSessionStore(workdir=str(tmp_path))
    try:
        writer.record_action_revision(
            "s-stale",
            step_id="step_a",
            revision=1,
            action_type="mutation",
            tool_name="write_file",
            target_paths=["a.py"],
            workspace_fingerprint="fp-rev1",
        )
        writer.record_verification_evidence(
            "s-stale",
            step_id="step_a",
            revision=1,
            workspace_fingerprint="fp-rev1",
            check_name="tests",
            command="pytest -q",
            passed=True,
            sandbox_enforced=True,
            authority="confirmed",
            receipt={"status": "ok"},
        )
        writer.record_verification_evidence(
            "s-stale",
            step_id="step_a",
            revision=1,
            workspace_fingerprint="fp-rev1",
            check_name="terminal_receipt",
            passed=True,
            sandbox_enforced=True,
            authority="confirmed",
            receipt={"outcome": "success", "settlement": "commit_requested"},
        )
        # Unconfirmed / non-sandboxed evidence must never validate
        writer.record_verification_evidence(
            "s-stale",
            step_id="step_a",
            revision=1,
            workspace_fingerprint="fp-rev1",
            check_name="lint",
            command="ruff check",
            passed=True,
            sandbox_enforced=False,
            authority="unconfirmed",
            receipt={"status": "ok"},
        )
    finally:
        writer.close()

    reader = SqliteSessionStore(workdir=str(tmp_path))
    try:
        # Exact match accepts confirmed sandboxed evidence and receipt
        valid = reader.get_valid_verification_evidence(
            "s-stale", current_revision=1, current_fingerprint="fp-rev1"
        )
        assert [e["check_name"] for e in valid] == ["tests"]
        rec = reader.get_latest_receipt(
            "s-stale", current_revision=1, current_fingerprint="fp-rev1"
        )
        assert rec is not None and rec["receipt"]["outcome"] == "success"

        # Changed disk fingerprint rejects both evidence and receipt
        assert (
            reader.get_valid_verification_evidence(
                "s-stale", current_revision=1, current_fingerprint="fp-changed-disk"
            )
            == []
        )
        assert (
            reader.get_latest_receipt(
                "s-stale", current_revision=1, current_fingerprint="fp-changed-disk"
            )
            is None
        )
        # Empty fingerprint fails closed
        assert (
            reader.get_valid_verification_evidence(
                "s-stale", current_revision=1, current_fingerprint=""
            )
            == []
        )

        # A newer mutation advances latest revision -> old rev-1 evidence is stale even with old fp
        reader.record_action_revision(
            "s-stale",
            step_id="step_b",
            revision=2,
            action_type="mutation",
            tool_name="edit_file_atomic",
            target_paths=["a.py"],
            workspace_fingerprint="fp-rev2",
        )
        assert (
            reader.get_valid_verification_evidence(
                "s-stale", current_revision=1, current_fingerprint="fp-rev1"
            )
            == []
        )
        assert (
            reader.get_valid_verification_evidence(
                "s-stale", current_revision=2, current_fingerprint="fp-rev2"
            )
            == []
        )
        assert (
            reader.get_latest_receipt(
                "s-stale", current_revision=1, current_fingerprint="fp-rev1"
            )
            is None
        )
        assert (
            reader.get_latest_receipt(
                "s-stale", current_revision=2, current_fingerprint="fp-rev2"
            )
            is None
        )
    finally:
        reader.close()


def test_redaction_and_fail_closed_corrupted_rows(tmp_path: Path) -> None:
    store = SqliteSessionStore(workdir=str(tmp_path))
    db_path = store.db_path
    assert db_path is not None
    try:
        with pytest.raises(ValueError):
            store.record_step_disposition("s-red", "bad", "bad", "invented_status")

        store.record_step_disposition(
            "s-red",
            "step_secret",
            "step_secret",
            "rollback_failed",
            revision=1,
            residual_files=[f"dir/{SECRET}.py"],
            details={"note": f"token={SECRET}"},
        )
        store.record_verification_evidence(
            "s-red",
            step_id="step_secret",
            revision=1,
            workspace_fingerprint="fp-red",
            check_name="tests",
            command=f"pytest -k {SECRET}",
            passed=True,
            sandbox_enforced=True,
            authority="confirmed",
            receipt={"summary": f"leaked {SECRET}"},
        )
    finally:
        store.close()

    # Raw SQLite file must not contain the synthetic secret
    raw_conn = sqlite3.connect(str(db_path))
    try:
        rows = raw_conn.execute("SELECT * FROM step_dispositions").fetchall()
        ev_rows = raw_conn.execute("SELECT * FROM verification_evidence").fetchall()
        assert SECRET not in str(rows)
        assert SECRET not in str(ev_rows)

        # Tamper JSON columns to simulate corruption
        raw_conn.execute(
            "UPDATE step_dispositions SET details_json = 'not-json' WHERE step_id = 'step_secret'"
        )
        raw_conn.execute(
            "UPDATE verification_evidence SET receipt_json = '[1,2,3]' WHERE session_id = 's-red'"
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    reopened = SqliteSessionStore(workdir=str(tmp_path))
    try:
        # Corrupted rows fail closed (return None / omitted)
        assert reopened.get_step_disposition("step_secret") is None
        assert reopened.get_unresolved_dispositions("s-red") == []
        assert (
            reopened.get_valid_verification_evidence(
                "s-red", current_revision=1, current_fingerprint="fp-red"
            )
            == []
        )
    finally:
        reopened.close()


def test_private_mode_durable_state_stays_strictly_in_memory(tmp_path: Path) -> None:
    store = get_session_store(workdir=str(tmp_path), private=True)
    assert isinstance(store, NullSessionStore)
    assert store.get_schema_version() == 6

    store.record_step_disposition(
        "priv-1", "step_p1", "step_p1", "edited", revision=1, modified_files=["secret.py"]
    )
    store.record_action_revision(
        "priv-1",
        step_id="step_p1",
        revision=1,
        action_type="mutation",
        tool_name="edit_file_atomic",
        target_paths=["secret.py"],
        workspace_fingerprint="fp-priv",
    )
    store.record_verification_evidence(
        "priv-1",
        step_id="step_p1",
        revision=1,
        workspace_fingerprint="fp-priv",
        check_name="tests",
        passed=True,
        sandbox_enforced=True,
        authority="confirmed",
        receipt={"status": "ok"},
    )

    assert len(store.get_unresolved_dispositions("priv-1")) == 1
    assert store.get_latest_revision("priv-1") == 1
    assert (
        len(
            store.get_valid_verification_evidence(
                "priv-1", current_revision=1, current_fingerprint="fp-priv"
            )
        )
        == 1
    )

    # Zero disk artifacts created in tmp_path
    assert list(tmp_path.rglob("*")) == []
