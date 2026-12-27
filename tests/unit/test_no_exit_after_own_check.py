"""A passing command does not end a run before the model has answered (FA26-44).

pytest-440 and pytest-4497, 2026-12-27: runs ended the moment a test command of the
model's own passed, once with "1 skipped".  The model never saw the result.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from src.core.orchestration.task_receipt import can_fast_exit_after_verified_pass


@pytest.mark.parametrize(("tier", "tool", "allowed"), [
    ("standard", "bash", False),
    ("standard", "run_tests", False),
    ("frontier", "run_tests", False),
    (None, "run_tests", False),
    ("compact", "bash", False),
    ("compact", "run_tests", True),  # saves small models a turn; pinned by test_task_lifecycle_receipt
])
def test_who_may_skip_the_answer(tier: Any, tool: str, allowed: bool, tmp_path: Any) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    orch: Any = SimpleNamespace(working_dir=str(tmp_path), _session_modified_files={"a.py"})
    with patch("src.core.orchestration.graph.validation_authority.get_or_create_debt_tracker",
               return_value=SimpleNamespace(unpaid_debt=lambda: [])):
        assert can_fast_exit_after_verified_pass(
            task="Fix a.py", orchestrator=orch, batch_tool=tool, mutating_tool_calls_count=1,
            state={"model_tier": tier, "working_dir": str(tmp_path), "modified_files": ["a.py"]},
            batch_result={"ok": True, "result": {"status": "ok", "returncode": 0, "command": "python -m pytest t.py"}},
            inline_verifications=[], errors=[]) is allowed
