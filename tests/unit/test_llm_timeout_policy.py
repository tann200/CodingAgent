"""TG-18 regression tests: LLM-call timeout policy for slow local models.

Named acceptance tests for the TASKLIST TG-18 row (phase 1):
- the resolved per-attempt window rides in the model-call kwargs, so the
  HTTP read window matches the budget instead of the 120s adapter default
  firing under a 600s local budget (2027-01-01: the hosted base itself
  moved 120 s -> the owner's 500 s — the explicit window overrides the
  adapter's DEFAULT_TIMEOUT, so the adapter-side fix alone left the agent
  path at 120 s; NIGHT-5 N3)
- the local class covers the bundled local engines/presets (mlx, strata,
  basalt, litellm, ollama), not just the historical llama_server/mlx_lm
- the turn-level deadline covers the adapter's bounded retry chain
- read/connect timeouts retry at the HTTP layer instead of falling through
  to the error-dict -> empty-response -> nudge-burn path
- non-network exceptions still propagate fail-closed (no retry)
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter


def _make_adapter(**kwargs) -> OpenAICompatibleAdapter:
    defaults = {
        "base_url": "http://localhost:1234/v1",
        "api_key": "test-key",
        "default_model": "llama-3",
        "models": ["llama-3"],
        "name": "test_adapter",
    }
    defaults.update(kwargs)
    return OpenAICompatibleAdapter(**defaults)


def _ok_model_response() -> dict:
    return {
        "choices": [
            {"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
        ]
    }


def _run_turn(monkeypatch, provider_name: str, captured: dict, settings=None) -> None:
    """Drive one turn through the real helper with a kwargs-capturing fake."""
    import src.core.orchestration.graph.nodes.frontier_turn_helpers as fth

    # Hermetic against the developer's real project settings.
    monkeypatch.setattr(
        "src.core.orchestration.project_settings.get_active_settings",
        lambda: settings,
    )
    monkeypatch.setattr(fth, "record_turn_token_usage", lambda *a, **k: None)

    async def fake_call_model(**kwargs):
        captured.update(kwargs)
        return _ok_model_response()

    asyncio.run(
        fth.call_llm_for_turn_impl(
            messages=[{"role": "user", "content": "hi"}],
            provider_name=provider_name,
            model_name="m",
            orchestrator=SimpleNamespace(cancel_event=None),
            turns_taken=1,
            call_model_fn=fake_call_model,
            tools_schema=[],
        )
    )


def _run_turn_deadline(monkeypatch, provider_name: str, settings=None):
    """Drive one turn capturing the timeout handed to run_timed_model_call."""
    import src.core.orchestration.graph.nodes.frontier_turn_helpers as fth
    import src.core.orchestration.task_receipt as tr

    monkeypatch.setattr(
        "src.core.orchestration.project_settings.get_active_settings",
        lambda: settings,
    )
    monkeypatch.setattr(fth, "record_turn_token_usage", lambda *a, **k: None)
    seen: dict = {}

    async def fake_timed(coro, *, orchestrator, turn, timeout):
        seen["timeout"] = timeout
        return await coro

    async def fake_call_model(**kwargs):
        return _ok_model_response()

    monkeypatch.setattr(tr, "run_timed_model_call", fake_timed)
    asyncio.run(
        fth.call_llm_for_turn_impl(
            messages=[{"role": "user", "content": "hi"}],
            provider_name=provider_name,
            model_name="m",
            orchestrator=SimpleNamespace(cancel_event=None),
            turns_taken=1,
            call_model_fn=fake_call_model,
            tools_schema=[],
        )
    )
    return seen.get("timeout")


# ---------------------------------------------------------------------------
# Per-attempt window plumbing (frontier_turn_helpers -> model-call kwargs)
# ---------------------------------------------------------------------------


class TestPerAttemptWindowPlumbing:
    def test_local_llama_server_default_window(self, monkeypatch) -> None:
        monkeypatch.delenv("CODINGAGENT_LOCAL_TIMEOUT", raising=False)
        captured: dict = {}
        _run_turn(monkeypatch, "llama_server", captured)
        assert captured.get("timeout") == 600

    def test_hosted_provider_default_window(self, monkeypatch) -> None:
        monkeypatch.delenv("CODINGAGENT_LOCAL_TIMEOUT", raising=False)
        captured: dict = {}
        _run_turn(monkeypatch, "openai", captured)
        # The hosted base was 120 s until 2027-01-01 (owner's value, 500 s):
        # the explicit window overrides the adapter's DEFAULT_TIMEOUT, so the
        # adapter-side 500 s pin alone left the agent path at 120 s — the GLM
        # bench's pr14987 CA cells proved it (3×120 s retries, NIGHT-5 N3).
        assert captured.get("timeout") == 500

    def test_unset_provider_counts_as_local(self, monkeypatch) -> None:
        monkeypatch.setenv("CODINGAGENT_LOCAL_TIMEOUT", "90")
        captured: dict = {}
        _run_turn(monkeypatch, "", captured)
        assert captured.get("timeout") == 90

    @pytest.mark.parametrize(
        "provider", ["mlx", "mlx_lm", "strata", "basalt", "litellm", "ollama"]
    )
    def test_bundled_local_presets_classified_local(
        self, monkeypatch, provider
    ) -> None:
        # TG-18: the pre-fix tuple missed every consolidated local provider.
        monkeypatch.setenv("CODINGAGENT_LOCAL_TIMEOUT", "777")
        captured: dict = {}
        _run_turn(monkeypatch, provider, captured)
        assert captured.get("timeout") == 777

    def test_local_env_override(self, monkeypatch) -> None:
        monkeypatch.setenv("CODINGAGENT_LOCAL_TIMEOUT", "90")
        captured: dict = {}
        _run_turn(monkeypatch, "llama_server", captured)
        assert captured.get("timeout") == 90

    def test_project_settings_override_wins(self, monkeypatch) -> None:
        monkeypatch.setenv("CODINGAGENT_LOCAL_TIMEOUT", "900")
        captured: dict = {}
        _run_turn(
            monkeypatch,
            "llama_server",
            captured,
            settings=SimpleNamespace(max_llm_wait_seconds=45),
        )
        assert captured.get("timeout") == 45

    def test_unlimited_setting_sends_none(self, monkeypatch) -> None:
        captured: dict = {}
        _run_turn(
            monkeypatch,
            "llama_server",
            captured,
            settings=SimpleNamespace(max_llm_wait_seconds=0),
        )
        assert captured.get("timeout") is None


# ---------------------------------------------------------------------------
# Turn-level deadline covers the bounded retry chain
# ---------------------------------------------------------------------------


class TestTurnDeadlineCoversRetryChain:
    def test_local_deadline_widened(self, monkeypatch) -> None:
        monkeypatch.delenv("CODINGAGENT_LOCAL_TIMEOUT", raising=False)
        # 3 adapter attempts x 600s window + 30s backoff headroom.
        assert _run_turn_deadline(monkeypatch, "llama_server") == 600 * 3 + 30

    def test_hosted_deadline_widened(self, monkeypatch) -> None:
        monkeypatch.delenv("CODINGAGENT_LOCAL_TIMEOUT", raising=False)
        # 3 adapter attempts x the owner's 500 s window + 30 s headroom
        # (the hosted base moved 120 -> 500 on 2027-01-01; see above).
        assert _run_turn_deadline(monkeypatch, "openai") == 500 * 3 + 30

    def test_env_override_scales_deadline(self, monkeypatch) -> None:
        monkeypatch.setenv("CODINGAGENT_LOCAL_TIMEOUT", "90")
        assert _run_turn_deadline(monkeypatch, "llama_server") == 90 * 3 + 30

    def test_unlimited_deadline_stays_none(self, monkeypatch) -> None:
        assert (
            _run_turn_deadline(
                monkeypatch,
                "llama_server",
                settings=SimpleNamespace(max_llm_wait_seconds=0),
            )
            is None
        )


# ---------------------------------------------------------------------------
# Adapter HTTP-layer timeout retry (openai_compat _execute_with_retry)
# ---------------------------------------------------------------------------


def _ok_http_response() -> MagicMock:
    r = MagicMock()
    r.status_code = 200
    r.headers = {}
    return r


class TestAdapterTimeoutRetry:
    def test_read_timeout_retried_then_success(self) -> None:
        adapter = _make_adapter()
        ok = _ok_http_response()
        calls: list = []

        def _se(*args, **kwargs):
            calls.append(1)
            if len(calls) < 3:
                raise requests.exceptions.ReadTimeout("read timed out")
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se), patch("time.sleep"):
            r = adapter._execute_with_retry("http://x/v1/chat", {}, stream=False)
        assert r is ok
        assert len(calls) == 3

    def test_all_read_timeouts_raise_last(self) -> None:
        adapter = _make_adapter()
        calls: list = []

        def _se(*args, **kwargs):
            calls.append(1)
            raise requests.exceptions.ReadTimeout("read timed out")

        with patch.object(adapter, "_safe_post", side_effect=_se), patch("time.sleep"):
            with pytest.raises(requests.exceptions.ReadTimeout):
                adapter._execute_with_retry("http://x", {}, stream=False)
        assert len(calls) == 3

    def test_connect_timeout_retried(self) -> None:
        # ConnectTimeout subclasses both ConnectionError and Timeout.
        adapter = _make_adapter()
        ok = _ok_http_response()
        calls: list = []

        def _se(*args, **kwargs):
            calls.append(1)
            if len(calls) < 2:
                raise requests.exceptions.ConnectTimeout("connect timed out")
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se), patch("time.sleep"):
            r = adapter._execute_with_retry("http://x", {}, stream=False)
        assert r is ok
        assert len(calls) == 2

    def test_connection_error_retry_unchanged(self) -> None:
        # Regression pin: the widened except still retries ConnectionError.
        adapter = _make_adapter()
        ok = _ok_http_response()
        calls: list = []

        def _se(*args, **kwargs):
            calls.append(1)
            if len(calls) < 2:
                raise requests.exceptions.ConnectionError("refused")
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se), patch("time.sleep"):
            r = adapter._execute_with_retry("http://x", {}, stream=False)
        assert r is ok
        assert len(calls) == 2

    def test_non_network_exception_not_retried(self) -> None:
        adapter = _make_adapter()
        calls: list = []

        def _se(*args, **kwargs):
            calls.append(1)
            raise ValueError("boom")

        with patch.object(adapter, "_safe_post", side_effect=_se), patch(
            "time.sleep"
        ) as mock_sleep:
            with pytest.raises(ValueError):
                adapter._execute_with_retry("http://x", {}, stream=False)
        assert len(calls) == 1
        mock_sleep.assert_not_called()

    def test_explicit_timeout_used_as_http_window(self) -> None:
        adapter = _make_adapter()
        ok = _ok_http_response()
        seen: list = []

        def _se(*args, **kwargs):
            seen.append(kwargs.get("timeout"))
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se):
            adapter._execute_with_retry("http://x", {}, stream=False, timeout=600)
        assert seen == [600]

    def test_default_timeout_when_unset(self) -> None:
        adapter = _make_adapter()
        ok = _ok_http_response()
        seen: list = []

        def _se(*args, **kwargs):
            seen.append(kwargs.get("timeout"))
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se):
            adapter._execute_with_retry("http://x", {}, stream=False)
        assert seen == [OpenAICompatibleAdapter.DEFAULT_TIMEOUT]

    def test_streaming_path_receives_same_window(self) -> None:
        # For streaming responses requests applies the window per read, so
        # the explicit timeout is the inter-chunk idle bound.
        adapter = _make_adapter()
        ok = _ok_http_response()
        seen: list = []

        def _se(*args, **kwargs):
            seen.append(kwargs.get("timeout"))
            return ok

        with patch.object(adapter, "_safe_post", side_effect=_se):
            adapter._execute_with_retry("http://x", {}, stream=True, timeout=1830)
        assert seen == [1830]
