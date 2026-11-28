"""OpenTelemetry export for CodingAgent EventBus events.

Usage:
    from src.core.observability.otel_exporter import OtelExporter
    exporter = OtelExporter()
    exporter.subscribe(event_bus)

Activation:
    Set ``OTEL_EXPORTER_OTLP_ENDPOINT`` (or ``OTEL_SERVICE_NAME``) env var to
    enable.  Without it the exporter is a silent no-op.

Events mapped:
    - ``tool.call.start`` / ``tool.call.finish`` / ``tool.call.error`` → spans
    - ``agent.message`` → span
    - ``response.stream_chunk`` → span events (aggregated per-turn)
    - ``provider.status.changed`` → span attributes
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any


class OtelExporter:
    """Maps CodingAgent EventBus events to OpenTelemetry spans.

    All imports from ``opentelemetry`` are deferred so the module is safe to
    import even when the optional dependencies are not installed.  The
    ``subscribe()`` method is a no-op unless ``OTEL_EXPORTER_OTLP_ENDPOINT``
    is set.
    """

    def __init__(self, service_name: str | None = None) -> None:
        self._endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        self._service_name = service_name or os.environ.get(
            "OTEL_SERVICE_NAME", "codingagent"
        )
        self._enabled = bool(self._endpoint)
        self._tracer: Any = None
        self._active_spans: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._turn_span: Any = None
        self._turn_id: str | None = None
        # One exporter may be attached to several buses, but never twice to the
        # same bus. Keep the registered handlers so close() can detach them.
        self._subscriptions: dict[int, tuple[Any, tuple[tuple[str, Any], ...]]] = {}

    # ── Public API ─────────────────────────────────────────────────────────

    def subscribe(self, event_bus: Any) -> None:
        """Subscribe to EventBus events once per bus.

        Safe to call even when OTel is disabled — this is a no-op when
        ``self._enabled`` is ``False``. Repeated calls for the same bus are
        ignored so a shared EventBus cannot emit duplicate spans.
        """
        if not self._enabled:
            return
        bus_id = id(event_bus)
        if bus_id in self._subscriptions:
            return
        self._init_opentelemetry()
        if not self._tracer:
            return
        handlers: tuple[tuple[str, Any], ...] = (
            ("tool.execute.start", self._on_tool_start),
            ("tool.execute.finish", self._on_tool_finish),
            ("tool.execute.error", self._on_tool_error),
            ("tool.call.start", self._on_tool_start),
            ("tool.call.finish", self._on_tool_finish),
            ("tool.call.error", self._on_tool_error),
            ("agent.message", self._on_agent_message),
            ("response.stream_chunk", self._on_stream_chunk),
            ("provider.status.changed", self._on_provider_status),
        )
        for topic, handler in handlers:
            event_bus.subscribe(topic, handler)
        self._subscriptions[bus_id] = (event_bus, handlers)

    def unsubscribe(self, event_bus: Any) -> None:
        """Detach every handler previously registered for *event_bus*."""
        entry = self._subscriptions.pop(id(event_bus), None)
        if entry is None:
            return
        bus, handlers = entry
        for topic, handler in handlers:
            try:
                bus.unsubscribe(topic, handler)
            except Exception:
                pass

    # ── Internal: OTel initialisation ─────────────────────────────────────

    def _init_opentelemetry(self) -> None:
        try:
            from opentelemetry import trace  # type: ignore[import-not-found]
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace.export import BatchSpanProcessor  # type: ignore[import-not-found]

            existing = trace.get_tracer_provider()
            if hasattr(existing, "add_span_processor"):
                self._tracer = trace.get_tracer(__name__)
                return

            resource = Resource.create(
                {"service.name": self._service_name}
            )
            provider = TracerProvider(resource=resource)
            exporter = OTLPSpanExporter(endpoint=self._endpoint)
            processor = BatchSpanProcessor(exporter)
            provider.add_span_processor(processor)
            trace.set_tracer_provider(provider)
            self._tracer = trace.get_tracer(__name__)
        except Exception:
            pass

    @staticmethod
    def _extract_tool_name(payload: Any) -> str:
        if isinstance(payload, dict):
            return str(
                payload.get("tool_name")
                or payload.get("tool")
                or payload.get("title")
                or payload.get("name")
                or ""
            )
        return str(payload)

    @staticmethod
    def _redact(text: str) -> str:
        try:
            from src.core.security.redaction import redact_secrets

            return redact_secrets(text)
        except Exception:
            return text

    # ── Event handlers ─────────────────────────────────────────────────────

    @staticmethod
    def _tool_span_identity(payload: Any, tool_name: str) -> tuple[str, str | None]:
        """Return a stable span key and tool-call id when the payload has one."""
        call_id: Any = None
        corr_id: Any = None
        if isinstance(payload, dict):
            call_id = payload.get("tool_call_id")
            corr_id = payload.get("correlation_id")
        if call_id:
            return f"tool:{tool_name}:call:{call_id}", str(call_id)
        if corr_id:
            return f"tool:{tool_name}:corr:{corr_id}", None
        return f"tool:{tool_name}:{time.monotonic_ns()}", None

    def _on_tool_start(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        try:
            tool_name = self._extract_tool_name(payload)
            key, call_id = self._tool_span_identity(payload, tool_name)
            with self._lock:
                # Both tool.execute.* and tool.call.* are subscribed; a single
                # call must still produce only one span.
                if key in self._active_spans:
                    return
                span = self._tracer.start_span(f"tool.{tool_name}")
                span.set_attribute("tool.name", tool_name)
                if call_id:
                    span.set_attribute("tool.call_id", call_id)
                corr_id = payload.get("correlation_id") if isinstance(payload, dict) else None
                if corr_id:
                    span.set_attribute("correlation_id", str(corr_id))
                self._active_spans[key] = span
        except Exception:
            pass

    def _on_tool_finish(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        try:
            tool_name = self._extract_tool_name(payload) if isinstance(payload, dict) else ""
            # Prefer the exact tool_call_id/correlation_id, then fall back to
            # the most recent active span for this tool.
            key = self._find_tool_span_key(tool_name, payload)
            if key is None:
                return
            with self._lock:
                span = self._active_spans.pop(key, None)
            if span is not None:
                if isinstance(payload, dict):
                    duration = payload.get("duration_ms")
                    if duration is not None:
                        span.set_attribute("tool.duration_ms", duration)
                    result = (
                        payload.get("result")
                        or payload.get("raw_output")
                        or payload.get("rawOutput")
                        or ""
                    )
                    if result:
                        span.set_attribute("tool.result", self._redact(str(result))[:200])
                span.end()
        except Exception:
            pass

    def _on_tool_error(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        try:
            tool_name = self._extract_tool_name(payload) if isinstance(payload, dict) else ""
            key = self._find_tool_span_key(tool_name, payload)
            if key is None:
                return
            with self._lock:
                span = self._active_spans.pop(key, None)
            if span is not None:
                error = (
                    payload.get("error") if isinstance(payload, dict) else str(payload)
                )
                span.set_attribute("error", self._redact(str(error))[:500])
                span.set_attribute("tool.success", False)
                span.end()
        except Exception:
            pass

    def _on_agent_message(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        try:
            role = (
                payload.get("role") if isinstance(payload, dict) else "unknown"
            )
            content_len = (
                len(payload.get("content", ""))
                if isinstance(payload, dict)
                else 0
            )
            span = self._tracer.start_span(f"agent.{role}")
            span.set_attribute("agent.role", role)
            span.set_attribute("agent.content_length", content_len)
            span.end()
        except Exception:
            pass

    def _on_stream_chunk(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        # We do not create spans per chunk — too noisy. Instead we add a
        # single event on the turn span when present.
        if self._turn_span is not None:
            try:
                chunk_len = len(payload) if isinstance(payload, str) else 0
                self._turn_span.add_event(
                    "stream_chunk", {"length": chunk_len}
                )
            except Exception:
                pass

    def _on_provider_status(self, payload: Any) -> None:
        if not self._enabled or self._tracer is None:
            return
        try:
            if isinstance(payload, dict):
                span = self._tracer.start_span("provider.status_changed")
                for key in ("provider", "provider_family", "status", "model"):
                    val = payload.get(key)
                    if val is not None:
                        span.set_attribute(f"provider.{key}", str(val))
                span.end()
        except Exception:
            pass

    # ── Helpers ────────────────────────────────────────────────────────────

    def _find_tool_span_key(
        self, tool_name: str, payload: Any = None
    ) -> str | None:
        """Return the exact span for a call id, or the newest span for a tool."""
        markers: list[str] = []
        if isinstance(payload, dict):
            call_id = payload.get("tool_call_id")
            corr_id = payload.get("correlation_id")
            if call_id:
                markers.append(f":call:{call_id}")
            if corr_id:
                markers.append(f":corr:{corr_id}")
        with self._lock:
            for marker in markers:
                exact = [k for k in self._active_spans if k.endswith(marker)]
                if exact:
                    return exact[0]
            candidates = [
                k for k in self._active_spans if k.startswith(f"tool:{tool_name}:")
            ]
            if not candidates:
                return None
            candidates.sort(reverse=True)
            return candidates[0]

    def set_turn_context(self, turn_id: str) -> None:
        """Optionally create a top-level turn span."""
        if not self._enabled or self._tracer is None:
            return
        self._turn_id = turn_id
        self._turn_span = self._tracer.start_span(f"turn.{turn_id}")
        self._turn_span.set_attribute("turn_id", turn_id)

    def end_turn(self) -> None:
        if self._turn_span is not None:
            self._turn_span.end()
            self._turn_span = None
            self._turn_id = None

    def flush(self) -> None:
        """Force all buffered spans to be exported."""
        if not self._enabled:
            return
        try:
            from opentelemetry import trace  # type: ignore[import-not-found]
            provider = trace.get_tracer_provider()
            if hasattr(provider, "force_flush"):
                provider.force_flush()
        except Exception:
            pass
