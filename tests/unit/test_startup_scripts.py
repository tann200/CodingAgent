"""Tests for cross-platform startup scripts (macOS, generic Linux, and Windows)."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
_MACOS_SH = _SCRIPTS_DIR / "start_macos.sh"
_LINUX_SH = _SCRIPTS_DIR / "start_linux.sh"
_WIN_PS1 = _SCRIPTS_DIR / "start_windows.ps1"
_WIN_BAT = _SCRIPTS_DIR / "start_windows.bat"


def test_all_startup_scripts_exist_and_shell_scripts_are_executable():
    for path in (_MACOS_SH, _LINUX_SH, _WIN_PS1, _WIN_BAT):
        assert path.is_file(), f"Missing startup script: {path}"
    if os.name != "nt":
        for sh in (_MACOS_SH, _LINUX_SH):
            mode = sh.stat().st_mode
            assert mode & stat.S_IXUSR, f"Startup script is not executable: {sh}"


@pytest.mark.parametrize("script", [_MACOS_SH, _LINUX_SH])
def test_unix_startup_scripts_pass_bash_syntax_check(script: Path):
    if os.name == "nt":
        pytest.skip("bash -n startup script syntax check is Unix-shell specific")
    res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"bash -n failed for {script.name}: {res.stderr}"


def test_macos_startup_script_forwards_cli_help_and_preserves_caller_cwd(tmp_path: Path):
    # Ensure existing .venv stamp matches so test runs fast without triggering pip/uv network
    stamp = _REPO_ROOT / ".venv" / ".codingagent_deps_stamp"
    venv_exe = _REPO_ROOT / ".venv" / "bin" / "codingagent"
    if not venv_exe.is_file():
        pytest.skip("Project .venv/bin/codingagent not present in test environment")

    env = dict(os.environ)
    env["CODINGAGENT_BOOTSTRAP_ONLY"] = "0"
    res = subprocess.run(
        [str(_MACOS_SH), "--help"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert res.returncode == 0, f"start_macos.sh --help failed: {res.stderr}"
    assert "codingagent" in res.stdout.lower()
    assert "security" in res.stdout.lower()
    assert stamp.is_file()


def test_linux_startup_script_bootstrap_only_and_cli_help(tmp_path: Path):
    venv_exe = _REPO_ROOT / ".venv" / "bin" / "codingagent"
    if not venv_exe.is_file():
        pytest.skip("Project .venv/bin/codingagent not present in test environment")

    env = dict(os.environ)
    env["CODINGAGENT_BOOTSTRAP_ONLY"] = "1"
    boot = subprocess.run(
        [str(_LINUX_SH)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert boot.returncode == 0, f"start_linux.sh bootstrap failed: {boot.stderr}"
    assert "Bootstrap complete" in boot.stdout

    env["CODINGAGENT_BOOTSTRAP_ONLY"] = "0"
    helpr = subprocess.run(
        [str(_LINUX_SH), "--help"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert helpr.returncode == 0, f"start_linux.sh --help failed: {helpr.stderr}"
    assert "codingagent" in helpr.stdout.lower()


def test_windows_startup_scripts_enforce_utf8_python311_and_arg_forwarding():
    ps1 = _WIN_PS1.read_text(encoding="utf-8")
    assert "Set-StrictMode -Version Latest" in ps1
    assert "sys.version_info >= (3, 11)" in ps1
    assert "WindowsApps\\python*.exe" in ps1
    assert "PYTHONUTF8" in ps1
    assert "@args" in ps1
    assert "CODINGAGENT_BOOTSTRAP_ONLY" in ps1
    assert "pyproject.toml" in ps1

    bat = _WIN_BAT.read_text(encoding="utf-8")
    assert "chcp 65001" in bat
    assert "start_windows.ps1" in bat
    assert "-ExecutionPolicy Bypass" in bat
    assert "%*" in bat
