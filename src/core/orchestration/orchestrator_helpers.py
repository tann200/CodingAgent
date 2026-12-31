"""Miscellaneous orchestrator helper methods.

Extracted from orchestrator.py (Phase G5/G6) — groups small helpers that
don't belong to any single thematic module.

All functions take ``orch`` as the first argument (the Orchestrator instance).
"""

from __future__ import annotations

from src.core.messaging.event_types import ContextCompactFailed, GitBranch, ModelRouting, ProviderModelsCached, WorkingDirUnavailable
import datetime
import json
import logging
import re
import subprocess
import threading
import traceback
import time
import tempfile
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.logger import logger as guilogger
from src.core.memory.session_ids import resolve_session_id
from src.core.orchestration.durable_step_state import persist_step_open, persist_step_settlement
from src.core.orchestration.pre_rollback_export import export_and_rollback
from src.core.orchestration.stopped_runs import note_step
from src.core.utils.strings import valid_str as _valid_str, extract_str as _extract_str

logger = logging.getLogger(__name__)

_TIMINGS_LOCK = threading.Lock()
DEFAULT_TIMINGS_MAX_ENTRIES = 200


def _append_timing_entry(
    working_dir: Any,
    entry: Dict[str, Any],
    *,
    max_entries: Optional[int] = None,
) -> None:
    """Append a timing record to ``.codingAgent/timings.json`` as a bounded ring buffer.

    TASK-21: Caps the file to the most recent *max_entries* records (default 200)
    so long-lived sessions and test suites cannot grow ``timings.json`` unboundedly.
    """
    if not working_dir:
        return
    if os.environ.get("CODINGAGENT_PRIVATE", "").strip().lower() in ("1", "true", "yes"):
        return
    try:
        cap = max_entries
        if cap is None:
            env_cap = os.environ.get("CODINGAGENT_TIMINGS_MAX_ENTRIES", "").strip()
            cap = int(env_cap) if env_cap.isdigit() and int(env_cap) > 0 else DEFAULT_TIMINGS_MAX_ENTRIES
        try:
            from src.tools.tools_config import agent_context_path

            agent_context_dir = agent_context_path(working_dir)
        except Exception:
            agent_context_dir = working_dir / ".codingAgent"
        timings_path = agent_context_dir / "timings.json"
        with _TIMINGS_LOCK:
            if timings_path.exists():
                try:
                    existing = json.loads(timings_path.read_text(encoding="utf-8"))
                    if isinstance(existing, list):
                        data = existing
                    else:
                        data = [existing]
                except Exception:
                    data = []
            else:
                data = []
            data.append(entry)
            if len(data) > cap:
                data = data[-cap:]
            timings_path.parent.mkdir(parents=True, exist_ok=True)
            from src.core.io_utils import atomic_write_json

            atomic_write_json(timings_path, data, logger=guilogger)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Provider / model config publishing
# ---------------------------------------------------------------------------


def _publish_active_config_impl(orch: Any) -> None:
    """Publish the currently active adapter / model selection to the event bus."""
    provider = ""
    model = ""
    available_models: list = []

    # 1) Prefer orchestrator-level capabilities when provided (authoritative)
    try:
        if hasattr(orch, "get_provider_capabilities") and callable(
            orch.get_provider_capabilities
        ):
            try:
                caps = orch.get_provider_capabilities()
                if isinstance(caps, dict):
                    provider = (
                        caps.get("provider_name")
                        or caps.get("provider")
                        or caps.get("name")
                        or ""
                    )
                    model = caps.get("model") or caps.get("default_model") or ""
            except Exception:
                pass
    except Exception:
        pass

    # 2) Fall back to central ProviderManager/provider_capabilities implementation
    if not provider or not model:
        try:
            from src.core.orchestration.provider_capabilities import (
                get_provider_capabilities_impl as _get_caps,
            )

            try:
                caps2 = _get_caps(orch)
                if isinstance(caps2, dict):
                    provider = provider or (caps2.get("provider_name") or "")
                    model = model or (caps2.get("model") or "")
            except Exception:
                pass
            # If provider/model from the central implementation are not
            # concrete (eg. MagicMock placeholders), fall back to a
            # conservative inspection of the active adapter attributes.
            try:
                from src.core.orchestration.provider_capabilities import (
                    _valid_str as _pc_valid,
                    _extract_str as _pc_extract,
                )
            except Exception:
                # Fall back to the module-level canonical helpers already imported.
                _pc_valid = _valid_str
                _pc_extract = _extract_str

            # Only inspect adapter attributes when provider/model are not
            # already resolved to concrete values.
            if (not provider or not provider.strip() or "MagicMock" in provider) or (
                not model or not model.strip() or "MagicMock" in model
            ):
                try:
                    adapter = getattr(orch, "_adapter", None)
                    if adapter is not None:
                        # Provider fallback
                        if not (
                            _pc_valid(provider) if isinstance(provider, str) else False
                        ):
                            p_attr = getattr(adapter, "provider", None)
                            p_cand = _pc_extract(p_attr)
                            if p_cand and _pc_valid(p_cand):
                                provider = p_cand
                            else:
                                # adapter may expose a simple name attribute
                                name_attr = getattr(adapter, "name", None)
                                name_cand = _pc_extract(name_attr)
                                if name_cand and _pc_valid(name_cand):
                                    provider = name_cand

                        # Model fallback
                        if not (_pc_valid(model) if isinstance(model, str) else False):
                            dm = _pc_extract(getattr(adapter, "default_model", None))
                            if dm and _pc_valid(dm):
                                model = dm
                            else:
                                ms = getattr(adapter, "models", None)
                                if isinstance(ms, list):
                                    for m in ms:
                                        m_c = _pc_extract(m)
                                        if m_c and _pc_valid(m_c):
                                            model = m_c
                                            break
                except Exception:
                    pass
        except Exception:
            # 3) ProviderManager unavailable; try direct ProviderManager lookup
            try:
                if getattr(orch, "_adapter", None):
                    from src.core.inference.llm_manager import get_provider_manager as _get_pm_local
                    pm = _get_pm_local()
                    if pm:
                        try:
                            caps = pm.get_provider_capabilities(orch._adapter)
                            if isinstance(caps, dict):
                                provider = provider or (
                                    caps.get("provider_name")
                                    or caps.get("provider")
                                    or ""
                                )
                                model = model or (
                                    caps.get("model") or caps.get("default_model") or ""
                                )
                        except Exception:
                            pass
            except Exception:
                pass

    # Publish sanitized values to the event bus. Filter available models to only
    # include concrete strings.
    if hasattr(orch, "event_bus"):
        adapter = getattr(orch, "_adapter", None)
        if adapter is not None:
            try:
                ms = getattr(adapter, "models", None)
                if isinstance(ms, list):
                    # filter in place using the existing validator
                    available_models = [str(m).strip() for m in ms if _valid_str(m)]
                else:
                    try:
                        from src.core.utils.strings import valid_str as _vs3

                        if _vs3(ms):
                            available_models = [str(ms).strip()]
                    except Exception:
                        if isinstance(ms, str) and ms.strip():
                            available_models = [str(ms).strip()]
            except Exception:
                available_models = getattr(adapter, "models", []) or []

        try:
            orch.event_bus.publish_typed(
                ModelRouting(
                    selected=model or "",
                    provider=provider or "",
                    available_models=available_models,
                    persist=False,
                )
            )
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Context compaction
# ---------------------------------------------------------------------------


def _compact_messages_impl(orch: Any, messages: list) -> str:
    """Callback passed to MessageManager for inline context compaction.

    When the conversation history overflows the token budget,
    MessageManager calls this method with the messages that would be
    dropped.  We generate a prose summary that is injected back into
    the conversation so the agent always has access to prior context.
    """
    try:
        from src.core.memory.distiller import compact_messages_to_prose

        return compact_messages_to_prose(messages, working_dir=orch.working_dir)
    except Exception as e:
        guilogger.warning(f"_compact_messages failed (non-fatal): {e}")
        return ""


def compact_context_impl(orch: Any) -> bool:
    """S9-B: Immediately distill the current conversation history.

    Triggers compaction regardless of the token threshold so the user can
    manually free context window space at any time via the ``/compact`` TUI
    slash command.

    Uses :class:`~src.core.memory.compaction_service.CompactionService` as the
    unified facade, which tries the LLM summariser first and falls back to the
    deterministic sliding-window compactor.

    Returns:
        True if compaction ran successfully; False on error or no history.
    """
    try:
        from pathlib import Path

        from src.core.memory.compaction_service import CompactionService

        history = list(orch.msg_mgr.messages) if hasattr(orch, "msg_mgr") else []
        if not history:
            return False

        working_dir: Path | None = None
        try:
            working_dir = Path(orch.working_dir) if hasattr(orch, "working_dir") else None
        except Exception:
            pass

        event_bus = getattr(orch, "event_bus", None)
        service = CompactionService(
            history=history,
            working_dir=working_dir,
            event_bus=event_bus,
        )
        result = service.compact()
        if result.success:
            if result.compacted_history and hasattr(orch, "msg_mgr") and orch.msg_mgr is not None:
                lock = getattr(orch.msg_mgr, "_lock", None) or getattr(orch, "_msg_mgr_lock", None)
                if lock is not None:
                    with lock:
                        orch.msg_mgr.messages = list(result.compacted_history)
                else:
                    orch.msg_mgr.messages = list(result.compacted_history)
            for _kv_attr in ("kv_cache_governor", "_kv_cache_governor"):
                _kv = getattr(orch, _kv_attr, None)
                if _kv is not None and hasattr(_kv, "reset"):
                    try:
                        _kv.reset()
                    except Exception:
                        pass
            guilogger.info(
                "compact_context: compaction complete via method=%s "
                "tokens=%d→%d",
                result.method,
                result.tokens_before,
                result.tokens_after,
            )
        else:
            guilogger.warning("compact_context: compaction failed: %s", result.error)
        return result.success
    except Exception as exc:
        guilogger.warning(f"compact_context: unexpected error: {exc}")
        try:
            _bus = getattr(orch, "event_bus", None)
            if _bus:
                _bus.publish_typed(ContextCompactFailed(message=f"Context compaction failed: {exc}"))
        except Exception:
            pass
        return False


# ---------------------------------------------------------------------------
# Step transactions (rollback)
# ---------------------------------------------------------------------------


def begin_step_transaction_impl(orch: Any) -> str:
    """Start a step-level atomic transaction.

    Creates a new snapshot group for the current execution step.
    All files written during this step are accumulated into this snapshot.
    Call rollback_step_transaction_impl() to undo all writes in the step.

    Returns:
        The step snapshot ID.
    """
    step_id = "step_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    orch._step_snapshot_id = step_id
    persist_step_open(orch, step_id)
    note_step(orch, step_id)
    guilogger.debug(f"begin_step_transaction: started {step_id}")
    # Record timing of begin_step_transaction (bounded ring buffer)
    if not getattr(orch, "private", False):
        _append_timing_entry(
            getattr(orch, "working_dir", None),
            {
                "phase": "begin_step_transaction",
                "elapsed": 0.0,
                "ts": int(time.time()),
                "step_id": step_id,
            },
        )
    return step_id


def rollback_step_transaction_impl(orch: Any) -> dict:
    """Rollback all writes made during the current step transaction.

    Restores every file that was written since begin_step_transaction() was called.

    Returns:
        Rollback result dict with keys ok, restored_files, restored_count.
    """
    if not orch._step_snapshot_id:
        return {"ok": False, "error": "No active step transaction"}

    snap_id = orch._step_snapshot_id
    rb = getattr(orch, "rollback_manager", None)
    if (
        rb is not None
        and snap_id not in getattr(rb, "snapshots", {})
        and not (getattr(rb, "snapshot_dir", None) and (rb.snapshot_dir / f"{snap_id}.json").exists())
    ):
        guilogger.debug(
            "rollback_step_transaction: no writes recorded for step %s — nothing to rollback",
            snap_id,
        )
        orch._step_snapshot_id = None
        persist_step_settlement(orch, None, snapshot_id=snap_id, settlement="rolled_back")
        return {"ok": True, "restored_files": [], "restored_count": 0}

    result = export_and_rollback(orch, snap_id)  # FA26-F7: keep the attempt
    if result.get("ok") is True:
        guilogger.info(
            f"rollback_step_transaction: restored {result.get('restored_count', 0)} "
            f"file(s) from step {snap_id}"
        )
        orch._step_snapshot_id = None
        persist_step_settlement(orch, None, snapshot_id=snap_id, settlement="rolled_back")
    else:
        # Fail closed: a failed rollback must leave the transaction open so the
        # residual files remain attributable and can be retried/quarantined.
        guilogger.error(
            "rollback_step_transaction: rollback failed for %s; keeping transaction open",
            snap_id,
        )
    return result


def list_step_transaction_files_impl(orch: Any) -> List[str]:
    """Return paths recorded in the active step snapshot, never file contents."""
    snap_id = getattr(orch, "_step_snapshot_id", None)
    if not isinstance(snap_id, str) or not snap_id:
        return []
    rb = getattr(orch, "rollback_manager", None)
    if rb is None:
        return []

    snapshots = getattr(rb, "snapshots", None)
    entries = snapshots.get(snap_id) if isinstance(snapshots, dict) else None
    if not entries:
        snapshot_dir = getattr(rb, "snapshot_dir", None)
        if snapshot_dir is not None:
            try:
                path = Path(snapshot_dir) / f"{snap_id}.json"
                if path.is_file():
                    data = json.loads(path.read_text(encoding="utf-8"))
                    entries = data.get("files") or []
            except Exception:
                return []
    if not isinstance(entries, (list, tuple)):
        return []

    paths: set[str] = set()
    for entry in entries:
        value = entry.get("path") if isinstance(entry, dict) else getattr(entry, "path", None)
        if isinstance(value, str) and value:
            paths.add(value)
    return sorted(paths)


def commit_step_transaction_impl(orch: Any) -> bool:
    """Commit (clean up) the current step transaction.

    Called after verification passes.  Removes the snapshot data associated
    with the current step so it does not accumulate in memory and on disk.
    Returns True only when the snapshot was cleared successfully.
    """
    snap_id = getattr(orch, "_step_snapshot_id", None)
    if not snap_id:
        guilogger.debug("commit_step_transaction: no active step transaction — nothing to commit")
        return True
    try:
        if hasattr(orch, "rollback_manager") and orch.rollback_manager is not None:
            orch.rollback_manager.commit_step(snap_id)
            guilogger.debug("commit_step_transaction: committed snapshot %s", snap_id)
        orch._step_snapshot_id = None
        persist_step_settlement(orch, None, snapshot_id=snap_id, settlement="commit_requested")
        return True
    except Exception:
        guilogger.warning(
            "commit_step_transaction: commit failed for %s; keeping transaction open",
            snap_id,
        )
        persist_step_settlement(orch, None, snapshot_id=snap_id, settlement="commit_unconfirmed")
        return False


# ---------------------------------------------------------------------------
# Tool helpers
# ---------------------------------------------------------------------------


def _get_tool_timeout_impl(orch: Any, tool_name: str) -> int:
    """Get timeout in seconds for a tool. T9: Tool Timeout Protection.

    Delegates to :mod:`src.core.orchestration.tool_registry` so the
    authoritative timeout map lives in one place (ARCH-1).
    """
    try:
        from src.core.orchestration.tool_registry import get_tool_timeout as _gtt

        return _gtt(tool_name)
    except Exception as _e:
        # tool_registry unavailable (e.g. during unit-test isolation); use safe default.
        logger.warning("Could not load tool timeout for '%s' from tool_registry (using default 30s): %s", tool_name, _e)
        return 30


def _normalize_tool_result_impl(orch: Any, res: Any) -> Dict[str, Any]:
    """Ensure tool results conform to a minimal contract.

    Accepts various return shapes and normalizes to a dict with either 'status' or 'ok'.
    """
    try:
        if isinstance(res, dict):
            return res
        return {"status": "ok", "result": res}
    except Exception:
        return {"status": "error", "error": "tool result normalization failed"}


# ---------------------------------------------------------------------------
# Session / snapshot helpers
# ---------------------------------------------------------------------------


def _flush_usage_buffer_impl(orch: Any) -> None:
    """F17: Legacy flush method — delegates to SessionCostTracker for backward compatibility.

    .. deprecated::
        Call ``orch.cost_tracker.flush()`` directly.  This wrapper exists only to
        avoid breaking any external callers.  Internal call sites in
        ``run_agent_once()`` now call ``cost_tracker.flush()`` directly.
    """
    orch.cost_tracker.flush(task_id=getattr(orch, "_current_task_id", ""))


def _create_session_snapshot_impl(orch: Any) -> None:
    """Create a session snapshot for resume capability.

    Delegates to :meth:`SessionManager.create_snapshot`.
    """
    if not hasattr(orch, "session_mgr"):
        return
    orch.session_mgr.create_snapshot(usage_buffer=getattr(orch, "_usage_buffer", None))


# ---------------------------------------------------------------------------
# Working directory scaffolding
# ---------------------------------------------------------------------------


def _ensure_working_dir_impl(orch: Any) -> None:
    """Ensure the working directory and .codingAgent scaffold exist."""
    start_ts = time.time()
    try:
        orch.working_dir.mkdir(parents=True, exist_ok=True)
        # TASK-36: Ephemeral --private mode never writes .codingAgent/ session, memory, or trace artifacts.
        if getattr(orch, "private", False):
            return

        # Phase 3: Scaffold per-workspace context directory (uses tools_config)
        try:
            from src.tools.tools_config import agent_context_path

            agent_context_dir = agent_context_path(orch.working_dir)
        except Exception:
            agent_context_dir = orch.working_dir / ".codingAgent"
            agent_context_dir.mkdir(parents=True, exist_ok=True)

        task_state_path = agent_context_dir / "TASK_STATE.md"
        if not task_state_path.exists():
            # Write atomically via mkstemp -> replace to avoid partial files
            try:
                fd, tmp = tempfile.mkstemp(
                    dir=str(task_state_path.parent), suffix=".tmp"
                )
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        f.write("# Current Task\n\n# Completed Steps\n\n# Next Step\n")
                    try:
                        shutil.move(tmp, str(task_state_path))
                    except Exception:
                        os.replace(tmp, str(task_state_path))
                except Exception:
                    try:
                        if os.path.exists(tmp):
                            os.unlink(tmp)
                    except Exception:
                        pass
                    raise
            except Exception:
                try:
                    task_state_path.write_text(
                        "# Current Task\n\n# Completed Steps\n\n# Next Step\n"
                    )
                except Exception:
                    guilogger.debug(
                        "orchestrator_helpers: failed to write TASK_STATE.md fallback: %s",
                        traceback.format_exc(),
                    )

        active_path = agent_context_dir / "ACTIVE.md"
        if not active_path.exists():
            try:
                fd, tmp = tempfile.mkstemp(dir=str(active_path.parent), suffix=".tmp")
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        f.write("No active goal.")
                    try:
                        os.replace(tmp, str(active_path))
                    except Exception:
                        shutil.move(tmp, str(active_path))
                except Exception:
                    try:
                        if os.path.exists(tmp):
                            os.unlink(tmp)
                    except Exception:
                        pass
                    raise
            except Exception:
                try:
                    active_path.write_text("No active goal.")
                except Exception:
                    guilogger.debug(
                        "orchestrator_helpers: failed to write ACTIVE.md fallback: %s",
                        traceback.format_exc(),
                    )

        trace_path = agent_context_dir / "execution_trace.json"
        if not trace_path.exists():
            try:
                trace_path.parent.mkdir(parents=True, exist_ok=True)
                from src.core.io_utils import atomic_write_json
                if not atomic_write_json(trace_path, [], logger=guilogger):
                    trace_path.write_text(json.dumps([]))
            except Exception:
                try:
                    trace_path.write_text(json.dumps([]))
                except Exception:
                    guilogger.debug(
                        "orchestrator_helpers: failed to write trace_path fallback: %s",
                        traceback.format_exc(),
                    )

    except Exception as e:
        guilogger.error(
            f"Orchestrator: failed to create working dir {orch.working_dir}: {e}"
        )
        # BUG-VOL22-3: Record the failure on the orchestrator so callers can check
        # whether the working directory is usable before dispatching file tools.
        # We do NOT re-raise here because _ensure_working_dir_impl is called from
        # __init__ (via orchestrator_bootstrap), and raising would prevent the
        # orchestrator from constructing at all — worse than a degraded state.
        try:
            orch._working_dir_unavailable = True
            _bus = getattr(orch, "event_bus", None)
            if _bus:
                _bus.publish_typed(WorkingDirUnavailable(path=str(orch.working_dir), error=str(e)))
        except Exception:
            pass
    finally:
        # Best-effort bounded timing record for diagnostics (skipped in --private mode)
        if not getattr(orch, "private", False):
            _append_timing_entry(
                getattr(orch, "working_dir", None),
                {
                    "phase": "ensure_working_dir",
                    "elapsed": time.time() - start_ts,
                    "ts": int(start_ts),
                },
            )


# ---------------------------------------------------------------------------
# Background model check
# ---------------------------------------------------------------------------


def _background_model_check_impl(orch: Any) -> None:
    """Check for available models in the background (non-blocking)."""
    if getattr(orch, "_closed", False) is True:
        return
    start_ts = time.time()
    # Guarded import to avoid circular imports during tests or when the
    _get_provider_manager: Any = None
    # provider manager module is unavailable in isolated environments.
    try:
        from src.core.inference.llm_manager import get_provider_manager as _get_provider_manager  # type: ignore[assignment]
    except Exception:
        pass

    try:
        if _get_provider_manager is None:
            return
        pm = None
        try:
            pm = _get_provider_manager()
        except Exception:
            pm = None

        if pm:
            # Resolve the active provider name from the orchestrator/adapter.
            active_prov = (
                getattr(orch, "_provider_name", None)
                or getattr(getattr(orch, "adapter", None), "name", None)
                or ""
            )
            active_prov = str(active_prov).strip().lower()

            # First try to use cached models to avoid redundant API calls
            cached = None
            try:
                cached = pm.get_cached_models(active_prov)
            except Exception:
                pass

            # Only call API if no cached models available and background probes are enabled
            if not cached and os.environ.get(
                "CODINGAGENT_DISABLE_BACKGROUND_PROBES", ""
            ).strip().lower() not in ("1", "true", "yes"):
                try:
                    adapters = pm.list_providers()
                    if active_prov in adapters and getattr(orch, "_closed", False) is not True:
                        ad = pm.get_provider(active_prov)
                        if ad and hasattr(ad, "get_models_from_api"):
                            ad.get_models_from_api()
                except Exception:
                    pass

            if getattr(orch, "_closed", False) is True:
                return
            try:
                orch.event_bus.publish_typed(ProviderModelsCached(provider=active_prov))
                orch.event_bus.publish(
                    "provider.models.probing.completed", {"provider": active_prov}
                )
            except Exception:
                pass
    except Exception as _e:
        guilogger.warning(f"background_model_check failed: {_e}")
    finally:
        # Record bounded timing for provider/model check (skipped in --private mode)
        if not getattr(orch, "private", False) and getattr(orch, "_closed", False) is not True:
            _append_timing_entry(
                getattr(orch, "working_dir", None),
                {
                    "phase": "background_model_check",
                    "elapsed": time.time() - start_ts,
                    "ts": int(start_ts),
                },
            )


# ---------------------------------------------------------------------------
# Git status publishing
# ---------------------------------------------------------------------------


def _publish_git_status_impl(orch: Any) -> None:
    """TUI-07: Publish git.branch event so the TUI sidebar stays current.

    Called from start_new_task() and after run_agent_once() completes.
    All subprocess errors are silently swallowed — git status is informational.
    """
    try:
        branch = subprocess.check_output(
            ["git", "branch", "--show-current"],
            cwd=str(orch.working_dir),
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return  # not a git repo or git not available

    try:
        status_out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(orch.working_dir),
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
        dirty = bool(status_out.strip())
    except Exception:
        dirty = False

    # Parse ahead/behind counts from `git status -sb` if possible
    ahead = 0
    behind = 0
    try:
        sb_out = subprocess.check_output(
            ["git", "status", "-sb"],
            cwd=str(orch.working_dir),
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
        m = re.search(r"\[ahead (\d+)(?:, behind (\d+))?\]", sb_out)
        if not m:
            m = re.search(r"\[behind (\d+)\]", sb_out)
            if m:
                behind = int(m.group(1))
        else:
            ahead = int(m.group(1))
            if m.group(2):
                behind = int(m.group(2))
    except Exception:
        pass

    try:
        orch.event_bus.publish_typed(GitBranch(branch=branch, dirty=dirty, ahead=ahead, behind=behind))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Budget status
# ---------------------------------------------------------------------------


def get_budget_status_impl(orch: Any, session_id: Optional[str] = None) -> Dict[str, Any]:
    """Get current token budget status for UI display (from TokenBudgetMonitor)."""
    budget = orch.token_monitor.get_budget(resolve_session_id(session_id, context="budget-status"))
    token_budget = {
        "used_tokens": budget.used_tokens,
        "max_tokens": budget.max_tokens,
        "usage_ratio": budget.usage_ratio,
        "should_compact": budget.should_compact,
        "should_warn": budget.should_warn,
        "current_turn": budget.current_turn,
    }
    return {
        "token_budget": token_budget,
        "usage_ratio": budget.usage_ratio,
        "used_tokens": budget.used_tokens,
        "max_tokens": budget.max_tokens,
    }
