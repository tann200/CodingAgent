"""WebSocket session endpoint for EventBus-based real-time updates."""

from __future__ import annotations

import asyncio
import hmac
import logging
from typing import Any, Callable, Dict

from fastapi import WebSocket, WebSocketDisconnect

from src.core.env_shims import getenv_with_compat as _getenv

from src.core.orchestration.event_bus import EventBus
from src.server.event_delivery import enqueue_with_drop_policy
from src.server.event_subscriptions import resolve_initial_websocket_events
from src.server.metrics import record_dropped_session_event
from src.server.server_config import (
    extract_admin_token_from_headers,
    validate_session_id,
    validate_websocket_origin,
)
from src.server.websocket_control import (
    build_control_error_payload,
    build_control_pong_payload,
    build_control_subscribed_payload,
    build_control_subscriptions_payload,
    build_control_unsubscribed_payload,
    parse_websocket_control_message,
)
from src.core.security.redaction import redact_data

logger = logging.getLogger(__name__)

def _make_websocket_handler(
    event_bus: EventBus,
    session_id: str,
    q: asyncio.Queue[Any],
    drop_policy: str,
    loop: asyncio.AbstractEventLoop,
) -> Callable[[str], Callable[[dict[str, Any]], None]]:
    """Factory: build the per-event handler closure for a WebSocket connection.

    The returned handler filters by session_id, then enqueues to the websocket
    sender queue using the configured drop policy. Queue capacity limits events
    pending delivery; it is not a rate limit on events that the sender can
    immediately drain.
    """

    def _record_dropped(event_name: str) -> None:
        record_dropped_session_event(event_name, session_id)

    def make_handler(ev_name: str) -> Callable[[dict[str, Any]], None]:
        def handler(payload: dict[str, Any]) -> None:
            try:
                if session_id != "all":
                    if not isinstance(payload, dict) or payload.get("session_id") != session_id:
                        return

                def _enqueue() -> None:
                    enqueue_with_drop_policy(
                        q,
                        (ev_name, payload),
                        drop_policy=drop_policy,
                        on_drop=_record_dropped,
                        on_evict=_record_dropped if drop_policy == "drop_oldest" else None,
                    )

                loop.call_soon_threadsafe(_enqueue)
            except Exception:
                pass

        return handler

    return make_handler


async def websocket_session_handler(
    session_id: str,
    websocket: WebSocket,
    event_bus: EventBus,
) -> None:
    """WebSocket endpoint forwarding selected EventBus events to the client.

    Features:
    - initial subscription via `events` query param (comma-separated)
    - per-connection queue size via `queue_max_size` query param
    - backpressure policy via `drop_policy` query param (drop_oldest|drop_new)
    - dynamic subscribe/unsubscribe via JSON control messages
      * {"type": "subscribe", "event": "event.name"}
      * {"type": "unsubscribe", "event": "event.name"}
    - keepalive messages controlled by `keepalive` query param (seconds)

    Authentication mirrors the HTTP admin endpoints: if CODING_AGENT_ADMIN_TOKEN is set,
    the client must provide either a Bearer token in the Authorization header or
    X-CodingAgent-Token header. Tokens passed via the query string are not accepted.
    """
    admin_token = _getenv("CODINGAGENT_ADMIN_TOKEN", "CODING_AGENT_ADMIN_TOKEN")

    qp = websocket.query_params
    events_param = qp.get("events")
    queue_max_raw = qp.get("queue_max_size") or _getenv("CODINGAGENT_SSE_QUEUE_MAX", "CODING_AGENT_SSE_QUEUE_MAX")
    try:
        qms = int(queue_max_raw) if queue_max_raw is not None else 100
    except Exception:
        qms = 100
    # Bound queue_max_size server-side to prevent memory exhaustion
    qms = max(1, min(qms, 1000))

    raw_drop_policy = (qp.get("drop_policy") or _getenv("CODINGAGENT_SSE_DROP_POLICY", "CODING_AGENT_SSE_DROP_POLICY") or "drop_oldest").lower()
    drop_policy = raw_drop_policy if raw_drop_policy in ("drop_oldest", "drop_new") else "drop_oldest"

    keepalive_raw = qp.get("keepalive") or _getenv("CODINGAGENT_SSE_KEEPALIVE", "CODING_AGENT_SSE_KEEPALIVE")
    try:
        keepalive_interval = int(keepalive_raw) if keepalive_raw is not None else 15
    except Exception:
        keepalive_interval = 15
    # Bound keepalive interval between 1s and 300s server-side
    keepalive_interval = max(1, min(keepalive_interval, 300))

    try:
        session_id = validate_session_id(session_id, allow_all=True)
    except ValueError:
        try:
            await websocket.close(code=1008)
        except Exception:
            pass
        return

    if not validate_websocket_origin(websocket.headers):
        try:
            await websocket.close(code=1008)
        except Exception:
            pass
        return

    if session_id == "all" and not admin_token:
        try:
            await websocket.close(code=1008)
        except Exception:
            pass
        return

    if admin_token:
        token = extract_admin_token_from_headers(websocket.headers)
        if not token or not hmac.compare_digest(token, admin_token):
            try:
                await websocket.close(code=1008)
            except Exception:
                pass
            return

    if not event_bus:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
        return

    await websocket.accept()

    loop = asyncio.get_running_loop()
    q: asyncio.Queue[Any] = asyncio.Queue(maxsize=max(1, int(qms)))
    send_lock = asyncio.Lock()

    async def _send_ws_json(ev_name: str, data_obj: Any) -> None:
        async with send_lock:
            await websocket.send_json({"event": ev_name, "data": redact_data(data_obj)})

    initial_events = resolve_initial_websocket_events(events_param)

    handlers: Dict[str, Callable[[dict[str, Any]], None]] = {}

    make_handler = _make_websocket_handler(event_bus, session_id, q, drop_policy, loop)

    for ev in initial_events:
        try:
            h = make_handler(ev)
            event_bus.subscribe(ev, h)
            handlers[ev] = h
        except Exception:
            pass

    async def _keepalive_sender():
        try:
            while True:
                await asyncio.sleep(keepalive_interval)
                enqueue_with_drop_policy(
                    q,
                    ("_keepalive", {"comment": "ping"}),
                    drop_policy=drop_policy,
                    on_drop=lambda ev: record_dropped_session_event(ev, session_id),
                    on_evict=(
                        (lambda ev: record_dropped_session_event(ev, session_id))
                        if drop_policy == "drop_oldest"
                        else None
                    ),
                )
        except asyncio.CancelledError:
            return

    keepalive_task = asyncio.create_task(_keepalive_sender())

    async def _sender():
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                event_name, payload = item
                try:
                    await _send_ws_json(event_name, payload)
                except WebSocketDisconnect:
                    break
                except Exception:
                    continue
        except asyncio.CancelledError:
            return

    async def _receiver():
        try:
            while True:
                text = await websocket.receive_text()
                msg = parse_websocket_control_message(text)
                if msg is None:
                    continue
                typ = msg.get("type")
                if typ == "subscribe":
                    ev = msg.get("event")
                    if not ev or not isinstance(ev, str) or len(ev) > 64:
                        continue
                    if ev in handlers:
                        continue
                    if len(handlers) >= 32:
                        try:
                            ev_n, pay = build_control_error_payload(ev)
                            await _send_ws_json(ev_n, pay)
                        except WebSocketDisconnect:
                            return
                        except Exception:
                            pass
                        continue
                    try:
                        h = make_handler(ev)
                        event_bus.subscribe(ev, h)
                        handlers[ev] = h
                        try:
                            ev_n, pay = build_control_subscribed_payload(ev)
                            await _send_ws_json(ev_n, pay)
                        except WebSocketDisconnect:
                            return
                        except Exception:
                            pass
                    except Exception:
                        try:
                            ev_n, pay = build_control_error_payload(ev)
                            await _send_ws_json(ev_n, pay)
                        except WebSocketDisconnect:
                            return
                        except Exception:
                            pass
                elif typ == "unsubscribe":
                    ev = msg.get("event")
                    if not ev:
                        continue
                    h = handlers.get(ev)
                    if h:
                        try:
                            event_bus.unsubscribe(ev, h)
                        except Exception:
                            pass
                        handlers.pop(ev, None)
                        try:
                            ev_n, pay = build_control_unsubscribed_payload(ev)
                            await _send_ws_json(ev_n, pay)
                        except WebSocketDisconnect:
                            return
                        except Exception:
                            pass
                    else:
                        try:
                            ev_n, pay = build_control_unsubscribed_payload(
                                ev, was_subscribed=False
                            )
                            await _send_ws_json(ev_n, pay)
                        except WebSocketDisconnect:
                            return
                        except Exception:
                            pass
                elif typ == "list":
                    try:
                        ev_n, pay = build_control_subscriptions_payload(
                            list(handlers.keys())
                        )
                        await _send_ws_json(ev_n, pay)
                    except WebSocketDisconnect:
                        return
                    except Exception:
                        pass
                elif typ == "ping":
                    try:
                        ev_n, pay = build_control_pong_payload()
                        await _send_ws_json(ev_n, pay)
                    except WebSocketDisconnect:
                        return
                    except Exception:
                        pass
                else:
                    pass
        except WebSocketDisconnect:
            return
        except asyncio.CancelledError:
            return
        except Exception:
            logger.warning("WebSocket _receiver: unexpected error, closing receiver", exc_info=True)
            return

    sender_task = asyncio.create_task(_sender())
    receiver_task = asyncio.create_task(_receiver())

    try:
        done, pending = await asyncio.wait(
            [sender_task, receiver_task], return_when=asyncio.FIRST_COMPLETED
        )
        for t in pending:
            try:
                t.cancel()
            except Exception:
                pass
    except Exception:
        logger.exception("WebSocket session error")
    finally:
        try:
            keepalive_task.cancel()
        except Exception:
            pass
        try:
            sender_task.cancel()
        except Exception:
            pass
        try:
            receiver_task.cancel()
        except Exception:
            pass
        for ev, h in list(handlers.items()):
            try:
                event_bus.unsubscribe(ev, h)
            except Exception:
                pass
