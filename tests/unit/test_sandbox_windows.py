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
    # AU-13/SEC23-H1: the Windows job-object backend reports process isolation
    # honestly — job objects do not enforce FS/network isolation.
    setattr(fake_cp, "process_isolated", True)
    setattr(fake_cp, "sandbox_enforced", False)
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
    # AU-13: job objects isolate the process tree but do NOT enforce FS/network.
    assert getattr(res, "process_isolated", False) is True
    assert getattr(res, "sandbox_enforced", False) is False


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
    # AU-13/SEC23-H1: job objects confine the process tree, not FS/network access.
    assert getattr(res, "process_isolated", False) is True
    assert getattr(res, "sandbox_enforced", False) is False
    assert getattr(res, "sandbox_backend", "") == "windows_job_object"


def test_windows_path_to_wsl_converts_valid_and_rejects_unsafe_paths() -> None:
    assert sw.windows_path_to_wsl(r"C:\Users\dev\CodingAgent") == "/mnt/c/Users/dev/CodingAgent"
    assert sw.windows_path_to_wsl("D:/work/my repo") == "/mnt/d/work/my repo"
    assert sw.windows_path_to_wsl("C:\\") == "/mnt/c"
    assert sw.windows_path_to_wsl("/mnt/e/proj/sub") == "/mnt/e/proj/sub"

    for bad in (
        "",
        "relative/path",
        r"\\server\share\repo",
        "//server/share/repo",
        r"C:\Users\..\Windows",
        "/mnt/c/foo/../bar",
        "C:\\Users\\bad\npath",
    ):
        with pytest.raises(ValueError):
            sw.windows_path_to_wsl(bad)


def test_build_windows_wsl_bwrap_cmd_network_and_distro_flags() -> None:
    cmd_default = sw.build_windows_wsl_bwrap_cmd(
        ["pytest", "-q"],
        r"C:\dev\repo",
        network=False,
        level="workspace",
    )
    assert cmd_default[:4] == ["wsl.exe", "--exec", "bwrap", "--unshare-all"]
    assert "--share-net" not in cmd_default
    assert "--bind" in cmd_default and "/mnt/c/dev/repo" in cmd_default
    assert "--chdir" in cmd_default
    assert cmd_default[-3:] == ["--", "pytest", "-q"]

    cmd_net = sw.build_windows_wsl_bwrap_cmd(
        ["curl", "https://example.com"],
        r"D:\ws",
        network=True,
        level="workspace",
        distro="Ubuntu-24.04",
    )
    assert cmd_net[:5] == ["wsl.exe", "-d", "Ubuntu-24.04", "--exec", "bwrap"]
    assert "--share-net" in cmd_net

    # level="full" blocks network even if network=True
    cmd_full = sw.build_windows_wsl_bwrap_cmd(
        ["echo", "hi"],
        r"D:\ws",
        network=True,
        level="full",
    )
    assert "--share-net" not in cmd_full

    with pytest.raises(ValueError):
        sw.build_windows_wsl_bwrap_cmd(["echo"], r"C:\ws", distro="bad;distro")


def test_run_windows_wsl_bwrap_scrubs_env_clears_wslenv_and_propagates_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_env: dict[str, str] = {}

    def _fake_run(cmd, cwd=None, timeout=None, **kwargs):
        captured_env.update(kwargs.get("env") or {})
        return subprocess.CompletedProcess(cmd, 0, stdout="wsl-ok", stderr="")

    monkeypatch.setattr(sw, "_wsl_executable", lambda: "wsl.exe")
    monkeypatch.setattr(sw.subprocess, "run", _fake_run)
    res = sw.run_windows_wsl_bwrap(
        ["echo", "hi"],
        Path(r"C:\dev\repo"),
        timeout=10.0,
        level="workspace",
        network=False,
        scrub_env_fn=sandbox._scrub_sandbox_env,
        env={"PATH": "/usr/bin", "OPENAI_API_KEY": "sk-" + "secret123", "WSLENV": "OPENAI_API_KEY"},
        capture_output=True,
        text=True,
    )
    assert res.stdout == "wsl-ok"
    assert getattr(res, "sandbox_enforced", False) is True
    assert getattr(res, "sandbox_backend", "") == "windows_wsl_bwrap"
    assert "OPENAI_API_KEY" not in captured_env
    assert captured_env.get("WSLENV") == ""

    def _raise_timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd=["wsl.exe"], timeout=1.0)

    monkeypatch.setattr(sw.subprocess, "run", _raise_timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        sw.run_windows_wsl_bwrap(
            ["sleep", "10"],
            Path(r"C:\dev\repo"),
            timeout=1.0,
            level="workspace",
            scrub_env_fn=sandbox._scrub_sandbox_env,
        )


def test_sandbox_enforces_fs_and_network_truthful_on_windows_wsl_vs_job_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox, "_bwrap_available", lambda: False)
    monkeypatch.setattr(sandbox, "_sandbox_exec_available", lambda: False)
    monkeypatch.setattr(sandbox.platform, "system", lambda: "Windows")
    monkeypatch.setattr(sw.platform, "system", lambda: "Windows")

    # Default Win32 Job Object mode: truthful False for FS/network kernel isolation
    monkeypatch.delenv("CODINGAGENT_WINDOWS_WSL_SANDBOX", raising=False)
    assert sandbox.sandbox_enforces_fs_and_network() is False

    # Opted-in WSL2 bwrap mode when available: True + routes run_sandboxed to WSL backend
    monkeypatch.setenv("CODINGAGENT_WINDOWS_WSL_SANDBOX", "1")
    fake_cp = subprocess.CompletedProcess(["wsl.exe"], 0, stdout="wsl-routed", stderr="")
    setattr(fake_cp, "sandbox_enforced", True)
    setattr(fake_cp, "sandbox_backend", "windows_wsl_bwrap")
    with (
        patch.object(sw, "windows_wsl_bwrap_available", return_value=True),
        patch.object(sw, "run_windows_wsl_bwrap", return_value=fake_cp) as mock_wsl,
    ):
        assert sandbox.sandbox_enforces_fs_and_network() is True
        assert sandbox.sandbox_available() is True
        out = sandbox.run_sandboxed(["echo", "1"], cwd=tmp_path, sandbox_level="workspace")
    mock_wsl.assert_called_once()
    assert out.stdout == "wsl-routed"

    # Opted-in WSL2 bwrap requested but missing fails closed when enforcement is required
    monkeypatch.setattr(sandbox, "_enforcement_required", lambda: True)
    with patch.object(sw, "windows_wsl_bwrap_available", return_value=False):
        assert sandbox.sandbox_enforces_fs_and_network() is False
        with pytest.raises(RuntimeError, match="CODINGAGENT_WINDOWS_WSL_SANDBOX=1"):
            sandbox.run_sandboxed(["echo", "1"], cwd=tmp_path, sandbox_level="workspace")

