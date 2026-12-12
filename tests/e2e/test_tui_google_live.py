"""Compatibility entrypoint for the original single live Google TUI smoke."""

import os
from pathlib import Path

import pytest

from tests.exercises.catalog import EXERCISES
from tests.e2e.test_stack_exercises_live import run_google_exercise


@pytest.mark.real_llm
@pytest.mark.gemini
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_tui_live_google_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_property,
) -> None:
    if os.getenv("CODINGAGENT_RUN_GOOGLE_TUI") != "1":
        pytest.skip("Set CODINGAGENT_RUN_GOOGLE_TUI=1 to authorize a paid Google run")
    if os.getenv("CODINGAGENT_GOOGLE_TUI_MODEL"):
        monkeypatch.setenv(
            "CODINGAGENT_EXERCISE_MODEL", os.environ["CODINGAGENT_GOOGLE_TUI_MODEL"],
        )
    await run_google_exercise(
        "tui", EXERCISES[0], tmp_path, monkeypatch, record_property,
    )
