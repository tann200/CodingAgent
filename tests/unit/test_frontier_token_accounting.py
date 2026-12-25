"""Focused regression tests for frontier-turn token accounting."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_frontier_turn_passes_session_id_and_records_token_totals(tmp_path):
    from src.core.orchestration.graph.nodes.frontier_turn_helpers import (
        call_llm_for_turn_impl,
    )
    from src.core.orchestration.session_cost_tracker import SessionCostTracker

    captured: dict = {}

    async def fake_call_model(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "provider": "llama_server",
            "model": "qwen3.5:9b",
            "prompt_tokens": 120,
            "completion_tokens": 24,
            "total_tokens": 144,
            "choices": [
                {
                    "message": {"role": "assistant", "content": "LIVEOK"},
                    "finish_reason": "stop",
                }
            ],
        }

    tracker = SessionCostTracker(working_dir=tmp_path)
    orch = SimpleNamespace(
        _current_task_id="token-accounting-session",
        cost_tracker=tracker,
    )

    response, content_text, tool_calls = await call_llm_for_turn_impl(
        messages=[{"role": "user", "content": "Reply with exactly: LIVEOK"}],
        provider_name="llama_server",
        model_name="qwen3.5:9b",
        orchestrator=orch,
        turns_taken=0,
        call_model_fn=fake_call_model,
        tools_schema=[],
    )

    assert captured["session_id"] == "token-accounting-session"
    assert content_text.strip() == "LIVEOK"
    assert tool_calls == []
    assert response["prompt_tokens"] == 120
    assert tracker.token_totals() == {
        "input_tokens": 120,
        "output_tokens": 24,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "llm_calls": 1,
        "cache_hit_rate": 0.0,
    }


@pytest.mark.asyncio
async def test_frontier_turn_ignores_missing_token_counts(tmp_path):
    from src.core.orchestration.graph.nodes.frontier_turn_helpers import (
        call_llm_for_turn_impl,
    )
    from src.core.orchestration.session_cost_tracker import SessionCostTracker

    async def fake_call_model(**kwargs):
        return {
            "ok": True,
            "choices": [
                {
                    "message": {"role": "assistant", "content": "LIVEOK"},
                    "finish_reason": "stop",
                }
            ],
        }

    tracker = SessionCostTracker(working_dir=tmp_path)
    orch = SimpleNamespace(cost_tracker=tracker)

    await call_llm_for_turn_impl(
        messages=[{"role": "user", "content": "Reply with exactly: LIVEOK"}],
        provider_name="llama_server",
        model_name="qwen3.5:9b",
        orchestrator=orch,
        turns_taken=0,
        call_model_fn=fake_call_model,
        tools_schema=[],
    )

    assert tracker.token_totals() == {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "llm_calls": 0,
        "cache_hit_rate": 0.0,
    }
