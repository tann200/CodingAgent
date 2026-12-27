"""The context set on the local server is the limit; no size per model (owner, 2026-12-27)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.core.context.context_builder import ContextBuilder
from src.core.context.prompt_ledger import shorten_old_outputs
from src.core.context.token_truncation import estimate_text_tokens
from src.core.inference import kv_cache_governor, provider_context, server_context
from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.inference.server_context import clearing_share, prompt_budget
from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

MODELS = ["qwen4-35b-a3b", "gemma-4-12b", "qwen3.5-9b", "gemma-4-e4b"]
SIZES = [32_768, 40_960, 65_536, 100_000, 128_000, 300_000]


@pytest.fixture(autouse=True)
def _clean() -> Any:
    provider_context.set_active_context_length(0)
    yield
    provider_context.set_active_context_length(0)


def _run(monkeypatch: pytest.MonkeyPatch, model: str, size: int) -> Any:
    """An orchestrator that has just asked a server with *size* tokens."""
    rows = [{"id": model, "context_length": size, "meta": {"n_ctx": size}}]
    monkeypatch.setattr(server_context, "_fetch_models", lambda url, headers: rows)
    adapter = OpenAICompatibleAdapter(base_url="http://127.0.0.1:8080/v1", name="basalt")
    adapter.provider = {"name": "basalt", "type": "openai_compat"}
    provider_context.set_active_context_length(adapter.get_loaded_context_length(model), provider_id="basalt")
    return SimpleNamespace(adapter=adapter, _adapter=adapter, workflow_config=None)


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("size", SIZES)
def test_the_whole_server_size_is_used_and_notes_come_before_clearing(
    monkeypatch: pytest.MonkeyPatch, model: str, size: int
) -> None:
    orch = _run(monkeypatch, model, size)
    policy = resolve_runtime_policy(orch, model=model, provider="basalt")
    assert policy.context_window == size

    budget, _most = prompt_budget(orch, policy.policy_tier)
    compacts_at = size * policy.compaction_trigger_ratio
    clears_at = budget * clearing_share(orch, policy.policy_tier)
    assert compacts_at < clears_at < budget < size
    assert compacts_at >= size * 0.55, "most of the server is used"


@pytest.mark.parametrize("model", MODELS)
def test_old_results_stay_whole_up_to_the_compaction(monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    size = 100_000
    orch = _run(monkeypatch, model, size)
    policy = resolve_runtime_policy(orch, model=model, provider="basalt")
    text = "word " * 800
    count = int(size * policy.compaction_trigger_ratio * 0.95) // estimate_text_tokens(text)
    history: List[Dict[str, Any]] = [{"role": "user", "content": "Fix the bug"}]
    for n in range(count):
        call = {"id": f"c{n}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        history.append({"role": "assistant", "content": "", "tool_calls": [call]})
        history.append({"role": "tool", "tool_call_id": f"c{n}", "name": "read_file", "content": f"{n} {text}"})
    budget, most = prompt_budget(orch, policy.policy_tier)
    share = clearing_share(orch, policy.policy_tier)

    def never(messages: Any, keep: int) -> Any:
        raise AssertionError("cleared before the compaction")

    kept = shorten_old_outputs(orch, history, token_budget=budget, most=most, shorten=never, step_at=share)
    built = ContextBuilder(working_dir=".").build_prompt(
        role_name="operational", active_skills=[], task_description="Fix the bug", tools=[], conversation=kept,
        max_tokens=budget, model_tier=policy.policy_tier, provider_capabilities={"supports_native_tools": True},
        clear_at=share,
    )
    results = [m for m in built if m["role"] == "tool"]
    assert len(results) == count
    assert all("word word" in m["content"] for m in results)


def test_a_memory_estimate_does_not_overrule_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kv_cache_governor, "create_governor_for_model", lambda name: object())
    orch = _run(monkeypatch, "gemma-4-12b", 100_000)
    assert kv_cache_governor.get_or_create_governor_for_orchestrator(orch, "gemma-4-12b") is None
    silent = SimpleNamespace(adapter=SimpleNamespace(context_window=0))
    assert kv_cache_governor.get_or_create_governor_for_orchestrator(silent, "gemma-4-12b") is not None


def test_without_a_size_from_the_server_nothing_changes() -> None:
    orch = SimpleNamespace(adapter=SimpleNamespace(context_window=0))
    for tier in ("nano", "compact", "standard", "frontier"):
        assert prompt_budget(orch, tier) == (provider_context.get_context_budget(model_tier=tier), 40_000)
        assert clearing_share(orch, tier) is None
