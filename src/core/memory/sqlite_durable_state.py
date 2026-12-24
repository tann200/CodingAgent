"""DP-6a: Durable step, revision, verification evidence, and snapshot disposition store.

Collaborator owned by ``SqliteSessionStore`` (canonical SQLite backend) plus an
ephemeral ``InMemoryDurableState`` counterpart for ``NullSessionStore`` so
``--private`` sessions remain strictly in memory with zero disk writes.

All persisted metadata is secret-redacted fail-closed on both write and read.
Corrupted JSON rows fail closed rather than exposing raw payloads.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

from src.core.memory.session_ids import resolve_session_id
from src.core.security.redaction import redact_data, redact_secrets

logger = logging.getLogger(__name__)

VALID_STEP_STATUSES = frozenset(
    {
        "open",
        "edited",
        "verified",
        "committed",
        "commit_unconfirmed",
        "rolled_back",
        "rollback_failed",
    }
)
TERMINAL_STEP_STATUSES = frozenset({"committed", "rolled_back"})
_MAX_PATHS = 50
_MAX_PATH_LEN = 300


def _clean_str(value: Any, limit: int = 300) -> str:
    if value is None:
        return ""
    return redact_secrets(str(value))[:limit]


def _clean_paths(paths: Optional[Sequence[Any]]) -> List[str]:
    if not paths:
        return []
    seen: set[str] = set()
    cleaned: List[str] = []
    for raw in paths:
        if not isinstance(raw, str) or not raw:
            continue
        safe = redact_secrets(raw)[:_MAX_PATH_LEN]
        if safe and safe not in seen:
            seen.add(safe)
            cleaned.append(safe)
            if len(cleaned) >= _MAX_PATHS:
                break
    return sorted(cleaned)


def _safe_json_loads(raw: Any, expected_type: type) -> Any:
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except Exception:
        return None
    if not isinstance(parsed, expected_type):
        return None
    return redact_data(parsed)


class DurableStateManager:
    """SQLite-backed collaborator for durable step, revision, and evidence records."""

    def __init__(self, conn_manager: Any, store_lock: threading.RLock) -> None:
        self._cm = conn_manager
        self._lock = store_lock

    def _writer(self) -> sqlite3.Connection:
        return self._cm.get_writer_connection()

    def _reader(self) -> sqlite3.Connection:
        return self._cm.get_connection()

    # ------------------------------------------------------------------
    # Step & snapshot dispositions
    # ------------------------------------------------------------------

    def record_step_disposition(
        self,
        session_id: str,
        step_id: str,
        snapshot_id: str,
        status: str,
        *,
        revision: int = 0,
        modified_files: Optional[Sequence[str]] = None,
        residual_files: Optional[Sequence[str]] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if status not in VALID_STEP_STATUSES:
            raise ValueError(f"Unsupported step disposition status: {status!r}")
        sid = _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200)
        stid = _clean_str(step_id, 200)
        snap = _clean_str(snapshot_id, 200)
        if not stid:
            raise ValueError("step_id must be non-empty")
        mod_json = json.dumps(_clean_paths(modified_files), ensure_ascii=False)
        res_json = json.dumps(_clean_paths(residual_files), ensure_ascii=False)
        det_payload = redact_data(details) if isinstance(details, dict) else {}
        det_json = json.dumps(det_payload, ensure_ascii=False, default=str)
        rev = max(0, int(revision))

        with self._lock:
            conn = self._writer()
            conn.execute(
                """
                INSERT INTO step_dispositions (
                    step_id, session_id, snapshot_id, status, workspace_revision,
                    modified_files_json, residual_files_json, details_json,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(step_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    snapshot_id = excluded.snapshot_id,
                    status = excluded.status,
                    workspace_revision = MAX(step_dispositions.workspace_revision, excluded.workspace_revision),
                    modified_files_json = CASE
                        WHEN excluded.modified_files_json != '[]' THEN excluded.modified_files_json
                        ELSE step_dispositions.modified_files_json
                    END,
                    residual_files_json = CASE
                        WHEN excluded.status IN ('committed', 'rolled_back') THEN '[]'
                        WHEN excluded.residual_files_json != '[]' THEN excluded.residual_files_json
                        ELSE step_dispositions.residual_files_json
                    END,
                    details_json = excluded.details_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (stid, sid, snap, status, rev, mod_json, res_json, det_json),
            )
            conn.commit()

    def _row_to_disposition(self, row: sqlite3.Row) -> Optional[Dict[str, Any]]:
        status = str(row["status"] or "")
        if status not in VALID_STEP_STATUSES:
            return None
        mod = _safe_json_loads(row["modified_files_json"], list)
        res = _safe_json_loads(row["residual_files_json"], list)
        det = _safe_json_loads(row["details_json"], dict)
        if mod is None or res is None or det is None:
            return None
        return {
            "step_id": _clean_str(row["step_id"], 200),
            "session_id": _clean_str(row["session_id"], 200),
            "snapshot_id": _clean_str(row["snapshot_id"], 200),
            "status": status,
            "workspace_revision": int(row["workspace_revision"] or 0),
            "modified_files": _clean_paths(mod),
            "residual_files": _clean_paths(res),
            "details": det,
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def get_step_disposition(self, step_id: str) -> Optional[Dict[str, Any]]:
        conn = self._reader()
        try:
            row = conn.execute(
                "SELECT * FROM step_dispositions WHERE step_id = ?",
                (str(step_id),),
            ).fetchone()
        except sqlite3.OperationalError:
            return None
        if not row:
            return None
        return self._row_to_disposition(row)

    def list_step_dispositions(
        self,
        session_id: str,
        *,
        statuses: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        conn = self._reader()
        try:
            if statuses:
                valid = [s for s in statuses if s in VALID_STEP_STATUSES]
                if not valid:
                    return []
                placeholders = ",".join("?" for _ in valid)
                rows = conn.execute(
                    f"SELECT * FROM step_dispositions WHERE session_id = ? "  # noqa: S608 -- f-string interpolates only ? placeholders; values are bound
                    f"AND status IN ({placeholders}) ORDER BY created_at, step_id",
                    (sid, *valid),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM step_dispositions WHERE session_id = ? "
                    "ORDER BY created_at, step_id",
                    (sid,),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        out: List[Dict[str, Any]] = []
        for row in rows:
            parsed = self._row_to_disposition(row)
            if parsed is not None:
                out.append(parsed)
        return out

    def get_unresolved_dispositions(self, session_id: str) -> List[Dict[str, Any]]:
        unresolved = sorted(VALID_STEP_STATUSES - TERMINAL_STEP_STATUSES)
        return self.list_step_dispositions(session_id, statuses=unresolved)

    # ------------------------------------------------------------------
    # Action revisions
    # ------------------------------------------------------------------

    def record_action_revision(
        self,
        session_id: str,
        *,
        step_id: Optional[str] = None,
        revision: int,
        action_type: str,
        tool_name: Optional[str] = None,
        target_paths: Optional[Sequence[str]] = None,
        workspace_fingerprint: str = "",
    ) -> int:
        sid = _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200)
        stid = _clean_str(step_id, 200) if step_id else None
        rev = max(0, int(revision))
        act = _clean_str(action_type, 80)
        tname = _clean_str(tool_name, 120) if tool_name else None
        paths_json = json.dumps(_clean_paths(target_paths), ensure_ascii=False)
        fp = _clean_str(workspace_fingerprint, 128)

        with self._lock:
            conn = self._writer()
            cur = conn.execute(
                """
                INSERT INTO action_revisions (
                    session_id, step_id, revision, action_type, tool_name,
                    target_paths_json, workspace_fingerprint
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, stid, rev, act, tname, paths_json, fp),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def get_latest_revision(self, session_id: str) -> int:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        conn = self._reader()
        try:
            row = conn.execute(
                "SELECT MAX(revision) AS max_rev FROM action_revisions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            act_rev = int(row["max_rev"]) if row and row["max_rev"] is not None else 0
            row2 = conn.execute(
                "SELECT MAX(workspace_revision) AS max_rev FROM step_dispositions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            step_rev = int(row2["max_rev"]) if row2 and row2["max_rev"] is not None else 0
            return max(act_rev, step_rev)
        except sqlite3.OperationalError:
            return 0

    def list_action_revisions(
        self, session_id: str, *, step_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        conn = self._reader()
        try:
            if step_id is not None:
                rows = conn.execute(
                    "SELECT * FROM action_revisions WHERE session_id = ? AND step_id = ? "
                    "ORDER BY revision, id",
                    (sid, str(step_id)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM action_revisions WHERE session_id = ? ORDER BY revision, id",
                    (sid,),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        out: List[Dict[str, Any]] = []
        for row in rows:
            paths = _safe_json_loads(row["target_paths_json"], list)
            if paths is None:
                continue
            out.append(
                {
                    "id": int(row["id"]),
                    "session_id": _clean_str(row["session_id"], 200),
                    "step_id": _clean_str(row["step_id"], 200) if row["step_id"] else None,
                    "revision": int(row["revision"] or 0),
                    "action_type": _clean_str(row["action_type"], 80),
                    "tool_name": _clean_str(row["tool_name"], 120) if row["tool_name"] else None,
                    "target_paths": _clean_paths(paths),
                    "workspace_fingerprint": _clean_str(row["workspace_fingerprint"], 128),
                    "created_at": str(row["created_at"] or ""),
                }
            )
        return out

    # ------------------------------------------------------------------
    # Verification evidence & receipts
    # ------------------------------------------------------------------

    def record_verification_evidence(
        self,
        session_id: str,
        *,
        step_id: Optional[str] = None,
        revision: int,
        workspace_fingerprint: str = "",
        check_name: str,
        command: Optional[str] = None,
        passed: bool = False,
        sandbox_enforced: bool = False,
        authority: str = "unconfirmed",
        receipt: Optional[Dict[str, Any]] = None,
    ) -> int:
        sid = _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200)
        stid = _clean_str(step_id, 200) if step_id else None
        rev = max(0, int(revision))
        fp = _clean_str(workspace_fingerprint, 128)
        cname = _clean_str(check_name or "unknown", 120)
        cmd = _clean_str(command, 400) if command else None
        auth = _clean_str(authority or "unconfirmed", 40)
        rec_payload = redact_data(receipt) if isinstance(receipt, dict) else {}
        rec_json = json.dumps(rec_payload, ensure_ascii=False, default=str)

        with self._lock:
            conn = self._writer()
            cur = conn.execute(
                """
                INSERT INTO verification_evidence (
                    session_id, step_id, revision, workspace_fingerprint,
                    check_name, command, passed, sandbox_enforced, authority,
                    receipt_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    stid,
                    rev,
                    fp,
                    cname,
                    cmd,
                    1 if passed else 0,
                    1 if sandbox_enforced else 0,
                    auth,
                    rec_json,
                ),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def _row_to_evidence(self, row: sqlite3.Row) -> Optional[Dict[str, Any]]:
        rec = _safe_json_loads(row["receipt_json"], dict)
        if rec is None:
            return None
        return {
            "id": int(row["id"]),
            "session_id": _clean_str(row["session_id"], 200),
            "step_id": _clean_str(row["step_id"], 200) if row["step_id"] else None,
            "revision": int(row["revision"] or 0),
            "workspace_fingerprint": _clean_str(row["workspace_fingerprint"], 128),
            "check_name": _clean_str(row["check_name"], 120),
            "command": _clean_str(row["command"], 400) if row["command"] else None,
            "passed": bool(row["passed"]),
            "sandbox_enforced": bool(row["sandbox_enforced"]),
            "authority": _clean_str(row["authority"], 40),
            "receipt": rec,
            "created_at": str(row["created_at"] or ""),
        }

    def get_valid_verification_evidence(
        self,
        session_id: str,
        *,
        current_revision: int,
        current_fingerprint: str,
        check_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return confirmed, sandbox-enforced passing evidence valid for the exact revision+fingerprint."""
        if not isinstance(current_fingerprint, str) or not current_fingerprint.strip():
            return []
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        latest_rev = self.get_latest_revision(sid)
        if int(current_revision) < latest_rev:
            return []

        conn = self._reader()
        try:
            if check_name:
                rows = conn.execute(
                    """
                    SELECT * FROM verification_evidence
                    WHERE session_id = ? AND revision = ? AND workspace_fingerprint = ?
                      AND passed = 1 AND sandbox_enforced = 1 AND authority = 'confirmed'
                      AND check_name = ?
                    ORDER BY created_at, id
                    """,
                    (sid, int(current_revision), current_fingerprint, check_name),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM verification_evidence
                    WHERE session_id = ? AND revision = ? AND workspace_fingerprint = ?
                      AND passed = 1 AND sandbox_enforced = 1 AND authority = 'confirmed'
                      AND check_name != 'terminal_receipt'
                    ORDER BY created_at, id
                    """,
                    (sid, int(current_revision), current_fingerprint),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        out: List[Dict[str, Any]] = []
        for row in rows:
            parsed = self._row_to_evidence(row)
            if parsed is not None:
                out.append(parsed)
        return out

    def get_latest_receipt(
        self,
        session_id: str,
        *,
        current_revision: Optional[int] = None,
        current_fingerprint: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Return the latest terminal receipt if valid for the requested revision/fingerprint."""
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        conn = self._reader()
        try:
            row = conn.execute(
                """
                SELECT * FROM verification_evidence
                WHERE session_id = ? AND check_name = 'terminal_receipt'
                ORDER BY id DESC LIMIT 1
                """,
                (sid,),
            ).fetchone()
        except sqlite3.OperationalError:
            return None
        if not row:
            return None
        parsed = self._row_to_evidence(row)
        if parsed is None:
            return None
        if current_revision is not None:
            latest_rev = self.get_latest_revision(sid)
            if parsed["revision"] != int(current_revision) or parsed["revision"] < latest_rev:
                return None
        if current_fingerprint is not None:
            if not current_fingerprint.strip() or parsed["workspace_fingerprint"] != current_fingerprint:
                return None
        return parsed


class InMemoryDurableState:
    """In-memory durable state counterpart for ``NullSessionStore`` (private mode)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dispositions: Dict[str, Dict[str, Any]] = {}
        self._revisions: List[Dict[str, Any]] = []
        self._evidence: List[Dict[str, Any]] = []

    def record_step_disposition(
        self,
        session_id: str,
        step_id: str,
        snapshot_id: str,
        status: str,
        *,
        revision: int = 0,
        modified_files: Optional[Sequence[str]] = None,
        residual_files: Optional[Sequence[str]] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if status not in VALID_STEP_STATUSES:
            raise ValueError(f"Unsupported step disposition status: {status!r}")
        now = str(time.time())
        with self._lock:
            existing = self._dispositions.get(step_id)
            mod = _clean_paths(modified_files) or (existing["modified_files"] if existing else [])
            if status in TERMINAL_STEP_STATUSES:
                res: List[str] = []
            else:
                res = _clean_paths(residual_files) or (existing["residual_files"] if existing else [])
            self._dispositions[step_id] = {
                "step_id": _clean_str(step_id, 200),
                "session_id": _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200),
                "snapshot_id": _clean_str(snapshot_id, 200),
                "status": status,
                "workspace_revision": max(
                    existing["workspace_revision"] if existing else 0, max(0, int(revision))
                ),
                "modified_files": mod,
                "residual_files": res,
                "details": redact_data(details) if isinstance(details, dict) else {},
                "created_at": existing["created_at"] if existing else now,
                "updated_at": now,
            }

    def get_step_disposition(self, step_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self._dispositions.get(str(step_id))
            return dict(item) if item is not None else None

    def list_step_dispositions(
        self, session_id: str, *, statuses: Optional[Sequence[str]] = None
    ) -> List[Dict[str, Any]]:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        allowed = set(statuses) if statuses else None
        with self._lock:
            return [
                dict(d)
                for d in self._dispositions.values()
                if d["session_id"] == sid and (allowed is None or d["status"] in allowed)
            ]

    def get_unresolved_dispositions(self, session_id: str) -> List[Dict[str, Any]]:
        return self.list_step_dispositions(
            session_id, statuses=sorted(VALID_STEP_STATUSES - TERMINAL_STEP_STATUSES)
        )

    def record_action_revision(
        self,
        session_id: str,
        *,
        step_id: Optional[str] = None,
        revision: int,
        action_type: str,
        tool_name: Optional[str] = None,
        target_paths: Optional[Sequence[str]] = None,
        workspace_fingerprint: str = "",
    ) -> int:
        with self._lock:
            row_id = len(self._revisions) + 1
            self._revisions.append(
                {
                    "id": row_id,
                    "session_id": _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200),
                    "step_id": _clean_str(step_id, 200) if step_id else None,
                    "revision": max(0, int(revision)),
                    "action_type": _clean_str(action_type, 80),
                    "tool_name": _clean_str(tool_name, 120) if tool_name else None,
                    "target_paths": _clean_paths(target_paths),
                    "workspace_fingerprint": _clean_str(workspace_fingerprint, 128),
                    "created_at": str(time.time()),
                }
            )
            return row_id

    def get_latest_revision(self, session_id: str) -> int:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        with self._lock:
            act_max = max((r["revision"] for r in self._revisions if r["session_id"] == sid), default=0)
            step_max = max(
                (d["workspace_revision"] for d in self._dispositions.values() if d["session_id"] == sid),
                default=0,
            )
            return max(act_max, step_max)

    def list_action_revisions(
        self, session_id: str, *, step_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        with self._lock:
            return [
                dict(r)
                for r in self._revisions
                if r["session_id"] == sid and (step_id is None or r["step_id"] == step_id)
            ]

    def record_verification_evidence(
        self,
        session_id: str,
        *,
        step_id: Optional[str] = None,
        revision: int,
        workspace_fingerprint: str = "",
        check_name: str,
        command: Optional[str] = None,
        passed: bool = False,
        sandbox_enforced: bool = False,
        authority: str = "unconfirmed",
        receipt: Optional[Dict[str, Any]] = None,
    ) -> int:
        with self._lock:
            row_id = len(self._evidence) + 1
            self._evidence.append(
                {
                    "id": row_id,
                    "session_id": _clean_str(resolve_session_id(session_id, context="sqlite-durable-state"), 200),
                    "step_id": _clean_str(step_id, 200) if step_id else None,
                    "revision": max(0, int(revision)),
                    "workspace_fingerprint": _clean_str(workspace_fingerprint, 128),
                    "check_name": _clean_str(check_name or "unknown", 120),
                    "command": _clean_str(command, 400) if command else None,
                    "passed": bool(passed),
                    "sandbox_enforced": bool(sandbox_enforced),
                    "authority": _clean_str(authority or "unconfirmed", 40),
                    "receipt": redact_data(receipt) if isinstance(receipt, dict) else {},
                    "created_at": str(time.time()),
                }
            )
            return row_id

    def get_valid_verification_evidence(
        self,
        session_id: str,
        *,
        current_revision: int,
        current_fingerprint: str,
        check_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not isinstance(current_fingerprint, str) or not current_fingerprint.strip():
            return []
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        if int(current_revision) < self.get_latest_revision(sid):
            return []
        with self._lock:
            return [
                dict(e)
                for e in self._evidence
                if e["session_id"] == sid
                and e["revision"] == int(current_revision)
                and e["workspace_fingerprint"] == current_fingerprint
                and e["passed"] is True
                and e["sandbox_enforced"] is True
                and e["authority"] == "confirmed"
                and (
                    e["check_name"] == check_name
                    if check_name
                    else e["check_name"] != "terminal_receipt"
                )
            ]

    def get_latest_receipt(
        self,
        session_id: str,
        *,
        current_revision: Optional[int] = None,
        current_fingerprint: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        sid = resolve_session_id(session_id, context="sqlite-durable-state")
        with self._lock:
            matches = [
                e for e in self._evidence if e["session_id"] == sid and e["check_name"] == "terminal_receipt"
            ]
        if not matches:
            return None
        latest = dict(matches[-1])
        if current_revision is not None:
            if latest["revision"] != int(current_revision) or latest["revision"] < self.get_latest_revision(sid):
                return None
        if current_fingerprint is not None:
            if not current_fingerprint.strip() or latest["workspace_fingerprint"] != current_fingerprint:
                return None
        return latest
