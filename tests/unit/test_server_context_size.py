"""The context size comes from the server (FA26-32; no limit per model since 2026-12-27).

Basalt served qwen4-35b with 300,000 tokens; CodingAgent assumed 65,536 and shortened
the history five times in pytest-4497 (benchmark 2026-12-27).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core.inference import provider_context, server_context
from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy

ROWS: List[Dict[str, Any]] = [
    {"id": "qwen4-35b-a3b", "context_length": 300000, "meta": {"n_ctx": 300000}},  # Basalt
    {"id": "gemma-4-12b", "context_length": 98304},
    {"id": "small-server-35b-qwen4", "max_model_len": 40960},  # vLLM
    {"id": "llama-cpp-qwen4-35b", "meta": {"n_ctx": 32768, "n_ctx_train": 262144}},
    {"id": "silent-qwen4-35b"},
]


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Any:
    provider_context.set_active_context_length(0)
    monkeypatch.setattr(server_context, "_fetch_models", lambda url, headers: ROWS)
    yield
    provider_context.set_active_context_length(0)


def _adapter(url: str = "http://127.0.0.1:8080/v1", limits: Optional[Dict[str, Any]] = None,
             ) -> OpenAICompatibleAdapter:
    adapter = OpenAICompatibleAdapter(base_url=url, name="basalt")
    adapter.provider = {"name": "basalt", "type": "openai_compat"}
    if limits is not None:
        adapter.provider["model_context_limits"] = limits
    return adapter


@pytest.mark.parametrize("model,size", [
    ("qwen4-35b-a3b", 300000),          # all of it: the owner sets it on the server
    ("gemma-4-12b", 98304),             # small models too
    ("small-server-35b-qwen4", 40960),  # never more than the server has
    ("llama-cpp-qwen4-35b", 32768),     # what is loaded, not what was trained
    ("silent-qwen4-35b", 0),            # unknown: the old defaults apply
    ("not-served", 0),
])
def test_the_size_that_is_used(model: str, size: int) -> None:
    assert _adapter().get_loaded_context_length(model) == size


def test_a_limit_can_be_set_for_one_model() -> None:
    limits = {"qwen4-35b-a3b": 200000, "gemma-4-12b": 500000}
    assert _adapter(limits=limits).get_loaded_context_length("qwen4-35b-a3b") == 200000
    assert _adapter(limits=limits).get_loaded_context_length("gemma-4-12b") == 98304


@pytest.mark.parametrize("bad", ["many", -5, None, True])
def test_a_wrong_limit_is_ignored(bad: Any) -> None:
    assert _adapter(limits={"qwen4-35b-a3b": bad}).get_loaded_context_length("qwen4-35b-a3b") == 300000


def test_the_run_policy_uses_it() -> None:
    adapter = _adapter()
    size = adapter.get_loaded_context_length("qwen4-35b-a3b")
    provider_context.set_active_context_length(size, provider_id="basalt")
    orchestrator = SimpleNamespace(adapter=adapter, _adapter=adapter, workflow_config=None)
    policy = resolve_runtime_policy(orchestrator, model="qwen4-35b-a3b", provider="basalt")
    assert (policy.policy_tier, policy.context_window) == ("standard", 300000)
    # The answer may still use what the server really has.
    assert adapter._request_context_window() == 300000


def test_internet_providers_are_not_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(url: str, headers: Dict[str, str]) -> List[Dict[str, Any]]:
        raise AssertionError("asked")

    monkeypatch.setattr(server_context, "_fetch_models", fail)
    assert _adapter("https://openrouter.ai/api/v1").get_loaded_context_length("qwen4-35b-a3b") == 0


def test_a_server_that_is_down_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(url: str, headers: Dict[str, str]) -> List[Dict[str, Any]]:
        raise OSError("connection refused")

    monkeypatch.setattr(server_context, "_fetch_models", down)
    adapter = _adapter()
    assert adapter.get_loaded_context_length("qwen4-35b-a3b") == 0
    assert adapter._request_context_window() == 0
