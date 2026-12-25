"""Named regression tests: Gate 5 workspace-venv interpreter allowance (P0a)
and actionable deny hints (P0b).

s2 bench evidence (2026-12-25, real-issues sanity cells): the venv-steering
prompt instructs ``.venv/Scripts/python.exe -m pytest ...``, but Gate 5's
tier allowlist matched bare names only -- the instructed command was hard-
rejected ("Command '.venv/Scripts/python.exe' not allowed"), and the model
burned turns on blocked retries plus heredoc attempts that the operator
preflight blocks without guidance.  ``is_workspace_venv_python`` now allows
path-form interpreters confined to the workdir venv (capability-neutral:
bare ``python``/``python3`` are already Tier-2 auto-allowed), and both block
messages carry the way around them.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from src.tools._bash_safety import _validate_bash_segment
from src.tools._bash_exec import bash
from src.tools._security import GATE5_DENY_HINT, is_workspace_venv_python


def _mkvenv(ws: Path, rel: str = ".venv/Scripts") -> None:
    (ws / rel).mkdir(parents=True, exist_ok=True)


class TestIsWorkspaceVenvPython:
    """Helper-level shape + confinement rules (pure path logic)."""

    def test_windows_venv_python_allowed(self, tmp_path):
        _mkvenv(tmp_path)
        assert is_workspace_venv_python(".venv/Scripts/python.exe", tmp_path)

    def test_posix_venv_python_versioned_allowed(self, tmp_path):
        _mkvenv(tmp_path, ".venv/bin")
        assert is_workspace_venv_python(".venv/bin/python3.12", tmp_path)

    def test_plain_venv_dir_allowed(self, tmp_path):
        _mkvenv(tmp_path, "venv/bin")
        assert is_workspace_venv_python("venv/bin/python", tmp_path)

    def test_case_insensitive_basename_and_parts(self, tmp_path):
        _mkvenv(tmp_path)
        assert is_workspace_venv_python(".venv/Scripts/Python.EXE", tmp_path)
        assert is_workspace_venv_python(".VENV/SCRIPTS/python.exe", tmp_path)

    def test_absolute_path_inside_workdir_allowed(self, tmp_path):
        _mkvenv(tmp_path)
        assert is_workspace_venv_python(
            str(tmp_path / ".venv" / "Scripts" / "python.exe"), tmp_path
        )

    def test_traversal_escape_rejected(self, tmp_path):
        assert not is_workspace_venv_python(".venv/../../evil/python.exe", tmp_path)

    def test_absolute_outside_workdir_rejected(self, tmp_path):
        elsewhere = tmp_path.parent / "oc_venv_test_elsewhere"
        assert not is_workspace_venv_python(
            str(elsewhere / ".venv" / "Scripts" / "python.exe"), tmp_path
        )

    def test_non_python_venv_binary_rejected(self, tmp_path):
        _mkvenv(tmp_path)
        assert not is_workspace_venv_python(".venv/Scripts/pip.exe", tmp_path)
        assert not is_workspace_venv_python(".venv/Scripts/activate", tmp_path)

    def test_non_venv_path_rejected(self, tmp_path):
        assert not is_workspace_venv_python("tools/python.exe", tmp_path)

    def test_bare_name_not_the_helper_job(self, tmp_path):
        # Bare names belong to the tier sets (Gate 5 handles them above).
        assert not is_workspace_venv_python("python", tmp_path)
        assert not is_workspace_venv_python("python3", tmp_path)

    def test_missing_workdir_fail_closed(self):
        assert not is_workspace_venv_python(".venv/Scripts/python.exe", None)

    def test_deny_hint_is_actionable(self):
        # P0b: the hint must name the escapes, not just the block.
        assert "write_file" in GATE5_DENY_HINT
        assert ".venv/Scripts/python.exe" in GATE5_DENY_HINT


class TestGate5VenvPython:
    """Gate-level: the instructed bench command must pass Gate 5."""

    def _validate(self, cmd: str, tmp_path: Path):
        parts = shlex.split(cmd)
        return _validate_bash_segment(parts, cmd, tmp_path, sandbox_enforced=False)

    def test_instructed_venv_pytest_command_passes(self, tmp_path):
        _mkvenv(tmp_path)
        res = self._validate(".venv/Scripts/python.exe -m pytest tests -q", tmp_path)
        assert res is None, f"gate rejected the venv-steered command: {res}"

    def test_traversal_form_still_rejected(self, tmp_path):
        res = self._validate(".venv/../../evil/python.exe -m pytest", tmp_path)
        assert res is not None and "not allowed" in str(res.get("error", ""))

    def test_non_venv_path_still_rejected_with_hint(self, tmp_path):
        res = self._validate("tools/python.exe -m pytest", tmp_path)
        assert res is not None and "not allowed" in str(res.get("error", ""))
        assert "write_file" in res["error"]  # P0b actionable guidance


def test_bash_tool_venv_python_reaches_execution(tmp_path, monkeypatch):
    """End-to-end: the allowlist denial must not fire; a nonexistent
    interpreter then fails at spawn -- a strictly later, honest stage."""
    monkeypatch.setenv("CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "1")
    _mkvenv(tmp_path)
    res = bash(".venv/Scripts/python.exe -m pytest tests -q", workdir=tmp_path)
    err = str(res.get("error", ""))
    assert "not allowed. Allowed" not in err
