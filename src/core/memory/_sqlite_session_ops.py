"""Session delete/fork & decision-sidecar helpers for ``SqliteSessionStore``.

Extracted from ``src/core/memory/sqlite_session_store.py`` to keep the SQLite
facade concise and cleanly under 900 LOC.
"""

from __future__ import annotations

import logging
import sqlite3
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.core.memory.sqlite_store_queries import (
    build_recent_decisions_params,
    build_recent_decisions_sql,
)
from src.core.memory.sqlite_store_session_ops import (
    copy_missing_snapshot_rows,
    copy_session_rows,
    copy_session_snapshots,
)
from src.core.memory.sqlite_store_sidecar import (
    build_decision_records,
    read_decisions_sidecar,
    resolve_agent_context_dir,
    write_json_sidecar_with_fallback,
)

logger = logging.getLogger(__name__)

_SESSION_TABLES = (
    "messages",
    "tool_calls",
    "errors",
    "plans",
    "decisions",
    "mistakes",
    "session_plans",
    "session_snapshots",
    "session_states",
)


def delete_session_rows(conn: sqlite3.Connection, sid: str) -> int:
    """Delete all database rows belonging to *sid* and return total row count."""
    total = 0
    try:
        cur = conn.execute(
            """DELETE FROM session_snapshot_rows
               WHERE snapshot_id IN (SELECT snapshot_id FROM session_snapshots WHERE session_id=?)
                 AND snapshot_id NOT IN (SELECT snapshot_id FROM session_snapshots WHERE session_id != ?)""",
            (sid, sid),
        )
        if cur is not None and cur.rowcount is not None and cur.rowcount > 0:
            total += cur.rowcount
    except Exception:
        pass

    try:
        cur = conn.execute(
            "DELETE FROM session_children WHERE parent_session_id=? OR child_session_id=?",
            (sid, sid),
        )
        if cur is not None and cur.rowcount is not None and cur.rowcount > 0:
            total += cur.rowcount
    except Exception:
        pass

    for tbl in _SESSION_TABLES:
        try:
            cur = conn.execute(f"DELETE FROM {tbl} WHERE session_id=?", (sid,))  # noqa: S608 -- tbl iterates internal _SESSION_TABLES constant
            if cur is not None and cur.rowcount is not None and cur.rowcount > 0:
                total += cur.rowcount
        except Exception:
            pass

    for fts_tbl in ("messages_fts", "mistakes_fts"):
        try:
            cur = conn.execute(f"DELETE FROM {fts_tbl} WHERE session_id=?", (sid,))  # noqa: S608 -- fts_tbl iterates internal literal tuple
            if cur is not None and cur.rowcount is not None and cur.rowcount > 0:
                total += cur.rowcount
        except Exception:
            pass

    conn.commit()
    return total


def fork_session_rows(
    conn: sqlite3.Connection,
    *,
    source_session_id: str,
    dest_session_id: str,
) -> None:
    """Copy all session rows and snapshot records from *source_session_id* to *dest_session_id*."""
    try:
        copy_session_rows(
            conn=conn,
            source_session_id=source_session_id,
            dest_session_id=dest_session_id,
        )
        snapshot_ids = copy_session_snapshots(
            conn=conn,
            source_session_id=source_session_id,
            dest_session_id=dest_session_id,
        )
        try:
            copy_missing_snapshot_rows(conn=conn, snapshot_ids=snapshot_ids)
        except Exception:
            pass
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error("SqliteSessionStore.fork_session failed: %s", e)
        raise


def write_decisions_sidecar_file(
    *,
    get_connection: Callable[[], sqlite3.Connection],
    workdir: Path,
    agent_context_dir: Optional[Any],
    limit: int = 50,
) -> None:
    """Collect recent decisions from SQLite and write ``decisions.json`` sidecar."""
    try:
        conn = get_connection()
        rows = conn.execute(
            build_recent_decisions_sql(),
            build_recent_decisions_params(limit),
        ).fetchall()
        decisions = build_decision_records(rows)
        ac_dir = resolve_agent_context_dir(
            workdir=workdir,
            agent_context_dir=agent_context_dir,
        )
        write_json_sidecar_with_fallback(
            dest=Path(ac_dir) / "decisions.json",
            payload=decisions,
            logger=logger,
            debug_prefix="SqliteSessionStore.write_decisions_json",
        )
    except Exception:
        logger.debug(
            "SqliteSessionStore.write_decisions_json failed\n%s",
            traceback.format_exc(),
        )


def read_recent_decisions_records(
    *,
    get_connection: Callable[[], sqlite3.Connection],
    workdir: Path,
    agent_context_dir: Optional[Any],
    max_entries: int = 10,
) -> List[Dict[str, Any]]:
    """Read recent decisions from SQLite or fallback ``decisions.json`` sidecar."""
    try:
        conn = get_connection()
        rows = conn.execute(
            build_recent_decisions_sql(),
            build_recent_decisions_params(max_entries),
        ).fetchall()
        return build_decision_records(rows)
    except Exception:
        try:
            path = resolve_agent_context_dir(
                workdir=workdir,
                agent_context_dir=agent_context_dir,
            )
            return read_decisions_sidecar(
                path=Path(path) / "decisions.json",
                max_entries=max_entries,
            )
        except Exception:
            return []
