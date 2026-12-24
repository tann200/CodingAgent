"""Durable round-boundary graph state snapshots (audit PHASE-3 item 3.4).

The inference loop writes a JSON-safe copy of the graph state after each
completed round, keyed on the orchestrator's task id (the thread id). On a
process crash the snapshot survives; re-invoking the same thread (for example
``--continue`` with the original task id) rehydrates ``initial_state`` from
the snapshot so completed rounds are not redone. This is the crash-recovery
mechanism used by the live graph; legacy per-superstep checkpointer methods
were removed because the runner only persists these round snapshots.

All persistence is best-effort (graceful degradation): a failing save or
load never breaks graph execution.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.io_utils import atomic_write_text
from src.core.logger import logger as guilogger
from src.core.memory.session_ids import resolve_session_id

_SAFE_THREAD_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _safe_thread_id(raw: Any) -> Optional[str]:
    """Return *raw* as a safe filename component, or None if it contains traversal chars."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or ".." in s or not _SAFE_THREAD_ID_RE.match(s):
        return None
    return s


_LOCK = threading.RLock()

# Channels that carry live per-run objects.  They are not persisted in
# snapshots; rehydrated initial state rebuilds them fresh.
LIVE_CHANNELS = frozenset(
    {
        "cancel_event",
        "workflow_config",
        "_file_lock_manager",
        "_agent_session_manager",
        "_write_queue",
        "_pending_injections_source",
    }
)

# thread_id -> resolved checkpoint dir, so lookups can still recover the
# storage location when no orchestrator object is on hand.
_DIR_REGISTRY: Dict[str, str] = {}


def _checkpointing_enabled() -> bool:
    """Return whether durable checkpointing is active for this process.

    An explicit ``CODINGAGENT_GRAPH_CHECKPOINTING`` env value wins over the
    ``graph_checkpointing`` config key.  The default is OFF under pytest so
    test runs never write into the module's session store or a repository's
    ``.codingAgent`` tree.
    """
    try:
        import os
        from src.core.io_utils import is_private_mode

        if is_private_mode():
            return False
        env = os.environ.get("CODINGAGENT_GRAPH_CHECKPOINTING", "")
        if env == "0":
            return False
        if env == "1":
            return True
    except Exception:
        pass
    try:
        from src.core.config_loader import get as _cfg_get

        v = _cfg_get("graph_checkpointing")
        if v is not None:
            return bool(v)
    except Exception:
        pass
    return "pytest" not in sys.modules


def _checkpoints_dir_for(orch: Any) -> Optional[Path]:
    """Resolve the agent-context checkpoint dir for an orchestrator."""
    try:
        if getattr(orch, "private", False) or not _checkpointing_enabled():
            return None
        from src.tools.tools_config import agent_context_path

        wd = getattr(orch, "working_dir", None)
        if not wd:
            return None
        d = agent_context_path(Path(str(wd))) / "checkpoints"
        d.mkdir(parents=True, exist_ok=True)
        return d
    except Exception:
        return None


def thread_key(orch: Any) -> str:
    """Stable checkpoint thread id for an orchestrator (= its task id).

    FU23-H3: id-less orchestrators resolve to the per-process fallback id
    instead of the shared ``"default"`` thread (two concurrent id-less
    processes would otherwise collide on one checkpoint file).
    """
    return resolve_session_id(
        getattr(orch, "_current_task_id", None), context="checkpoint-thread-key"
    )


# ---------------------------------------------------------------------------
# Round-boundary state snapshots (the crash-recovery mechanism)
# ---------------------------------------------------------------------------


def _sanitize_value(v: Any, _depth: int = 0) -> Any:
    """Reduce *v* to JSON-encodable form; raise for unsupported types."""
    if _depth > 10:
        raise ValueError("depth exceeded")
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, Path):
        return str(v)
    if isinstance(v, dict):
        return {
            str(k): _sanitize_value(x, _depth + 1)
            for k, x in list(v.items())[:2000]
        }
    if isinstance(v, (list, tuple, set)):
        return [_sanitize_value(x, _depth + 1) for x in list(v)[:2000]]
    raise ValueError(type(v).__name__)


def _snapshot_path(orch: Any) -> Optional[Path]:
    d = _checkpoints_dir_for(orch)
    if d is None:
        return None
    thread = _safe_thread_id(thread_key(orch))
    if thread is None:
        return None
    _DIR_REGISTRY[thread] = str(d)
    return d / f"checkpoint_{thread}.state.jsonl"


def save_thread_state(orch: Any, state: Dict[str, Any]) -> None:
    """Persist a JSON-safe, secret-redacted copy of the graph state for *orch*'s thread."""
    try:
        path = _snapshot_path(orch)
        if path is None:
            return
        payload: Dict[str, Any] = {}
        for k, v in (state or {}).items():
            if k in LIVE_CHANNELS:
                continue
            try:
                sv = _sanitize_value(v)
                json.dumps(sv, ensure_ascii=False)
                payload[k] = sv
            except Exception:
                continue
        try:
            from src.core.security.redaction import redact_data

            payload = redact_data(payload)
        except Exception as _red_err:
            guilogger.warning(
                "checkpoint: secret redaction failed closed (skipping snapshot): %s",
                _red_err,
            )
            return
        line = json.dumps(
            {
                "kind": "state",
                "ts": time.time(),
                "state": payload,
            },
            ensure_ascii=False,
        )
        with _LOCK:
            # DE26-3: shared atomic writer (mkstemp + fsync + bounded-retry
            # replace).  The previous FIXED ".jsonl.tmp" name could collide
            # between concurrent writers on one thread id, and the
            # unsynchronized write had no fsync -- a crash between write and
            # replace could promote a torn file as the crash-recovery
            # checkpoint.  The single-line payload format is preserved; the
            # best-effort contract is unchanged (a False receipt only warns).
            if not atomic_write_text(path, line + "\n", logger=guilogger):
                guilogger.warning(
                    "checkpoint: state snapshot failed to persist for %s "
                    "(DE26-3)",
                    path,
                )
    except Exception as _snap_err:
        guilogger.debug("checkpoint: state snapshot failed (non-fatal): %s", _snap_err)


def load_thread_state(orch: Any) -> Optional[Dict[str, Any]]:
    """Return the most recent state snapshot for *orch*'s thread, if any."""
    try:
        path = _snapshot_path(orch)
        if path is None or not path.exists():
            return None
        try:
            with _LOCK:
                raw = path.read_text(encoding="utf-8")
        except Exception:
            # DE26-3: unreadable-path races (purge between exists() and
            # read, permissions) stay silent -- best-effort contract.
            return None
        try:
            data = json.loads(raw)
        except Exception as parse_err:
            # DE26-3: an existing-but-corrupt checkpoint must not be
            # indistinguishable from "no checkpoint": crash recovery would
            # silently redo completed rounds after --continue.
            guilogger.warning(
                "checkpoint: snapshot %s failed to parse; crash recovery "
                "disabled for this thread (DE26-3): %s",
                path,
                parse_err,
            )
            return None
        state = data.get("state") if isinstance(data, dict) else None
        if not isinstance(state, dict):
            guilogger.warning(
                "checkpoint: snapshot %s carries no usable state payload; "
                "crash recovery disabled for this thread (DE26-3)",
                path,
            )
            return None
        return state
    except Exception:
        return None


def has_resumable_checkpoint(
    graph: Any,
    orch: Any,
    cancel_event: Any = None,
) -> bool:
    """True when a durable state snapshot exists for *orch*'s thread.

    ``graph`` is accepted for call-site symmetry (a compiled graph always
    carries the checkpointer); only the snapshot store is consulted.
    """
    if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
        return False
    return load_thread_state(orch) is not None


def rehydrate_initial_state(
    initial_state: Dict[str, Any],
    prior: Dict[str, Any],
) -> Dict[str, Any]:
    """Merge a persisted snapshot over a freshly built initial state.

    Never rehydrates stale ``cancelled``/``failed`` checkpoints or snapshots
    whose ``task`` does not match the current prompt, and never overwrites the
    fresh ``task`` or ``cancel_event``.
    """
    merged = dict(initial_state)
    if not isinstance(prior, dict) or not prior:
        return merged

    prior_run = prior.get("run")
    if isinstance(prior_run, dict) and prior_run.get("status") in ("cancelled", "failed"):
        return merged

    fresh_task = merged.get("task")
    prior_task = prior.get("task")
    if fresh_task and prior_task and fresh_task != prior_task:
        return merged

    for k, v in prior.items():
        if k in LIVE_CHANNELS or k == "task":
            continue
        if v is not None:
            merged[k] = v
    return merged


def purge_thread_checkpoint(orch: Any) -> None:
    """Delete all persisted state for *orch*'s thread (task finished)."""
    try:
        thread = thread_key(orch)
        d = _DIR_REGISTRY.pop(thread, None)
        if d is None:
            path = _snapshot_path(orch)
            d = str(path.parent) if path is not None else None
        if not d:
            return
        base = Path(d)
        for name in (
            f"checkpoint_{thread}.jsonl",
            f"checkpoint_{thread}.writes.jsonl",
            f"checkpoint_{thread}.state.jsonl",
        ):
            try:
                (base / name).unlink(missing_ok=True)
            except Exception:
                pass
    except Exception:
        pass
