import asyncio
from types import SimpleNamespace

from src.core.inference.call_postprocess import (
    attempt_model_fallback,
    is_error_result,
    is_permanent_config_error,
    is_permanent_error_exception,
    publish_llm_response_hook,
    record_token_usage,
    update_circuit_breaker_for_result,
)


class _Breaker:
    def __init__(self):
        self.successes = 0
        self.failures = 0

    def record_success(self):
        self.successes += 1

    def record_failure(self):
        self.failures += 1


class _Monitor:
    def __init__(self):
        self.calls = []

    def record_usage(self, session_id, prompt_tokens, completion_tokens, total_tokens):
        self.calls.append((session_id, prompt_tokens, completion_tokens, total_tokens))


class _HookRegistry:
    def __init__(self):
        self.calls = []

    def call(self, hook_name, payload):
        self.calls.append((hook_name, payload))


def test_is_error_result_detects_top_level_and_meta_errors():
    assert is_error_result({"ok": False}) is True
    assert is_error_result({"error": "boom"}) is True
    assert is_error_result({"meta": {"error": "bad"}}) is True
    assert is_error_result({"ok": True}) is False


def test_attempt_model_fallback_returns_successful_alternative():
    async def _run():
        calls = []

        async def _get_available_models(_base_url, _api_key, _provider):
            return ["primary", "backup"]

        async def _call_model_internal(messages, provider, model, stream, format_json, tools, **kwargs):
            calls.append(model)
            if model == "backup":
                return {"ok": True, "text": "fallback ok"}
            return {"ok": False, "error": "broken"}

        success_calls = []
        result, cb_handled = await attempt_model_fallback(
            enabled=True,
            current_result={"ok": False, "error": "broken"},
            current_model="primary",
            provider="openai",
            messages=[{"role": "user", "content": "hi"}],
            stream=False,
            format_json=False,
            tools=None,
            kwargs={},
            max_fallbacks=2,
            get_available_models=_get_available_models,
            call_model_internal=_call_model_internal,
            on_success=lambda: success_calls.append(True),
        )

        assert result == {"ok": True, "text": "fallback ok"}
        assert cb_handled is True  # G-01: fallback handled the CB update
        assert calls == ["backup"]
        assert success_calls == [True]

    asyncio.run(_run())


def test_update_circuit_breaker_for_result_records_failure_and_success():
    breaker = _Breaker()

    update_circuit_breaker_for_result(
        provider_key="openai",
        result={"ok": False, "error": "bad"},
        get_circuit_breaker=lambda _provider: breaker,
    )
    update_circuit_breaker_for_result(
        provider_key="openai",
        result={"ok": True},
        get_circuit_breaker=lambda _provider: breaker,
    )

    assert breaker.failures == 1
    assert breaker.successes == 1


def test_record_token_usage_records_top_level_usage():
    monitor = _Monitor()

    record_token_usage(
        session_id="session-1",
        result={"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
        get_token_budget_monitor=lambda: monitor,
    )

    assert monitor.calls == [("session-1", 3, 4, 7)]


def test_publish_llm_response_hook_sends_expected_payload():
    registry = _HookRegistry()

    publish_llm_response_hook(
        enabled=True,
        hook_registry=registry,
        hook_name="llm.response",
        result={"ok": True, "text": "hello"},
        model="gpt-4o",
        provider="openai",
    )

    assert registry.calls == [
        (
            "llm.response",
            {
                "content": "hello",
                "model": "gpt-4o",
                "provider": "openai",
                "ok": True,
            },
        )
    ]


# ---------------------------------------------------------------------------
# FU23-M5: provider error taxonomy at the breaker/fallback boundary
# ---------------------------------------------------------------------------


def test_is_permanent_config_error_status_code_shapes():
    """Permanent status codes classify across every shape adapters produce."""
    # Top-level status_code.
    assert is_permanent_config_error({"ok": False, "status_code": 401}) is True
    # meta.status_code.
    assert (
        is_permanent_config_error(
            {"meta": {"error": "http_error", "status_code": 400}}
        )
        is True
    )
    # raw.meta.status_code -- openai_compat's http_error normalization path.
    assert (
        is_permanent_config_error(
            {
                "ok": False,
                "error": "unauthorized",
                "raw": {
                    "meta": {"error": "http_error", "status_code": 403}
                },
            }
        )
        is True
    )
    # Transient codes stay transient.
    assert (
        is_permanent_config_error(
            {"meta": {"error": "http_error", "status_code": 429}}
        )
        is False
    )
    assert (
        is_permanent_config_error(
            {"meta": {"error": "http_error", "status_code": 503}}
        )
        is False
    )
    # 404 is deliberately transient (ambiguous: wrong endpoint vs. missing
    # model -- same-provider model fallback may fix it).
    assert (
        is_permanent_config_error(
            {"meta": {"error": "http_error", "status_code": 404}}
        )
        is False
    )
    # No status anywhere -> falls through to the error-key vocabulary.
    assert is_permanent_config_error({"ok": False, "error": "boom"}) is False


def test_is_permanent_config_error_vocabulary():
    """Config-shaped error keys classify without any status code."""
    assert is_permanent_config_error({"error": "no_model_configured"}) is True
    assert is_permanent_config_error({"error": "request_exception"}) is False
    # http_error carries its verdict in the status code, not the key.
    assert is_permanent_config_error({"error": "http_error"}) is False


def test_is_permanent_error_exception():
    """Raised exceptions classify by status code; statusless stays transient."""

    class _HTTPError(Exception):
        def __init__(self, code):
            self.status_code = code

    class _RespHTTPError(Exception):
        def __init__(self, code):
            self.response = SimpleNamespace(status_code=code)

    assert is_permanent_error_exception(_HTTPError(401)) is True
    assert is_permanent_error_exception(_RespHTTPError(403)) is True
    assert is_permanent_error_exception(_HTTPError(429)) is False
    # No status (connection/timeout/unknown) stays transient -- the
    # conservative default that keeps counting toward the breaker.
    assert is_permanent_error_exception(ConnectionError("refused")) is False
    assert is_permanent_error_exception(RuntimeError("boom")) is False


def test_update_circuit_breaker_permanent_error_leaves_breaker_untouched():
    """FU23-M5: a permanent config error must not open the breaker; a
    transient one still counts (the existing generic-error pin above)."""
    breaker = _Breaker()

    update_circuit_breaker_for_result(
        provider_key="openai",
        result={"ok": False, "meta": {"error": "http_error", "status_code": 401}},
        get_circuit_breaker=lambda _provider: breaker,
    )
    assert breaker.failures == 0
    assert breaker.successes == 0

    update_circuit_breaker_for_result(
        provider_key="openai",
        result={"ok": False, "meta": {"error": "http_error", "status_code": 503}},
        get_circuit_breaker=lambda _provider: breaker,
    )
    assert breaker.failures == 1


def test_attempt_model_fallback_aborts_on_permanent_error():
    """FU23-M5: same-provider model fallback cannot fix a permanent error
    (same credentials, same payload shape) -- do not burn attempts."""

    async def _run():
        calls = []

        async def _get_available_models(_base_url, _api_key, _provider):
            calls.append("models")
            return ["backup"]

        async def _call_model_internal(
            messages, provider, model, stream, format_json, tools, **kwargs
        ):
            calls.append(model)
            return {"ok": True, "text": "fallback ok"}

        permanent = {
            "ok": False,
            "meta": {"error": "http_error", "status_code": 401},
        }
        result, cb_handled = await attempt_model_fallback(
            enabled=True,
            current_result=permanent,
            current_model="primary",
            provider="openai",
            messages=[{"role": "user", "content": "hi"}],
            stream=False,
            format_json=False,
            tools=None,
            kwargs={},
            max_fallbacks=2,
            get_available_models=_get_available_models,
            call_model_internal=_call_model_internal,
        )

        assert result is permanent  # unchanged
        assert cb_handled is False
        assert calls == []  # no model listing, no fallback attempts

    asyncio.run(_run())
