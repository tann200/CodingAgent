"""DP-10a revalidation: saved session state is redacted and crash-readable.

The Nov-30 memory/session-state note requires SQLite to remain canonical,
JSON files to be projections only, and no raw prompt, command environment or
credential to survive in a resume record. Verify the boundary directly with a
fresh store instance (simulating restart), in both save/load orders, and with
a corrupted record.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

SECRET = "sk-1234567890abcdefghijklmnopqrstuv"
PLACEHOLDER = "[REDACTED]"


@pytest.mark.parametrize("order", ["save_first", "probe_first"])
def test_session_state_is_redacted_and_survives_restart(tmp_path: Path, order: str) -> None:
    from src.core.memory.sqlite_session_store import SqliteSessionStore

    writer = SqliteSessionStore(workdir=str(tmp_path))
    if order == "probe_first":
        assert writer.load_session_state("dp10-session") is None

    writer.save_session_state(
        "dp10-session",
        {
            "last_prompt": f"deploy with {SECRET}",
            "env": {"API_KEY": SECRET},
            "nested": [{"command": f"curl -H x:{SECRET}"}],
        },
        role="coder",
        task=f"fix {SECRET}",
    )
    writer.close()

    reader = SqliteSessionStore(workdir=str(tmp_path))
    try:
        state = reader.load_session_state("dp10-session")
    finally:
        reader.close()

    assert state is not None
    assert SECRET not in str(state)
    assert state["last_prompt"] == f"deploy with {PLACEHOLDER}"
    assert state["env"]["API_KEY"] == PLACEHOLDER
    assert state["nested"][0]["command"] == f"curl -H x:{PLACEHOLDER}"


def test_corrupted_session_state_record_fails_closed(tmp_path: Path) -> None:
    from src.core.memory.sqlite_session_store import SqliteSessionStore

    writer = SqliteSessionStore(workdir=str(tmp_path))
    db_path = writer.db_path
    assert db_path is not None
    writer.save_session_state("dp10-corrupt", {"value": "before"}, task="ok")
    writer.close()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE session_states SET state_json=? WHERE session_id=?",
            ('{"state": "not-a-dict", "task": "' + SECRET + '"}', "dp10-corrupt"),
        )
        conn.commit()
    finally:
        conn.close()

    reader = SqliteSessionStore(workdir=str(tmp_path))
    try:
        assert reader.load_session_state("dp10-corrupt") is None
    finally:
        reader.close()


def test_private_store_has_no_sqlite_file(tmp_path: Path) -> None:
    from src.core.memory.session_store import get_session_store

    store = get_session_store(workdir=str(tmp_path), private=True)
    store.save_session_state("dp10-private", {"secret": SECRET})
    assert not list(tmp_path.rglob("*.db"))
    assert not list(tmp_path.rglob("*.sqlite*"))
