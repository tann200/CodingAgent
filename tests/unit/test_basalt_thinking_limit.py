"""Basalt gets a thinking limit (FA26-29).

Rerun 2026-12-27, pytest-440: six answers of 11,000 to 12,000 tokens took half of the
run.  ``thinkingBudgetTokens`` was configured and ``--reasoning`` existed, but neither
reached the server: the generic adapter knew no field for them.

The limit comes from config only (owner decision 2026-12-27): the provider entry's
``thinkingBudgetTokens`` or ``--reasoning``.  With neither, no field is sent and the
server's own budget governs — no default lives in code.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import pytest

from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter
from src.core.inference.thinking_utils import set_active_reasoning_effort

_FIELDS = ("reasoning_budget_tokens", "reasoning_effort", "reasoning_budget",
           "enable_thinking", "chat_template_kwargs")


@pytest.fixture(autouse=True)
def _no_override() -> Any:
    set_active_reasoning_effort(None)
    yield
    set_active_reasoning_effort(None)


def _sent(name: str = "basalt", limit: Optional[int] = 4096, tier: str = "standard",
          model: str = "qwen4-35b-a3b", **kwargs: Any) -> Dict[str, Any]:
    adapter = OpenAICompatibleAdapter(base_url="http://127.0.0.1:8080/v1", name=name)
    adapter.provider = {"name": name, "type": "openai_compat"}
    if limit is not None:
        adapter.provider["thinking_budget_tokens"] = limit
    messages = [{"role": "user", "content": "x"}]
    payload, _ = adapter._build_payload(messages, model, {"policy_tier": tier, **kwargs})
    assert payload["messages"] == messages
    return {key: payload[key] for key in _FIELDS if key in payload}


def test_the_configured_limit_is_sent() -> None:
    assert _sent() == {"reasoning_budget_tokens": 4096}


def test_a_configuration_without_the_key_defers_to_the_server() -> None:
    # A provider file saved by an older version does not have the key.  The budget
    # then comes from the server's own config, never from a default in code.
    assert _sent(limit=None) == {}


def test_zero_means_no_limit() -> None:
    assert _sent(limit=0) == {}


@pytest.mark.parametrize("level,tokens", [("low", 1024), ("medium", 2560), ("high", 6144)])
def test_reasoning_option_sets_the_limit_and_keeps_the_prompt(level: str, tokens: int) -> None:
    # Never ``reasoning_effort``: Qwen4's template writes it before the system
    # message, so a change would make the server read the whole prompt again.
    set_active_reasoning_effort(level)
    assert _sent() == {"reasoning_budget_tokens": tokens}


def test_reasoning_off_turns_thinking_off() -> None:
    set_active_reasoning_effort("off")
    assert _sent() == {"reasoning_effort": "none"}


def test_retries_may_think_longer() -> None:
    set_active_reasoning_effort("low")
    assert _sent(verification_retries=1) == {"reasoning_budget_tokens": 2560}


@pytest.mark.parametrize("tier,model", [("compact", "qwen3.5-9b"), ("compact", "gemma-4-12b")])
def test_small_models_are_unchanged(tier: str, model: str) -> None:
    # Their thinking is a separate experiment (SM-8).
    assert _sent(tier=tier, model=model) == {}
    assert _sent(tier=tier, model=model, disable_thinking=True) == {}


def test_other_servers_do_not_get_the_field() -> None:
    assert _sent(name="litellm") == {}


def test_the_bundled_configuration_carries_no_budget() -> None:
    # Owner decision 2026-12-27: the bundled entry ships no thinking budget;
    # Basalt's own server config governs requests that name none.
    from src.core.inference.provider_config import load_provider_file

    entry = next(p for p in load_provider_file() if p.get("name") == "basalt")
    assert "thinking_budget_tokens" not in entry
