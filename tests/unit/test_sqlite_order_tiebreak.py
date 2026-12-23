"""DP-10g pinning tests: deterministic ORDER BY tiebreaks on created_at ties.

Nov-28 full audit §7/§9 residual: several session-store queries ordered rows
by ``created_at`` alone.  Because ``created_at`` defaults to second-granularity
``CURRENT_TIMESTAMP``, rows written in the same second tie and SQLite returns
them in unspecified order — first/last-message summaries, LIKE search results,
mistake/decision lists and fork copies could reorder between runs.

Fix pattern: append a stable ``id`` tiebreak (ASC/DESC to match the primary
ordering).  These tests make the tie observable by inserting rows with
explicit ids *out of rowid order* so a scan without the tiebreak returns the
wrong row, then assert the fixed queries are id-deterministic.
"""

from __future__ import annotations

import sqlite3

from src.core.memory.sqlite_session_store import SqliteSessionStore as SessionStore
from src.core.memory.sqlite_store_queries import (
    build_like_search_params,
    build_like_search_sql,
    build_mistake_like_search_params,
    build_mistake_like_search_sql,
    build_recent_decisions_params,
    build_recent_decisions_sql,
)
from src.core.memory.sqlite_store_session_ops import copy_session_rows

_TIE_TS = "2026-01-01 00:00:00"


def _insert(store: SessionStore, table: str, columns: str, values: tuple) -> None:
    conn = store._get_connection()
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({', '.join('?' * len(values))})", values)
    conn.commit()


def _insert_tied_messages(store: SessionStore, sid: str) -> None:
    """Two user + two assistant messages sharing one created_at, inserted in
    descending explicit-id order so table scan order != id order."""
    _insert(
        store,
        "messages",
        "id, session_id, role, content, created_at",
        (9, sid, "user", "user-nine", _TIE_TS),
    )
    _insert(
        store,
        "messages",
        "id, session_id, role, content, created_at",
        (2, sid, "user", "user-two", _TIE_TS),
    )
    _insert(
        store,
        "messages",
        "id, session_id, role, content, created_at",
        (8, sid, "assistant", "assistant-eight", _TIE_TS),
    )
    _insert(
        store,
        "messages",
        "id, session_id, role, content, created_at",
        (3, sid, "assistant", "assistant-three", _TIE_TS),
    )


def test_session_text_summary_tiebreaks_by_id(tmp_path) -> None:
    """First user = lowest id, last assistant = highest id despite the tie."""
    store = SessionStore(workdir=str(tmp_path))
    sid = "tie-s1"
    _insert_tied_messages(store, sid)

    summary = store.get_session_text_summary(sid)
    assert summary.startswith("Task: user-two")
    assert "Result: assistant-eight" in summary


def test_like_search_tiebreaks_by_id_desc(tmp_path) -> None:
    store = SessionStore(workdir=str(tmp_path))
    sid = "tie-s2"
    _insert(store, "messages", "id, session_id, role, content, created_at",
              (9, sid, "user", "needle-nine", _TIE_TS))
    _insert(store, "messages", "id, session_id, role, content, created_at",
              (2, sid, "user", "needle-two", _TIE_TS))

    conn = store._get_connection()
    rows = conn.execute(
        build_like_search_sql(session_id=sid),
        build_like_search_params(query="needle", limit=10, session_id=sid),
    ).fetchall()
    contents = [r["content"] for r in rows]
    assert contents == ["needle-nine", "needle-two"]  # id DESC, not scan order


def test_mistake_like_search_tiebreaks_by_id_desc(tmp_path) -> None:
    store = SessionStore(workdir=str(tmp_path))
    _insert(store, "mistakes", "id, session_id, summary, context, tool, created_at",
              (7, "s", "oops-seven", "ctx", "t", _TIE_TS))
    _insert(store, "mistakes", "id, session_id, summary, context, tool, created_at",
              (1, "s", "oops-one", "ctx", "t", _TIE_TS))

    conn = store._get_connection()
    rows = conn.execute(build_mistake_like_search_sql(), build_mistake_like_search_params(query="oops", limit=10)).fetchall()
    summaries = [r["summary"] for r in rows]
    assert summaries == ["oops-seven", "oops-one"]


def test_recent_decisions_tiebreaks_by_id_desc(tmp_path) -> None:
    store = SessionStore(workdir=str(tmp_path))
    _insert(store, "decisions", "id, session_id, decision, rationale, created_at",
              (6, "s", "decide-six", "why", _TIE_TS))
    _insert(store, "decisions", "id, session_id, decision, rationale, created_at",
              (4, "s", "decide-four", "why", _TIE_TS))

    conn = store._get_connection()
    rows = conn.execute(build_recent_decisions_sql(), build_recent_decisions_params(10)).fetchall()
    decisions = [r["decision"] for r in rows]
    assert decisions == ["decide-six", "decide-four"]


def test_fork_copy_preserves_id_order_under_created_at_tie(tmp_path) -> None:
    """copy_session_rows must walk source rows in (created_at, id) order so the
    forked session reproduces the original ordering."""
    store = SessionStore(workdir=str(tmp_path))
    src, dst = "fork-src", "fork-dst"
    _insert_tied_messages(store, src)

    conn = store._get_connection()
    copy_session_rows(conn=conn, source_session_id=src, dest_session_id=dst)

    src_rows = conn.execute(
        "SELECT id, content FROM messages WHERE session_id=? ORDER BY created_at, id",
        (src,),
    ).fetchall()
    dst_rows = conn.execute(
        "SELECT content FROM messages WHERE session_id=? ORDER BY id",
        (dst,),
    ).fetchall()
    expected = [r["content"] for r in src_rows]
    assert [r["content"] for r in dst_rows] == expected
    # The tie ordering is the id order, not the insertion/scan order:
    # ids 2, 3, 8, 9 interleave the roles.
    assert expected == ["user-two", "assistant-three", "assistant-eight", "user-nine"]


def test_tiebreak_sql_strings_carry_id_tiebreak(tmp_path) -> None:
    """Mechanism pin: every fixed builder embeds the id tiebreak."""
    assert "ORDER BY created_at DESC, id DESC" in build_like_search_sql(session_id="s")
    assert "ORDER BY created_at DESC, id DESC" in build_like_search_sql(session_id=None)
    assert "ORDER BY created_at DESC, id DESC" in build_mistake_like_search_sql()
    assert "ORDER BY created_at DESC, id DESC" in build_recent_decisions_sql()

    # FTS builders keep ORDER BY rank (relevance is the intended order).
    from src.core.memory.sqlite_store_queries import (
        build_message_search_sql,
        build_mistake_search_sql,
    )

    assert "ORDER BY rank" in build_message_search_sql(session_id=None)[0]
    assert "ORDER BY rank" in build_mistake_search_sql()
