"""Before the turns run out, the model is told once to finish (FA26-F1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.orchestration.loop_guards import remind_turn_limit
from tests.unit.test_append_only_prompt import _requests, _reused


def test_sent_once_at_four_fifths() -> None:
    sent = [turn for turn in range(1, 121) if remind_turn_limit([], turn, 120)]
    assert sent == [96]
    text = remind_turn_limit([], 96, 120)[0]["content"]
    assert "25 of 120 turns" in text and "tests" in text


def test_history_is_extended_not_changed() -> None:
    history = [{"role": "user", "content": "x"}]
    assert remind_turn_limit(history, 96, 120)[:1] == history
    assert len(history) == 1


@pytest.mark.parametrize("limit", [0, 2, 9])
def test_very_short_runs_are_left_alone(limit: int) -> None:
    assert not any(remind_turn_limit([], turn, limit) for turn in range(1, limit + 1))


@pytest.mark.asyncio
async def test_the_loop_sends_it_and_keeps_the_prompt_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = await _requests(tmp_path, monkeypatch, turns=19, lines=5)  # limit 24
    marked = [i + 1 for i, r in enumerate(requests)
              if sum("turns are left" in str(m["content"]) for m in r)]
    assert marked and marked[0] == 20  # 80% of 24, rounded up
    assert sum("turns are left" in str(m["content"]) for m in requests[-1]) == 1
    for before, after in zip(requests, requests[1:]):
        assert _reused(before, after)
