"""Unit & live-Windows tests for the Win32 Job Object sandbox backend."""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.tools import _sandbox_windows as sw
from src.tools import sandbox


def test_windows_sandbox_unavailable_on_non_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sw, "_WINDOWS_SANDBOX_AVAILABLE", None)
    monkeypatch.setattr(sw.platform, "system", lambda: "Darwin")
    assert sw.windows_sandbox_available() is False


def test_run_sandboxed_routes_to_windows_backend_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_cp = subprocess.CompletedProcess(["cmd"], 0, stdout="win-ok", stderr="")
    setattr(fake_cp, "sandbox_enforced", True)
    setattr(fake_cp, "sandbox_backend", "windows_job_object")

    monkeypatch.setattr(sandbox, "_bwrap_available", lambda: False)
    monkeypatch.setattr(sandbox, "_sandbox_exec_available", lambda: False)
    monkeypatch.setattr(sandbox.platform, "system", lambda: "Windows")
    with (
        patch.object(sw, "windows_sandbox_available", return_value=True),
        patch.object(sw, "run_windows_sandboxed", return_value=fake_cp) as mock_run,
    ):
        assert sandbox.sandbox_available() is True
        res = sandbox.run_sandboxed(
            ["python", "-c", "print(1)"],
            cwd=tmp_path,
            sandbox_level="workspace",
            capture_output=True,
            text=True,
        )
    mock_run.assert_called_once()
    assert res.stdout == "win-ok"
    assert getattr(res, "sandbox_enforced", False) is True


@pytest.mark.skipif(platform.system() != "Windows", reason="Windows-only live JobObject test")
def test_live_windows_job_object_executes_and_isolates_temp(tmp_path: Path) -> None:
    assert sw.windows_sandbox_available() is True
    res = sandbox.run_sandboxed(
        [sys.executable, "-c", "import os; print(os.environ.get('TEMP', ''))"],
        cwd=tmp_path,
        sandbox_level="workspace",
        timeout=15.0,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "codingagent-sandbox-tmp-" in res.stdout
    assert getattr(res, "sandbox_enforced", False) is True
    assert getattr(res, "sandbox_backend", "") == "windows_job_object"
