"""A large server keeps old tool results until the history is compacted (FA26-36).

Rerun 2026-12-27 on 89eb455: with 128,000 tokens allowed, old results were still
cleared at about 46,000, five times in pytest-4497 and seven times in pytest-440.
Clearing writes no notes; compaction does (FA26-34).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.core.context.prompt_ledger import shorten_old_outputs
from src.core.context.token_truncation import estimate_text_tokens
from src.core.inference import provider_context
from src.core.inference.server_context import prompt_budget
from src.core.orchestration.graph.runtime_policy import get_runtime_policy_for_tier


@pytest.fixture(autouse=True)
def working_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provider_context, "_load_active_context_length", lambda *_a, **_k: 128_000)


def _orch(served: Any) -> Any:
    return SimpleNamespace(adapter=SimpleNamespace(context_window=served))


def _cleared(orch: Any, tier: str, tokens: int) -> bool:
    """Whether tool results of *tokens* tokens in total are shortened."""
    text = "word " * 1_000
    history: List[Dict[str, Any]] = [
        {"role": "tool", "tool_call_id": f"c{i}", "content": text}
        for i in range(tokens // estimate_text_tokens(text))
    ]
    budget, most = prompt_budget(orch, tier)
    calls: List[int] = []

    def shorten(messages: List[Dict[str, Any]], keep: int) -> List[Dict[str, Any]]:
        calls.append(keep)
        return messages

    shorten_old_outputs(orch, history, token_budget=budget, shorten=shorten, most=most)
    return bool(calls)


def test_the_35b_keeps_results_until_compaction_starts() -> None:
    policy = get_runtime_policy_for_tier("standard")
    starts_at = int(128_000 * policy.compaction_trigger_ratio)
    assert not _cleared(_orch(300_000), "standard", starts_at)
    assert _cleared(_orch(300_000), "standard", 125_000), "still a limit when no server count arrives"


@pytest.mark.parametrize(("served", "tier"), [
    (128_000, "standard"),  # no room to spare
    (0, "standard"),        # size unknown
    (None, "standard"),
    (300_000, "compact"),   # 9B and 12B: unchanged until tested (SM-8)
    (300_000, "nano"),
    (200_000, "frontier"),
])
def test_everything_else_is_unchanged(served: Any, tier: str) -> None:
    assert prompt_budget(_orch(served), tier) == (provider_context.get_context_budget(model_tier=tier), 40_000)


def test_the_budget_stays_inside_the_server() -> None:
    budget, _most = prompt_budget(_orch(300_000), "standard")
    assert 128_000 < budget <= 300_000 * 0.8
