from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Dict, List, Optional

_private_run: ContextVar[bool] = ContextVar("private_inference_run", default=False)


@contextmanager
def private_inference_scope(private: bool):
    """Keep fallback disabled for private runs, including their worker calls."""
    token = _private_run.set(_private_run.get() or private)
    try:
        yield
    finally:
        _private_run.reset(token)


def fallback_allowed_by_privacy() -> bool:
    if _private_run.get():
        return False
    try:
        from src.core.io_utils import is_private_mode

        return is_private_mode() is False
    except Exception:
        logging.getLogger(__name__).warning("Could not determine inference privacy; fallback disabled")
        return False


def is_error_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("ok") is False or "error" in result:
        return True
    meta = result.get("meta")
    return bool(isinstance(meta, dict) and meta.get("error"))


# FU23-M5: permanent (config/auth/billing) provider failures.  These are not
# provider-health signals: counting them toward the circuit breaker masks a
# configuration error as provider unavailability and spends the recovery
# window on probes that cannot succeed until the config changes.
#
# Deliberate boundaries: 404 stays TRANSIENT (ambiguous -- wrong endpoint vs.
# missing model; same-provider model fallback may fix it), and all 429s stay
# transient (rate limiting is the canonical transient signal; the hard-quota
# refinement is the adapter's fail-fast job).
_PERMANENT_CONFIG_STATUS_CODES = frozenset({400, 401, 402, 403, 422})
_PERMANENT_CONFIG_ERROR_KEYS = frozenset({"no_model_configured"})


def _error_status_code(result: Any) -> Optional[int]:
    """Extract an HTTP status code from an error result, if one is present.

    Adapters surface it in different shapes depending on the call path:
    top-level ``status_code``, ``meta.status_code``, or nested under the raw
    adapter payload (``raw.meta.status_code`` -- openai_compat's http_error
    path).  Check all of them.
    """
    if not isinstance(result, dict):
        return None
    containers: List[Any] = [result, result.get("meta"), result.get("raw")]
    raw = result.get("raw")
    if isinstance(raw, dict):
        containers.append(raw.get("meta"))
    for container in containers:
        if isinstance(container, dict):
            code = container.get("status_code")
            if isinstance(code, int) and not isinstance(code, bool):
                return code
    return None


def is_permanent_config_error(result: Any) -> bool:
    """True when *result* is a permanent config/auth/billing failure (FU23-M5).

    Permanent means retrying -- on this provider, with another model, or on
    another candidate -- cannot fix it without an operator config change.
    Everything else (timeouts, connection errors, 429 rate limits, 5xx,
    unknown shapes) counts as transient and keeps the existing
    breaker/fallback behavior.
    """
    if not isinstance(result, dict):
        return False
    code = _error_status_code(result)
    if code is not None:
        return code in _PERMANENT_CONFIG_STATUS_CODES
    err = result.get("error")
    return isinstance(err, str) and err in _PERMANENT_CONFIG_ERROR_KEYS


def is_permanent_error_exception(exc: BaseException) -> bool:
    """FU23-M5: :func:`is_permanent_config_error` for raised exceptions.

    An HTTP-status-carrying exception (``exc.status_code`` or
    ``exc.response.status_code``) is permanent when its code is in
    ``_PERMANENT_CONFIG_STATUS_CODES``.  Anything without a status code
    (connection errors, timeouts, unknown shapes) stays transient -- the
    conservative default that keeps counting toward the breaker.
    """
    code: Any = getattr(exc, "status_code", None)
    if not (isinstance(code, int) and not isinstance(code, bool)):
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None) if response is not None else None
    if not (isinstance(code, int) and not isinstance(code, bool)):
        return False
    return code in _PERMANENT_CONFIG_STATUS_CODES


async def attempt_model_fallback(
    *,
    enabled: bool,
    current_result: Any,
    current_model: Optional[str],
    provider: Optional[str],
    messages: List[Dict[str, Any]],
    stream: bool,
    format_json: bool,
    tools: Optional[List[Any]],
    kwargs: Dict[str, Any],
    max_fallbacks: int,
    get_available_models: Callable[[str, str, str], Awaitable[List[str]]],
    call_model_internal: Callable[..., Awaitable[Any]],
    on_success: Optional[Callable[[], None]] = None,
) -> "tuple[Any, bool]":
    """Return ``(result, cb_handled)`` where ``cb_handled`` is True when a
    fallback succeeded and ``on_success`` already recorded success in the
    circuit breaker — the caller must skip the second ``record_success`` call
    to prevent double-counting (G-01/G-02).
    """
    if not enabled or not is_error_result(current_result):
        return current_result, False

    if is_permanent_config_error(current_result):
        # FU23-M5: same-provider model fallback cannot fix a permanent
        # config/auth/billing error (same credentials, same payload shape)
        # -- return it unchanged instead of burning fallback attempts.
        return current_result, False

    try:
        models = await get_available_models("", "", provider or "")
        if not models:
            return current_result, False

        attempts = 0
        for fallback_model in models:
            if fallback_model == current_model:
                continue
            if attempts >= max_fallbacks:
                break
            attempts += 1
            fallback_result = await call_model_internal(
                messages,
                provider,
                fallback_model,
                stream,
                format_json,
                tools,
                **kwargs,
            )
            if not is_error_result(fallback_result):
                if on_success is not None:
                    try:
                        on_success()
                    except Exception:
                        pass
                # G-01: circuit breaker success already recorded via on_success;
                # signal caller to skip its own record_success call.
                return fallback_result, True
    except Exception as _fb_exc:
        # G-03: log the exception so programming bugs (AttributeError, TypeError)
        # are not silently swallowed alongside expected network/provider errors.
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "attempt_model_fallback: unexpected error during fallback: %s", _fb_exc
        )
        return current_result, False

    return current_result, False


def update_circuit_breaker_for_result(
    *,
    provider_key: str,
    result: Any,
    get_circuit_breaker: Callable[[str], Any],
) -> None:
    if not provider_key:
        return
    breaker = get_circuit_breaker(provider_key)
    if is_error_result(result):
        if is_permanent_config_error(result):
            # FU23-M5: a permanent config/auth/billing error is not a
            # provider-health signal -- leave the breaker untouched and make
            # the misconfiguration visible instead of masking it as downtime.
            logging.getLogger(__name__).warning(
                "Provider %r returned a permanent configuration error; "
                "circuit breaker left untouched (FU23-M5)",
                provider_key,
            )
            return
        breaker.record_failure()
    else:
        breaker.record_success()


def record_token_usage(
    *,
    session_id: Optional[str],
    result: Any,
    get_token_budget_monitor: Optional[Callable[[], Any]],
) -> None:
    if not session_id or not isinstance(result, dict):
        return

    prompt_tokens = int(result.get("prompt_tokens") or 0)
    completion_tokens = int(result.get("completion_tokens") or 0)
    total_tokens = int(result.get("total_tokens") or (prompt_tokens + completion_tokens))
    if total_tokens <= 0 or get_token_budget_monitor is None:
        return

    try:
        get_token_budget_monitor().record_usage(
            session_id,
            prompt_tokens,
            completion_tokens,
            total_tokens,
        )
    except Exception:
        pass


def publish_llm_response_hook(
    *,
    enabled: bool,
    hook_registry: Any,
    hook_name: str,
    result: Any,
    model: Optional[str],
    provider: Optional[str],
) -> None:
    if not enabled or hook_registry is None:
        return
    try:
        text = result.get("text", "") if isinstance(result, dict) else ""
        hook_registry.call(
            hook_name,
            {
                "content": text,
                "model": model or "",
                "provider": provider or "",
                "ok": result.get("ok", True) if isinstance(result, dict) else True,
            },
        )
    except Exception:
        pass
