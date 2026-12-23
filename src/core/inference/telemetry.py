from __future__ import annotations
from typing import Any, Dict, Optional, Callable
import time
import logging

try:
    from src.core.orchestration.event_bus import get_event_bus as _get_event_bus
except Exception:
    _get_event_bus = None  # type: ignore[assignment]

from src.core.messaging.event_types import ModelResponse

logger = logging.getLogger(__name__)


def publish_model_response(
    event_bus: Any,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    latency: float,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    payload_extra: Optional[Dict[str, Any]] = None
    if extra:
        try:
            from src.core.security.redaction import redact_data
            redacted = redact_data(extra)
            payload_extra = redacted if isinstance(redacted, dict) else {"redacted": True}
        except Exception:
            payload_extra = {"redacted": True}
    try:
        if event_bus and hasattr(event_bus, "publish"):
            event_bus.publish_typed(
                ModelResponse(
                    provider=provider,
                    model=model,
                    prompt_tokens=int(prompt_tokens or 0),
                    completion_tokens=int(completion_tokens or 0),
                    total_tokens=int(total_tokens or 0),
                    latency=float(latency or 0.0),
                    ts=time.time(),
                    extra=payload_extra,
                )
            )
    except Exception:
        # best-effort
        pass


def with_telemetry(func: Callable) -> Callable:
    """Telemetry wrapper to log latency, tokens, and model info."""

    def wrapper(self, *args, **kwargs):
        # perf_counter is monotonic with the highest available resolution
        # (100 ns on Windows via QPC).  time.time() has ~15.6 ms granularity
        # there and can jump with NTP adjustments, which would report fast
        # calls as 0.0 s latency or even negative deltas.
        start_time = time.perf_counter()
        try:
            response = func(self, *args, **kwargs)
            latency = time.perf_counter() - start_time

            # Extract info from standardized payload
            if isinstance(response, dict):
                response["latency"] = latency
                provider = response.get("provider", getattr(self, "name", "unknown"))
                model = response.get("model", "unknown")
                p_tokens = response.get("prompt_tokens", 0)
                c_tokens = response.get("completion_tokens", 0)

                logger.info(
                    f"[LLM Telemetry] provider={provider} "
                    f"model={model} "
                    f"latency={latency:.2f}s "
                    f"prompt_tokens={p_tokens} "
                    f"completion_tokens={c_tokens}"
                )

                # M-9: Do not publish a premature 0-token ModelResponse for an
                # unconsumed streaming handle; llm_manager emits the real
                # post-stream ModelResponse once token counts are known.
                raw_handle = response.get("raw")
                is_unconsumed_stream = (
                    p_tokens == 0
                    and c_tokens == 0
                    and raw_handle is not None
                    and (
                        hasattr(raw_handle, "iter_lines")
                        or (
                            hasattr(raw_handle, "__iter__")
                            and not isinstance(raw_handle, (dict, list, str, bytes))
                        )
                    )
                )

                # Attempt to publish event if provider manager is accessible
                if not is_unconsumed_stream:
                    try:
                        if _get_event_bus is not None:
                            bus = _get_event_bus()
                            if bus:
                                publish_model_response(
                                    bus,
                                    provider,
                                    model,
                                    p_tokens,
                                    c_tokens,
                                    p_tokens + c_tokens,
                                    latency,
                                )
                    except Exception:
                        pass

            return response
        except Exception as e:
            latency = time.perf_counter() - start_time
            try:
                from src.core.security.redaction import redact_secrets
                safe_err = redact_secrets(str(e))
            except Exception:
                safe_err = f"{type(e).__name__} (details redacted)"
            logger.error(
                f"[LLM Telemetry] FAILED provider={getattr(self, 'name', 'unknown')} "
                f"latency={latency:.2f}s error={safe_err}"
            )
            raise e

    return wrapper
