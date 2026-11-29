"""HTTP/SSE server for multi-client architecture (Gap 2 implementation)."""

from __future__ import annotations

import hmac
import logging
import re
import threading
import uuid
from typing import Dict, Literal, Optional

import uvicorn

from src.core.env_shims import getenv_with_compat as _getenv
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import StreamingResponse, Response
from contextlib import asynccontextmanager
from pydantic import BaseModel, field_validator

from src.core.orchestration.event_bus import EventBus
from src.core.orchestration.approval_gate import pending_gate_binding
from src.core.messaging.event_types import (
    BashApprovalDenied,
    BashApprovalGranted,
    SessionCreated,
    ToolPermissionDenied,
    ToolPermissionGranted,
)

from src.server.websocket_handler import websocket_session_handler
from src.server import task_endpoints as _task_endpoints
from src.server.server_config import (
    extract_admin_token_from_headers,
    metrics_basic_auth_valid,
    read_sse_adapter_settings,
    resolve_effective_bind_host,
    validate_server_exposure,
    validate_session_id,
    validate_websocket_origin,
)
from src.server.scheduler_endpoints import (
    load_scheduler_worker,
)
from src.server.metrics import (
    format_metrics_text,
    inc_admin_auth_counter,
    inc_corrective_prompt_counter,
)
from src.server.sse_adapter import ServerEventBusAdapter

_TASK_REGISTRY = _task_endpoints._TASK_REGISTRY
_TASK_REGISTRY_LOCK = _task_endpoints._TASK_REGISTRY_LOCK
_get_or_create_orchestrator = _task_endpoints._get_or_create_orchestrator
register_task_endpoints = _task_endpoints.register_task_endpoints
task_router = _task_endpoints.task_router

logger = logging.getLogger(__name__)


# Pydantic models for API
class SessionCreateRequest(BaseModel):
    session_id: Optional[str] = None
    metadata: Optional[Dict[str, str]] = None

    @field_validator("session_id", mode="before")
    @classmethod
    def _validate_session_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return validate_session_id(str(v))


class SessionResponse(BaseModel):
    session_id: str
    status: str = "created"


_TOOL_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_ACTION_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class ApprovalDecisionRequest(BaseModel):
    """Operator decision for a pending tool or bash approval gate."""

    gate_type: Literal["tool", "bash"]
    session_id: str
    tool_id: str
    action_digest: str
    approved: bool

    @field_validator("session_id", mode="before")
    @classmethod
    def _validate_session_id(cls, v: str) -> str:
        return validate_session_id(str(v))

    @field_validator("tool_id", mode="before")
    @classmethod
    def _validate_tool_id(cls, v: str) -> str:
        tool_id = str(v)
        if not _TOOL_ID_RE.fullmatch(tool_id):
            raise ValueError(
                "Invalid tool_id: must match ^[A-Za-z0-9._:-]{1,128}$"
            )
        return tool_id

    @field_validator("action_digest", mode="before")
    @classmethod
    def _validate_action_digest(cls, v: str) -> str:
        digest = str(v)
        if not _ACTION_DIGEST_RE.fullmatch(digest):
            raise ValueError("Invalid action_digest: expected a SHA-256 hex digest")
        return digest


class ApprovalDecisionResponse(BaseModel):
    status: str = "accepted"
    session_id: str
    tool_id: str
    approved: bool


# Create FastAPI app
@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Lifespan handler to initialize and cleanup server resources."""
    bind_host = resolve_effective_bind_host()
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
    validate_server_exposure(bind_host, admin_token)
    _task_endpoints._get_task_executor()
    # Preserve a pre-registered orchestrator EventBus (e.g. CODINGAGENT_HTTP_SERVER=true);
    # only create a local standalone EventBus when none is bound yet.
    if event_bus is None:
        local_bus = EventBus()
        register_event_bus(local_bus)
    logger.info("CodingAgent HTTP/SSE server started (lifespan)")
    try:
        yield
    finally:
        try:
            _task_endpoints.shutdown_task_executor(wait=False)
        except Exception:
            pass
        logger.info("CodingAgent HTTP/SSE server shutting down (lifespan)")


app = FastAPI(title="CodingAgent Server", version="0.1.0", lifespan=_lifespan)
app.include_router(task_router)
# Global instances (in practice, these would be managed by the orchestrator)
event_bus: Optional[EventBus] = None
sse_adapter: Optional[ServerEventBusAdapter] = None
_REGISTERED_CORRECTIVE_BUS: Optional[EventBus] = None
_REGISTER_EVENT_BUS_LOCK = threading.Lock()
_HTTP_SERVER_SINGLETON_LOCK = threading.Lock()
_HTTP_SERVER_THREAD: Optional[threading.Thread] = None


def register_event_bus(bus: EventBus) -> None:
    """Bind a provided EventBus to the server and register internal subscribers.

    Use this when the orchestrator supplies the EventBus instance so server
    can reuse it rather than creating its own.

    Thread-safe: a lock prevents concurrent calls from double-subscribing or
    creating multiple ``sse_adapter`` instances.
    """
    global event_bus, sse_adapter, _REGISTERED_CORRECTIVE_BUS
    with _REGISTER_EVENT_BUS_LOCK:
        if event_bus is bus and sse_adapter is not None:
            return

        if _REGISTERED_CORRECTIVE_BUS is not None and _REGISTERED_CORRECTIVE_BUS is not bus:
            try:
                _REGISTERED_CORRECTIVE_BUS.unsubscribe(
                    "perception.corrective_prompt", _on_perception_corrective
                )
            except Exception:
                pass

        event_bus = bus
        register_task_endpoints(event_bus=event_bus)
        # Pick SSE adapter settings from environment so deployers can tune
        # queue sizing and keepalive without changing code.
        _qms, _ka, _dp = read_sse_adapter_settings()
        sse_adapter = ServerEventBusAdapter(
            event_bus, queue_max_size=_qms, keepalive_interval=_ka, drop_policy=_dp
        )

        # Subscribe to corrective prompt events to maintain metrics
        try:
            event_bus.subscribe("perception.corrective_prompt", _on_perception_corrective)
            _REGISTERED_CORRECTIVE_BUS = event_bus
        except Exception:
            pass


def _require_admin_auth(request: Request) -> None:
    """Require admin token if CODING_AGENT_ADMIN_TOKEN environment variable is set.

    Accepts Bearer token via Authorization header or X-CodingAgent-Token header.
    If no admin token is configured, the endpoints are open for local usage.
    """
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
    if not admin_token:
        return
    inc_admin_auth_counter("attempts")
    token = extract_admin_token_from_headers(request.headers)
    if token and hmac.compare_digest(token, admin_token):
        inc_admin_auth_counter("successes")
        return
    inc_admin_auth_counter("failures")
    raise HTTPException(status_code=401, detail="Unauthorized")


def _require_approval_auth(request: Request) -> None:
    """Fail closed unless an operator token is configured and verified.

    Approval decisions are a permission boundary, so this endpoint does not
    inherit the open-local default used by read-only and task endpoints.
    """
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
    if not admin_token:
        raise HTTPException(
            status_code=503,
            detail="Approval decisions require CODINGAGENT_ADMIN_TOKEN",
        )
    _require_admin_auth(request)


register_task_endpoints(logger=logger, require_admin_auth=_require_admin_auth)


def _on_perception_corrective(payload: Dict) -> None:
    try:
        reason = payload.get("reason") if isinstance(payload, dict) else None
        tier = payload.get("model_tier") if isinstance(payload, dict) else None
        inc_corrective_prompt_counter(reason, tier)
    except Exception:
        pass


"""Lifespan-managed startup/shutdown handled in _lifespan."""


@app.post("/session", response_model=SessionResponse, dependencies=[Depends(_require_admin_auth)])
async def create_session(session_req: SessionCreateRequest, request: Request):
    """Create a new session (or use provided session ID)."""
    session_id = session_req.session_id or f"session-{uuid.uuid4().hex}"
    # In a full implementation, we'd store session metadata
    # For now, just publish a session created event
    if event_bus:
        event_bus.publish_typed(SessionCreated(session_id=session_id, metadata=session_req.metadata or {}))
    return SessionResponse(session_id=session_id)


@app.get("/session/{session_id}/events", dependencies=[Depends(_require_admin_auth)])
async def session_events(session_id: str, request: Request):
    """Server-Sent Events endpoint for a session."""
    try:
        session_id = validate_session_id(session_id, allow_all=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if session_id == "all":
        admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
        if not admin_token:
            raise HTTPException(
                status_code=403,
                detail="CODINGAGENT_ADMIN_TOKEN required for /session/all stream",
            )
    if not sse_adapter:
        raise HTTPException(status_code=503, detail="Server not properly initialized")

    # Return SSE response
    return StreamingResponse(
        sse_adapter.event_generator(session_id),
        media_type="text/event-stream",
    )


@app.post(
    "/approval",
    response_model=ApprovalDecisionResponse,
    dependencies=[Depends(_require_approval_auth)],
)
async def resolve_approval(decision: ApprovalDecisionRequest, request: Request):
    """Resolve a pending approval gate for an active server session.

    The decision must match the gate's registered session and SHA-256 action
    digest. A foreign session, stale gate, or mismatched action cannot release
    another session's approval gate.
    """
    if not _task_endpoints.session_has_active_task(decision.session_id):
        raise HTTPException(status_code=404, detail="No active task for session")

    binding = pending_gate_binding(decision.gate_type, decision.tool_id)
    if (
        binding is None
        or binding[0] != decision.session_id
        or binding[1] != decision.action_digest
    ):
        raise HTTPException(status_code=409, detail="No matching pending approval")

    if event_bus is None:
        raise HTTPException(status_code=503, detail="Server event bus unavailable")

    if decision.gate_type == "tool":
        if decision.approved:
            event_bus.publish_typed(
                ToolPermissionGranted(
                    tool_id=decision.tool_id,
                    session_id=decision.session_id,
                    action_digest=decision.action_digest,
                )
            )
        else:
            event_bus.publish_typed(
                ToolPermissionDenied(
                    tool_id=decision.tool_id,
                    session_id=decision.session_id,
                    action_digest=decision.action_digest,
                )
            )
    elif decision.approved:
        event_bus.publish_typed(
            BashApprovalGranted(
                tool_id=decision.tool_id,
                session_id=decision.session_id,
                action_digest=decision.action_digest,
            )
        )
    else:
        event_bus.publish_typed(
            BashApprovalDenied(
                tool_id=decision.tool_id,
                session_id=decision.session_id,
                action_digest=decision.action_digest,
            )
        )

    if pending_gate_binding(decision.gate_type, decision.tool_id) is not None:
        raise HTTPException(
            status_code=409, detail="Approval was not accepted by the active gate"
        )

    logger.info(
        "Resolved %s approval %s for session %s",
        decision.gate_type,
        decision.tool_id,
        decision.session_id,
    )
    return ApprovalDecisionResponse(
        session_id=decision.session_id,
        tool_id=decision.tool_id,
        approved=decision.approved,
    )


@app.get("/health")
async def health_check():
    """Health check endpoint.

    Returns the service status plus capability flags so operators can
    immediately see which optional features are active without reading source.
    """
    # P3-1: Report semantic search mode so operators know if sentence-transformers
    # is installed and real embedding-based search is active.
    _semantic_search_available = False
    try:
        import sentence_transformers  # type: ignore[import-not-found]  # noqa: F401
        _semantic_search_available = True
    except ImportError:
        pass

    # P3-3: Report OTel export status.
    import os as _os
    _otel_enabled = bool(_os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", ""))

    return {
        "status": "healthy",
        "capabilities": {
            "semantic_search": _semantic_search_available,
            "semantic_search_note": (
                "real embedding-based search active"
                if _semantic_search_available
                else "SHA-256 stub active — install sentence-transformers for real semantic search: pip install codingagent[semantic]"
            ),
            "otel_export": _otel_enabled,
        },
    }


@app.get("/metrics")
async def metrics_endpoint(request: Request):
    """Expose in-process corrective-prompt metrics in Prometheus text format.

    SEC-13: Require Basic auth when CODINGAGENT_METRICS_AUTH is set, or admin
    token auth whenever CODINGAGENT_ADMIN_TOKEN is configured. Per-client
    session labels are omitted from unauthenticated responses.
    """
    basic_auth = _getenv("CODINGAGENT_METRICS_AUTH", "CODING_AGENT_METRICS_AUTH")
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")

    if basic_auth:
        if not metrics_basic_auth_valid(request.headers, basic_auth):
            # Allow valid admin bearer token when both are configured
            tok = extract_admin_token_from_headers(request.headers) if admin_token else None
            if not (admin_token and tok and hmac.compare_digest(tok, admin_token)):
                return Response(status_code=401, content="Unauthorized")
    elif admin_token:
        _require_admin_auth(request)

    text = format_metrics_text(include_session_labels=bool(basic_auth or admin_token))
    return Response(content=text, media_type="text/plain; version=0.0.4")


@app.get("/scheduler/jobs", dependencies=[Depends(_require_admin_auth)])
async def list_scheduler_jobs(request: Request):
    """List registered scheduler jobs and metadata."""
    _sched = load_scheduler_worker(logger=logger)

    try:
        jobs = _sched.list_jobs()
        factories = {}
        try:
            factories = _sched.list_job_factories()
        except Exception:
            factories = {}
        return {"jobs": jobs, "factories": factories}
    except Exception as e:
        logger.warning(f"Failed to list scheduler jobs: {e}")
        raise HTTPException(status_code=503, detail="Scheduler unavailable")


@app.post("/scheduler/jobs/{name}/unregister", dependencies=[Depends(_require_admin_auth)])
async def unregister_scheduler_job(name: str, request: Request):
    """Unregister a scheduler job by name."""
    _sched = load_scheduler_worker(logger=logger)

    try:
        removed = _sched.disable_job(name)
        if not removed:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"removed": True, "name": name}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Failed to unregister job {name}: {e}")
        raise HTTPException(status_code=503, detail="Scheduler unavailable")


@app.post("/scheduler/jobs/clear", dependencies=[Depends(_require_admin_auth)])
async def clear_scheduler_jobs(request: Request):
    """Clear all registered scheduler jobs."""
    _sched = load_scheduler_worker(logger=logger)

    try:
        _sched.clear_jobs()
        return {"cleared": True}
    except Exception as e:
        logger.warning(f"Failed to clear scheduler jobs: {e}")
        raise HTTPException(status_code=503, detail="Scheduler unavailable")


@app.post("/scheduler/jobs/{name}/enable", dependencies=[Depends(_require_admin_auth)])
async def enable_scheduler_job(name: str, request: Request):
    """Enable/restore a job registered via a job factory."""
    _sched = load_scheduler_worker(logger=logger)

    try:
        ok = _sched.enable_job(name)
        if not ok:
            raise HTTPException(status_code=404, detail="Job factory not found")
        return {"enabled": True, "name": name}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Failed to enable job {name}: {e}")
        raise HTTPException(status_code=503, detail="Scheduler unavailable")


@app.patch("/scheduler/jobs/{name}", dependencies=[Depends(_require_admin_auth)])
@app.patch("/scheduler/jobs/{name}/interval", dependencies=[Depends(_require_admin_auth)])
@app.post("/scheduler/jobs/{name}/interval", dependencies=[Depends(_require_admin_auth)])
async def update_scheduler_job_interval(name: str, request: Request):
    """Update the interval for a specific job.

    Expects JSON body: {"interval": <seconds>}.
    """
    try:
        payload = await request.json()
        interval = int(payload.get("interval", 0))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payload")

    if interval < 1:
        raise HTTPException(status_code=400, detail="interval must be >= 1")

    _sched = load_scheduler_worker(logger=logger)

    try:
        ok = _sched.update_job_interval(name, interval)
        if not ok:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"updated": True, "name": name, "interval": interval}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Failed to update interval for job {name}: {e}")
        raise HTTPException(status_code=503, detail="Scheduler unavailable")


@app.websocket("/ws/session/{session_id}")
async def websocket_session_events(session_id: str, websocket: WebSocket):
    """WebSocket endpoint — delegates to websocket_handler for full logic."""
    try:
        session_id = validate_session_id(session_id, allow_all=True)
    except ValueError:
        await websocket.close(code=1008)
        return

    if not validate_websocket_origin(websocket.headers):
        await websocket.close(code=1008)
        return

    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
    if session_id == "all" and not admin_token:
        await websocket.close(code=1008)
        return
    if admin_token:
        inc_admin_auth_counter("attempts")
        token = extract_admin_token_from_headers(websocket.headers)
        if not token or not hmac.compare_digest(token, admin_token):
            inc_admin_auth_counter("failures")
            await websocket.close(code=1008)
            return
        inc_admin_auth_counter("successes")

    if event_bus is None:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
        return
    await websocket_session_handler(session_id, websocket, event_bus)


def run_server(host: str = "127.0.0.1", port: int = 8000):
    """Run the HTTP/SSE server."""
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")
    validate_server_exposure(host, admin_token)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run_server()
