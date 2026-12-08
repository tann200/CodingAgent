from __future__ import annotations

import json
import os
import shutil
import tempfile
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple


def get_last_plan_path(*, workdir: str, agent_context_path_fn: Optional[Callable[[Path], Path]] = None) -> Path:
    """Return the persisted last-plan path for a working directory."""
    if agent_context_path_fn is not None:
        try:
            return agent_context_path_fn(Path(workdir)) / "last_plan.json"
        except Exception:
            pass
    return Path(workdir) / ".codingAgent" / "last_plan.json"


def save_last_plan(
    *,
    workdir: str,
    plan: list,
    task: str,
    step: int,
    get_last_plan_path_fn: Callable[[str], Path],
    logger: Any,
    atomic_write_json_fn: Optional[Callable[..., bool]] = None,
    now_fn: Callable[[], datetime] = datetime.now,
    extra: Optional[Mapping[str, Any]] = None,
) -> bool:
    """Persist the latest plan with atomic-write and mkstemp fallbacks.

    Returns whether the record actually landed on disk. Failures are logged and
    swallowed (planning must never be blocked by its own bookkeeping), so the
    caller cannot otherwise distinguish "persisted" from "silently lost" — and a
    lost plan-progress record is exactly what P3.3 exists to prevent.

    ``extra`` adds supplementary keys to the record (P3.3 uses it for the
    ``plan_completed`` flag).  The canonical identity keys are always written
    last, so a caller cannot corrupt the record's plan/task/step identity through
    ``extra``.
    """
    plan_path = get_last_plan_path_fn(workdir)
    try:
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        data: Dict[str, Any] = dict(extra or {})
        data.update(
            {
                "plan": plan,
                "task": task,
                "current_step": step,
                "working_dir": str(workdir),
                "saved_at": now_fn().isoformat(),
            }
        )
        try:
            if atomic_write_json_fn is None:
                from src.core.io_utils import atomic_write_json as _atomic_write_json

                atomic_write_json_fn = _atomic_write_json

            logger.debug("planning_node: attempting atomic_write_json for %s", plan_path)
            ok = atomic_write_json_fn(plan_path, data, logger=logger)
            if ok:
                logger.info("planning_node: saved plan to %s", plan_path)
                return True
            logger.warning(
                "planning_node: atomic_write_json returned False for %s; falling back",
                plan_path,
            )
        except Exception:
            logger.debug(
                "planning_node: atomic_write_json unavailable or failed for %s; falling back\n%s",
                plan_path,
                traceback.format_exc(),
            )

        fd, tmp_path = tempfile.mkstemp(dir=str(plan_path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
                try:
                    handle.flush()
                    os.fsync(handle.fileno())
                except Exception:
                    pass
            try:
                os.replace(tmp_path, str(plan_path))
            except Exception:
                try:
                    shutil.move(tmp_path, str(plan_path))
                except Exception:
                    logger.warning(
                        "planning_node: mkstemp fallback failed for %s; final fallback to write_text",
                        plan_path,
                    )
                    plan_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            try:
                if fd:
                    os.close(fd)
            except Exception:
                pass
            raise
        return plan_path.exists()
    except Exception as exc:
        logger.warning("planning_node: failed to save last plan: %s", exc)
        return False


def append_plan_audit_log(
    *,
    workdir: str,
    plan: list,
    task: str,
    step: int,
    get_last_plan_path_fn: Callable[[str], Path],
    logger: Any,
    now_fn: Callable[[], datetime] = datetime.now,
    reason: str = "plan_saved",
) -> None:
    """Append a plan snapshot to the append-only plan_history.jsonl audit log.

    The log lives at ``<agent_context_dir>/plan_history.jsonl`` and is never
    truncated — every planning decision is preserved for post-hoc analysis.
    ``reason`` records *why* the snapshot was taken (P3.3 adds
    ``plan_completed``), so an append-only reader can tell a fresh plan from a
    completion record without diffing consecutive entries.
    Failures are logged at DEBUG level and swallowed so they never block execution.
    """
    try:
        plan_path = get_last_plan_path_fn(workdir)
        history_path = plan_path.parent / "plan_history.jsonl"
        entry = {
            "ts": now_fn().isoformat(),
            "task": task,
            "step": step,
            "reason": reason,
            "plan_len": len(plan),
            "plan": plan,
        }
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with open(history_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")
        logger.debug("planning_node: appended plan to audit log %s", history_path)
    except Exception as exc:
        logger.debug("planning_node: plan audit log write skipped: %s", exc)


def hydrate_repo_context_from_index(
    *,
    working_dir: str,
    task: str,
    relevant_files: Sequence[str],
    key_symbols: Sequence[str],
    get_symbols_for_task_fn: Callable[..., Sequence[dict[str, Any]]],
    logger: Any,
    max_results: int = 8,
    max_files: int = 10,
    max_symbols: int = 10,
) -> Tuple[list[str], list[str], list[dict[str, Any]]]:
    """Best-effort repo-index fallback for planning context."""
    indexed_symbols: list[dict[str, Any]] = []
    hydrated_files = list(relevant_files)
    hydrated_symbols = list(key_symbols)

    if not working_dir or not task or (hydrated_files and hydrated_symbols):
        return hydrated_files, hydrated_symbols, indexed_symbols

    try:
        indexed_symbols = list(get_symbols_for_task_fn(working_dir, task, max_results=max_results) or [])
        if indexed_symbols:
            if not hydrated_files:
                hydrated_files = list(
                    dict.fromkeys(
                        str(sym.get("file_path"))
                        for sym in indexed_symbols
                        if sym.get("file_path")
                    )
                )[:max_files]
            if not hydrated_symbols:
                hydrated_symbols = list(
                    dict.fromkeys(
                        str(sym.get("name"))
                        for sym in indexed_symbols
                        if sym.get("name")
                    )
                )[:max_symbols]
            logger.info(
                "planning_node: hydrated repo context from index (%d files, %d symbols)",
                len(hydrated_files),
                len(hydrated_symbols),
            )
    except Exception as exc:
        logger.debug(
            "planning_node: repo-context hydration failed (non-critical): %s",
            exc,
        )

    return hydrated_files, hydrated_symbols, indexed_symbols
