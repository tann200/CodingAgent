"""provider_fallback.py — Cross-provider graceful fallback (P1-1).

Implements ``ProviderFallbackChain``: when the primary provider returns an
error result *and* its circuit breaker opens (or it is already open), this
chain automatically retries the call against each configured secondary
provider in priority order, stopping on the first success.

This complements the existing within-provider model fallback in
``call_postprocess.attempt_model_fallback`` (which tries different *models*
on the *same* provider).  Those two layers together give three levels of
resilience:

1. Same provider, same model — ``call_model`` / ``_call_model_internal``
2. Same provider, different model — ``attempt_model_fallback``
3. Different provider — ``ProviderFallbackChain.call``   ← this module

Configuration
-------------
Controlled entirely through environment variables so no config-file changes
are required:

``LLM_PROVIDER_FALLBACK_ENABLED``
    ``"1"`` opts in; unset or ``"0"`` disables cross-provider fallback.

``LLM_PROVIDER_FALLBACK_ORDER``
    Comma-separated canonical provider keys defining the preferred fallback
    order.  When empty (default), the chain iterates all registered providers
    in ``ProviderManager.list_providers()`` order, skipping the primary.

``LLM_PROVIDER_FALLBACK_MAX``
    Maximum number of secondary providers to try before giving up.
    Default ``2``.

Usage
-----
``ProviderFallbackChain`` is designed to be called from ``call_model()``
after the existing model-level fallback has already been exhausted::

    chain = get_fallback_chain()
    result, used_provider = await chain.call(
        primary_result=res,
        primary_provider=provider,
        messages=messages,
        model=model,
        stream=stream,
        format_json=format_json,
        tools=tools,
        kwargs=kwargs,
        call_model_internal=_call_model_internal,
        get_provider_manager=get_provider_manager,
        get_circuit_breaker=get_circuit_breaker,
        publish=_publish,            # optional event-bus publish fn
    )
    if used_provider and used_provider != primary_provider:
        # a different provider answered — downstream may want to know
        pass
"""

from __future__ import annotations

import logging
import os
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from .call_postprocess import (
    fallback_allowed_by_privacy,
    is_error_result,
    is_permanent_config_error,
    is_permanent_error_exception,
)

logger = logging.getLogger(__name__)


def cross_provider_fallback_enabled() -> bool:
    opt_in = os.getenv("LLM_PROVIDER_FALLBACK_ENABLED", "").strip().lower()
    return opt_in in ("1", "true", "yes", "on") and fallback_allowed_by_privacy()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (ValueError, TypeError):
        return default


class ProviderFallbackChain:
    """Try alternative providers when the primary one fails.

    Designed to be a singleton (use ``get_fallback_chain()``), but safe to
    instantiate directly in tests.
    """

    def _is_enabled(self) -> bool:
        return cross_provider_fallback_enabled()

    def _max_attempts(self) -> int:
        return _env_int("LLM_PROVIDER_FALLBACK_MAX", default=2)

    def _candidate_providers(
        self,
        primary_provider: Optional[str],
        list_providers: Callable[[], List[str]],
    ) -> List[str]:
        """Return ordered list of fallback provider keys (primary excluded)."""
        order_env = os.getenv("LLM_PROVIDER_FALLBACK_ORDER", "").strip()
        if order_env:
            candidates = [k.strip() for k in order_env.split(",") if k.strip()]
        else:
            try:
                candidates = list_providers()
            except Exception:
                candidates = []

        primary_key = (primary_provider or "").lower().replace(" ", "_")
        return [k for k in candidates if k.lower().replace(" ", "_") != primary_key]

    def _resolve_candidate_model(
        self,
        candidate_key: str,
        original_model: Optional[str],
        mgr: Any,
    ) -> Optional[str]:
        """Resolve a model name supported by candidate_key.

        Preserves original_model if supported; otherwise falls back to
        candidate provider's default_model or configured model list.
        """
        if not mgr:
            return original_model
        try:
            adapter = mgr.get_provider(candidate_key)
            if adapter is None:
                return original_model

            supported_models: List[str] = getattr(adapter, "models", []) or []
            if original_model and original_model in supported_models:
                return original_model

            default_model = getattr(adapter, "default_model", None)
            if default_model:
                return str(default_model)

            if supported_models:
                return str(supported_models[0])

            return None
        except Exception:
            return original_model

    def _is_candidate_authenticated(self, candidate_key: str, mgr: Any) -> bool:
        """Return False when a fallback provider demonstrably lacks required credentials."""
        if not mgr or not hasattr(mgr, "get_provider"):
            return False
        try:
            adapter = mgr.get_provider(candidate_key)
        except Exception:
            return False
        if adapter is None:
            return False
        if getattr(adapter, "REQUIRES_API_KEY", False) is True:
            key = getattr(adapter, "api_key", None)
            if not (isinstance(key, str) and key.strip()):
                return False
        if getattr(adapter, "AUTH_FLOW", None) == "github_device":
            try:
                from src.core.inference.adapters.github_copilot_auth import is_authenticated

                if not is_authenticated():
                    return False
            except Exception:
                return False
        return True

    async def call(
        self,
        *,
        primary_result: Any,
        primary_provider: Optional[str],
        messages: List[Dict[str, Any]],
        model: Optional[str],
        stream: bool,
        format_json: bool,
        tools: Optional[List[Any]],
        kwargs: Dict[str, Any],
        call_model_internal: Callable[..., Awaitable[Any]],
        get_provider_manager: Callable[[], Any],
        get_circuit_breaker: Callable[[str], Any],
        publish: Optional[Callable[[str, Any], None]] = None,
    ) -> Tuple[Any, Optional[str]]:
        """Attempt cross-provider fallback.

        Returns ``(result, used_provider)`` where ``used_provider`` is the
        canonical key of the provider that ultimately succeeded (or
        ``primary_provider`` if no fallback was needed/available).

        The original ``primary_result`` is returned unchanged when:
        - fallback is disabled
        - the primary result is not an error
        - no candidate providers are available / open
        - all candidates also fail
        """
        if not self._is_enabled():
            return primary_result, primary_provider

        if not is_error_result(primary_result):
            return primary_result, primary_provider

        try:
            mgr = get_provider_manager()
            candidates = self._candidate_providers(
                primary_provider, mgr.list_providers
            )
        except Exception as exc:
            logger.debug("ProviderFallbackChain: could not list providers: %s", exc)
            return primary_result, primary_provider

        max_attempts = self._max_attempts()
        attempts = 0

        for candidate_key in candidates:
            if attempts >= max_attempts or not self._is_enabled():
                break

            # Skip cloud fallback candidates that lack required credentials
            if not self._is_candidate_authenticated(candidate_key, mgr):
                logger.debug(
                    "ProviderFallbackChain: skipping %r — missing credentials",
                    candidate_key,
                )
                continue

            # Atomically check & claim HALF_OPEN probe slot via allow_request()
            try:
                cb = get_circuit_breaker(candidate_key)
                allow_fn = getattr(cb, "allow_request", None)
                if callable(allow_fn):
                    _admitted = allow_fn()
                    admitted = _admitted if isinstance(_admitted, bool) else (not cb.is_open())
                else:
                    admitted = not cb.is_open()
                if not admitted:
                    logger.debug(
                        "ProviderFallbackChain: skipping %r — circuit breaker open",
                        candidate_key,
                    )
                    continue
            except Exception:
                pass

            attempts += 1
            logger.info(
                "ProviderFallbackChain: trying provider %r (attempt %d/%d)",
                candidate_key,
                attempts,
                max_attempts,
            )

            candidate_model = self._resolve_candidate_model(candidate_key, model, mgr)
            try:
                result = await call_model_internal(
                    messages,
                    candidate_key,
                    candidate_model,
                    stream,
                    format_json,
                    tools,
                    **kwargs,
                )
            except BaseException as exc:
                if not isinstance(exc, Exception):
                    try:
                        get_circuit_breaker(candidate_key).release_probe()
                    except Exception:
                        pass
                    raise
                from src.core.security.redaction import redact_secrets as _redact

                logger.warning(
                    "ProviderFallbackChain: provider %r raised %s: %s",
                    candidate_key,
                    type(exc).__name__,
                    _redact(str(exc)),
                )
                try:
                    if is_permanent_error_exception(exc):
                        # FU23-M5: permanent config/auth error -- not a
                        # provider-health signal; leave the breaker alone.
                        logger.warning(
                            "ProviderFallbackChain: provider %r raised a "
                            "permanent configuration error; breaker left "
                            "untouched (FU23-M5)",
                            candidate_key,
                        )
                    else:
                        get_circuit_breaker(candidate_key).record_failure()
                except Exception:
                    pass
                continue

            if not is_error_result(result):
                logger.info(
                    "ProviderFallbackChain: fallback succeeded via %r", candidate_key
                )
                try:
                    get_circuit_breaker(candidate_key).record_success()
                except Exception:
                    pass
                if publish is not None:
                    try:
                        publish(
                            "provider.fallback.used",
                            {
                                "primary": primary_provider,
                                "fallback": candidate_key,
                                "model": candidate_model,
                            },
                        )
                    except Exception:
                        pass
                return result, candidate_key
            else:
                from src.core.security.redaction import redact_secrets as _redact

                logger.warning(
                    "ProviderFallbackChain: provider %r returned error: %s",
                    candidate_key,
                    _redact(str(result.get("error", "?") if isinstance(result, dict) else result)),
                )
                if is_permanent_config_error(result):
                    # FU23-M5: permanent config/auth/billing error -- not a
                    # provider-health signal; leave the breaker alone.
                    logger.warning(
                        "ProviderFallbackChain: provider %r returned a "
                        "permanent configuration error; breaker left "
                        "untouched (FU23-M5)",
                        candidate_key,
                    )
                else:
                    try:
                        get_circuit_breaker(candidate_key).record_failure()
                    except Exception:
                        pass

        logger.warning(
            "ProviderFallbackChain: all %d fallback(s) exhausted for primary %r",
            attempts,
            primary_provider,
        )
        return primary_result, primary_provider


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_FALLBACK_CHAIN: Optional[ProviderFallbackChain] = None


def get_fallback_chain() -> ProviderFallbackChain:
    """Return the module-level singleton ``ProviderFallbackChain``."""
    global _FALLBACK_CHAIN
    if _FALLBACK_CHAIN is None:
        _FALLBACK_CHAIN = ProviderFallbackChain()
    return _FALLBACK_CHAIN
