"""A command gets the time it asks for and keeps its output (FA26-46).

pytest-440, 2026-12-27: ``bash`` offers ``timeout_secs``, but the pipeline stopped
every command after 60 seconds and dropped the output.  The model then wrote scripts
that ran the tests elsewhere, and slept: 7 to 12 of 15 minutes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch

import pytest

from src.core.orchestration.tool_registry import BASH_MAX_TIMEOUT, get_tool_timeout, timeout_for_call
from src.tools._bash_exec import bash


@pytest.mark.parametrize(("args", "given"), [
    ({"command": "x"}, None),
    ({"command": "x", "timeout_secs": 300}, 300),
    ({"command": "x", "timeout_secs": 5}, 5),
    ({"command": "x", "timeout_secs": 99_999}, BASH_MAX_TIMEOUT),
    ({"command": "x", "timeout_secs": -1}, None),
    ({"command": "x", "timeout_secs": "soon"}, None),
])
def test_the_pipeline_waits_longer_than_the_command(args: Dict[str, Any], given: Any) -> None:
    limit = timeout_for_call("bash", args, get_tool_timeout("bash"))
    assert args.get("timeout_secs") == given, "out of range values are corrected, not refused"
    assert (given or get_tool_timeout("bash")) < limit <= BASH_MAX_TIMEOUT + 30


def test_other_tools_and_no_limit_are_unchanged() -> None:
    args = {"path": "a", "timeout_secs": 500}
    assert timeout_for_call("grep", args, 30) == 30 and args["timeout_secs"] == 500
    assert timeout_for_call("bash", {"timeout_secs": 500}, 0) == 0


def test_two_minutes_without_asking() -> None:
    assert get_tool_timeout("bash") == 120


def test_a_stopped_command_keeps_its_output_and_says_what_to_do(tmp_path: Path) -> None:
    from src.tools import _bash_exec

    stopped = _bash_exec.subprocess.TimeoutExpired("pytest", 7, output="....F..", stderr="")
    with patch.object(_bash_exec._sandbox, "run_sandboxed", side_effect=stopped):
        result = bash("python -m pytest testing", workdir=tmp_path, timeout_secs=7)
    assert result["stdout"] == "....F.." and result["interrupted"] is True
    assert "7 seconds" in result["error"] and "timeout_secs" in result["error"]
