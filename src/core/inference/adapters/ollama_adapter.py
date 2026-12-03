from __future__ import annotations
from typing import Any, Dict, List, Optional
from pathlib import Path
import json
import logging
import os
import time
import requests

from src.core.inference.adapters._ollama_format import (
    build_base_variants as _build_base_variants,
    build_endpoints as _build_endpoints,
    extract_ollama_options as _extract_ollama_options_helper,
    extract_tool_calls_from_chat as _extract_tool_calls_helper,
    format_outbound_messages as _format_outbound_messages_helper,
    normalize_inbound_tool_calls as _normalize_inbound_tool_calls_helper,
    parse_json_response_field as _parse_json_response_field_helper,
    resolve_ollama_num_ctx as _resolve_ollama_num_ctx_helper,
)

# Import helper shims from llm_manager with safe fallbacks
try:
    from src.core.inference.llm_manager import (
        lm_resolve_config_path,
        lm_load_provider,
        lm_save_provider,
        lm_select_model_name,
        lm_call_requests,
        lm_post_stream_compatible,
        LM_DEFAULT_TIMEOUT,
    )
except Exception:
    # Provide minimal fallbacks to keep adapter operational during tests
    def lm_resolve_config_path(path=None):  # type: ignore[misc]
        return Path(path) if path else Path("config/providers.json")

    def lm_load_provider(path=None):  # type: ignore[misc]
        try:
            with open(path or "config/providers.json", "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None

    def lm_save_provider(data, path=None, initial_path=None):  # type: ignore[misc]
        try:
            target = (
                Path(initial_path)
                if initial_path
                else Path(path or "config/providers.json")
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            to_write = data
            if isinstance(data, dict) and target.exists():
                try:
                    existing = json.loads(target.read_text(encoding="utf-8"))
                    if isinstance(existing, list):
                        name = data.get("name")
                        updated = [
                            p
                            if (not isinstance(p, dict) or p.get("name") != name)
                            else data
                            for p in existing
                        ]
                        if not any(
                            isinstance(p, dict) and p.get("name") == name
                            for p in existing
                        ):
                            updated.append(data)
                        to_write = updated
                except Exception as exc:
                    _logger.debug("ollama_adapter: _write_models_cache inner error: %s", exc)
            target.write_text(json.dumps(to_write), encoding="utf-8")
            return True
        except Exception as exc:
            _logger.debug("ollama_adapter: _write_models_cache failed: %s", exc)
            return False

    def lm_select_model_name(models, requested=None):  # type: ignore[misc]
        if not models:
            return None
        for m in models:
            if isinstance(m, dict):
                if (m.get("id") or m.get("name") or m.get("key")) == requested:
                    return requested
        return models[0] if models else None

    def lm_call_requests(method, url, **kwargs):  # type: ignore[misc]
        return getattr(requests, method.lower())(url, **kwargs)

    def lm_post_stream_compatible(url, json_data=None, headers=None, timeout=None):  # type: ignore[misc]
        return requests.post(url, json=json_data, timeout=timeout)

    LM_DEFAULT_TIMEOUT = 5

from src.core.inference.llm_client import LLMClient
from src.core.inference.telemetry import with_telemetry
from src.core.utils.retry import (
    DEFAULT_RESILIENCE_POLICY,
    is_retryable_exception,
    is_retryable_status_code,
    jittered_backoff,
)
from src.core.utils.strings import valid_str as _valid_str

_logger = logging.getLogger(__name__)

# Total attempts (not extra retries) for a transient-failed generation request.
# Mirrors openai_compat_adapter._execute_with_retry so both providers behave alike.
_MAX_GENERATION_ATTEMPTS = 3
# Ceiling for the jittered wait between generation attempts.
_MAX_GENERATION_BACKOFF = 30.0

# Malformed-request / configuration errors from `requests`. These are permanent:
# replaying the identical request cannot succeed, so retrying only burns backoff
# before surfacing the real misconfiguration. `is_retryable_exception` classifies
# any status-less exception as transient (its documented catch-all), which is the
# right default but too permissive for the generation path.
# Note `SSLError` is deliberately excluded: it subclasses `ConnectionError` and a
# TLS handshake failure is frequently transient (e.g. a server restart).
_PERMANENT_REQUEST_ERRORS = (
    requests.exceptions.InvalidURL,
    requests.exceptions.MissingSchema,
    requests.exceptions.InvalidSchema,
    requests.exceptions.InvalidHeader,
    requests.exceptions.InvalidProxyURL,
    requests.exceptions.URLRequired,
    requests.exceptions.TooManyRedirects,
)

# Standard Ollama Generation Options
OLLAMA_OPTIONS = {
    "temperature",
    "seed",
    "num_predict",
    "top_k",
    "top_p",
    "tfs_z",
    "typical_p",
    "repeat_last_n",
    "repeat_penalty",
    "presence_penalty",
    "frequency_penalty",
    "mirostat",
    "mirostat_tau",
    "mirostat_eta",
    "penalize_newline",
    "stop",
    "num_keep",
    "num_ctx",
    "kv_cache_type",
}


class OllamaAdapter(LLMClient):
    # TASK-29: Patient local timeout for VRAM loading & long Metal prefill
    DEFAULT_TIMEOUT = float(os.getenv("CODINGAGENT_LOCAL_TIMEOUT", "600.0"))

    def __init__(
        self, config_path=None, name=None, base_url=None, api_key=None, models=None
    ):
        # Keep initial_config_path for save semantics
        self._initial_config_path = Path(config_path) if config_path else None
        # Resolve provider from config_path only if no explicit base_url provided
        self.config_path = lm_resolve_config_path(config_path)
        self.provider = None
        if base_url is None:
            # attempt to load provider from config file (backwards compatibility)
            self.provider = lm_load_provider(self.config_path)
        if isinstance(self.provider, list) and len(self.provider) > 0:
            # Find the first ollama provider
            found = None
            for p in self.provider:
                if (
                    str(p.get("type")).lower() == "ollama"
                    or str(p.get("name")).lower() == "ollama"
                ):
                    found = p
                    break
            self.provider = found or self.provider[0]
        # Ensure provider is a dict (or None) for .get() calls downstream
        if not isinstance(self.provider, dict):
            self.provider = None

        # If base_url provided by caller, prefer that and consider provider present
        self.base_url = base_url or (
            self.provider.get("base_url")  # type: ignore[union-attr]
            if self.provider
            else "http://localhost:11434/api"
        )
        self.api_key = api_key or (
            self.provider.get("api_key") if self.provider else None  # type: ignore[union-attr]
        )
        # models: prefer explicit models arg, then provider.models from config, otherwise empty list
        # Guarded import for shared validator to avoid circular imports in tests.
        if models is not None:
            # accept list[str] or list[dict], extract string ids conservatively
            out = []
            for m in models:
                if isinstance(m, dict):
                    fid = m.get("id") or m.get("key") or m.get("name") or m.get("model")
                else:
                    fid = m
                if fid and _valid_str(fid):
                    out.append(str(fid).strip())
            self.models = out
        elif self.provider:
            out = []
            models_field = self.provider.get("models")
            if isinstance(models_field, list):
                for m in models_field:
                    if isinstance(m, dict):
                        fid = (
                            m.get("id")
                            or m.get("key")
                            or m.get("name")
                            or m.get("model")
                        )
                    else:
                        fid = m
                    if fid and _valid_str(fid):
                        out.append(str(fid).strip())
            self.models = out
        else:
            self.models = []
        self.name: str = str(
            name
            or (self.provider.get("name") if isinstance(self.provider, dict) else None)
            or "ollama"
        )
        # missing_provider: False if either provider config exists or a base_url was explicitly provided
        self.missing_provider = False if (self.provider or base_url) else True
        _cfg_default = (
            self.provider.get("default_model")
            if isinstance(self.provider, dict)
            else None
        )
        self.default_model: Optional[str] = (
            str(_cfg_default).strip()
            if isinstance(_cfg_default, str) and _cfg_default.strip()
            else (self.models[0] if self.models else None)
        )

    def _save_provider(self):
        if self.provider is None:
            return
        return lm_save_provider(
            self.provider, self.config_path, self._initial_config_path
        )

    def _select_model_name(self, model):
        return lm_select_model_name(self.models, model)

    def _request_with_retry(
        self,
        method: str,
        url: str,
        timeout: float = 30.0,
        max_retries: int = 3,
        **kwargs,
    ) -> Optional[requests.Response]:
        """Make an HTTP request with retry and capped, jittered backoff.

        Uses the shared resilience policy for status classification
        (``is_retryable_status_code``) and ``jittered_backoff`` for the wait.
        """
        _MAX_RETRIES = max_retries
        _MAX_BACKOFF = 30.0
        last_response = None
        for _attempt in range(_MAX_RETRIES):
            try:
                request_method = getattr(requests, method.lower())
                response = request_method(url, timeout=timeout, **kwargs)
                if is_retryable_status_code(response.status_code) and _attempt < _MAX_RETRIES - 1:
                    time.sleep(
                        jittered_backoff(_attempt + 1, base_delay=2.0, max_delay=_MAX_BACKOFF)
                    )
                    last_response = response
                    continue
                return response
            except requests.exceptions.ConnectionError:
                if _attempt < _MAX_RETRIES - 1:
                    time.sleep(
                        jittered_backoff(_attempt + 1, base_delay=2.0, max_delay=_MAX_BACKOFF)
                    )
                    continue
                raise
        return last_response

    def _post_generation_with_retry(
        self,
        url: str,
        payload: Dict[str, Any],
        *,
        timeout: float = DEFAULT_RESILIENCE_POLICY.request_timeout,
        max_attempts: int = _MAX_GENERATION_ATTEMPTS,
    ) -> Any:
        """POST a non-streaming generation request, retrying transient failures.

        Ollama returns 5xx while a model is being paged into VRAM and drops the
        connection when the host is under memory pressure.  Both are transient,
        so a single failure should not cost the user the whole turn.  Mirrors
        ``openai_compat_adapter._execute_with_retry`` so the two providers have
        matching behaviour.

        Retries on a retryable HTTP status and on a transient exception
        (``is_retryable_exception``), waiting ``jittered_backoff`` between
        attempts.  Non-retryable responses are returned immediately and never
        retried — the caller still owns status handling via ``raise_for_status``.
        Permanent malformed-request errors
        (``_PERMANENT_REQUEST_ERRORS``) are re-raised on the first attempt.

        Only the non-streaming path may use this.  A streaming response has
        already emitted tokens by the time a mid-stream failure surfaces, so
        replaying it would duplicate output; streaming callers must handle
        mid-stream failure themselves.

        Returns the raw response (``requests.Response`` or, for a mocked
        transport, whatever ``_call_requests`` produced).  Re-raises the last
        transient exception only when no response was ever obtained.
        """
        last_response: Any = None
        last_exc: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                response = self._call_requests(
                    "post", url, json=payload, stream=False, timeout=timeout
                )
            except Exception as exc:
                if isinstance(exc, _PERMANENT_REQUEST_ERRORS) or not is_retryable_exception(
                    exc
                ):
                    raise
                last_exc = exc
                if attempt < max_attempts - 1:
                    _logger.warning(
                        "ollama_adapter generation attempt %d/%d: transient error %s, retrying",
                        attempt + 1,
                        max_attempts,
                        exc,
                    )
                    time.sleep(
                        jittered_backoff(
                            attempt + 1, base_delay=2.0, max_delay=_MAX_GENERATION_BACKOFF
                        )
                    )
                    continue
                raise
            status = getattr(response, "status_code", None)
            if not is_retryable_status_code(status):
                return response
            last_response = response
            if attempt < max_attempts - 1:
                _logger.warning(
                    "ollama_adapter generation attempt %d/%d: status %s, retrying",
                    attempt + 1,
                    max_attempts,
                    status,
                )
                time.sleep(
                    jittered_backoff(
                        attempt + 1, base_delay=2.0, max_delay=_MAX_GENERATION_BACKOFF
                    )
                )
        if last_exc is not None:
            raise last_exc
        return last_response

    def _base_variants(self) -> List[str]:
        return _build_base_variants(self.base_url)

    def _make_endpoints(self, path: str) -> List[str]:
        return _build_endpoints(self.base_url, path)

    def validate_connection(self) -> bool:
        """Return True if Ollama server is reachable and responds with model list."""
        try:
            res = self.get_models_from_api()
            return bool(res and isinstance(res, dict) and res.get("models") is not None)
        except Exception:
            return False

    def get_models_from_api(self):
        # Prefer canonical Ollama API: base may already include '/api'
        base = (self.base_url or "").rstrip("/")
        candidates = []
        if base.endswith("/api"):
            candidates.append(base + "/tags")
            candidates.append(base[:-4] + "/tags")
        else:
            candidates.append(base + "/api/tags")
            candidates.append(base + "/tags")
        candidates.append(base + "/v1/tags")
        tried = []
        for url in candidates:
            try:
                tried.append(url)
                response = self._request_with_retry('get', url, timeout=10, max_retries=1)
                if response is None:
                    continue
                try:
                    data = response.json()
                except Exception:
                    data = None
                if response.status_code >= 400:
                    if isinstance(data, dict) and data.get("error"):
                        continue
                    response.raise_for_status()
                # Ollama tags response often includes 'models' or a list of model dicts
                models_raw = None
                if isinstance(data, dict):
                    if "models" in data and isinstance(data["models"], list):
                        models_raw = data["models"]
                    elif "tags" in data and isinstance(data["tags"], list):
                        models_raw = data["tags"]
                    else:
                        # find first list in values
                        for v in data.values():
                            if isinstance(v, list):
                                models_raw = v
                                break
                elif isinstance(data, list):
                    models_raw = data
                if not models_raw:
                    continue
                models_out = []
                for item in models_raw:
                    if isinstance(item, dict):
                        raw_key = (
                            item.get("name")
                            or item.get("model")
                            or item.get("id")
                            or item.get("key")
                        )
                        name = (
                            str(raw_key).split("/")[-1] if raw_key is not None else None
                        )
                        if name:
                            models_out.append(name)
                    elif isinstance(item, str):
                        name = str(item).split("/")[-1]
                        models_out.append(name)
                if models_out:
                    return {"models": models_out}
            except requests.exceptions.ConnectionError:
                # Connection to the daemon failed. All candidate URLs point to the same host;
                # don't waste time trying alternative path variants on an unreachable host.
                break
            except Exception as e:
                _logger.debug("get_models_from_api failed for %s: %s", url, e)
                continue
        _logger.warning("Ollama service not reachable; tried endpoints: %s", tried)
        return {"models": []}

    def update_models_list(self):
        api_models = self.get_models_from_api()
        # Accept both [{'name':...},...] and ['name', ...] shapes from adapters/tests
        raw = api_models.get("models", []) or []
        # Guarded import for shared validator to avoid circular imports in tests.
        normalized = []
        for m in raw:
            if isinstance(m, dict):
                name = m.get("name") or m.get("id") or m.get("key") or m.get("model")
                if name and _valid_str(name):
                    normalized.append(str(name).strip())
            elif isinstance(m, str) and _valid_str(m):
                normalized.append(str(m).strip())

        if self.provider is None:
            self.provider = {}
        # update provider.models but keep other provider fields intact
        self.provider["models"] = normalized
        # Attempt to persist but don't fail tests if write fails
        try:
            self._save_provider()
        except Exception as exc:
            _logger.debug("ollama_adapter: _save_provider failed: %s", exc)

        # Update adapter.models in-place when possible so references remain valid
        try:
            # If models is a list object already present, mutate it in-place
            if hasattr(self, "models") and isinstance(self.models, list):
                self.models[:] = normalized
            else:
                self.models = normalized
        except Exception:
            self.models = normalized
        return self.models

    def get_model_info(self, model_name=None):
        if not self.models and model_name is None:
            # CODE_QUALITY_AUDIT #8 fix: use logger instead of print() so errors
            # go to the structured log stream, not stdout.
            _logger.error("get_model_info: no models loaded")
            return {}
        model_name = self._select_model_name(model_name)
        if model_name is None:
            _logger.error("get_model_info: unable to find a model")
            return {}
        # Try show endpoint variants
        endpoints = self._make_endpoints("/api/show") + self._make_endpoints("/show")
        payload = {"model": model_name}
        for url in endpoints:
            try:
                resp = self._call_requests("post", url, json=payload, timeout=20)
                if isinstance(resp, dict) and resp.get("meta"):
                    return resp
                # If _call_requests returned requests.Response, handle
                try:
                    if hasattr(resp, "status_code"):
                        if resp.status_code >= 400:  # type: ignore[reportAttributeAccessIssue]
                            continue
                        return resp.json()  # type: ignore[reportAttributeAccessIssue]
                except Exception as exc:
                    _logger.debug("ollama_adapter: get_model_info response parse failed: %s", exc)
                if isinstance(resp, dict):
                    return resp
            except Exception:
                continue
        _logger.debug("get_model_info: no show endpoint succeeded")
        return {}

    def _parse_json_response_field(self, response_text):
        """Try to parse a response string as JSON and return python object."""
        return _parse_json_response_field_helper(response_text)

    def _resolve_num_ctx(self, options: dict) -> Optional[int]:
        return _resolve_ollama_num_ctx_helper(options, self.provider)

    def get_loaded_context_length(self, model_name: str = "") -> int:
        """Best-effort live context length from Ollama's ``/api/ps`` endpoint.

        Ollama has changed which context field it exposes across versions, so
        several common names are accepted.  Returns ``0`` when no loaded model
        matches or the runtime does not report a context size.
        """
        base = (self.base_url or "").rstrip("/")
        if not base:
            return 0
        if base.endswith("/api"):
            urls = [f"{base}/ps", f"{base[:-4]}/api/ps"]
        else:
            urls = [f"{base}/api/ps", f"{base}/ps"]

        target = str(
            model_name or getattr(self, "default_model", None) or ""
        ).lower()
        best_ctx = 0
        for url in urls:
            try:
                resp = self._call_requests("get", url, timeout=5)
                if hasattr(resp, "status_code") and int(resp.status_code) >= 400:
                    continue
                data = resp.json() if hasattr(resp, "json") else resp
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for item in data.get("models") or []:
                if not isinstance(item, dict):
                    continue
                loaded_name = str(
                    item.get("name") or item.get("model") or item.get("id") or ""
                ).lower()
                if target and target not in loaded_name and loaded_name not in target:
                    continue
                for key in ("context_length", "num_ctx", "n_ctx", "context"):
                    value = item.get(key)
                    if isinstance(value, (int, float)) and int(value) > best_ctx:
                        best_ctx = int(value)
                        break
                details = item.get("details") or {}
                if isinstance(details, dict):
                    value = details.get("num_ctx")
                    if isinstance(value, (int, float)) and int(value) > best_ctx:
                        best_ctx = int(value)
        return best_ctx

    def _clamp_num_predict(self, options: dict) -> None:
        """Clamp Ollama ``num_predict`` against the effective runtime window."""
        if "num_predict" not in options:
            return
        window = 0
        try:
            from src.core.inference.provider_context import (
                clamp_response_tokens,
                get_live_context_window,
            )

            window = get_live_context_window("ollama")
        except Exception:
            return
        if window <= 0:
            try:
                window = int(self._resolve_num_ctx(dict(options)) or 0)
            except Exception:
                window = 0
        if window <= 0:
            return
        try:
            configured = int(options["num_predict"])
            clamped = clamp_response_tokens(window, configured)
        except (TypeError, ValueError):
            return
        if clamped is not None:
            options["num_predict"] = clamped

    def _extract_ollama_options(self, kwargs: dict) -> tuple[dict, dict]:
        """Separates Ollama-specific options from generic kwargs."""
        return _extract_ollama_options_helper(
            kwargs, ollama_option_keys=OLLAMA_OPTIONS, provider=self.provider
        )

    @with_telemetry
    def generate(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        stream: bool = False,
        timeout: Optional[float] = None,
        provider: Optional[str] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Generate a completion using Ollama. Returns normalized LLMClient payload."""
        try:
            raw_response = self._chat_internal(
                messages, model=model, stream=stream, timeout=timeout, **kwargs
            )

            # Check structured error dicts BEFORE stream wrapping so streaming
            # HTTP/connection failures never masquerade as {"ok": True, "raw": {"meta": ...}}.
            if (
                isinstance(raw_response, dict)
                and "meta" in raw_response
                and isinstance(raw_response["meta"], dict)
                and raw_response["meta"].get("error")
            ):
                return {
                    "ok": False,
                    "provider": "ollama",
                    "model": model or "unknown",
                    "error": raw_response["meta"]["error"],
                    "raw": raw_response,
                }

            if isinstance(raw_response, dict) and raw_response.get("error"):
                return {
                    "ok": False,
                    "provider": "ollama",
                    "model": model or "unknown",
                    "error": str(raw_response["error"]),
                    "raw": raw_response,
                }

            if stream:
                return {
                    "ok": True,
                    "provider": "ollama",
                    "model": model or "unknown",
                    "latency": 0.0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "choices": [],
                    "raw": raw_response,
                }

            # Normalize Ollama response (including ID-less tool_calls & thinking)
            msg = raw_response.get("message", {})
            choice: Dict[str, Any] = {
                "message": {
                    "role": msg.get("role", "assistant"),
                    "content": msg.get("content", ""),
                },
                "finish_reason": "stop",
            }
            if msg.get("thinking"):
                choice["message"]["reasoning_content"] = str(msg["thinking"])
            if "tool_calls" in msg and isinstance(msg["tool_calls"], list):
                norm_tcs = self._normalize_inbound_tool_calls(msg["tool_calls"])
                choice["tool_calls"] = norm_tcs
                choice["message"]["tool_calls"] = norm_tcs
                if norm_tcs:
                    choice["finish_reason"] = "tool_calls"

            raw_meta = raw_response.get("meta") if isinstance(raw_response, dict) else None
            meta_block: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
            p_tokens = int(
                (raw_response.get("prompt_eval_count") if isinstance(raw_response, dict) else None)
                or meta_block.get("prompt_eval_count")
                or 0
            )
            c_tokens = int(
                (raw_response.get("eval_count") if isinstance(raw_response, dict) else None)
                or meta_block.get("eval_count")
                or 0
            )

            return {
                "ok": True,
                "provider": "ollama",
                "model": raw_response.get("model", model or "unknown"),
                "latency": 0.0,
                "prompt_tokens": p_tokens,
                "completion_tokens": c_tokens,
                "total_tokens": p_tokens + c_tokens,
                "usage": {
                    "prompt_tokens": p_tokens,
                    "completion_tokens": c_tokens,
                    "total_tokens": p_tokens + c_tokens,
                },
                "choices": [choice],
                "raw": raw_response,
            }
        except Exception as e:
            try:
                from src.core.security.redaction import redact_secrets

                safe_err = redact_secrets(str(e))
            except Exception:
                safe_err = f"{type(e).__name__} (details redacted)"
            return {
                "ok": False,
                "provider": "ollama",
                "model": model or "unknown",
                "error": safe_err,
                "raw": {},
            }

    def _generate_internal(
        self, prompt, model=None, stream=False, format_json=False, **kwargs
    ):
        """Original generate logic for backward compatibility."""
        model_name = self._select_model_name(model)
        if model_name is None:
            raise ValueError("No model available to generate from.")
        url = f"{self.base_url}/generate"

        # FIX: Extract Ollama options correctly
        options, payload_kwargs = self._extract_ollama_options(kwargs)
        self._clamp_num_predict(options)

        payload = {
            "model": model_name,
            "prompt": prompt,
            "stream": stream,
            **payload_kwargs,
        }
        if options:
            payload["options"] = options

        if format_json and "format" not in payload:
            payload["format"] = "json"

        try:
            if stream:
                try:
                    response = requests.post(
                        url,
                        json=payload,
                        stream=True,
                        timeout=DEFAULT_RESILIENCE_POLICY.first_token_timeout,
                    )
                except Exception:
                    response = self._post_stream_compatible(url, payload)
            else:
                # Retryable: a 5xx here means the model is still loading into
                # VRAM, which is transient for a local provider.
                response = self._post_generation_with_retry(
                    url, payload, timeout=DEFAULT_RESILIENCE_POLICY.request_timeout
                )
            if isinstance(response, dict) and response.get("meta"):
                return response
            if hasattr(response, "raise_for_status"):
                response.raise_for_status()  # type: ignore[union-attr]
            elif not isinstance(response, dict):
                return {"error": "unexpected response type"}
            if stream:

                def _stream_gen(resp):
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        chunk = ""
                        try:
                            chunk = (
                                line.decode("utf-8", errors="replace")
                                if isinstance(line, (bytes, bytearray))
                                else str(line)
                            )
                            yield json.loads(chunk)
                        except Exception:
                            try:
                                yield {"raw": chunk}
                            except Exception:
                                yield {"raw_bytes": line}

                return _stream_gen(response)
            else:
                data = response.json()  # type: ignore[union-attr]
                if format_json:
                    parsed = self._parse_json_response_field(data.get("response"))
                    if parsed is None or parsed == "" or parsed == data.get("response"):
                        meta = (
                            data.get("meta", {})
                            if isinstance(data.get("meta", {}), dict)
                            else {}
                        )
                        fallback_text = None
                        if isinstance(meta, dict):
                            fallback_text = meta.get("thinking") or meta.get("thoughts")
                        if not fallback_text:
                            fallback_text = data.get("thinking") or data.get("thoughts")
                        if fallback_text:
                            parsed_fb = self._parse_json_response_field(fallback_text)
                            if isinstance(parsed_fb, (dict, list)):
                                parsed = parsed_fb
                    return {
                        "model": data.get("model"),
                        "created_at": data.get("created_at"),
                        "response_raw": data.get("response"),
                        "response": parsed,
                        "meta": {
                            k: v
                            for k, v in data.items()
                            if k not in ("model", "created_at", "response")
                        },
                    }
                return data
        except requests.exceptions.ConnectionError:
            msg = "Ollama service not available: connection error"
            _logger.warning(msg)
            return {"meta": {"error": msg}}
        except Exception as e:
            _logger.warning("generate failed: %s", e)
            return {"meta": {"error": "generate_failed", "exception": str(e)}}

    @staticmethod
    def _normalize_inbound_tool_calls(raw_tool_calls: List[Any]) -> List[Dict[str, Any]]:
        """Ensure Ollama tool_calls carry deterministic ``id`` and OpenAI ``function`` shape."""
        return _normalize_inbound_tool_calls_helper(raw_tool_calls)

    @staticmethod
    def _format_outbound_messages(messages: Any) -> Any:
        """Project canonical OpenAI-style history into Ollama ``/api/chat`` shape."""
        return _format_outbound_messages_helper(messages)

    def _chat_internal(
        self,
        messages,
        model=None,
        stream=False,
        format_json=False,
        timeout=None,
        **kwargs,
    ):
        """Chat with the model using messages (list of {role, content})."""
        model_name = self._select_model_name(model)
        if model_name is None:
            raise ValueError("No model available for chat.")
        # TASK-39: Normalize bare root URL at request time (preserves self.base_url verbatim)
        _root = (self.base_url or "http://localhost:11434/api").rstrip("/")
        _api_base = _root if (_root.endswith("/api") or _root.endswith("/v1")) else f"{_root}/api"
        url = f"{_api_base}/chat"

        messages = self._format_outbound_messages(messages)

        # FIX: Extract Ollama options correctly so temperature/seed actually apply
        options, payload_kwargs = self._extract_ollama_options(kwargs)
        self._clamp_num_predict(options)

        payload = {
            "model": model_name,
            "messages": messages,
            "stream": stream,
            **payload_kwargs,
        }
        if options:
            payload["options"] = options

        # TASK-29: Unified reasoning effort & thinking-budget clamp for Ollama
        _req_effort = payload_kwargs.pop("reasoning_effort", None)
        _ver_retries = int(payload_kwargs.pop("verification_retries", 0) or 0)
        _tier = payload_kwargs.pop("policy_tier", None)
        _disable_think = bool(payload_kwargs.pop("disable_thinking", False))
        try:
            if not _disable_think and self.provider and isinstance(self.provider, dict):
                _disable_think = bool(self.provider.get("disable_thinking", False))
        except Exception as exc:
            _logger.debug("ollama_adapter: disable_thinking check failed: %s", exc)
        try:
            from src.core.inference.thinking_utils import (
                apply_reasoning_to_payload,
                resolve_reasoning_effort,
            )

            _eff = resolve_reasoning_effort(
                session_effort=_req_effort,
                model_id=model_name,
                tier=_tier,
                verification_retries=_ver_retries,
                disable_thinking=_disable_think,
            )
            apply_reasoning_to_payload("ollama", payload, _eff, model_id=model_name)
        except Exception as exc:
            if _disable_think and "think" not in payload:
                payload["think"] = False
            _logger.debug("ollama_adapter: reasoning effort resolution skipped: %s", exc)

        if format_json and "format" not in payload:
            payload["format"] = "json"

        try:
            if stream:
                try:
                    # Extended timeout for VRAM loading
                    response = requests.post(
                        url,
                        json=payload,
                        stream=True,
                        timeout=DEFAULT_RESILIENCE_POLICY.first_token_timeout,
                    )
                except Exception:
                    response = self._post_stream_compatible(url, payload)
            else:
                # Retryable: matches _generate so both entry points behave alike.
                response = self._post_generation_with_retry(
                    url, payload, timeout=DEFAULT_RESILIENCE_POLICY.request_timeout
                )
            if isinstance(response, dict) and response.get("meta"):
                return response
            if hasattr(response, "raise_for_status"):
                response.raise_for_status()  # type: ignore[union-attr]
            elif not isinstance(response, dict):
                return {"error": "unexpected response type"}
            if stream:

                def _stream_gen(resp):
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        chunk = ""
                        try:
                            chunk = (
                                line.decode("utf-8", errors="replace")
                                if isinstance(line, (bytes, bytearray))
                                else str(line)
                            )
                            yield json.loads(chunk)
                        except Exception:
                            try:
                                yield {"raw": chunk}
                            except Exception:
                                yield {"raw_bytes": line}

                return _stream_gen(response)
            else:
                data = response.json()  # type: ignore[union-attr]
                message = data.get("message") or {}
                content = message.get("content") if isinstance(message, dict) else None
                parsed = (
                    self._parse_json_response_field(content) if format_json else content
                )

                if format_json and (
                    parsed is None or parsed == "" or parsed == content
                ):
                    meta = (
                        data.get("meta", {})
                        if isinstance(data.get("meta", {}), dict)
                        else {}
                    )
                    fallback_text = None
                    if isinstance(meta, dict):
                        fallback_text = meta.get("thinking") or meta.get("thoughts")
                    if not fallback_text:
                        fallback_text = data.get("thinking") or data.get("thoughts")
                    if fallback_text:
                        parsed_fb = self._parse_json_response_field(fallback_text)
                        if isinstance(parsed_fb, (dict, list)):
                            parsed = parsed_fb

                if format_json and isinstance(content, str):
                    try:
                        maybe = json.loads(content)
                        if isinstance(maybe, (dict, list)):
                            parsed = maybe
                    except Exception as exc:
                        _logger.debug("ollama_adapter: JSON parse of content failed: %s", exc)
                result = {
                    "model": data.get("model"),
                    "created_at": data.get("created_at"),
                    "message": message,
                    "response": parsed,
                    "meta": {
                        k: v
                        for k, v in data.items()
                        if k not in ("model", "created_at", "message")
                    },
                }
                if not isinstance(result, dict):
                    result = {"meta": {"error": "invalid_response_shape"}}
                if "response" not in result and "meta" not in result:
                    result["meta"] = {"note": "no_response"}
                return result
        except requests.exceptions.ConnectionError:
            msg = "Ollama service not available: connection error"
            _logger.warning(msg)
            return {"meta": {"error": msg}}
        except Exception as e:
            _logger.warning("chat failed: %s", e)
            return {"meta": {"error": "chat_failed", "exception": str(e)}}

    def extract_tool_calls(self, chat_response):
        return _extract_tool_calls_helper(chat_response)

    def _do_request(self, method: str, url: str, **kwargs):
        timeout = kwargs.pop("timeout", self.DEFAULT_TIMEOUT)
        m = method.lower()
        if m == "post":
            return requests.post(url, timeout=timeout, **kwargs)
        if m == "get":
            return requests.get(url, timeout=timeout, **kwargs)
        return requests.request(method, url, timeout=timeout, **kwargs)

    def _call_requests(self, method: str, url: str, **kwargs):
        return lm_call_requests(method, url, **kwargs)

    def _post_stream_compatible(self, url: str, payload: dict):
        return lm_post_stream_compatible(url, payload)
