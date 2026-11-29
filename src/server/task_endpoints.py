"""Task execution endpoints, models, and in-process registry (G8)."""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from src.core.messaging.event_types import AgentEnd, AgentStart, ModelRouting, SessionCreated
from src.core.security.redaction import redact_secrets
from src.server.server_config import validate_session_id

logger = logging.getLogger(__name__)

# In-process task registry: task_id -> dict with status/result/cancel_event
_TASK_REGISTRY: Dict[str, Dict[str, Any]] = {}
_TASK_REGISTRY_LOCK = threading.Lock()

# Per-session execution locks with refcounts so concurrent POST /task calls for
# the same session_id serialize cleanly without leaking idle session entries.
_SESSION_LOCKS_GUARD = threading.Lock()
_SESSION_LOCKS: Dict[str, tuple[threading.Lock, int]] = {}


def _checkout_session_lock(session_id: str) -> threading.Lock:
    with _SESSION_LOCKS_GUARD:
        entry = _SESSION_LOCKS.get(session_id)
        if entry is None:
            lock = threading.Lock()
            _SESSION_LOCKS[session_id] = (lock, 1)
            return lock
        lock, count = entry
        _SESSION_LOCKS[session_id] = (lock, count + 1)
        return lock


def _checkin_session_lock(session_id: str) -> None:
    with _SESSION_LOCKS_GUARD:
        entry = _SESSION_LOCKS.get(session_id)
        if entry is None:
            return
        lock, count = entry
        if count <= 1:
            _SESSION_LOCKS.pop(session_id, None)
        else:
            _SESSION_LOCKS[session_id] = (lock, count - 1)

# P3-2: TTL for completed/failed/cancelled task records (1 hour).
_TASK_REGISTRY_TTL_SECONDS: float = float(
    os.environ.get("CODING_AGENT_TASK_REGISTRY_TTL", "3600")
)

# Bounded thread pool for task execution — prevents unbounded thread creation.
_TASK_EXECUTOR_LOCK = threading.Lock()
_TASK_EXECUTOR = ThreadPoolExecutor(
    max_workers=int(os.environ.get("CODING_AGENT_TASK_MAX_WORKERS", "10")),
    thread_name_prefix="task",
)


def _get_task_executor() -> ThreadPoolExecutor:
    global _TASK_EXECUTOR
    with _TASK_EXECUTOR_LOCK:
        if getattr(_TASK_EXECUTOR, "_shutdown", False):
            _TASK_EXECUTOR = ThreadPoolExecutor(
                max_workers=int(os.environ.get("CODING_AGENT_TASK_MAX_WORKERS", "10")),
                thread_name_prefix="task",
            )
        return _TASK_EXECUTOR


def shutdown_task_executor(wait: bool = False) -> None:
    """Shut down the background task executor (called from FastAPI lifespan exit)."""
    with _TASK_EXECUTOR_LOCK:
        try:
            _TASK_EXECUTOR.shutdown(wait=wait)
        except Exception:
            pass

# Bounded queue limit for admitted tasks waiting to execute.
_TASK_MAX_QUEUE: int = int(
    os.environ.get(
        "CODINGAGENT_TASK_MAX_QUEUE",
        os.environ.get("CODING_AGENT_TASK_MAX_QUEUE", "50"),
    )
)

_ALLOWED_WORKSPACE_ROOTS: Optional[List[Path]] = None


def set_allowed_workspace_roots(roots: Optional[List[str | Path]]) -> None:
    """Explicitly set the allowed workspace roots for task execution."""
    global _ALLOWED_WORKSPACE_ROOTS
    if roots is None:
        _ALLOWED_WORKSPACE_ROOTS = None
    else:
        _ALLOWED_WORKSPACE_ROOTS = [Path(r).resolve() for r in roots]


def get_allowed_workspace_roots() -> List[Path]:
    """Return the list of allowed workspace roots.

    Defaults to CODINGAGENT_ALLOWED_WORKSPACE_ROOTS or CODING_AGENT_ALLOWED_WORKSPACE_ROOTS
    env var (delimited by os.pathsep or comma). If not configured, defaults to [Path.cwd().resolve()].
    """
    if _ALLOWED_WORKSPACE_ROOTS is not None:
        return list(_ALLOWED_WORKSPACE_ROOTS)

    env_val = os.environ.get(
        "CODINGAGENT_ALLOWED_WORKSPACE_ROOTS",
        os.environ.get("CODING_AGENT_ALLOWED_WORKSPACE_ROOTS", ""),
    ).strip()
    if env_val:
        parts: List[str] = []
        for chunk in env_val.split(os.pathsep):
            for sub in chunk.split(","):
                s = sub.strip()
                if s:
                    parts.append(s)
        if parts:
            return [Path(p).resolve() for p in parts]

    return [Path.cwd().resolve()]


def validate_working_dir_within_roots(
    working_dir: Optional[str],
    allowed_roots: Optional[List[Path]] = None,
) -> Path:
    """Validate that *working_dir* resolves to a path within an approved workspace root.

    Raises HTTPException(403) if outside approved roots, or HTTPException(400) if invalid path.
    """
    roots = allowed_roots if allowed_roots is not None else get_allowed_workspace_roots()
    if working_dir is None:
        if roots:
            return roots[0]
        return Path.cwd().resolve()

    try:
        resolved = Path(working_dir).resolve()
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"working_dir is not a valid path: {exc}",
        ) from exc

    if not resolved.is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"working_dir does not exist or is not a directory: {resolved}",
        )

    if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
        raise HTTPException(
            status_code=403,
            detail=f"working_dir '{resolved}' is not within an approved workspace root",
        )
    return resolved


_TASK_MAX_HISTORY = int(os.getenv("CODINGAGENT_TASK_MAX_HISTORY", "1000"))


def _evict_stale_tasks() -> None:
    """Remove terminal task records older than _TASK_REGISTRY_TTL_SECONDS or exceeding _TASK_MAX_HISTORY.

    Called inside the registry lock before each new task insertion so the
    dict stays bounded without a background thread.
    """
    cutoff = time.time() - _TASK_REGISTRY_TTL_SECONDS
    stale = [
        tid
        for tid, rec in _TASK_REGISTRY.items()
        if rec.get("status") in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
        and isinstance(rec.get("finished_at"), float)
        and rec["finished_at"] < cutoff
    ]
    for tid in stale:
        _TASK_REGISTRY.pop(tid, None)

    if len(_TASK_REGISTRY) >= _TASK_MAX_HISTORY:
        terminal_tasks = [
            (tid, rec.get("finished_at") or 0.0)
            for tid, rec in _TASK_REGISTRY.items()
            if rec.get("status") in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
        ]
        terminal_tasks.sort(key=lambda x: x[1])
        excess = len(_TASK_REGISTRY) - _TASK_MAX_HISTORY + 1
        for tid, _ in terminal_tasks[:excess]:
            _TASK_REGISTRY.pop(tid, None)


@dataclass
class _TaskEndpointDeps:
    event_bus: Optional[Any] = None
    logger: Optional[logging.Logger] = None
    require_admin_auth: Optional[Callable[[Request], None]] = None


_deps = _TaskEndpointDeps()


def register_task_endpoints(
    *,
    event_bus: Optional[Any] = None,
    logger: Optional[logging.Logger] = None,
    require_admin_auth: Optional[Callable[[Request], None]] = None,
) -> None:
    if event_bus is not None:
        _deps.event_bus = event_bus
    if logger is not None:
        _deps.logger = logger
    if require_admin_auth is not None:
        _deps.require_admin_auth = require_admin_auth


class TaskStatus(str, Enum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def session_has_active_task(session_id: str) -> bool:
    """Return whether *session_id* owns a queued or running server task."""
    with _TASK_REGISTRY_LOCK:
        return any(
            str(rec.get("session_id") or "") == session_id
            and rec.get("status") in (TaskStatus.ACCEPTED, TaskStatus.RUNNING)
            for rec in _TASK_REGISTRY.values()
        )


class TaskCreateRequest(BaseModel):
    # P2-1: Enforce non-empty task with a reasonable upper bound (32 KB) to
    # prevent OOM / context-overflow from arbitrarily large inputs.
    task: str = Field(..., min_length=1, max_length=32_000)
    session_id: Optional[str] = None
    # P1-2: working_dir is validated to be an existing absolute directory so
    # callers cannot supply path-traversal strings like "../../etc".
    working_dir: Optional[str] = None
    model: Optional[str] = None

    @field_validator("session_id", mode="before")
    @classmethod
    def _validate_session_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return validate_session_id(str(v))

    @field_validator("working_dir", mode="before")
    @classmethod
    def _validate_working_dir(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v_str = str(v).strip()
        if not v_str:
            return None
        if len(v_str) > 4096:
            raise ValueError("working_dir path too long")
        return v_str


class TaskStatusResponse(BaseModel):
    task_id: str
    session_id: str
    status: TaskStatus
    result: Optional[str] = None
    error: Optional[str] = None
    started_at: Optional[float] = None
    finished_at: Optional[float] = None


def _apply_task_model_override(orch: Any, model: Optional[str]) -> None:
    """Apply an explicit per-task model override so adapter defaults never shadow it."""
    if not model:
        return
    try:
        setattr(orch, "model", model)
    except Exception:
        pass
    adapter = getattr(orch, "adapter", None)
    if adapter is not None:
        try:
            setattr(adapter, "default_model", model)
        except Exception:
            pass
    bus = getattr(orch, "event_bus", None)
    if bus is not None and hasattr(bus, "publish_typed"):
        try:
            bus.publish_typed(ModelRouting(provider="", selected=model, available_models=[]))
        except Exception:
            pass


def _get_or_create_orchestrator(
    working_dir: Optional[str],
    model: Optional[str],
    event_bus: Optional[Any] = None,
):
    from src.core.orchestration.orchestrator import Orchestrator

    orch = (
        Orchestrator(working_dir=working_dir, event_bus=event_bus)
        if working_dir
        else Orchestrator(event_bus=event_bus)
    )
    _apply_task_model_override(orch, model)
    return orch


_FAILED_RESULT_STATUSES = frozenset({"failed", "error", "errored"})
_CANCELLED_RESULT_STATUSES = frozenset({"cancelled", "canceled"})
_NON_TERMINAL_RESULT_STATUSES = frozenset(
    {
        "running",
        "awaiting_approval",
        "verifying",
        "recovering",
        "pending",
        "in_progress",
        "blocked",
        "partial",
    }
)


def _classify_result(
    result: Any,
) -> tuple[Optional[str], Optional[str], bool]:
    """Return ``(result_text, error_text, cancelled)`` from an orchestrator result.

    A result is a failure when it explicitly carries ``ok:false``, an ``error``,
    a failed status, or a non-terminal status.  The CLI classifier is equally
    strict; the server must not accept older status-less success envelopes.
    """
    if not isinstance(result, dict):
        return str(result), None, False

    result_text = (
        result.get("assistant_message") or result.get("result") or str(result)
    )
    status = str(result.get("status") or "").strip().lower()
    error: Optional[str] = None
    if result.get("error"):
        error = str(result["error"])
    if (
        result.get("ok") is False
        or status in _FAILED_RESULT_STATUSES
        or status in _NON_TERMINAL_RESULT_STATUSES
    ):
        error = error or f"orchestrator_status_{status or 'failed'}"
    cancelled = (
        bool(result.get("cancelled") or result.get("canceled"))
        or status in _CANCELLED_RESULT_STATUSES
    )
    return result_text, error, cancelled


def _run_task_thread(
    task_id: str,
    session_id: str,
    task: str,
    working_dir: Optional[str],
    model: Optional[str],
    cancel_event: threading.Event,
) -> None:
    bus = _deps.event_bus
    log = _deps.logger or logging.getLogger(__name__)

    with _TASK_REGISTRY_LOCK:
        rec = _TASK_REGISTRY.get(task_id)
        if rec is None:
            return
        # If task was cancelled before starting, abort immediately without running or creating orchestrator
        if cancel_event.is_set() or rec.get("status") == TaskStatus.CANCELLED:
            rec["status"] = TaskStatus.CANCELLED
            rec["finished_at"] = time.time()
            if bus:
                try:
                    bus.publish_typed(
                        AgentEnd(
                            task_id=task_id,
                            session_id=session_id,
                            status=TaskStatus.CANCELLED.value,
                            result="",
                            error="Cancelled before start",
                        )
                    )
                except Exception:
                    pass
            return
        rec["status"] = TaskStatus.RUNNING
        rec["started_at"] = time.time()

    from src.core.orchestration.event_bus import reset_session_id, set_session_id
    from src.core.orchestration.orchestrator_scheduler import suppress_scheduler_init

    # Serialize concurrent tasks targeting the same session_id so history hydration
    # and persistence never interleave; poll so cancellation wakes up promptly.
    session_lock = _checkout_session_lock(session_id)
    lock_acquired = False
    try:
        while not lock_acquired:
            if cancel_event.is_set():
                with _TASK_REGISTRY_LOCK:
                    rec = _TASK_REGISTRY.get(task_id, {})
                    rec["status"] = TaskStatus.CANCELLED
                    rec["finished_at"] = time.time()
                if bus:
                    try:
                        bus.publish_typed(
                            AgentEnd(
                                task_id=task_id,
                                session_id=session_id,
                                status=TaskStatus.CANCELLED.value,
                                result="",
                                error="Cancelled while waiting for session lock",
                            )
                        )
                    except Exception:
                        pass
                return
            lock_acquired = session_lock.acquire(timeout=0.1)

        sess_token = set_session_id(session_id)
        timeout_timer: Optional[threading.Timer] = None
        try:
            raw_timeout = os.environ.get("CODINGAGENT_TASK_TIMEOUT", "").strip()
            if raw_timeout:
                t_sec = float(raw_timeout)
                if t_sec > 0:
                    timeout_timer = threading.Timer(t_sec, cancel_event.set)
                    timeout_timer.daemon = True
                    timeout_timer.start()
        except Exception:
            timeout_timer = None

        if bus:
            try:
                bus.publish_typed(AgentStart(task_id=task_id, session_id=session_id, task=redact_secrets(task)[:200]))
            except Exception:
                pass

        result_text: Optional[str] = None
        error_text: Optional[str] = None
        result_cancelled = False
        orch = None
        try:
            if cancel_event.is_set():
                raise RuntimeError("Task was cancelled before start")

            from src.server.app import _get_or_create_orchestrator as orchestrator_factory
            with suppress_scheduler_init():
                try:
                    orch = orchestrator_factory(working_dir, model, event_bus=bus)
                except TypeError:
                    orch = orchestrator_factory(working_dir, model)

            _apply_task_model_override(orch, model)

            # Propagate task_id and session_id into orchestrator state so session stores,
            # message history, and checkpoints are tied to the client session.
            orch._skip_scheduler = True
            orch._skip_http_server = True
            orch._current_task_id = session_id
            orch.session_id = session_id
            orch.task_id = task_id
            if hasattr(orch, "session_mgr") and orch.session_mgr:
                try:
                    orch.session_mgr.task_id = session_id
                    if hasattr(orch.session_mgr, "update_session_state"):
                        orch.session_mgr.update_session_state(session_id=session_id)
                except Exception:
                    pass

            if cancel_event.is_set():
                raise RuntimeError("Task was cancelled before start")

            # SPEC-15: Hydrate prior conversation history for multi-turn session continuity
            prior_messages = []
            if hasattr(orch, "session_store") and orch.session_store:
                try:
                    raw_msgs = orch.session_store.get_messages(session_id)
                    for m in raw_msgs:
                        if isinstance(m, dict) and "role" in m and "content" in m:
                            entry = {"role": m["role"], "content": m["content"]}
                            for extra_k in ("tool_calls", "tool_call_id", "name"):
                                if extra_k in m:
                                    entry[extra_k] = m[extra_k]
                            prior_messages.append(entry)
                except Exception:
                    pass
            elif hasattr(orch, "msg_mgr") and orch.msg_mgr:
                try:
                    prior_messages = list(orch.msg_mgr.get_messages())
                except Exception:
                    pass

            if prior_messages and hasattr(orch, "msg_mgr") and orch.msg_mgr is not None:
                try:
                    msg_lock = getattr(orch.msg_mgr, "_lock", None)
                    if msg_lock is not None:
                        with msg_lock:
                            orch.msg_mgr.messages = list(prior_messages)
                    else:
                        orch.msg_mgr.messages = list(prior_messages)
                except Exception:
                    pass

            messages = prior_messages + [{"role": "user", "content": task}]
            tools = getattr(orch, "tools", {}) or {}
            try:
                tools = orch.get_tools_for_role("default")
            except Exception:
                pass

            result = orch.run_agent_once(
                system_prompt_name=None,
                messages=messages,
                tools=tools,
                cancel_event=cancel_event,
            )
            result_text, result_error, result_cancelled = _classify_result(result)
            if result_error:
                error_text = result_error
        except Exception as exc:
            if cancel_event.is_set() and "cancel" in str(exc).lower():
                # Cancellation is an explicit terminal state, not a failure
                # envelope. Preserve the cancelled contract for /task clients.
                result_cancelled = True
                log.info("Task %s cancelled before or during start", task_id)
            else:
                error_text = redact_secrets(str(exc))
                log.error("Task %s failed: %s", task_id, error_text)
        finally:
            if timeout_timer is not None:
                timeout_timer.cancel()
            reset_session_id(sess_token)
            if orch is not None:
                try:
                    if hasattr(orch, "close") and callable(orch.close):
                        orch.close()
                except Exception as close_exc:
                    log.debug("Error closing orchestrator for task %s: %s", task_id, close_exc)
    finally:
        if lock_acquired:
            session_lock.release()
        _checkin_session_lock(session_id)

    final_status = TaskStatus.FAILED if error_text else TaskStatus.COMPLETED
    if cancel_event.is_set() or result_cancelled:
        if not error_text:
            final_status = TaskStatus.CANCELLED

    safe_result = redact_secrets(result_text) if result_text else None
    safe_error = redact_secrets(error_text) if error_text else None

    with _TASK_REGISTRY_LOCK:
        rec = _TASK_REGISTRY.get(task_id, {})
        rec["status"] = final_status
        rec["result"] = safe_result
        rec["error"] = safe_error
        rec["finished_at"] = time.time()

    if bus:
        try:
            bus.publish_typed(
                AgentEnd(
                    task_id=task_id,
                    session_id=session_id,
                    status=final_status.value,
                    result=(safe_result or "")[:500],
                    error=safe_error,
                )
            )
        except Exception:
            pass


def _require_admin_auth_dep(request: Request) -> None:
    if _deps.require_admin_auth is not None:
        _deps.require_admin_auth(request)


task_router = APIRouter(tags=["tasks"])


@task_router.post(
    "/task",
    response_model=TaskStatusResponse,
    status_code=202,
    dependencies=[Depends(_require_admin_auth_dep)],
)
async def submit_task(request_body: TaskCreateRequest, request: Request):
    # Enforce workspace root allowlist
    effective_dir = request_body.working_dir
    if effective_dir is None:
        roots = get_allowed_workspace_roots()
        if roots:
            effective_dir = str(roots[0])
        else:
            effective_dir = str(Path.cwd().resolve())

    resolved_workdir = validate_working_dir_within_roots(effective_dir)
    working_dir_str = str(resolved_workdir)

    task_id = str(uuid.uuid4())
    session_id = request_body.session_id or f"session-{task_id[:8]}"
    cancel_event = threading.Event()

    with _TASK_REGISTRY_LOCK:
        _evict_stale_tasks()
        # Enforce bounded queue capacity for waiting/accepted tasks
        queued_count = sum(
            1
            for rec in _TASK_REGISTRY.values()
            if rec.get("status") == TaskStatus.ACCEPTED
        )
        if queued_count >= _TASK_MAX_QUEUE:
            raise HTTPException(
                status_code=503,
                detail="Task queue is full; server overloaded. Please retry later.",
            )

        rec: Dict[str, object] = {
            "task_id": task_id,
            "session_id": session_id,
            "status": TaskStatus.ACCEPTED,
            "result": None,
            "error": None,
            "created_at": time.time(),
            "started_at": None,
            "finished_at": None,
            "cancel_event": cancel_event,
        }
        _TASK_REGISTRY[task_id] = rec

    bus = _deps.event_bus
    if bus:
        try:
            bus.publish_typed(SessionCreated(session_id=session_id, task_id=task_id))
        except Exception:
            pass

    _get_task_executor().submit(
        _run_task_thread,
        task_id,
        session_id,
        request_body.task,
        working_dir_str,
        request_body.model,
        cancel_event,
    )

    return TaskStatusResponse(
        task_id=task_id,
        session_id=session_id,
        status=TaskStatus.ACCEPTED,
    )


@task_router.get(
    "/task/{task_id}",
    response_model=TaskStatusResponse,
    dependencies=[Depends(_require_admin_auth_dep)],
)
async def get_task_status(task_id: str, request: Request):
    with _TASK_REGISTRY_LOCK:
        rec = _TASK_REGISTRY.get(task_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskStatusResponse(
        task_id=rec["task_id"],
        session_id=rec["session_id"],
        status=rec["status"],
        result=rec.get("result"),
        error=rec.get("error"),
        started_at=rec.get("started_at"),
        finished_at=rec.get("finished_at"),
    )


@task_router.post(
    "/task/{task_id}/cancel",
    response_model=TaskStatusResponse,
    dependencies=[Depends(_require_admin_auth_dep)],
)
async def cancel_task(task_id: str, request: Request):
    with _TASK_REGISTRY_LOCK:
        rec = _TASK_REGISTRY.get(task_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Task not found")
        cancel_event = rec.get("cancel_event")
        if cancel_event:
            cancel_event.set()
        # If task was still ACCEPTED (queued), mark CANCELLED immediately
        if rec.get("status") == TaskStatus.ACCEPTED:
            rec["status"] = TaskStatus.CANCELLED
            rec["finished_at"] = time.time()
    return TaskStatusResponse(
        task_id=rec["task_id"],
        session_id=rec["session_id"],
        status=rec["status"],
        result=rec.get("result"),
        error=rec.get("error"),
        started_at=rec.get("started_at"),
        finished_at=rec.get("finished_at"),
    )


@task_router.get(
    "/tasks",
    response_model=List[TaskStatusResponse],
    dependencies=[Depends(_require_admin_auth_dep)],
)
async def list_tasks(request: Request, limit: int = 50):
    # A4: Cap limit to prevent a caller from dumping the entire registry in one
    # response.  Values outside [1, 500] are silently clamped.
    limit = max(1, min(limit, 500))
    with _TASK_REGISTRY_LOCK:
        items = list(_TASK_REGISTRY.values())
    items.sort(
        key=lambda r: r.get("started_at") or r.get("created_at") or 0.0,
        reverse=True,
    )
    items = items[: max(1, limit)]
    return [
        TaskStatusResponse(
            task_id=r["task_id"],
            session_id=r["session_id"],
            status=r["status"],
            result=r.get("result"),
            error=r.get("error"),
            started_at=r.get("started_at"),
            finished_at=r.get("finished_at"),
        )
        for r in items
    ]
