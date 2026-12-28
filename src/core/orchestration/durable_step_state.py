"""DP-6a: Durable step, revision, verification evidence, and settlement helpers.

Wires live orchestration lifecycle transitions (step open, mutation, verification,
settlement commit/rollback, terminal receipt, and restart recovery inspection)
into the canonical SQLite ``SessionStore`` (or in-memory ``NullSessionStore`` in
``--private`` mode). All helper functions are fail-safe around storage errors so
they never convert a failed settlement or rollback into a false success.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from src.core.memory.session_ids import resolve_session_id
from src.core.security.redaction import redact_data, redact_secrets

logger = logging.getLogger(__name__)

_SETTLEMENT_TO_STATUS = {
    "commit_requested": "committed",
    "committed": "committed",
    "kept_unfinished": "committed",
    "commit_unconfirmed": "commit_unconfirmed",
    "rolled_back": "rolled_back",
    "rollback_failed": "rollback_failed",
    "deferred": "edited",
}
_MAX_HASH_FILE_BYTES = 2 * 1024 * 1024


def _host_enforces_sandbox() -> bool:
    """AU-13/SEC23-H1: True only when this host actually enforces FS+network isolation.

    Lazy import + fail-closed: any import or predicate failure is treated as NOT
    enforced so gates can never accidentally confirm receipts or evidence.
    """
    try:
        from src.tools.sandbox import sandbox_enforces_fs_and_network

        return bool(sandbox_enforces_fs_and_network())
    except Exception:
        return False


def _resolve_session_id(orch: Any, state: Optional[Mapping[str, Any]] = None) -> str:
    if isinstance(state, Mapping) and state.get("session_id"):
        return str(state["session_id"])
    for attr in ("session_id", "_current_task_id"):
        val = getattr(orch, attr, None) if orch is not None else None
        if isinstance(val, str) and val:
            return val
    # FU23-H3: fail-safe per-process identity instead of the shared "unknown" bucket.
    return resolve_session_id(None, context="durable-step-state")


def _resolve_store(orch: Any) -> Any:
    if orch is None:
        return None
    store = getattr(orch, "session_store", None)
    if store is None:
        return None
    if getattr(orch, "private", False) and not getattr(store, "private", False):
        # Never write disk records when orchestrator is in private mode.
        return None
    return store


def _current_revision(orch: Any) -> int:
    tracker = getattr(orch, "_validation_debt_tracker", None) if orch is not None else None
    rev = getattr(tracker, "revision", 0)
    try:
        return max(0, int(rev))
    except Exception:
        return 0


def _normalize_tracked_path(raw: str, root: Optional[Path]) -> str:
    if root is None:
        return raw
    try:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = root / candidate
        return candidate.resolve().relative_to(root).as_posix()
    except Exception:
        return raw


def _collect_tracked_paths(
    orch: Any,
    state: Optional[Mapping[str, Any]] = None,
    extra: Optional[Iterable[str]] = None,
) -> List[str]:
    workdir = (
        (state.get("working_dir") if isinstance(state, Mapping) else None)
        or (getattr(orch, "working_dir", None) if orch is not None else None)
    )
    root = Path(str(workdir)).resolve() if workdir else None
    paths: set[str] = set()
    if orch is not None:
        for p in getattr(orch, "_session_modified_files", ()) or ():
            if isinstance(p, str) and p:
                paths.add(_normalize_tracked_path(p, root))
    if isinstance(state, Mapping):
        for p in state.get("modified_files") or ():
            if isinstance(p, str) and p:
                paths.add(_normalize_tracked_path(p, root))
    if extra:
        for p in extra:
            if isinstance(p, str) and p:
                paths.add(_normalize_tracked_path(p, root))
    return sorted(paths)


def compute_workspace_fingerprint(
    workdir: Optional[Any],
    paths: Optional[Sequence[str]] = None,
) -> str:
    """Compute a deterministic SHA-256 fingerprint for *paths* inside *workdir*.

    Read-only: never creates directories or files on disk.
    """
    hasher = hashlib.sha256()
    if not workdir:
        hasher.update(b"NO_WORKDIR")
        return hasher.hexdigest()

    root = Path(str(workdir)).resolve()
    normalized = sorted({str(p) for p in (paths or ()) if isinstance(p, str) and p})
    if not normalized:
        hasher.update(b"EMPTY_TRACKED_PATHS")
        return hasher.hexdigest()

    for raw in normalized:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = root / candidate
        try:
            resolved = candidate.resolve()
            rel = resolved.relative_to(root).as_posix()
        except Exception:
            # Outside workdir or unresolvable: bind raw sanitized label fail-closed.
            hasher.update(f"EXTERNAL:{raw}\n".encode("utf-8", errors="replace"))
            continue

        hasher.update(f"PATH:{rel}\n".encode("utf-8"))
        try:
            if not resolved.exists():
                hasher.update(b"STATE:ABSENT\n")
            elif resolved.is_dir():
                hasher.update(b"STATE:DIR\n")
            else:
                st = resolved.stat()
                hasher.update(f"STATE:FILE:{st.st_size}\n".encode("utf-8"))
                if st.st_size <= _MAX_HASH_FILE_BYTES:
                    with resolved.open("rb") as fh:
                        while True:
                            chunk = fh.read(65536)
                            if not chunk:
                                break
                            hasher.update(chunk)
                else:
                    hasher.update(f"MTIME:{st.st_mtime_ns}\n".encode("utf-8"))
        except OSError:
            hasher.update(b"STATE:UNREADABLE\n")

    return hasher.hexdigest()


def persist_step_open(orch: Any, step_id: str) -> None:
    """Record a newly opened step snapshot disposition."""
    store = _resolve_store(orch)
    if store is None or not hasattr(store, "record_step_disposition"):
        return
    try:
        sid = _resolve_session_id(orch)
        store.record_step_disposition(
            sid,
            step_id,
            step_id,
            "open",
            revision=_current_revision(orch),
            modified_files=[],
            details={"phase": "begin_step_transaction"},
        )
    except Exception as exc:
        logger.debug("durable_step_state: persist_step_open skipped: %s", exc)


def persist_step_mutation(
    orch: Any,
    *,
    tool_name: str,
    paths: Optional[Sequence[str]] = None,
    revision: Optional[int] = None,
) -> None:
    """Persist a workspace mutation revision and advance any open step to ``edited``."""
    store = _resolve_store(orch)
    if store is None:
        return
    try:
        sid = _resolve_session_id(orch)
        rev = _current_revision(orch) if revision is None else max(0, int(revision))
        step_id = getattr(orch, "_step_snapshot_id", None)
        step_str = step_id if isinstance(step_id, str) and step_id else None
        tracked = _collect_tracked_paths(orch, extra=paths)
        fp = compute_workspace_fingerprint(getattr(orch, "working_dir", None), tracked)
        if hasattr(store, "record_action_revision"):
            store.record_action_revision(
                sid,
                step_id=step_str,
                revision=rev,
                action_type="mutation",
                tool_name=tool_name,
                target_paths=list(paths or tracked),
                workspace_fingerprint=fp,
            )
        if step_str and hasattr(store, "record_step_disposition"):
            store.record_step_disposition(
                sid,
                step_str,
                step_str,
                "edited",
                revision=rev,
                modified_files=tracked,
                details={"last_tool": redact_secrets(str(tool_name))[:120], "fingerprint": fp},
            )
    except Exception as exc:
        logger.debug("durable_step_state: persist_step_mutation skipped: %s", exc)


def persist_verification_evidence(
    orch: Any,
    state: Optional[Mapping[str, Any]],
    *,
    results: Mapping[str, Any],
    verification_passed: bool,
    settlement: str,
) -> None:
    """Persist revision-bound verification check outcomes and update open step disposition."""
    store = _resolve_store(orch)
    if store is None:
        return
    try:
        sid = _resolve_session_id(orch, state)
        rev = _current_revision(orch)
        step_id = getattr(orch, "_step_snapshot_id", None)
        step_str = step_id if isinstance(step_id, str) and step_id else None
        tracked = _collect_tracked_paths(orch, state)
        workdir = (
            (state.get("working_dir") if isinstance(state, Mapping) else None)
            or getattr(orch, "working_dir", None)
        )
        fp = compute_workspace_fingerprint(workdir, tracked)

        if hasattr(store, "record_verification_evidence"):
            enforced_host = _host_enforces_sandbox()
            for check_name, raw in (results or {}).items():
                if not isinstance(raw, Mapping) or check_name == "step_rollback":
                    continue
                status = str(raw.get("status") or "")
                passed = bool(
                    status == "ok"
                    and raw.get("ok") is not False
                    and not raw.get("error")
                    and not raw.get("skipped")
                )
                raw_enforced = bool(raw.get("sandbox_enforced") is True)
                sandbox_enforced = raw_enforced and enforced_host
                cmd = raw.get("command") if isinstance(raw.get("command"), str) else None
                if not raw_enforced and isinstance(raw.get("commands"), list):
                    cmds = [c for c in raw["commands"] if isinstance(c, Mapping)]
                    if cmds and all(c.get("sandbox_enforced") is True for c in cmds) and enforced_host:
                        sandbox_enforced = True
                    if not cmd and cmds and isinstance(cmds[0].get("command"), str):
                        cmd = str(cmds[0]["command"])
                authority = "confirmed" if (passed and sandbox_enforced) else "unconfirmed"
                store.record_verification_evidence(
                    sid,
                    step_id=step_str,
                    revision=rev,
                    workspace_fingerprint=fp,
                    check_name=str(check_name),
                    command=cmd,
                    passed=passed,
                    sandbox_enforced=sandbox_enforced,
                    authority=authority,
                    receipt=redact_data(
                        {
                            "status": status,
                            "returncode": raw.get("returncode"),
                            "skipped": bool(raw.get("skipped")),
                        }
                    ),
                )
        if hasattr(store, "record_action_revision"):
            store.record_action_revision(
                sid,
                step_id=step_str,
                revision=rev,
                action_type="check",
                tool_name="verification_node",
                target_paths=tracked,
                workspace_fingerprint=fp,
            )
        if step_str and verification_passed and settlement not in ("commit_requested", "rolled_back", "rollback_failed"):
            if hasattr(store, "record_step_disposition"):
                store.record_step_disposition(
                    sid,
                    step_str,
                    step_str,
                    "verified",
                    revision=rev,
                    modified_files=tracked,
                    details={"verification_passed": True, "fingerprint": fp},
                )
    except Exception as exc:
        logger.debug("durable_step_state: persist_verification_evidence skipped: %s", exc)


def persist_step_settlement(
    orch: Any,
    state: Optional[Mapping[str, Any]],
    *,
    snapshot_id: str,
    settlement: str,
    residual_files: Optional[Sequence[str]] = None,
) -> None:
    """Persist commit, rollback, or rollback_failed disposition for *snapshot_id*."""
    store = _resolve_store(orch)
    if store is None or not snapshot_id:
        return
    status = _SETTLEMENT_TO_STATUS.get(settlement)
    if status is None:
        return
    try:
        sid = _resolve_session_id(orch, state)
        rev = _current_revision(orch)
        tracked = _collect_tracked_paths(orch, state)
        workdir = (
            (state.get("working_dir") if isinstance(state, Mapping) else None)
            or getattr(orch, "working_dir", None)
        )
        fp = compute_workspace_fingerprint(workdir, tracked)
        if hasattr(store, "record_step_disposition"):
            store.record_step_disposition(
                sid,
                snapshot_id,
                snapshot_id,
                status,
                revision=rev,
                modified_files=tracked,
                residual_files=list(residual_files or []),
                details={"settlement": settlement, "fingerprint": fp},
            )
        if hasattr(store, "record_action_revision"):
            action_type = (
                "commit"
                if status in ("committed", "commit_unconfirmed")
                else "rollback"
                if status == "rolled_back"
                else "rollback_failed"
            )
            store.record_action_revision(
                sid,
                step_id=snapshot_id,
                revision=rev,
                action_type=action_type,
                tool_name="settlement",
                target_paths=list(residual_files or tracked),
                workspace_fingerprint=fp,
            )
    except Exception as exc:
        logger.debug("durable_step_state: persist_step_settlement skipped: %s", exc)


def persist_terminal_receipt(
    orch: Any,
    state: Optional[Mapping[str, Any]],
    receipt: Mapping[str, Any],
) -> None:
    """Persist a bounded, redacted terminal receipt bound to current revision + fingerprint."""
    store = _resolve_store(orch)
    if store is None or not hasattr(store, "record_verification_evidence"):
        return
    if not isinstance(receipt, Mapping):
        return
    try:
        sid = _resolve_session_id(orch, state)
        rev = _current_revision(orch)
        step_id = getattr(orch, "_step_snapshot_id", None)
        step_str = step_id if isinstance(step_id, str) and step_id else None
        tracked = _collect_tracked_paths(orch, state)
        workdir = (
            (state.get("working_dir") if isinstance(state, Mapping) else None)
            or getattr(orch, "working_dir", None)
        )
        fp = compute_workspace_fingerprint(workdir, tracked)
        outcome = str(receipt.get("outcome") or "blocked")
        passed = outcome == "success"
        enforced_host = _host_enforces_sandbox()
        store.record_verification_evidence(
            sid,
            step_id=step_str,
            revision=rev,
            workspace_fingerprint=fp,
            check_name="terminal_receipt",
            command=None,
            passed=passed,
            sandbox_enforced=passed and enforced_host,
            authority="confirmed" if (passed and enforced_host) else "unconfirmed",
            receipt=dict(receipt),
        )
    except Exception as exc:
        logger.debug("durable_step_state: persist_terminal_receipt skipped: %s", exc)


def inspect_session_recovery(
    store: Any,
    session_id: str,
    workdir: Optional[Any],
    *,
    tracked_paths: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Inspect canonical SQLite state after restart and reject stale receipts/evidence."""
    unresolved = list(store.get_unresolved_dispositions(session_id) or [])
    all_steps = list(store.list_step_dispositions(session_id) or [])
    failed_recoveries = [s for s in unresolved if s.get("status") == "rollback_failed"]
    latest_rev = int(store.get_latest_revision(session_id) or 0)

    paths: set[str] = set(tracked_paths or ())
    for step in all_steps:
        for p in step.get("modified_files") or ():
            paths.add(str(p))
        for p in step.get("residual_files") or ():
            paths.add(str(p))

    current_fp = compute_workspace_fingerprint(workdir, sorted(paths))
    valid_evidence = list(
        store.get_valid_verification_evidence(
            session_id,
            current_revision=latest_rev,
            current_fingerprint=current_fp,
        )
        or []
    )
    valid_receipt = store.get_latest_receipt(
        session_id,
        current_revision=latest_rev,
        current_fingerprint=current_fp,
    )
    return {
        "session_id": session_id,
        "latest_revision": latest_rev,
        "workspace_fingerprint": current_fp,
        "unresolved_steps": unresolved,
        "failed_recoveries": failed_recoveries,
        "has_unsettled_work": bool(unresolved),
        "requires_manual_recovery": bool(failed_recoveries),
        "valid_evidence": valid_evidence,
        "valid_receipt": valid_receipt,
    }
