"""Finalize Node for the unified 6-node 2026 AgentRunner cognitive pipeline.

Completes agent run:
- Enforces the fail-closed Transaction Settlement Guard on open step snapshots
  so unverified, failed, or cancelled deferred-rollback edits never leak to disk.
- Performs on-demand memory compaction / distillation (inlined from legacy
  ``memory_update_node.py`` in TASK-25 Stage A) without blocking short tasks.
- Clears transient pipeline errors while preserving persistent errors.
- Guarantees terminal exit to END.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.memory.session_ids import resolve_session_id
from src.core.orchestration.graph.nodes.node_utils import _resolve_orchestrator
from src.core.orchestration.graph.state import RunnerConfig, StateLike, replace_state_list
from src.core.orchestration.orchestrator_helpers import list_step_transaction_files_impl
from src.core.orchestration.graph.quality_report import build_quality_report
from src.core.orchestration.this_run import left_everything_as_it_was
from src.core.security.redaction import redact_secrets

try:
    from src.core.memory.distiller import distill_context
except ImportError as _distiller_err:
    distill_context = None  # type: ignore[assignment]
    logging.getLogger(__name__).warning(
        "finalize_node: distiller unavailable (%s) — context compaction disabled",
        _distiller_err,
    )

logger = logging.getLogger(__name__)

_TRANSIENT_ERROR_PREFIXES = (
    "context_overflow",
    "tool_timeout",
    "kv_cache",
    "token_limit",
)


def _finalize_memory_sync(state: StateLike) -> Dict[str, Any]:
    """Run on-demand compaction / optional summary sync and strip transient errors.

    Inlined from legacy ``memory_update_node.py`` (TASK-25 Stage A).
    """
    working_dir = state.get("working_dir", "unknown")
    workdir_path = Path(working_dir)
    history = state.get("history", [])
    session_id = state.get("session_id")

    _budget_forced_compact = False
    try:
        from src.core.orchestration.token_budget import get_token_budget_monitor

        _monitor = get_token_budget_monitor()
        if _monitor.check_budget(state) == "compact":
            _budget_forced_compact = True
            _monitor.check_and_prepare_compaction(
                resolve_session_id(session_id, context="graph-finalize")
            )
            logger.info("finalize_node: token budget threshold reached — forcing compact")
    except Exception as _budget_err:
        logger.debug("finalize_node: token budget check skipped: %s", _budget_err)

    should_distill = state.get("_should_distill", False)
    force_compact = bool(state.get("_force_compact", False)) or _budget_forced_compact

    _updated_history = None
    _distilled_summary: str = ""

    if should_distill or force_compact:
        try:
            from src.core.memory.compaction_service import CompactionService

            _event_bus = None
            try:
                from src.core.orchestration.event_bus import get_event_bus

                _event_bus = get_event_bus()
            except Exception:
                pass

            svc = CompactionService(
                history=list(history),
                working_dir=workdir_path,
                event_bus=_event_bus,
                prefer_deterministic=False,
            )
            if force_compact or svc.should_compact():
                res = svc.compact()
                if res.success and res.compacted_history:
                    _updated_history = res.compacted_history
                    logger.info(
                        "finalize_node: history compacted (method=%s, %d->%d messages)",
                        res.method,
                        len(history),
                        len(_updated_history),
                    )
                elif force_compact:
                    _updated_history = [
                        {"role": "system", "content": "Session Summary:\nContext compacted."},
                        {"role": "user", "content": state.get("task", "")},
                    ]

            if should_distill and distill_context is not None:
                try:
                    distilled = distill_context(list(history), working_dir=workdir_path)
                    if isinstance(distilled, dict):
                        if not _updated_history and distilled.get("_compacted_history"):
                            _updated_history = distilled["_compacted_history"]
                        if distilled.get("current_state"):
                            _distilled_summary = str(distilled["current_state"])
                except Exception as _me3_err:
                    logger.debug("finalize_node: distill summary skipped: %s", _me3_err)
        except Exception as exc:
            logger.error("finalize_node: memory sync failed: %s", exc)

    prior_errors: list = list(state.get("errors") or [])  # type: ignore[arg-type]
    persistent_errors = [
        e
        for e in prior_errors
        if not any(str(e).startswith(pfx) for pfx in _TRANSIENT_ERROR_PREFIXES)
    ]

    out: Dict[str, Any] = {"_force_compact": False, "errors": persistent_errors}
    if _distilled_summary:
        out["analysis_summary"] = _distilled_summary
    if _updated_history is not None:
        out["history"] = replace_state_list(_updated_history)
    return out


async def finalize_node(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """Settle transactions and assemble final quality report."""
    return await _finalize_node_impl(state, config)


def list_step_transaction_paths(orchestrator: Any) -> List[str]:
    """Return a bounded, redacted path manifest for the active step snapshot."""
    if orchestrator is None:
        return []
    if hasattr(orchestrator, "list_step_transaction_files"):
        try:
            paths = orchestrator.list_step_transaction_files() or []
        except Exception:
            paths = []
    else:
        try:
            paths = list_step_transaction_files_impl(orchestrator)
        except Exception:
            paths = []
    return sorted({redact_secrets(str(p))[:300] for p in paths if isinstance(p, str) and p})


def _redacted_residual_manifest(
    *,
    snapshot_paths: List[str],
    rollback_result: Any,
) -> List[str]:
    """Return a bounded, secret-redacted list of paths that may remain on disk."""
    candidates: List[str] = list(snapshot_paths)
    if isinstance(rollback_result, dict):
        for entry in rollback_result.get("failed_files") or []:
            path = entry.get("path") if isinstance(entry, dict) else entry
            if isinstance(path, str):
                candidates.append(path)
        restored = {
            path
            for path in (rollback_result.get("restored_files") or [])
            if isinstance(path, str)
        }
        candidates = [path for path in candidates if path not in restored]

    manifest: set[str] = set()
    for path in candidates[:50]:
        safe = redact_secrets(str(path))
        if safe:
            manifest.add(safe[:300])
    return sorted(manifest)


def _settlement_failure_errors(manifest: List[str]) -> List[str]:
    errors = ["settlement_rollback_failed"]
    if manifest:
        suffix = "" if len(manifest) <= 20 else f" (+{len(manifest) - 20} more)"
        errors.append("residual_files: " + ", ".join(manifest[:20]) + suffix)
    else:
        errors.append("residual_files: unknown")
    return errors


def _record_settlement_failure(
    orchestrator: Any,
    state: StateLike,
    snapshot_id: str,
    residual_files: List[str],
) -> None:
    """Persist the minimal recovery identity in the canonical session store."""
    store = getattr(orchestrator, "session_store", None)
    if store is None or not hasattr(store, "add_error"):
        return
    session_id = resolve_session_id(
        state.get("session_id")
        or getattr(orchestrator, "session_id", None)
        or getattr(orchestrator, "_current_task_id", None),
        context="graph-finalize",
    )
    context = {
        "snapshot_id": redact_secrets(str(snapshot_id))[:200],
        "residual_files": [redact_secrets(str(p))[:300] for p in residual_files[:20]],
        "settlement": "rollback_failed",
    }
    try:
        store.add_error(
            str(session_id),
            "settlement_rollback_failed",
            "Rollback failed; manual recovery required",
            context,
        )
    except Exception:
        # Storage must never turn a settlement failure into a false success.
        pass
    from src.core.orchestration.durable_step_state import persist_step_settlement

    persist_step_settlement(
        orchestrator,
        state,
        snapshot_id=snapshot_id,
        settlement="rollback_failed",
        residual_files=residual_files,
    )


def rollback_open_step(
    orchestrator: Any, state: StateLike, snapshot_id: str,
) -> tuple[str, List[str]]:
    """Settle an open step or keep its snapshot and record the recovery identity."""
    rollback_result: Any = None
    try:
        rollback_result = orchestrator.rollback_step_transaction()
        if isinstance(rollback_result, dict) and rollback_result.get("ok") is True:
            orchestrator._step_snapshot_id = None
            from src.core.orchestration.durable_step_state import persist_step_settlement

            persist_step_settlement(
                orchestrator, state, snapshot_id=snapshot_id, settlement="rolled_back"
            )
            return "rolled_back", []
    except Exception as exc:
        logger.warning("Step rollback raised %s", type(exc).__name__)

    residual = _redacted_residual_manifest(
        snapshot_paths=list_step_transaction_paths(orchestrator),
        rollback_result=rollback_result,
    )
    _record_settlement_failure(orchestrator, state, snapshot_id, residual)
    logger.error("Step rollback failed; %d residual path(s) known", len(residual))
    return "rollback_failed", residual


async def _finalize_node_impl(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """Terminal execution node with fail-closed Transaction Settlement Guard."""
    logger.info("=== finalize_node START ===")
    run_state = dict(state.get("run") or {})
    orchestrator = _resolve_orchestrator(state, config)

    cancel_event = state.get("cancel_event") or (
        getattr(orchestrator, "cancel_event", None) if orchestrator else None
    )
    if (
        cancel_event is not None
        and hasattr(cancel_event, "is_set")
        and callable(cancel_event.is_set)
        and cancel_event.is_set() is True
    ):
        run_state["status"] = "cancelled"
        run_state["outcome"] = "cancelled"

    outcome = run_state.get("outcome") or "complete"
    if outcome in ("complete", "verify", "continue"):
        if run_state.get("status") not in ("failed", "cancelled"):
            run_state["status"] = "completed"
            run_state["outcome"] = "complete"

    # Transaction Settlement Guard: settle any open deferred-rollback snapshot
    _clock = getattr(orchestrator, "_lifecycle_clock", None) if orchestrator else None
    if _clock is not None:
        _clock.mark_settlement_start()
    untouched = False
    snap_id = getattr(orchestrator, "_step_snapshot_id", None) if orchestrator else None
    settlement = (state.get("verification") or {}).get("settlement", "no_open_snapshot")
    residual_files: List[str] = []

    # Q4: a bug report is a result, not a failure.  The claim check reads
    # the final answer and records the report only when a test that existed
    # before the run or follows from the task fails with the unchanged
    # product.  A refused claim leaves a note for the user.
    bug_marker: Optional[Dict[str, Any]] = None
    bug_note = ""
    if orchestrator is not None and run_state.get("status") not in ("failed", "cancelled"):
        try:
            from src.core.orchestration.bug_claim import settle_bug_claim

            bug_marker, bug_note = settle_bug_claim(orchestrator, state)
        except Exception as exc:
            logger.warning("finalize_node: bug claim check failed: %s", type(exc).__name__)
    if bug_marker is not None:
        run_state["status"] = "completed"
        run_state["outcome"] = "complete"

    if isinstance(snap_id, str) and snap_id:
        is_cancelled_or_failed = (
            run_state.get("status") in ("failed", "cancelled")
            or run_state.get("outcome") in ("failed", "cancelled")
            or (
                cancel_event is not None
                and hasattr(cancel_event, "is_set")
                and callable(cancel_event.is_set)
                and cancel_event.is_set() is True
            )
        )
        # The status of a question is decided above in run_state, not yet in the state.
        untouched = (not is_cancelled_or_failed) and left_everything_as_it_was(orchestrator, {**state, "run": run_state}, snap_id)
        if is_cancelled_or_failed:  # only for the words at the end; it is undone in the same way
            quiet = {**state, "run": {"status": "completed"}, "errors": [], "verification_passed": None}
            orchestrator._stopped_without_a_change = left_everything_as_it_was(orchestrator, quiet, snap_id)
        from src.core.orchestration.unfinished import required_open  # S7

        open_required = required_open(orchestrator) if orchestrator else []
        can_commit = (not is_cancelled_or_failed) and (
            state.get("verification_passed") is True
            or state.get("use_verification") is False
            or untouched
            or bug_marker is not None
        ) and not open_required
        if can_commit and getattr(orchestrator, "_closed", False) is True:
            run_state.update(status="cancelled", outcome="cancelled")
            can_commit = False
        if can_commit:
            settlement = "commit_unconfirmed"
            try:
                if hasattr(orchestrator, "commit_step_transaction"):
                    committed = orchestrator.commit_step_transaction()
                    settlement = "commit_requested" if committed is not False else "commit_unconfirmed"
                    if settlement == "commit_requested":
                        logger.info("finalize_node: committed open snapshot %s", snap_id)
                    else:
                        logger.warning("finalize_node: commit_step_transaction kept snapshot open: %s", snap_id)
                    from src.core.orchestration.durable_step_state import persist_step_settlement

                    persist_step_settlement(
                        orchestrator, state, snapshot_id=snap_id, settlement=settlement
                    )
            except Exception as exc:
                logger.warning(
                    "finalize_node: commit_step_transaction error: %s",
                    redact_secrets(str(exc))[:300],
                )
            if settlement == "commit_unconfirmed" and (
                getattr(orchestrator, "_closed", False) is True
                or (cancel_event is not None and cancel_event.is_set() is True)
            ):
                run_state.update(status="cancelled", outcome="cancelled")
                can_commit = False
        if not can_commit:
            from src.core.orchestration.unfinished import SETTLEMENT as KEPT, keep_unfinished

            stopped = str(run_state.get("stopped_at") or "")
            # S7: the note names the required points that are still open.
            if stopped:
                reason = f"Stopped: {stopped}"
            elif open_required:
                reason = "Required security points still open: " + "; ".join(open_required)
            else:
                reason = ""
            if run_state.get("status") != "cancelled" and keep_unfinished(
                orchestrator, state, state.get("verification_result") or {}, reason,
                cancelled=lambda: bool(cancel_event is not None and cancel_event.is_set() is True),
            ):
                settlement = KEPT
            else:
                settlement, residual_files = rollback_open_step(orchestrator, state, snap_id)
            if settlement == "rollback_failed" or run_state.get("status") != "cancelled":
                run_state["status"] = "failed"
                run_state["outcome"] = "failed"

    if settlement == "commit_requested" and untouched:
        settlement = "no_open_snapshot"  # nothing was there to keep

    if settlement == "rollback_failed" and not snap_id:
        residual_files = _redacted_residual_manifest(
            snapshot_paths=list(state.get("settlement_residual_files") or []),
            rollback_result=None,
        )
        snap_id = state.get("settlement_snapshot_id")
    if settlement in ("commit_unconfirmed", "rollback_failed"):
        run_state.update(status="failed", outcome="failed")
    if _clock is not None:
        _clock.mark_settlement_end(settlement)

    eval_verdict = state.get("evaluation_result") or (
        "complete" if run_state.get("status") == "completed" else "failed"
    )
    mem_state = dict(state)
    mem_state["evaluation_result"] = eval_verdict
    mem_state["settlement_residual_files"] = residual_files
    if settlement == "rollback_failed" and snap_id:
        mem_state["settlement_snapshot_id"] = redact_secrets(str(snap_id))[:200]
    if "_should_distill" not in state and not state.get("_force_compact"):
        mem_state["_should_distill"] = False

    res = _finalize_memory_sync(mem_state)
    res["run"] = run_state
    if bug_marker is not None:
        res["bug_report"] = bug_marker
    if bug_note:
        res["bug_claim_note"] = bug_note
    if settlement == "rollback_failed":
        res["errors"] = list(res.get("errors") or []) + _settlement_failure_errors(residual_files)
        res["settlement_residual_files"] = residual_files
    res["quality_report"] = build_quality_report(mem_state, settlement)
    if not res.get("evaluation_result"):
        res["evaluation_result"] = eval_verdict

    logger.info(
        "finalize_node: pipeline completed with status=%s, outcome=%s",
        run_state.get("status"),
        run_state.get("outcome"),
    )
    return res
