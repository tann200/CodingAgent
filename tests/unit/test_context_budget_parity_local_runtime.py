"""Focused regression tests for effective local context-window parity."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.core.context import context_builder as context_builder_module
from src.core.context.context_builder import ContextBuilder
from src.core.inference import local_runtime_autotune
from src.core.inference import provider_context
from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy
from src.core.orchestration.token_budget import TokenBudgetMonitor


@pytest.fixture(autouse=True)
def _clear_live_context():
    provider_context.set_active_context_length(0)
    yield
    provider_context.set_active_context_length(0)


def test_resolve_effective_context_window_precedence():
    adapter = SimpleNamespace(
        get_loaded_context_length=lambda model: 8192 if model == "local-model" else 0
    )

    assert provider_context.resolve_effective_context_window(
        explicit=4096, adapter=adapter, fallback=2048
    ) == (4096, "explicit")
    assert provider_context.resolve_effective_context_window(
        adapter=adapter, model="local-model", fallback=2048
    ) == (8192, "adapter")

    provider_context.set_active_context_length(16384, provider_id="llama_server")
    assert provider_context.resolve_effective_context_window(
        provider_id="llama_server", fallback=2048
    ) == (16384, "live")
    assert provider_context.resolve_effective_context_window(
        provider_id="mlx", fallback=2048
    ) == (2048, "fallback")
    assert provider_context.get_live_context_window("mlx") == 0


def test_autotune_captures_llama_server_live_context(monkeypatch):
    class _Response:
        status_code = 200
        content = b"{}"

        @staticmethod
        def json():
            return {"default_generation_settings": {"n_ctx": 24576}}

    def _fake_get(url, timeout):
        if url.endswith("/props"):
            return _Response()
        return SimpleNamespace(
            status_code=200,
            content=b"{}",
            json=lambda: {"data": [{"id": "gemma-4-e4b-it"}]},
        )

    monkeypatch.setattr(local_runtime_autotune.requests, "get", _fake_get)
    ok, models, live_n_ctx, _latency = local_runtime_autotune._default_probe_endpoint(
        "llama_server", "http://127.0.0.1:8080/v1"
    )
    assert ok is True
    assert models == ["gemma-4-e4b-it"]
    assert live_n_ctx == 24576


def test_runtime_policy_and_token_budget_use_live_window():
    provider_context.set_active_context_length(8192, provider_id="llama_server")

    policy = resolve_runtime_policy(provider="llama_server", model="qwen3.5:9b")
    assert policy.context_window == 8192

    monitor = TokenBudgetMonitor()
    monitor.check_budget(
        {"history": [{"role": "user", "content": "hello"}], "provider": "llama_server"}
    )
    # FU23-H3: state without a session_id keys the budget under the
    # resolver's per-process fallback, not the shared "default" bucket.
    from src.core.memory.session_ids import resolve_session_id

    fallback = resolve_session_id(None, context="token-budget")
    assert monitor.get_budget(fallback).max_tokens == 8192

    stale = resolve_runtime_policy(provider="mlx", model="gemma-4-e4b-it")
    assert stale.context_window != 8192


def test_token_budget_ignores_live_window_for_unknown_provider():
    provider_context.set_active_context_length(8192, provider_id="llama_server")
    monitor = TokenBudgetMonitor()
    monitor.update("cached-session", used_tokens=10, max_tokens=4096)

    monitor.check_budget({"history": [], "session_id": "cached-session"})

    assert monitor.get_budget("cached-session").max_tokens == 4096


def test_openai_compatible_payload_clamps_response_tokens():
    adapter = OpenAICompatibleAdapter(
        base_url="http://127.0.0.1:1234/v1", default_model="local-model"
    )
    adapter.context_window = 8192

    payload, _endpoint = adapter._build_payload(
        [{"role": "user", "content": "hello"}],
        "local-model",
        {"max_tokens": 20000},
    )
    assert payload["max_tokens"] == 2048

    uncapped, _endpoint = adapter._build_payload(
        [{"role": "user", "content": "hello"}], "local-model", {}
    )
    assert "max_tokens" not in uncapped


def test_context_builder_renders_retrieved_snippets_without_legacy_controller(tmp_path, monkeypatch):
    builder = ContextBuilder(working_dir=tmp_path, token_estimator=lambda text: len(text) // 4)
    captured: dict[str, object] = {}

    def _fake_repo_block(**kwargs):
        captured.update(kwargs)
        return kwargs.get("retrieved_snippets"), ""

    monkeypatch.setattr(builder, "_prepare_repository_context_block", _fake_repo_block)
    builder.build_prompt(
        role_name="operational",
        active_skills=[],
        task_description="Check budget",
        tools=[],
        conversation=[],
        max_tokens=10000,
        retrieved_snippets=[{"file_path": "a.py", "snippet": "pass"}],
        include_prior_context=False,
    )
    assert captured["retrieved_snippets"] == [{"file_path": "a.py", "snippet": "pass"}]


def test_invalidate_path_clears_static_prompt_cache(tmp_path):
    with context_builder_module._CACHE_LOCK:
        context_builder_module._STATIC_PROMPT_CACHE[("stale",)] = "old"
    try:
        ContextBuilder.invalidate_path(str(tmp_path / "AGENTS.md"))
        assert not context_builder_module._STATIC_PROMPT_CACHE
    finally:
        ContextBuilder.clear_cache()


def test_tool_output_pruning_is_gated_by_budget_pressure(tmp_path):
    builder = ContextBuilder(working_dir=tmp_path, token_estimator=lambda text: len(text) // 4)
    prune = MagicMock(side_effect=lambda messages, **kwargs: messages)
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(builder, "_prune_stale_tool_outputs", prune)
    try:
        builder._append_conversation_and_task_messages(
            built_messages=[],
            conversation=[{"role": "user", "content": "short"}],
            task_description="task",
            conversation_quota=10000,
        )
        assert prune.call_count == 0

        builder._append_conversation_and_task_messages(
            built_messages=[],
            conversation=[{"role": "user", "content": "short"}],
            task_description="task",
            conversation_quota=1,
        )
        assert prune.call_count == 1
    finally:
        monkeypatch.undo()
