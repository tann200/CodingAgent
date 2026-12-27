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


def test_output_is_read_after_the_stop_as_windows_needs(tmp_path: Path) -> None:
    """On Windows the timeout exception carries no output; a second read returns it."""
    import subprocess

    from src.tools import sandbox

    class Proc:
        pid, args, returncode = 2**30, ["x"], None
        reads = 0

        def communicate(self, input: Any = None, timeout: Any = None) -> Any:
            self.reads += 1
            if self.reads == 1:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return "....F..", "warned"

        def kill(self) -> None:
            pass

        poll = wait = lambda self, *a, **k: None

    with patch.object(sandbox.subprocess, "Popen", return_value=Proc()), pytest.raises(subprocess.TimeoutExpired) as info:
        sandbox._run_subprocess_proc_group(["x"], tmp_path, 1.0, capture_output=True, text=True)
    assert (info.value.output, info.value.stderr) == ("....F..", "warned")


def test_the_model_is_told_to_run_only_related_tests() -> None:
    """Two of three pytest-440 runs on 21a8c3e ended while waiting for the whole suite."""
    from pathlib import Path

    role = Path("src/config/agent-brain/roles/operational.md").read_text(encoding="utf-8")
    assert "Do not run the whole suite unless the task asks for it" in role
    assert "at most once, at the end" not in role
