"""Execution trace management for loop detection and audit trail.

Extracted from orchestrator.py (Phase G2) — single responsibility.
All functions take ``orch`` as the first argument (the Orchestrator instance).
"""

from __future__ import annotations

import json
import logging
import traceback
from pathlib import Path
from typing import Any

from src.core.logger import logger as guilogger

logger = logging.getLogger(__name__)


def _resolve_agent_context_dir(orch: Any) -> Path:
    """Resolve the per-workspace agent context directory for the orchestrator."""
    wd = Path(orch.working_dir)
    try:
        from src.tools.tools_config import agent_context_path

        return agent_context_path(wd)
    except Exception:
        return wd / ".codingAgent"


def _read_execution_trace_impl(orch: Any) -> list:
    """Read execution trace from disk."""
    # BUG-FIX: guard against None working_dir
    if not orch.working_dir:
        return []
    try:
        trace_path = _resolve_agent_context_dir(orch) / "execution_trace.json"
        if trace_path.exists():
            return json.loads(trace_path.read_text())
    except Exception:
        pass
    return []


def _normalize_args_impl(orch: Any, a: Any) -> Any:
    """Normalize args into a JSON-serializable Python structure.

    Ensures consistent comparison in loop detection regardless of
    original arg types (Path, objects, etc.).
    """
    try:
        return json.loads(json.dumps(a, default=str))
    except Exception:
        try:
            return str(a)
        except Exception:
            return None


def _append_execution_trace_impl(orch: Any, entry: dict) -> None:
    """Buffer execution trace entries in memory; flush to disk via flush_execution_trace.

    PB-4 fix: previously every tool call wrote the full trace JSON to disk synchronously,
    causing O(n) disk I/O per tool where n is trace length.  Now entries are kept in
    orch._execution_trace_buffer and flushed once per task by run_agent_once().
    """
    try:
        # Initialise buffer on first use (handles pickled/restored instances too)
        if not hasattr(orch, "_execution_trace_buffer"):
            orch._execution_trace_buffer = []  # type: ignore[attr-defined]

        # Compute retry count from recent buffer + persisted trace
        recent = orch._execution_trace_buffer[-10:]
        count = 0
        for e in recent:
            try:
                if e.get("tool") == entry.get("tool") and e.get(
                    "args"
                ) == _normalize_args_impl(orch, entry.get("args")):
                    count += 1
            except Exception:
                if e.get("tool") == entry.get("tool") and e.get("args") == entry.get(
                    "args"
                ):
                    count += 1
        entry["retries"] = count
        try:
            entry["args"] = _normalize_args_impl(orch, entry.get("args"))
        except Exception:
            pass
        # Attach correlation_id & session_id and enforce fail-closed secret
        # redaction inside execution_trace itself so no caller can leak secrets.
        if "correlation_id" not in entry:
            try:
                from src.core.orchestration.event_bus import get_correlation_id

                cid = get_correlation_id()
                if cid:
                    entry["correlation_id"] = cid
            except Exception:
                pass
        try:
            from src.core.security.redaction import redact_data

            redacted = redact_data(entry)
            if isinstance(redacted, dict):
                entry = redacted
        except Exception:
            entry = {
                "tool": str(entry.get("tool") or "unknown"),
                "ts": entry.get("ts"),
                "result_ok": bool(entry.get("result_ok", False)),
                "redacted": True,
            }
        orch._execution_trace_buffer.append(entry)
    except Exception as e:
        guilogger.error(f"Orchestrator: failed to buffer execution trace entry: {e}")


def flush_execution_trace_impl(orch: Any) -> None:
    """Flush buffered trace entries to disk once per task (called by run_agent_once)."""
    if getattr(orch, "private", False):
        return
    if not hasattr(orch, "_execution_trace_buffer") or not orch._execution_trace_buffer:
        return
    # BUG-FIX #6: guard against None working_dir
    if not orch.working_dir:
        return
    try:
        trace = _read_execution_trace_impl(orch)
        trace.extend(orch._execution_trace_buffer)
        orch._execution_trace_buffer = []
        # HR-2 fix: cap trace at 2000 entries to prevent unbounded file growth.
        # Loop detection only looks at a 300-second window, so older entries are stale.
        _TRACE_MAX = 2000
        if len(trace) > _TRACE_MAX:
            trace = trace[-_TRACE_MAX:]
        trace_path = _resolve_agent_context_dir(orch) / "execution_trace.json"

        def serializer(obj: Any) -> str:
            if isinstance(obj, Path):
                return str(obj)
            return str(obj)

        # Ensure parent directory exists immediately before writing
        trace_path.parent.mkdir(parents=True, exist_ok=True)

        # Prefer central atomic writer; fall back to write_text
        try:
            from src.core.io_utils import atomic_write_json

            guilogger.debug(
                "execution_trace: attempting atomic_write_json for %s", trace_path
            )
            ok = atomic_write_json(trace_path, trace, logger=guilogger)
            if ok:
                guilogger.info("Execution trace written atomically: %s", trace_path)
                return
            guilogger.warning(
                "execution_trace: atomic_write_json returned False for %s; falling back",
                trace_path,
            )
        except Exception:
            guilogger.debug(
                "execution_trace: atomic_write_json unavailable or failed for %s; falling back\n%s",
                trace_path,
                traceback.format_exc(),
            )

        # Fallback: write via a unique-temp + atomic replace to avoid
        # exposing partially-written JSON to readers.
        try:
            import tempfile
            import os
            import shutil

            fd = None
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(dir=str(trace_path.parent), suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    fd = None
                    json.dump(trace, f, indent=2, default=serializer)
                    try:
                        f.flush()
                        os.fsync(f.fileno())
                    except Exception:
                        pass
                try:
                    os.replace(tmp, str(trace_path))
                except Exception:
                    try:
                        shutil.move(tmp, str(trace_path))
                    except Exception:
                        pass
            finally:
                try:
                    if fd is not None:
                        os.close(fd)
                except Exception:
                    pass
        except Exception as e:
            guilogger.error(f"Orchestrator: failed to flush execution trace: {e}")
    except Exception as e:
        guilogger.error(f"Orchestrator: failed to flush execution trace: {e}")
