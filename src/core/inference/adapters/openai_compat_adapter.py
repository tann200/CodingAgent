"""OpenAI-compatible HTTP adapter base class.

Handles the full OpenAI wire protocol: chat/completions, /models listing,
Bearer token auth, streaming, tool/function calls.

This is the single generic adapter for every OpenAI-compatible endpoint.  The
bundled local-engine entries (strata, basalt, litellm, mlx_lm, llama_server)
are typed ``"openai_compat"`` and resolve straight to this class via the
ProviderManager aliases at the bottom of the module; cloud providers extend
it.  Subclasses only need to override:
  - __init__            — provider-specific config loading (files, env vars,
                          user prefs)
  - _headers()          — extra request headers (e.g. HTTP-Referer for OpenRouter)
  - _models_endpoints() — URL strategy for model listing (optional)
"""

from __future__ import annotations

import logging
import os
import random
import re
import time
from typing import Any, Dict, List, Optional, Union

import requests

from src.core.inference.llm_client import LLMClient
from src.core.inference.server_context import ServerContextMixin
from src.core.inference.thinking_utils import sends_thinking_back
from src.core.inference.telemetry import with_telemetry
from src.core.inference.wire_session import WIRE_SESSION_FIELD, session_field_allowed, session_headers_from_kwargs
from src.core.utils.retry import is_retryable_status_code
from src.core.utils.strings import valid_str as _valid_str

_logger = logging.getLogger(__name__)


class OpenAICompatibleAdapter(ServerContextMixin, LLMClient):
    """Base adapter for any OpenAI-compatible REST endpoint.

    Subclasses call ``super().__init__()`` with already-resolved values.
    All config loading (files, env vars, secrets) belongs in subclass
    constructors — this class only owns HTTP and protocol logic.
    """

    DEFAULT_TIMEOUT: float = 120.0

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        default_model: Optional[str] = None,
        models: Optional[List[str]] = None,
        name: str = "openai_compat",
        wire_session_id: bool = False,
        **kwargs,
    ):
        self.base_url = base_url or None
        self.api_key = api_key or None
        self.wire_session_id = bool(wire_session_id)  # WS-1 opt-in gate (fail-closed)
        # Sanitize default_model and models inputs so test placeholders don't leak.
        raw_default = default_model or kwargs.get("model") or None
        self.default_model = (
            str(raw_default).strip()
            if raw_default and _valid_str(raw_default)
            else None
        )
        if models:
            self.models: List[str] = [str(m).strip() for m in models if _valid_str(m)]
        else:
            self.models = []
        self.name = name
        # LIVE-CTX: set dynamically by the provider.context_window event handler
        # (via llm_manager.py → EventBus → core_bridge).  Declared here so that
        # static analysis and hasattr() checks in perception_node work correctly.
        self.context_window: int = 0

    # ------------------------------------------------------------------
    # URL helpers
    # ------------------------------------------------------------------

    def _compose(self, path: str) -> Optional[str]:
        """Build a full URL for *path*.

        If base_url already contains a version segment (/v1, /api…) the path is
        appended directly.  Otherwise a ``/api/v1/`` prefix is added so bare
        host-only URLs work without extra config.
        """
        if not self.base_url:
            return None
        base = str(self.base_url).rstrip("/")
        lower = base.lower()
        if lower.endswith("/v1") or "/v1/" in lower or lower.endswith("/api") or "/api/" in lower:
            return f"{base}/{path.lstrip('/')}"
        return f"{base}/api/v1/{path.lstrip('/')}"

    def _models_endpoints(self) -> List[str]:
        """Ordered list of URLs to try when listing models.

        Override in subclasses that have a fixed canonical URL (e.g. OpenRouter).
        """
        if not self.base_url:
            return []
        base = str(self.base_url).rstrip("/")
        if base.endswith("/v1"):
            return [f"{base}/models"]
        return [f"{base}/v1/models", f"{base}/models"]

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    def _headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _safe_post(
        self,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        timeout: Optional[float] = None,
        stream: bool = False,
    ):
        """POST with tolerance for test monkeypatches that use slimmer signatures."""
        if timeout is None:
            timeout = self.DEFAULT_TIMEOUT
        try:
            return requests.post(
                url, headers=headers, json=payload, timeout=timeout, stream=stream
            )
        except TypeError:
            try:
                return requests.post(url, headers=headers, json=payload, stream=stream)  # noqa: S113 -- TypeError fallback for slim-signature doubles; primary call sets timeout
            except TypeError:
                try:
                    return requests.post(url, data=payload, headers=headers, stream=stream)  # noqa: S113 -- TypeError fallback for slim-signature doubles; primary call sets timeout
                except TypeError:
                    return requests.post(url, data=payload, headers=headers)  # noqa: S113 -- TypeError fallback for slim-signature doubles; primary call sets timeout

    # ------------------------------------------------------------------
    # Model discovery
    # ------------------------------------------------------------------

    def get_models_from_api(self) -> Dict[str, Any]:
        """GET /models and return ``{"models": [...]}``.  Empty list on error.

        Accepts both ``{"data": [...]}`` (OpenAI/OpenRouter) and
        ``{"models": [...]}`` response shapes, as well as a bare
        top-level list.
        """
        endpoints = self._models_endpoints()
        if not endpoints:
            _logger.debug(
                "%s.get_models_from_api: no base_url configured",
                self.__class__.__name__,
            )
            return {"models": []}

        for ep in endpoints:
            try:
                r = requests.get(
                    ep, headers=self._headers(), timeout=self.DEFAULT_TIMEOUT
                )
            except requests.exceptions.RequestException as exc:
                _logger.warning(
                    "%s.get_models_from_api request failed for %s: %s",
                    self.__class__.__name__,
                    ep,
                    exc,
                )
                continue

            if r.status_code >= 400:
                _logger.debug(
                    "%s.get_models_from_api: %s returned %s",
                    self.__class__.__name__,
                    ep,
                    r.status_code,
                )
                continue

            try:
                data = r.json()
            except Exception:
                _logger.debug(
                    "%s.get_models_from_api: non-JSON from %s",
                    self.__class__.__name__,
                    ep,
                )
                continue

            raw = None
            if isinstance(data, dict):
                if "models" in data and isinstance(data["models"], list):
                    raw = data["models"]
                elif "data" in data and isinstance(data["data"], list):
                    raw = data["data"]
            elif isinstance(data, list):
                raw = data

            if not raw:
                _logger.debug(
                    "%s.get_models_from_api: unexpected shape from %s",
                    self.__class__.__name__,
                    ep,
                )
                continue

            out: List[Dict[str, Any]] = []
            for item in raw:
                if isinstance(item, dict):
                    raw_key = item.get("id") or item.get("key") or item.get("name")
                    if not raw_key:
                        continue
                    short = str(raw_key).split("/")[-1]
                    display = item.get("display_name") or item.get("name") or short
                    out.append(
                        {
                            "name": short,
                            "display_name": display,
                            "id": raw_key,
                            "key": short,
                        }
                    )
                elif isinstance(item, str):
                    short = str(item).split("/")[-1]
                    out.append(
                        {"name": short, "display_name": short, "id": item, "key": short}
                    )

            if out:
                return {"models": out}

        return {"models": []}

    def validate_connection(self) -> bool:
        ep = self._compose("models")
        if not ep:
            return False
        try:
            r = requests.get(ep, headers=self._headers(), timeout=self.DEFAULT_TIMEOUT)
            return r.status_code == 200
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Model name resolution — identity
    # ------------------------------------------------------------------

    def resolve_model_name(self, model_name: str) -> str:
        """Return *model_name* unchanged.

        Override in subclasses that need short-name → full-id mapping.
        """
        return model_name

    # ------------------------------------------------------------------
    # CP-12: Prompt-cache boundary preprocessing
    # ------------------------------------------------------------------

    @staticmethod
    def _preprocess_messages(
        messages: List[Dict[str, Any]],
        *,
        preserve_reasoning_content: bool = False,
    ) -> List[Dict[str, Any]]:
        """Strip internal prompt markers and provider-incompatible message keys.

        - Removes ``SYSTEM_PROMPT_DYNAMIC_BOUNDARY`` from system messages.
        - Strips Anthropic-only ``thinking_blocks`` from outbound messages.
        - Strips ``reasoning_content`` from historical assistant turns unless
          ``preserve_reasoning_content=True`` (OpenAI and DeepSeek APIs reject
          ``reasoning_content`` on input messages with HTTP 400).
        """
        try:
            from src.core.context.context_builder import (  # type: ignore[import]
                SYSTEM_PROMPT_DYNAMIC_BOUNDARY,
            )
        except Exception:
            SYSTEM_PROMPT_DYNAMIC_BOUNDARY = "__SYSTEM_PROMPT_DYNAMIC_BOUNDARY__"

        out: List[Dict[str, Any]] = []
        for msg in messages:
            if not isinstance(msg, dict):
                out.append(msg)
                continue
            needs_strip = "thinking_blocks" in msg or (
                not preserve_reasoning_content and "reasoning_content" in msg
            )
            cleaned_msg = (
                {
                    k: v
                    for k, v in msg.items()
                    if k != "thinking_blocks"
                    and (preserve_reasoning_content or k != "reasoning_content")
                }
                if needs_strip
                else msg
            )
            if cleaned_msg.get("role") == "system" and isinstance(
                cleaned_msg.get("content"), str
            ):
                content: str = cleaned_msg["content"]
                if SYSTEM_PROMPT_DYNAMIC_BOUNDARY in content:
                    cleaned = content.replace(
                        f"\n\n{SYSTEM_PROMPT_DYNAMIC_BOUNDARY}\n\n", "\n\n"
                    ).replace(SYSTEM_PROMPT_DYNAMIC_BOUNDARY, "")
                    out.append({**cleaned_msg, "content": cleaned})
                    continue
            out.append(cleaned_msg)
        return out

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    def _sanitize_kwargs(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """Strip kwargs whose values cannot be JSON-serialized.

        Non-serializable values (e.g. leaked internal objects from call_extra_args)
        would cause a TypeError in requests.post(json=...) and trigger a dangerous
        form-encoded fallback.
        """
        import json as _json
        clean: Dict[str, Any] = {}
        for k, v in kwargs.items():
            try:
                _json.dumps(v)
                clean[k] = v
            except (TypeError, ValueError):
                _logger.warning(
                    "_chat_internal: dropping non-serializable kwarg '%s' (%s)",
                    k, type(v).__name__,
                )
        return clean

    def _request_context_window(self) -> int:
        """Return the known hard context window for this request, or ``0``."""
        try:
            window = int(getattr(self, "context_window", 0) or 0)
        except (TypeError, ValueError):
            window = 0
        if window > 0:
            return window
        try:
            from src.core.inference.provider_context import get_live_context_window

            return get_live_context_window(str(getattr(self, "name", "") or ""))
        except Exception:
            return 0

    def _clamp_payload_response_tokens(self, payload: Dict[str, Any]) -> None:
        """Keep ``prompt + max output`` inside the known context window."""
        window = self._request_context_window()
        if window <= 0:
            return
        try:
            from src.core.inference.provider_context import clamp_response_tokens
        except Exception:
            return
        for key in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
            if key not in payload:
                continue
            try:
                configured = int(payload[key])
            except (TypeError, ValueError):
                continue
            clamped = clamp_response_tokens(window, configured)
            if clamped is not None:
                payload[key] = clamped

    def _build_payload(
        self,
        messages: Union[List[Dict[str, Any]], str],
        model_name: str,
        kwargs: Dict[str, Any],
    ) -> tuple[Dict[str, Any], Optional[str]]:
        """Build the request payload dict and endpoint URL.

        Returns:
            (payload, endpoint) — endpoint is None when no URL is resolvable.
        """
        _internal_keys = ("num_ctx", "kv_cache_quant", "disable_thinking", "policy_tier", "verification_retries", "reasoning_effort", "correlation_id")
        filtered = {k: v for k, v in kwargs.items() if k not in _internal_keys}
        if not session_field_allowed(self):  # WS-1 fail-closed payload gate
            filtered.pop(WIRE_SESSION_FIELD, None)
        if isinstance(messages, (list, tuple)):
            payload: Dict[str, Any] = {"model": model_name, "messages": messages, **filtered}
            ep = self._compose("chat/completions") or self._compose("responses")
            try:
                from src.core.inference.thinking_utils import wire_adapter_reasoning

                wire_adapter_reasoning(self, payload, model_name, kwargs)
            except Exception as exc:
                _logger.debug("openai_compat: reasoning effort wiring failed: %s", exc)
        else:
            payload = {"model": model_name, "input": str(messages)}
            ep = self._compose("responses") or self._compose("chat")
        self._clamp_payload_response_tokens(payload)
        return payload, ep

    def _apply_provider_flags(self, payload: Dict[str, Any]) -> None:
        """Mutate payload in-place with provider-specific flags.

        Currently handles:
        - ``functions`` key compat for providers that accept the legacy key
        - ``think: false`` injection when ``disable_thinking`` is set
        """
        # OpenAI compatibility: copy tools → functions if functions key absent.
        # Skip for providers that set skipFunctionsCompat (reject the legacy key).
        _skip_fn_compat = bool(getattr(self, "_skip_functions_compat", False))
        if not _skip_fn_compat:
            try:
                _prov_cfg2 = getattr(self, "provider", None) or {}
                if isinstance(_prov_cfg2, dict):
                    _skip_fn_compat = bool(
                        _prov_cfg2.get("skip_functions_compat", False)
                    )
            except Exception as exc:
                _logger.debug("openai_compat: skip_functions_compat check failed: %s", exc)
        if not _skip_fn_compat:
            try:
                if "tools" in payload and "functions" not in payload:
                    payload["functions"] = payload["tools"]
            except Exception as exc:
                _logger.debug("openai_compat: functions compat injection failed: %s", exc)

        # GAP-NEW-5: inject disable_thinking flag for providers that request it.
        _disable_think = False
        try:
            _prov_cfg = getattr(self, "provider", None) or {}
            if isinstance(_prov_cfg, dict):
                _disable_think = bool(_prov_cfg.get("disable_thinking", False))
        except Exception as exc:
            _logger.debug("openai_compat: disable_thinking check failed: %s", exc)
        if _disable_think and "think" not in payload:
            payload["think"] = False

    _HARD_QUOTA_PATTERNS = (
        "per day",
        "requests per day",
        "limit: 0",
        "insufficient_quota",
    )

    @classmethod
    def _is_hard_quota_429(cls, response: Any) -> bool:
        """Return True when a 429 response indicates daily/zero/billing quota exhaustion.

        Note: Google Gemini includes generic wording ("You exceeded your current
        quota, please check your plan and billing details") on BOTH transient
        per-minute (RPM) and daily (RPD) 429s, so we match specifically on daily,
        zero-limit, multi-hour retry hints, or Retry-After > 60s.
        """
        if response is None or getattr(response, "status_code", None) != 429:
            return False
        try:
            ra = (getattr(response, "headers", None) or {}).get("retry-after")
            if ra is not None and float(ra) > 60.0:
                return True
        except (TypeError, ValueError):
            pass
        try:
            body = str(getattr(response, "text", "") or "").lower()
        except Exception:
            body = ""
        if any(pat in body for pat in cls._HARD_QUOTA_PATTERNS):
            return True
        if re.search(r"retry\s+in\s+\d+h", body):
            return True
        return False

    @staticmethod
    def _parse_retry_wait_seconds(raw_val: Any) -> Optional[float]:
        """Parse numeric seconds or Go-style durations ('24.8s', '577ms', '1m5s')."""
        if raw_val is None:
            return None
        s = str(raw_val).strip().lower()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            pass
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)ms|(\d+(?:\.\d+)?)s)?", s)
        if not m or not any(m.groups()):
            return None
        mins = float(m.group(1) or 0.0)
        ms = float(m.group(2) or 0.0)
        secs = float(m.group(3) or 0.0)
        return mins * 60.0 + secs + ms / 1000.0

    def _execute_with_retry(
        self,
        ep: str,
        payload: Dict[str, Any],
        stream: bool,
        timeout: Optional[float] = None,
        headers_extra: Optional[Dict[str, str]] = None,
    ) -> Any:
        """POST *payload* to *ep* with exponential-backoff retry on transient errors.

        Returns the raw requests.Response (streaming or non-streaming).
        Fails fast on daily/billing hard-quota 429s so callers do not waste
        multiple retry cycles hammering an exhausted quota.  TG-18: read and
        connect timeouts retry like connection errors -- a silent prefill or
        slow decode on modest hardware is transient, not fatal.
        """
        _MAX_RETRIES = 3
        effective_timeout = timeout if timeout is not None else self.DEFAULT_TIMEOUT
        r = None
        last_exc: Optional[Exception] = None
        for _attempt in range(_MAX_RETRIES):
            try:
                # WS-1: merge here (not in _headers()) — subclass overrides are LSP-divergent.
                r = self._safe_post(
                    ep,
                    {**self._headers(), **(headers_extra or {})},
                    payload,
                    timeout=effective_timeout,
                    stream=stream,
                )
                if not is_retryable_status_code(r.status_code):
                    return r
                if r.status_code == 429 and self._is_hard_quota_429(r):
                    _logger.warning(
                        "%s.chat: status 429 (hard/daily quota exhausted), failing fast without retry",
                        self.__class__.__name__,
                    )
                    return r
                _logger.warning(
                    "%s.chat attempt %d/%d: status %d, retrying",
                    self.__class__.__name__,
                    _attempt + 1,
                    _MAX_RETRIES,
                    r.status_code,
                )
                if _attempt < _MAX_RETRIES - 1:
                    try:
                        r.close()
                    except Exception:
                        pass
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as _ce:
                last_exc = _ce
                _logger.warning(
                    "%s.chat attempt %d/%d: transient network error, retrying",
                    self.__class__.__name__,
                    _attempt + 1,
                    _MAX_RETRIES,
                )
            if _attempt < _MAX_RETRIES - 1:
                _retry_wait = min(float(4**_attempt), 60.0)  # 1s, 4s, 16s, capped at 60s
                if r is not None and r.status_code == 429:
                    hdrs = getattr(r, "headers", None) or {}
                    found_hdr_wait = False
                    for _hdr in (
                        "retry-after",
                        "x-ratelimit-reset-tokens",
                        "x-ratelimit-reset-requests",
                        "x-ratelimit-reset",
                    ):
                        parsed = self._parse_retry_wait_seconds(hdrs.get(_hdr))
                        if parsed is not None and parsed > 0:
                            _retry_wait = min(parsed, 62.0)
                            found_hdr_wait = True
                            break
                    if not found_hdr_wait:
                        try:
                            _btxt = str(getattr(r, "text", "") or "")
                            _bm = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)s", _btxt, re.IGNORECASE)
                            if _bm:
                                _retry_wait = min(float(_bm.group(1)), 62.0)
                        except Exception:
                            pass
                time.sleep(_retry_wait + random.random())  # noqa: S311 -- non-cryptographic retry-backoff jitter
                # P2-3: time.sleep() here is intentional and safe.
                # chat() is a synchronous method that must ALWAYS be called via
                # loop.run_in_executor() (see llm_manager.py run_with_correlation).
                # Sleeping inside the worker thread does not block the event loop.

        if last_exc is not None and r is None:
            raise last_exc
        return r

    _OVERFLOW_PATTERNS = (
        "context_length_exceeded",
        "context length exceeded",
        "maximum context length",
        "context window",
        "prompt is too long",
        "tokens exceeds",
        "exceeds the model's maximum",
        "input is too long",
        "exceeds the available context",
        "available context size",
        "exceeds context length",
        "context length is",
    )

    def _parse_error_response(self, he: Exception, r: Any) -> Dict[str, Any]:
        """Parse an HTTP error response into a structured error dict.

        Detects context-overflow errors so callers can trigger compaction.
        """
        resp = getattr(he, "response", None) or r
        body = None
        try:
            body = resp.json()
        except Exception:
            try:
                body = resp.text
            except Exception:
                body = str(he)

        user_message = None
        suggestions: List[str] = []
        _context_overflow = False

        try:
            if isinstance(body, dict):
                err = body.get("error") or body.get("errors")
                if isinstance(err, dict):
                    msg = err.get("message") or ""
                    msg_lower = str(msg).lower()
                    if any(p in msg_lower for p in self._OVERFLOW_PATTERNS):
                        _context_overflow = True
                        user_message = str(msg)
                    elif (
                        "insufficient system resources" in msg_lower
                        or "failed to load model" in msg_lower
                        or "requires approximately" in msg_lower
                    ):
                        user_message = str(msg)
                        m = re.search(
                            r"requires approximately ([0-9]+(?:\.[0-9]+)?) ?GB",
                            msg,
                            re.IGNORECASE,
                        )
                        if m:
                            suggestions.append(
                                f"This model needs ~{m.group(1)} GB RAM to load."
                            )
                        suggestions.append(
                            "Consider using a smaller model or increasing available memory."
                        )
                    else:
                        user_message = str(msg)
                elif isinstance(err, str):
                    err_lower = err.lower()
                    if any(p in err_lower for p in self._OVERFLOW_PATTERNS):
                        _context_overflow = True
                        user_message = err
            elif isinstance(body, str):
                body_lower = body.lower()
                if any(p in body_lower for p in self._OVERFLOW_PATTERNS):
                    _context_overflow = True
        except Exception:
            pass

        try:
            from src.core.security.redaction import redact_data, redact_secrets

            safe_body = redact_data(body)
            if isinstance(safe_body, str) and len(safe_body) > 4000:
                safe_body = safe_body[:4000] + "... [truncated]"
            safe_user_message = (
                redact_secrets(user_message) if isinstance(user_message, str) else user_message
            )
        except Exception:
            safe_body = "[provider error body redacted]"
            safe_user_message = (
                "[provider error message redacted]" if user_message else None
            )

        meta = {
            "error": "http_error",
            "status_code": getattr(resp, "status_code", None),
            "body": safe_body,
        }
        if _context_overflow:
            meta["context_overflow"] = True
        result: Dict[str, Any] = {"meta": meta}
        if _context_overflow:
            result["context_overflow"] = True
        if safe_user_message:
            result.update({"user_message": safe_user_message, "suggestions": suggestions})
        return result

    def _chat_internal(
        self,
        messages: Union[List[Dict[str, Any]], str],
        model: Optional[str] = None,
        stream: bool = False,
        format_json: bool = False,
        timeout: Optional[float] = None,
        **kwargs,
    ) -> Any:
        model_name = model
        if not model_name:
            if isinstance(self.models, list) and self.models:
                model_name = self.models[0]
            elif isinstance(self.default_model, str) and self.default_model:
                model_name = self.default_model
            else:
                return {
                    "error": "no_model_configured",
                    "user_message": (
                        f"No model configured for {self.name} adapter. "
                        "Add a model to providers.json or pass model explicitly."
                    ),
                }

        model_name = self.resolve_model_name(model_name)

        # CP-12: Strip the dynamic-boundary sentinel from message content.
        if isinstance(messages, (list, tuple)):
            messages = self._preprocess_messages(list(messages), preserve_reasoning_content=sends_thinking_back(getattr(self, "provider", None), kwargs))

        kwargs = self._sanitize_kwargs(kwargs)
        if stream:
            kwargs = {**kwargs, "stream": True}

        _ws_headers = session_headers_from_kwargs(kwargs)  # WS-1 header channel
        payload, ep = self._build_payload(messages, model_name, kwargs)
        if not ep:
            return {"error": "no_endpoint_configured"}
        if stream and "stream" not in payload:
            payload["stream"] = True

        try:
            if os.getenv("AGENT_DEBUG") in ("1", "true", "True"):
                _logger.debug(
                    "%s.chat POST %s payload keys: %s",
                    self.__class__.__name__,
                    ep,
                    list(payload.keys()),
                )

            if format_json and "response_format" not in payload:
                payload["response_format"] = {"type": "json_object"}

            self._apply_provider_flags(payload)

            r = self._execute_with_retry(ep, payload, stream, timeout=timeout, headers_extra=_ws_headers)

            if r is None:  # pragma: no cover — defensive; satisfies type narrowing
                raise RuntimeError(
                    "HTTP response is None after retry loop (unexpected)"
                )

            try:
                r.raise_for_status()
            except Exception as he:
                return self._parse_error_response(he, r)

            if stream:
                return r

            try:
                return r.json()
            except Exception:
                return {"error": "invalid_response_json"}

        except requests.exceptions.RequestException as exc:
            # CRED-1: str(exc) can contain the full request URL or a repr of the
            # PreparedRequest including Authorization headers — never propagate raw.
            _logger.warning(
                "%s.chat request failed: %s", self.__class__.__name__, type(exc).__name__
            )
            return {"error": "request_exception", "message": "network_error"}
        except Exception as exc:
            _logger.warning(
                "%s.chat unexpected error: %s", self.__class__.__name__, type(exc).__name__
            )
            return {"error": "unexpected", "message": "internal_error"}

    @with_telemetry
    def generate(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        stream: bool = False,
        timeout: Optional[float] = None,
        provider: Optional[str] = None,
        format_json: bool = False,
        **kwargs,
    ) -> Dict[str, Any]:
        """Synchronous call: return normalized payload."""
        try:
            raw_response = self._chat_internal(
                messages,
                model=model,
                stream=stream,
                format_json=format_json,
                timeout=timeout,
                **kwargs,
            )

            if (
                isinstance(raw_response, dict)
                and "meta" in raw_response
                and raw_response["meta"].get("error")
            ):
                return {
                    "ok": False,
                    "provider": self.name,
                    "model": model or self.default_model or "unknown",
                    "error": raw_response.get(
                        "user_message", raw_response["meta"]["error"]
                    ),
                    "raw": raw_response,
                }

            if isinstance(raw_response, dict) and "error" in raw_response:
                return {
                    "ok": False,
                    "provider": self.name,
                    "model": model or self.default_model or "unknown",
                    "error": raw_response["error"],
                    "raw": raw_response,
                }

            if stream:
                return {
                    "ok": True,
                    "provider": self.name,
                    "model": model or self.default_model or "unknown",
                    "latency": 0.0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "choices": [],
                    "raw": raw_response,
                }

            prompt_tokens = 0
            completion_tokens = 0
            choices: List[Dict[str, Any]] = []

            if not isinstance(raw_response, dict) or not raw_response.get("choices"):
                return {"ok": False, "provider": self.name, "model": model or self.default_model,
                        "error": "missing_choices", "raw": {}}
            if raw_response["choices"]:
                for c in raw_response["choices"]:
                    msg = c.get("message", {})
                    # Reasoning models (e.g. qwen3.5-9b in thinking mode) sometimes
                    # emit the actual response in reasoning_content / thinking and
                    # leave content as an empty string.  Fall back so the agent gets
                    # the answer rather than an empty string.
                    content = msg.get("content", "") or ""
                    has_tool_calls = bool(msg.get("tool_calls"))
                    raw_reasoning = (
                        msg.get("reasoning_content") or msg.get("thinking") or ""
                    )
                    if not content.strip() and not has_tool_calls:
                        content = raw_reasoning or content
                    choice_obj: Dict[str, Any] = {
                        "message": {
                            "role": msg.get("role", "assistant"),
                            "content": content,
                        },
                        "finish_reason": c.get("finish_reason"),
                    }
                    if "function_call" in msg:
                        choice_obj["message"]["function_call"] = msg["function_call"]
                    if "tool_calls" in msg:
                        choice_obj["tool_calls"] = msg["tool_calls"]
                        choice_obj["message"]["tool_calls"] = msg["tool_calls"]
                    if raw_reasoning:
                        choice_obj["message"]["reasoning_content"] = str(raw_reasoning)
                    if msg.get("thinking_blocks"):
                        choice_obj["message"]["thinking_blocks"] = msg["thinking_blocks"]
                    choices.append(choice_obj)

            cache_creation_input_tokens = 0
            cache_read_input_tokens = 0
            _u = raw_response.get("usage") if isinstance(raw_response, dict) else None
            if isinstance(_u, dict):
                prompt_tokens = int(_u.get("prompt_tokens") or 0)
                completion_tokens = int(_u.get("completion_tokens") or 0)
                cache_creation_input_tokens = int(_u.get("cache_creation_input_tokens", 0) or 0)
                _ptd = _u.get("prompt_tokens_details")
                cache_read_input_tokens = int(
                    _u.get("cache_read_input_tokens")
                    or (_ptd.get("cached_tokens") if isinstance(_ptd, dict) else 0)
                    or _u.get("cached_content_token_count")
                    or 0
                )

            return {
                "ok": True,
                "provider": self.name,
                "model": raw_response.get(
                    "model", model or self.default_model or "unknown"
                ),
                "latency": 0.0,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "cache_creation_input_tokens": cache_creation_input_tokens,
                "cache_read_input_tokens": cache_read_input_tokens,
                "choices": choices,
                "raw": raw_response,
            }

        except Exception as exc:
            return {
                "ok": False,
                "provider": self.name,
                "model": model or self.default_model or "unknown",
                "error": str(exc),
                "raw": {},
            }

    def extract_tool_calls(self, chat_response: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract ``[{"name": ..., "args": ...}]`` from an OpenAI chat response."""
        if isinstance(chat_response, dict):
            # Check top-level tool_calls first
            if "tool_calls" in chat_response:
                calls = chat_response["tool_calls"]
                if isinstance(calls, list):
                    return self._parse_tool_calls_list(calls)
                return []

            # Check nested: response["choices"][0]["message"]["tool_calls"]
            choices = chat_response.get("choices", [])
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                msg = choices[0].get("message")
                if isinstance(msg, dict):
                    calls = msg.get("tool_calls")
                    if isinstance(calls, list) and calls:
                        return self._parse_tool_calls_list(calls)
                    if "function_call" in msg:
                        return self._parse_tool_calls_list([msg["function_call"]])
            if "function_call" in chat_response:
                return self._parse_tool_calls_list([chat_response["function_call"]])
        return []

    def _parse_tool_calls_list(self, calls: List[Any]) -> List[Dict[str, Any]]:
        """Parse a list of tool calls, handling both OpenAI and direct formats."""
        import json

        out = []
        for c in calls:
            if isinstance(c, dict):
                # Handle both OpenAI format: {"function": {"name": ..., "arguments": ...}}
                # and direct format: {"name": ..., "arguments": ...}}
                func = c.get("function", c)
                if not isinstance(func, dict):
                    continue
                name = func.get("name")
                raw_args = func.get("arguments", func.get("args"))
                args = raw_args
                if isinstance(raw_args, str):
                    try:
                        args = json.loads(raw_args) if raw_args.strip() else {}  # a call without arguments
                    except (ValueError, RecursionError):
                        continue
                if isinstance(name, str) and name and isinstance(args, dict):
                    out.append({"name": name, "args": args})
        return out


# ---------------------------------------------------------------------------
# ProviderManager aliases
# _camelize("openai_compat") -> "OpenaiCompat" -> looks for "OpenaiCompatAdapter"
# first, then falls back to the module-level "Adapter".  Both are provided (the
# openrouter_adapter pattern): every bundled local engine (strata, basalt,
# litellm, mlx_lm, llama_server) is typed "openai_compat" and resolves through
# this module after the per-engine adapters were consolidated onto the generic
# OpenAI-compatible adapter.
# ---------------------------------------------------------------------------
Adapter = OpenAICompatibleAdapter
OpenaiCompatAdapter = OpenAICompatibleAdapter
