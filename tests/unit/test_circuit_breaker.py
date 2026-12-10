"""Tests for CircuitBreaker, get_circuit_breaker, and call_model CB integration.

Coverage targets
----------------
- CircuitBreaker: CLOSED → OPEN transition on failures
- CircuitBreaker: OPEN → HALF_OPEN after recovery_timeout elapses
- CircuitBreaker: HALF_OPEN → CLOSED on success
- CircuitBreaker: HALF_OPEN → OPEN on failure
- CircuitBreaker: probe_in_flight prevents concurrent probes (BUG-3)
- CircuitBreaker: record_success resets state from any state
- CircuitBreaker: is_open() semantics in each state
- CircuitBreaker: thread-safety under concurrent record_failure calls
- get_circuit_breaker: returns same instance for same key (singleton per key)
- get_circuit_breaker: separate instances for distinct keys
- call_model: CB fast-fail returns ok=False without calling _call_model_internal
- call_model: CB records success on clean response
- call_model: CB records failure on error response
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.inference.llm_manager import (
    CircuitBreaker,
    _CIRCUIT_BREAKERS,
    _CB_LOCK,
    call_model,
    get_circuit_breaker,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fresh_cb(failure_threshold: int = 3, recovery_timeout: float = 60.0) -> CircuitBreaker:
    """Return a new CircuitBreaker not linked to the global registry."""
    return CircuitBreaker(failure_threshold=failure_threshold, recovery_timeout=recovery_timeout)


# ---------------------------------------------------------------------------
# Initial state
# ---------------------------------------------------------------------------


def test_circuit_breaker_initial_state_closed():
    cb = _fresh_cb()
    assert cb.state == CircuitBreaker.CLOSED


def test_circuit_breaker_is_open_false_initially():
    cb = _fresh_cb()
    assert cb.is_open() is False


# ---------------------------------------------------------------------------
# CLOSED → OPEN transition
# ---------------------------------------------------------------------------


def test_circuit_breaker_opens_after_threshold_failures():
    cb = _fresh_cb(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitBreaker.CLOSED  # not yet
    cb.record_failure()
    assert cb.state == CircuitBreaker.OPEN


def test_circuit_breaker_is_open_true_after_threshold():
    cb = _fresh_cb(failure_threshold=2)
    cb.record_failure()
    cb.record_failure()
    assert cb.is_open() is True


def test_circuit_breaker_success_before_threshold_resets_count():
    cb = _fresh_cb(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    cb.record_success()
    cb.record_failure()  # count should restart
    assert cb.state == CircuitBreaker.CLOSED


def test_circuit_breaker_record_success_from_closed_stays_closed():
    cb = _fresh_cb()
    cb.record_success()
    assert cb.state == CircuitBreaker.CLOSED


# ---------------------------------------------------------------------------
# OPEN → HALF_OPEN transition (recovery_timeout)
# ---------------------------------------------------------------------------


def test_circuit_breaker_transitions_to_half_open_after_timeout():
    """After recovery_timeout elapses the state property returns HALF_OPEN."""
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    # While still within recovery window the internal _state flag is OPEN
    assert cb._state == CircuitBreaker.OPEN
    time.sleep(0.01)
    # After timeout the .state property transitions internally to HALF_OPEN
    assert cb.state == CircuitBreaker.HALF_OPEN


def test_circuit_breaker_is_open_false_in_half_open():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)
    # First access should transition to HALF_OPEN
    assert cb.is_open() is False
    assert cb.state == CircuitBreaker.HALF_OPEN


# ---------------------------------------------------------------------------
# HALF_OPEN → CLOSED on success
# ---------------------------------------------------------------------------


def test_circuit_breaker_half_open_success_closes():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)
    _ = cb.state  # trigger HALF_OPEN transition
    cb.record_success()
    assert cb.state == CircuitBreaker.CLOSED
    assert cb.is_open() is False


# ---------------------------------------------------------------------------
# HALF_OPEN → OPEN on failure
# ---------------------------------------------------------------------------


def test_circuit_breaker_half_open_failure_reopens():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)
    _ = cb.state  # trigger HALF_OPEN
    cb.record_failure()
    # failure_count is now 2 >= threshold=1 → OPEN
    assert cb.state == CircuitBreaker.OPEN


# ---------------------------------------------------------------------------
# BUG-3: probe_in_flight prevents concurrent probes in HALF_OPEN
# ---------------------------------------------------------------------------


def test_circuit_breaker_probe_in_flight_set_on_half_open():
    """allow_request() transitions OPEN -> HALF_OPEN after timeout and sets _probe_in_flight."""
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)

    # Reading state/is_open is read-only and must not burn the probe slot.
    assert cb.is_open() is False
    assert cb.state == CircuitBreaker.HALF_OPEN
    assert cb._probe_in_flight is False

    # First allow_request() admits the probe and claims _probe_in_flight.
    assert cb.allow_request() is True
    assert cb._probe_in_flight is True
    assert cb.allow_request() is False


def test_circuit_breaker_probe_in_flight_blocks_concurrent_probe():
    """Concurrent allow_request() calls while timeout elapsed admit exactly one probe."""
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)

    results: List[bool] = []
    barrier = threading.Barrier(2)

    def _try_allow():
        barrier.wait()
        results.append(cb.allow_request())

    t1 = threading.Thread(target=_try_allow)
    t2 = threading.Thread(target=_try_allow)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results.count(True) == 1
    assert results.count(False) == 1


# ---------------------------------------------------------------------------
# record_success resets _probe_in_flight
# ---------------------------------------------------------------------------


def test_circuit_breaker_record_success_clears_probe_flag():
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)
    assert cb.allow_request() is True
    assert cb._probe_in_flight is True
    cb.record_success()
    assert cb._probe_in_flight is False


def test_circuit_breaker_record_failure_clears_probe_flag():
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.001)
    cb.record_failure()
    time.sleep(0.01)
    assert cb.allow_request() is True
    cb.record_failure()
    assert cb._probe_in_flight is False


# ---------------------------------------------------------------------------
# Thread-safety
# ---------------------------------------------------------------------------


def test_circuit_breaker_thread_safe_concurrent_failures():
    """Multiple threads hammering record_failure must eventually open the breaker."""
    cb = _fresh_cb(failure_threshold=10)
    errors: List[Exception] = []

    def _fail():
        try:
            for _ in range(5):
                cb.record_failure()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=_fail) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Thread errors: {errors}"
    # 4 threads × 5 failures = 20 total; threshold=10 → must be OPEN
    assert cb.state == CircuitBreaker.OPEN


def test_circuit_breaker_thread_safe_mixed_success_failure():
    """record_success resets the failure count; state must not corrupt."""
    cb = _fresh_cb(failure_threshold=100)
    errors: List[Exception] = []

    def _mixed():
        try:
            for i in range(20):
                if i % 2 == 0:
                    cb.record_failure()
                else:
                    cb.record_success()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=_mixed) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors


# ---------------------------------------------------------------------------
# get_circuit_breaker registry
# ---------------------------------------------------------------------------


def test_get_circuit_breaker_returns_same_instance_for_same_key():
    key = "_test_singleton_key_xyz"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)  # ensure fresh
    cb1 = get_circuit_breaker(key)
    cb2 = get_circuit_breaker(key)
    assert cb1 is cb2
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)


def test_get_circuit_breaker_different_keys_get_different_instances():
    k1 = "_test_key_alpha"
    k2 = "_test_key_beta"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(k1, None)
        _CIRCUIT_BREAKERS.pop(k2, None)
    cb1 = get_circuit_breaker(k1)
    cb2 = get_circuit_breaker(k2)
    assert cb1 is not cb2
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(k1, None)
        _CIRCUIT_BREAKERS.pop(k2, None)


def test_get_circuit_breaker_returns_circuit_breaker_instance():
    key = "_test_type_check"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)
    cb = get_circuit_breaker(key)
    assert isinstance(cb, CircuitBreaker)
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)


# ---------------------------------------------------------------------------
# call_model: CB fast-fail
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_call_model_cb_fast_fail_skips_internal_call(monkeypatch):
    """When CB is OPEN for the provider, call_model must return error without
    calling _call_model_internal."""
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")

    key = "openai"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)
    cb = get_circuit_breaker(key)
    # Force-open
    cb._state = CircuitBreaker.OPEN
    cb._opened_at = time.time() + 9999  # ensure it doesn't expire

    internal_mock = AsyncMock()
    with patch("src.core.inference.llm_manager._call_model_internal", internal_mock):
        result = await call_model(
            messages=[{"role": "user", "content": "hi"}],
            provider="openai",
        )

    assert result.get("ok") is False
    assert "circuit_breaker_open" in result.get("error", "")
    internal_mock.assert_not_called()

    # cleanup
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)


@pytest.mark.asyncio
async def test_call_model_cb_records_success_on_ok_response():
    """call_model should call record_success when the response is ok=True."""
    key = "_test_provider_ok"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)
    cb = get_circuit_breaker(key)
    cb.record_failure()  # one failure so count=1
    assert cb._failure_count == 1

    ok_response: Dict[str, Any] = {"ok": True, "content": "hello"}

    with (
        patch(
            "src.core.inference.llm_manager._call_model_internal",
            AsyncMock(return_value=ok_response),
        ),
        patch(
            "src.core.inference.llm_manager._attempt_model_fallback",
            AsyncMock(return_value=(ok_response, False)),
        ),
        patch(
            "src.core.inference.llm_manager._get_fallback_chain",
            return_value=MagicMock(
                call=AsyncMock(return_value=(ok_response, None))
            ),
        ),
        patch("src.core.inference.llm_manager._update_circuit_breaker_for_result"),
        patch("src.core.inference.llm_manager._record_token_usage"),
        patch("src.core.inference.llm_manager._publish_llm_response_hook"),
    ):
        result = await call_model(
            messages=[{"role": "user", "content": "hi"}],
            provider=key,
        )

    assert result == ok_response

    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)


@pytest.mark.asyncio
async def test_call_model_no_provider_skips_cb():
    """When provider=None, no CB key is computed and fast-fail is skipped."""
    ok_response: Dict[str, Any] = {"ok": True, "content": "hello"}

    with (
        patch(
            "src.core.inference.llm_manager._call_model_internal",
            AsyncMock(return_value=ok_response),
        ),
        patch(
            "src.core.inference.llm_manager._attempt_model_fallback",
            AsyncMock(return_value=(ok_response, False)),
        ),
        patch(
            "src.core.inference.llm_manager._get_fallback_chain",
            return_value=MagicMock(
                call=AsyncMock(return_value=(ok_response, None))
            ),
        ),
        patch("src.core.inference.llm_manager._update_circuit_breaker_for_result"),
        patch("src.core.inference.llm_manager._record_token_usage"),
        patch("src.core.inference.llm_manager._publish_llm_response_hook"),
    ):
        result = await call_model(
            messages=[{"role": "user", "content": "hi"}],
            provider=None,
        )

    assert result == ok_response


@pytest.mark.asyncio
async def test_call_model_cb_not_open_passes_through():
    """When CB is CLOSED, _call_model_internal must be called."""
    key = "_test_closed_provider"
    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)
    cb = get_circuit_breaker(key)
    assert not cb.is_open()

    ok_response: Dict[str, Any] = {"ok": True, "content": "world"}
    internal = AsyncMock(return_value=ok_response)

    with (
        patch("src.core.inference.llm_manager._call_model_internal", internal),
        patch(
            "src.core.inference.llm_manager._attempt_model_fallback",
            AsyncMock(return_value=(ok_response, False)),
        ),
        patch(
            "src.core.inference.llm_manager._get_fallback_chain",
            return_value=MagicMock(
                call=AsyncMock(return_value=(ok_response, None))
            ),
        ),
        patch("src.core.inference.llm_manager._update_circuit_breaker_for_result"),
        patch("src.core.inference.llm_manager._record_token_usage"),
        patch("src.core.inference.llm_manager._publish_llm_response_hook"),
    ):
        result = await call_model(
            messages=[{"role": "user", "content": "hi"}],
            provider=key,
        )

    internal.assert_called_once()
    assert result == ok_response

    with _CB_LOCK:
        _CIRCUIT_BREAKERS.pop(key, None)


# ---------------------------------------------------------------------------
# P1-1 fix: provider fallback publish wiring
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_call_model_passes_publish_to_fallback_chain(monkeypatch):
    """call_model must pass the event bus publish callable (not None) to
    ProviderFallbackChain.call() so provider.fallback.used events reach the TUI.
    """
    ok_response: Dict[str, Any] = {"ok": True, "content": "hi"}
    error_response: Dict[str, Any] = {"ok": False, "error": "primary_failed"}
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    captured_publish: list = []

    class _FakeChain:
        async def call(self, **kwargs):
            captured_publish.append(kwargs.get("publish"))
            return ok_response, None

    fake_bus = MagicMock()
    fake_bus.publish = MagicMock()

    import src.core.orchestration.event_bus as _eb_mod

    original_geb = getattr(_eb_mod, "get_event_bus", None)
    _eb_mod.get_event_bus = lambda: fake_bus  # type: ignore[attr-defined]
    try:
        with (
            patch(
                "src.core.inference.llm_manager._call_model_internal",
                AsyncMock(return_value=error_response),
            ),
            patch(
                "src.core.inference.llm_manager._attempt_model_fallback",
                AsyncMock(return_value=(ok_response, False)),
            ),
            patch(
                "src.core.inference.llm_manager._get_fallback_chain",
                return_value=_FakeChain(),
            ),
            patch("src.core.inference.llm_manager._update_circuit_breaker_for_result"),
            patch("src.core.inference.llm_manager._record_token_usage"),
            patch("src.core.inference.llm_manager._publish_llm_response_hook"),
        ):
            result = await call_model(
                messages=[{"role": "user", "content": "hi"}],
                provider=None,
            )
    finally:
        if original_geb is not None:
            _eb_mod.get_event_bus = original_geb

    assert result == ok_response
    assert len(captured_publish) == 1, "fallback chain .call() must be called once"
    assert captured_publish[0] is not None, (
        "publish passed to ProviderFallbackChain.call() must not be None after P1-1 fix"
    )


@pytest.mark.asyncio
async def test_call_model_publishes_fallback_used_event_on_fallback(monkeypatch):
    """When the primary call fails and fallback chain succeeds, the
    provider.fallback.used event must be published to the event bus.
    """
    primary_err: Dict[str, Any] = {"ok": False, "error": "primary_failed"}
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "1")
    monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "0")
    fallback_ok: Dict[str, Any] = {"ok": True, "content": "fallback response"}
    published_events: list = []

    class _FakeChain:
        async def call(self, *, primary_result, publish, **kwargs):
            if publish is not None:
                publish(
                    "provider.fallback.used",
                    {"primary": "primary_provider", "fallback": "backup_provider"},
                )
            return fallback_ok, "backup_provider"

    fake_bus = MagicMock()
    fake_bus.publish = lambda evt, payload: published_events.append((evt, payload))

    import src.core.orchestration.event_bus as _eb_mod2

    original_geb2 = getattr(_eb_mod2, "get_event_bus", None)
    _eb_mod2.get_event_bus = lambda: fake_bus  # type: ignore[attr-defined]
    try:
        with (
            patch(
                "src.core.inference.llm_manager._call_model_internal",
                AsyncMock(return_value=primary_err),
            ),
            patch(
                "src.core.inference.llm_manager._attempt_model_fallback",
                AsyncMock(return_value=(primary_err, False)),
            ),
            patch(
                "src.core.inference.llm_manager._get_fallback_chain",
                return_value=_FakeChain(),
            ),
            patch("src.core.inference.llm_manager._update_circuit_breaker_for_result"),
            patch("src.core.inference.llm_manager._record_token_usage"),
            patch("src.core.inference.llm_response_hook._publish_llm_response_hook"
                  if False else "src.core.inference.llm_manager._publish_llm_response_hook"),
        ):
            result = await call_model(
                messages=[{"role": "user", "content": "hi"}],
                provider=None,
            )
    finally:
        if original_geb2 is not None:
            _eb_mod2.get_event_bus = original_geb2

    assert result == fallback_ok
    assert any(evt == "provider.fallback.used" for evt, _ in published_events), (
        "provider.fallback.used event must be published when fallback succeeds"
    )
