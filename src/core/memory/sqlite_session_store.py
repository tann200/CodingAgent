from __future__ import annotations
import sqlite3
import json
import logging
import traceback
import uuid

# ruff: noqa: E501
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.core.security.redaction import redact_data, redact_secrets

from src.core.memory.session_ids import resolve_session_id
from src.core.memory.sqlite_store_queries import (
    base_summary,
    build_fts_mistake_query,
    build_like_search_params,
    build_like_search_sql,
    build_mistake_like_search_params,
    build_mistake_like_search_sql,
    build_mistake_search_params,
    build_mistake_search_sql,
    build_message_search_params,
    build_message_search_sql,
    count_summary_fields,
    extract_session_ids,
    map_error_rows,
    map_like_search_rows,
    map_mistake_rows,
    map_search_rows,
    map_tool_call_rows,
)
from src.core.memory.sqlite_store_collaborators import (
    ConnectionManager,
    SchemaManager,
    SnapshotManager,
)
from src.core.memory.sqlite_durable_state import DurableStateManager

logger = logging.getLogger(__name__)


class SqliteSessionStore:
    """Canonical SQLite engine behind ``src.core.memory.session_store``.

    This is the single persistent session backend for orchestrator, server, CLI,
    memory tools, and TUI state. The public facade adds private-mode handling and
    backwards-compatible defaults; JSON session files are redacted projections,
    not a competing store.

    Internal concerns are delegated to three collaborator objects:
    - ``_cm``  (ConnectionManager):  DB path resolution + connection lifecycle.
    - ``_sm``  (SchemaManager):      DDL, FTS setup, schema migrations.
    - ``_snap`` (SnapshotManager):   Snapshot save/get/revert.
    """

    _SCHEMA_VERSION = 6  # AU-10: bumped from 5 for the decisions details_json column

    def __init__(self, workdir: Optional[str] = None):
        self.workdir = Path(workdir) if workdir else Path.cwd()
        # Use agent_context_path() for consistent behavior
        _agent_context_dir: Optional[Path] = None
        try:
            from src.tools.tools_config import agent_context_path

            _agent_context_dir = agent_context_path(self.workdir)
        except Exception:
            pass

        # Collaborators
        self._cm = ConnectionManager(
            workdir=self.workdir,
            agent_context_dir=_agent_context_dir,
        )
        self._sm = SchemaManager(
            conn_manager=self._cm,
            schema_version=self._SCHEMA_VERSION,
        )
        self._snap = SnapshotManager(
            conn_manager=self._cm,
            store_lock=self._cm._lock,
        )
        self._durable = DurableStateManager(
            conn_manager=self._cm,
            store_lock=self._cm._lock,
        )

        # Keep top-level aliases for backwards-compatible attribute access.
        self._lock = self._cm._lock
        self._local = self._cm._local
        self._session_locks = self._cm._session_locks
        self._session_locks_lock = self._cm._session_locks_lock
        self._thread_connections = self._cm._thread_connections
        self._thread_connections_lock = self._cm._thread_connections_lock

        # Historically the DB and tables were created at init-time. Some tests
        # expect the DB file to exist immediately after construction.
        try:
            self._get_writer_connection()
        except Exception:
            logger.debug(
                "SqliteSessionStore: eager DB creation failed during init\n%s",
                traceback.format_exc(),
            )

    # ------------------------------------------------------------------
    # Backwards-compatible shims that delegate to collaborators
    # ------------------------------------------------------------------

    @property
    def db_path(self) -> Optional[Path]:
        return self._cm.db_path

    @db_path.setter
    def db_path(self, value: Optional[Path]) -> None:
        self._cm.db_path = value

    @property
    def _agent_context_dir(self) -> Optional[Path]:
        return self._cm._agent_context_dir

    @_agent_context_dir.setter
    def _agent_context_dir(self, value: Optional[Path]) -> None:
        self._cm._agent_context_dir = value

    def _resolve_db_path(self) -> Path:
        return self._cm.resolve_db_path()

    def _get_connection(self) -> sqlite3.Connection:
        return self._cm.get_connection()

    def _get_writer_connection(self) -> sqlite3.Connection:
        return self._cm.get_writer_connection(on_first_create=self._ensure_tables)

    def get_schema_version(self) -> int:
        return self._sm.get_schema_version()

    def _ensure_tables(self) -> None:
        self._sm.ensure_tables()

    def _run_migrations(self, conn: sqlite3.Connection) -> None:
        self._sm._run_migrations(conn)

    def _migrate_v2(self, conn: sqlite3.Connection) -> None:
        self._sm._migrate_v2(conn)

    def _migrate_v3(self, conn: sqlite3.Connection) -> None:
        self._sm._migrate_v3(conn)

    def _migrate_v4(self, conn: sqlite3.Connection) -> None:
        self._sm._migrate_v4(conn)

    def _migrate_v5(self, conn: sqlite3.Connection) -> None:
        self._sm._migrate_v5(conn)

    # DP-6a: Durable step/revision/evidence/snapshot disposition API
    def record_step_disposition(self, session_id: str, step_id: str, snapshot_id: str, status: str, **kwargs: Any) -> None:
        self._durable.record_step_disposition(session_id, step_id, snapshot_id, status, **kwargs)

    def get_step_disposition(self, step_id: str) -> Optional[Dict[str, Any]]:
        return self._durable.get_step_disposition(step_id)

    def list_step_dispositions(self, session_id: str, *, statuses: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        return self._durable.list_step_dispositions(session_id, statuses=statuses)

    def get_unresolved_dispositions(self, session_id: str) -> List[Dict[str, Any]]:
        return self._durable.get_unresolved_dispositions(session_id)

    def record_action_revision(self, session_id: str, **kwargs: Any) -> int:
        return self._durable.record_action_revision(session_id, **kwargs)

    def get_latest_revision(self, session_id: str) -> int:
        return self._durable.get_latest_revision(session_id)

    def list_action_revisions(self, session_id: str, *, step_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self._durable.list_action_revisions(session_id, step_id=step_id)

    def record_verification_evidence(self, session_id: str, **kwargs: Any) -> int:
        return self._durable.record_verification_evidence(session_id, **kwargs)

    def get_valid_verification_evidence(
        self, session_id: str, *, current_revision: int, current_fingerprint: str, check_name: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self._durable.get_valid_verification_evidence(
            session_id, current_revision=current_revision, current_fingerprint=current_fingerprint, check_name=check_name
        )

    def get_latest_receipt(
        self, session_id: str, *, current_revision: Optional[int] = None, current_fingerprint: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        return self._durable.get_latest_receipt(
            session_id, current_revision=current_revision, current_fingerprint=current_fingerprint
        )

    def _ensure_fts_index(self, conn: sqlite3.Connection) -> None:
        self._sm._ensure_fts_index(conn)

    def save_snapshot(
        self,
        session_id: str,
        state_json: str,
        role: Optional[str] = None,
        task: Optional[str] = None,
    ) -> Optional[str]:
        return self._snap.save_snapshot(session_id, state_json, role, task)

    def save_session_state(
        self,
        session_id: str,
        state: Dict[str, Any],
        role: Optional[str] = None,
        task: Optional[str] = None,
    ) -> None:
        """Persist resumable subagent/session state dict in SQLite (secret-redacted)."""
        sid = resolve_session_id(session_id, context="sqlite-session-store")
        payload = {
            "state": redact_data(state),
            "role": role,
            "task": redact_secrets(task) if isinstance(task, str) else task,
        }
        state_json = json.dumps(payload, default=str)
        with self._lock:
            conn = self._get_writer_connection()
            conn.execute(
                """CREATE TABLE IF NOT EXISTS session_states (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            conn.execute(
                """INSERT INTO session_states (session_id, state_json, updated_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(session_id) DO UPDATE SET
                       state_json = excluded.state_json,
                       updated_at = CURRENT_TIMESTAMP""",
                (sid, state_json),
            )
            conn.commit()

    def load_session_state(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load persisted resumable session state dict, or None if absent."""
        sid = resolve_session_id(session_id, context="sqlite-session-store")
        conn = self._get_connection()
        try:
            row = conn.execute(
                "SELECT state_json FROM session_states WHERE session_id=?",
                (sid,),
            ).fetchone()
        except sqlite3.OperationalError:
            return None
        if not row:
            return None
        try:
            data = json.loads(row["state_json"])
            if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
                # Tampered/corrupt rows must fail closed instead of exposing a
                # raw payload that bypassed the write-side redactor.
                return None
            return redact_data(data["state"])
        except Exception:
            return None

    def get_snapshot(self, session_id: str, snapshot_id: str) -> Optional[str]:
        return self._snap.get_snapshot(session_id, snapshot_id)

    def revert_session(
        self, session_id: str, keep_messages: Optional[object] = False
    ) -> Dict[str, Any]:
        return self._snap.revert_session(session_id, keep_messages)

    def _revert_session_keep_messages(
        self, session_id: str, keep_messages: bool = False
    ) -> Dict[str, Any]:
        return self._snap._revert_session_keep_messages(session_id, keep_messages)

    def close(self) -> None:
        self._cm.close()

    # ------------------------------------------------------------------
    # High-level convenience API (parity with JsonlSessionStore)
    # ------------------------------------------------------------------

    def _execute_write(self, sql: str, params: tuple = ()):
        try:
            with self._lock:
                conn = self._get_writer_connection()
                cur = conn.execute(sql, params)
                conn.commit()
                return cur
        except Exception as e:
            logger.error("SqliteSessionStore: write failed: %s", e)
            raise

    def add_message(self, session_id: str, role: str, content: str) -> None:
        sid = resolve_session_id(session_id, context="sqlite-session-store")
        safe_content = redact_secrets(content)
        self._execute_write(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (sid, role, safe_content),
        )

    def get_messages(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]

    def iter_records(self, session_id: str) -> Iterator[Dict[str, Any]]:
        """Yield every message for *session_id* in chronological order.

        Sqlite-parity counterpart of ``JsonlSessionStore.iter_records``: a lazy
        generator that yields one message row at a time (bounded memory) rather
        than materialising the full session. Records are yield as
        ``{"session_id", "role", "content", "created_at"}`` dicts, matching the
        message representation the ``messages`` table stores.
        """
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT session_id, role, content, created_at "
            "FROM messages WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        )
        for row in rows:
            yield {
                "session_id": row["session_id"],
                "role": row["role"],
                "content": row["content"],
                "created_at": row["created_at"],
            }

    def read_page(
        self, session_id: str, page_size: int, offset: int = 0
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Return a page of messages plus whether more records remain.

        Sqlite-parity counterpart of ``JsonlSessionStore.read_page``: a
        cursor/page API that materialises only the requested page (up to
        *page_size* messages) and reports an explicit ``has_more`` signal so
        callers paginate instead of silently dropping data.
        """
        if page_size < 1:
            raise ValueError("page_size must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")

        conn = self._get_connection()
        rows = conn.execute(
            "SELECT session_id, role, content, created_at "
            "FROM messages WHERE session_id=? ORDER BY created_at, id "
            "LIMIT ? OFFSET ?",
            (resolve_session_id(session_id, context="sqlite-session-store"), page_size + 1, offset),
        ).fetchall()
        page = [
            {
                "session_id": r["session_id"],
                "role": r["role"],
                "content": r["content"],
                "created_at": r["created_at"],
            }
            for r in rows[:page_size]
        ]
        has_more = len(rows) > page_size
        return page, has_more

    def search(
        self,
        query: str,
        session_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Full-text search using FTS5.

        Args:
            query: Search query (supports FTS5 operators like AND, OR, NOT)
            session_id: Optional session filter
            limit: Maximum results to return

        Returns:
            List of matching message dicts with session_id, role, content
        """
        if not query or not query.strip():
            return []

        conn = self._get_connection()

        try:
            sql, _ = build_message_search_sql(session_id=session_id)
            params = build_message_search_params(
                query=query,
                limit=limit,
                session_id=session_id,
            )
            rows = conn.execute(sql, params).fetchall()

            return map_search_rows(rows)
        except Exception as e:
            logger.warning(
                f"SqliteSessionStore: FTS search error: {e}; falling back to LIKE search"
            )
            return self._search_fallback(query, session_id=session_id, limit=limit)

    def _search_fallback(
        self,
        query: str,
        session_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Fallback LIKE-based search when FTS is unavailable."""
        conn = self._get_connection()
        sql = build_like_search_sql(session_id=session_id)
        params = build_like_search_params(
            query=query,
            limit=limit,
            session_id=session_id,
        )
        rows = conn.execute(sql, params).fetchall()

        return map_like_search_rows(rows)

    def add_tool_call(
        self,
        session_id: str,
        tool_name: str,
        args: Any,
        result: Any,
        success: bool = True,
    ) -> None:
        sid = resolve_session_id(session_id, context="sqlite-session-store")
        safe_args = redact_data(args)
        safe_result = redact_data(result)
        try:
            args_text = json.dumps(safe_args, ensure_ascii=False)
        except Exception:
            args_text = str(safe_args)
        try:
            result_text = json.dumps(safe_result, ensure_ascii=False)
        except Exception:
            result_text = str(safe_result)
        self._execute_write(
            "INSERT INTO tool_calls (session_id, tool_name, args, result, success) VALUES (?, ?, ?, ?, ?)",
            (sid, tool_name, args_text, result_text, 1 if success else 0),
        )

    def get_tool_calls(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT tool_name, args, result, success FROM tool_calls WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchall()
        return map_tool_call_rows(rows)

    def add_plan(self, session_id: str, plan: Any, status: str = "active") -> None:
        from src.core.security.redaction import redact_secrets

        sid = resolve_session_id(session_id, context="sqlite-session-store")
        plan_text = (
            plan if isinstance(plan, str) else json.dumps(plan, ensure_ascii=False)
        )
        self._execute_write(
            "INSERT INTO plans (session_id, plan, status) VALUES (?, ?, ?)",
            (sid, redact_secrets(plan_text), status),
        )

    def get_plans(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT plan, status FROM plans WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchall()
        return [{"plan": r["plan"], "status": r["status"]} for r in rows]

    # P3-T4: Cross-session plan resumption via session_plans table
    def save_plan(self, session_id: str, plan: list, task: str, step: int) -> None:
        """Persist the current plan to the session store for cross-session resumption."""
        import datetime
        from src.core.security.redaction import redact_secrets

        self._execute_write(
            """INSERT OR REPLACE INTO session_plans
               (session_id, plan_json, task, current_step, saved_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                resolve_session_id(session_id, context="sqlite-session-store"),
                redact_secrets(json.dumps(plan, ensure_ascii=False)),
                redact_secrets(task or ""),
                step,
                datetime.datetime.utcnow().isoformat(),
            ),
        )

    def load_plan(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load the most recently saved plan for cross-session resumption.

        Returns a dict with keys ``plan``, ``task``, ``current_step`` or ``None``.
        """
        conn = self._get_connection()
        row = conn.execute(
            "SELECT plan_json, task, current_step FROM session_plans WHERE session_id = ?",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchone()
        if row:
            try:
                return {
                    "plan": json.loads(row["plan_json"]),
                    "task": row["task"],
                    "current_step": row["current_step"],
                }
            except Exception:
                return None
        return None

    # Error types that are transient / expected and should NOT be promoted to mistakes.
    _TRANSIENT_ERROR_TYPES: frozenset = frozenset(
        {"timeout", "permission_denied", "user_denied", "cancelled", "rate_limit"}
    )

    def add_error(
        self,
        session_id: str,
        error_type: str,
        error_message: str,
        context: Optional[Any] = None,
    ) -> None:
        from src.core.security.redaction import redact_secrets

        sid = resolve_session_id(session_id, context="sqlite-session-store")
        try:
            ctx = (
                json.dumps(context, ensure_ascii=False) if context is not None else None
            )
        except Exception:
            ctx = str(context)
        clean_err = redact_secrets(str(error_message))
        clean_ctx = redact_secrets(ctx) if ctx is not None else None
        self._execute_write(
            "INSERT INTO errors (session_id, error_type, error_message, context) VALUES (?, ?, ?, ?)",
            (sid, error_type, clean_err, clean_ctx),
        )
        # Learning loop: auto-promote non-transient errors to the mistakes table
        # so they are available for cross-session FTS retrieval.
        if error_type not in self._TRANSIENT_ERROR_TYPES:
            try:
                self.add_mistake(
                    session_id=sid,
                    summary=f"{error_type}: {clean_err[:100]}",
                    context=clean_err[:400],
                    tool=None,
                )
            except Exception:
                pass  # never let mistake recording block error recording

    def get_errors(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT error_type, error_message, context FROM errors WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchall()
        return map_error_rows(rows)

    def add_decision(
        self, session_id: str, decision: str, rationale: Optional[str] = None
    ) -> None:
        from src.core.security.redaction import redact_secrets

        sid = resolve_session_id(session_id, context="sqlite-session-store")
        clean_decision = redact_secrets(str(decision))
        clean_rationale = redact_secrets(str(rationale)) if rationale else None
        self._execute_write(
            "INSERT INTO decisions (session_id, decision, rationale) VALUES (?, ?, ?)",
            (sid, clean_decision, clean_rationale),
        )
        # Auto-flush recent decisions to the decisions.json sidecar so callers
        # that expect an immediate on-disk decisions file observe the new
        # decision. This is best-effort: failures should not propagate.
        try:
            self.write_decisions_json()
        except Exception:
            logger.debug(
                "SqliteSessionStore: write_decisions_json failed\n%s",
                traceback.format_exc(),
            )

    def add_grill_decision(
        self,
        session_id: str,
        *,
        question: str,
        answer: str,
        rationale: Optional[str] = None,
        assumed_defaults: Optional[List[str]] = None,
        open_risks: Optional[List[str]] = None,
    ) -> None:
        """AU-10: record a requirements-grill decision (five-field schema).

        REDACTION-PINNED: every text field is redacted at the sink, before it
        reaches the DB or the decisions.json sidecar — secrets never enter.
        The legacy ``decision`` column carries the chosen answer so old
        readers stay meaningful; the grill-specific fields (question,
        assumed defaults, open risks) live in ``details_json``.
        """

        def _clean(value: Optional[str]) -> Optional[str]:
            return redact_secrets(str(value)) if value is not None else None

        def _clean_list(values: Optional[List[str]]) -> List[str]:
            return [redact_secrets(str(v)) for v in (values or [])]

        details = {
            "question": _clean(question) or "",
            "assumed_defaults": _clean_list(assumed_defaults),
            "open_risks": _clean_list(open_risks),
        }
        self._execute_write(
            "INSERT INTO decisions (session_id, decision, rationale, details_json) "
            "VALUES (?, ?, ?, ?)",
            (
                resolve_session_id(session_id, context="sqlite-session-store"),
                _clean(answer) or "",
                _clean(rationale),
                json.dumps(details),
            ),
        )
        # Same best-effort sidecar flush as add_decision: callers that expect
        # an immediate on-disk decisions file observe the new record.
        try:
            self.write_decisions_json()
        except Exception:
            logger.debug(
                "SqliteSessionStore: write_decisions_json failed\n%s",
                traceback.format_exc(),
            )

    def get_decisions(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT decision, rationale, details_json, created_at FROM decisions WHERE session_id=? ORDER BY created_at, id",
            (resolve_session_id(session_id, context="sqlite-session-store"),),
        ).fetchall()
        from src.core.memory.sqlite_store_sidecar import parse_details_payload

        records: List[Dict[str, Any]] = []
        for r in rows:
            record: Dict[str, Any] = {
                "decision": r["decision"],
                "rationale": r["rationale"],
                "ts": r["created_at"],
                "provenance": {
                    "source": "session_decision",
                    "trust_level": "untrusted_reference",
                    "sanitized": True,
                },
            }
            # AU-10: grill decision schema — project the details_json fields
            # when present (redacted at insert; redaction is idempotent).
            details = parse_details_payload(r["details_json"])
            if details.get("question"):
                record["question"] = details["question"]
                record["answer"] = record["decision"]
            for key in ("assumed_defaults", "open_risks"):
                if details.get(key):
                    record[key] = details[key]
            records.append(record)
        return records

    # ------------------------------------------------------------------
    # Mistake retrieval (learning loop — FTS5 BM25)
    # ------------------------------------------------------------------

    def add_mistake(
        self,
        session_id: str,
        summary: str,
        context: Optional[str] = None,
        tool: Optional[str] = None,
    ) -> None:
        """Record a mistake for cross-session retrieval.

        Args:
            session_id: Current session identifier.
            summary:    Short description of what went wrong (used for FTS).
            context:    Optional surrounding context (e.g. tool args, error message).
            tool:       Optional tool name that produced the error.
        """
        from src.core.security.redaction import redact_secrets

        clean_summary = redact_secrets(str(summary))
        clean_context = redact_secrets(str(context)) if context else ""
        self._execute_write(
            "INSERT INTO mistakes (session_id, summary, context, tool) VALUES (?, ?, ?, ?)",
            (resolve_session_id(session_id, context="sqlite-session-store"), clean_summary, clean_context, tool or ""),
        )

    def search_mistakes(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Return up to *limit* past mistakes whose summary/context matches *query*.

        Uses FTS5 BM25 ranking when available; falls back to LIKE when not.
        Results are cross-session — this is intentionally workspace-global so
        the agent can learn from mistakes made in earlier sessions.

        Args:
            query: Natural-language query (e.g. the current task description).
            limit: Maximum number of results to return.

        Returns:
            List of dicts with keys: ``summary``, ``context``, ``tool``, ``ts``.
        """
        try:
            conn = self._get_connection()
            # Build an OR query from individual tokens so partial matches rank
            # instead of requiring all words to be present (FTS5 implicit AND).
            # Strip FTS5 special characters to avoid syntax errors.
            fts_query = build_fts_mistake_query(query)
            if not fts_query:
                return []
            rows = conn.execute(
                build_mistake_search_sql(),
                build_mistake_search_params(fts_query=fts_query, limit=limit),
            ).fetchall()
            return map_mistake_rows(rows, include_provenance=True)
        except Exception:
            pass

        # Fallback: LIKE search on summary
        try:
            conn = self._get_connection()
            rows = conn.execute(
                build_mistake_like_search_sql(),
                build_mistake_like_search_params(query=query, limit=limit),
            ).fetchall()
            return map_mistake_rows(rows, include_provenance=True)
        except Exception:
            return []

    def write_decisions_json(self, limit: int = 50) -> None:
        """Collect recent decisions from the DB and write decisions.json sidecar."""
        from src.core.memory._sqlite_session_ops import write_decisions_sidecar_file

        write_decisions_sidecar_file(
            get_connection=self._get_connection,
            workdir=self.workdir,
            agent_context_dir=getattr(self, "_agent_context_dir", None),
            limit=limit,
        )

    def read_recent_decisions(self, max_entries: int = 10) -> List[Dict[str, Any]]:
        """Read recent decisions from DB (preferred) or from decisions.json sidecar."""
        from src.core.memory._sqlite_session_ops import read_recent_decisions_records

        return read_recent_decisions_records(
            get_connection=self._get_connection,
            workdir=self.workdir,
            agent_context_dir=getattr(self, "_agent_context_dir", None),
            max_entries=max_entries,
        )

    def list_sessions(self) -> List[str]:
        conn = self._get_connection()
        rows = conn.execute(
            "SELECT DISTINCT session_id FROM (SELECT session_id FROM messages UNION SELECT session_id FROM tool_calls UNION SELECT session_id FROM errors UNION SELECT session_id FROM plans UNION SELECT session_id FROM decisions)"
        ).fetchall()
        return extract_session_ids(rows)

    def delete_session(self, session_id: str) -> int:
        """Delete rows in all tables for *session_id* and return total deleted rows."""
        from src.core.memory._sqlite_session_ops import delete_session_rows

        sid = resolve_session_id(session_id, context="sqlite-session-store")
        with self._lock:
            conn = self._get_writer_connection()
            total = delete_session_rows(conn, sid)

        try:
            self.write_decisions_json()
        except Exception as e:
            logger.debug("delete_session: write_decisions_json failed: %s", e)

        return total

    def fork_session(self, session_id: str, fork_id: Optional[str] = None) -> str:
        """Create an independent copy of *session_id* with a new session id."""
        from src.core.memory._sqlite_session_ops import fork_session_rows

        sid = resolve_session_id(session_id, context="sqlite-session-store")
        if sid not in self.list_sessions():
            raise ValueError(
                f"fork_session: source session '{session_id}' does not exist"
            )

        new_id = fork_id or uuid.uuid4().hex
        with self._lock:
            conn = self._get_writer_connection()
            fork_session_rows(conn, source_session_id=sid, dest_session_id=new_id)
        return new_id

    def get_session_summary(self, session_id: str) -> Dict[str, Any]:
        sid = resolve_session_id(session_id, context="sqlite-session-store")
        conn = self._get_connection()
        summary = base_summary(sid)
        for table_name, primary_key, secondary_key in count_summary_fields():
            try:
                row = conn.execute(
                    f"SELECT COUNT(*) FROM {table_name} WHERE session_id=?", (sid,)  # noqa: S608 -- table_name from internal count_summary_fields()
                ).fetchone()
                count = int(row[0]) if row else 0
                summary[primary_key] = count
                summary[secondary_key] = count
            except Exception:
                pass
        return summary

    # P4-T3: Cross-session memory retrieval helpers
    def get_recent_sessions(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Return the most recently active session IDs (by latest message).

        Returns a list of dicts with ``session_id`` and ``last_active`` keys.
        """
        conn = self._get_connection()
        try:
            rows = conn.execute(
                """SELECT session_id, MAX(created_at) as last_active
                   FROM messages
                   GROUP BY session_id
                   ORDER BY last_active DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
            return [{"session_id": r["session_id"], "last_active": r["last_active"]} for r in rows]
        except Exception:
            return []

    def get_session_text_summary(self, session_id: str, max_chars: int = 500) -> str:
        """Return a short human-readable text summary of a session.

        Pulls the first user message and the last assistant message as a proxy
        for what the session was about. Returns an empty string on any error.
        """
        conn = self._get_connection()
        try:
            first_user = conn.execute(
                "SELECT content FROM messages WHERE session_id=? AND role='user' ORDER BY created_at ASC, id ASC LIMIT 1",
                (resolve_session_id(session_id, context="sqlite-session-store"),),
            ).fetchone()
            last_assistant = conn.execute(
                "SELECT content FROM messages WHERE session_id=? AND role='assistant' ORDER BY created_at DESC, id DESC LIMIT 1",
                (resolve_session_id(session_id, context="sqlite-session-store"),),
            ).fetchone()
            parts = []
            if first_user:
                parts.append(f"Task: {first_user['content'][:200]}")
            if last_assistant:
                parts.append(f"Result: {last_assistant['content'][:200]}")
            return "; ".join(parts)[:max_chars]
        except Exception:
            return ""
