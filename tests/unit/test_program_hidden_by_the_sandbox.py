"""TUI-31: a check whose program the sandbox does not show did not run; it did not fail either."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.core.orchestration.graph.nodes import verification_helpers
from src.tools import sandbox, verification_tools

HIDDEN = "bwrap: execvp ruff: No such file or directory\n"


def _answers(monkeypatch: pytest.MonkeyPatch, code: int, stderr: str) -> None:
    monkeypatch.setattr(verification_tools.shutil, "which", lambda name, **_: f"/root/.local/bin/{name}")
    monkeypatch.setattr(
        verification_tools, "_run_subprocess", lambda cmd, **_: subprocess.CompletedProcess(cmd, code, "", stderr)
    )


@pytest.mark.parametrize("code, stderr, status", [(127, HIDDEN, "skipped"), (127, "run.sh: x: not found\n", "fail"), (1, "E501\n", "fail")])
def test_only_a_hidden_program_is_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, stderr: str, status: str) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    _answers(monkeypatch, code, stderr)
    assert verification_helpers.run_targeted_ruff([str(tmp_path / "a.py")], tmp_path)["status"] == status
    for check in (verification_tools._run_ruff, verification_tools._run_eslint_internal, verification_tools._run_tsc_internal):
        assert check(str(tmp_path))["status"] == status


@pytest.mark.skipif(sys.platform != "linux" or not sandbox._bwrap_available(), reason="needs bwrap")
def test_the_real_sandbox_says_127(tmp_path: Path) -> None:
    done = sandbox.run_sandboxed(["no-such-program-xyz"], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 127 and verification_tools.program_not_visible(done)
    own = sandbox.run_sandboxed(["sh", "-c", "exit 1"], cwd=tmp_path, capture_output=True, text=True)
    assert own.returncode == 1
