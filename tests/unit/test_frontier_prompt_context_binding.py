"""Regression: retrieved snippets must not be passed as active skills.

A positional call to ``ContextBuilder.build_prompt`` once placed snippet dicts
in the ``active_skills`` slot, producing an unhashable static-prompt cache key
and silently falling back to a stub prompt with no tools or context.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

from src.core.orchestration.graph.nodes.frontier_turn_helpers import (
    prepare_turn_messages_impl,
)


def test_snippets_are_passed_to_snippet_parameter_not_active_skills() -> None:
    captured: dict[str, Any] = {}

    class _FakeContextBuilder:
        def __init__(self, working_dir: Any = None) -> None:
            pass

        def build_prompt(self, **kwargs: Any) -> list[dict[str, str]]:
            captured.update(kwargs)
            return [{"role": "system", "content": "built"}]

    async def _run_direct(_loop: Any, _cid: Any, fn: Any) -> Any:
        return fn()

    snippets = [{"path": "a.py", "content": "print(1)"}]
    with (
        patch(
            "src.core.context.context_builder.ContextBuilder", _FakeContextBuilder
        ),
        patch(
            "src.core.orchestration.event_bus.run_with_correlation", _run_direct
        ),
    ):
        messages = asyncio.run(
            prepare_turn_messages_impl(
                orchestrator=object(),
                task="Do the thing",
                history=[],
                model_tier="nano",
                turns_taken=0,
                retrieved_snippets=snippets,
                tools_schema=[],
            )
        )

    assert messages == [{"role": "system", "content": "built"}]
    assert captured["active_skills"] == []
    assert captured["retrieved_snippets"] == snippets
