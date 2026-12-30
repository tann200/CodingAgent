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


def test_the_start_file_stands_in_the_main_folder_and_in_the_readme():
    assert (_REPO_ROOT / "start-codingagent.cmd").is_file()
    readme = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "start-codingagent.cmd" in readme and "scripts/start_linux.sh" in readme


_ON_GITHUB_WINDOWS = pytest.mark.skipif(
    os.name != "nt" or not os.environ.get("GITHUB_ACTIONS"),
    reason="installs into the .venv of the repo: only on the throw-away Windows computer of GitHub",
)


def _start(command: list[str], cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=str(cwd), env={**os.environ, "CODINGAGENT_NO_PAUSE": "1", **env}, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, check=False,
    )


@_ON_GITHUB_WINDOWS
@pytest.mark.timeout(1300)
def test_windows_scripts_really_start_it(tmp_path: Path):
    """From nothing: the old PowerShell installs, then every way to start works and gives the exit code back."""
    folder = tmp_path / "my project"
    folder.mkdir()
    fresh = _start(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_WIN_PS1)], folder,
                   CODINGAGENT_REINSTALL="1", CODINGAGENT_BOOTSTRAP_ONLY="1")
    assert fresh.returncode == 0 and "Bootstrap complete" in fresh.stdout, fresh.stdout[-1500:] + fresh.stderr[-1500:]
    for script in (_WIN_BAT, _REPO_ROOT / "start-codingagent.cmd"):
        good = _start(["cmd", "/c", str(script), "status"], folder)
        assert good.returncode == 0 and "my project" in good.stdout, good.stdout + good.stderr
        wrong = _start(["cmd", "/c", str(script), "--no-such-option"], folder)
        assert wrong.returncode != 0, f"{script.name} hides that the start failed"


@_ON_GITHUB_WINDOWS
@pytest.mark.timeout(700)
def test_a_double_click_that_fails_says_so(tmp_path: Path):
    copy = tmp_path / "copy"
    (copy / "scripts").mkdir(parents=True)
    start = copy / "start-codingagent.cmd"
    start.write_bytes((_REPO_ROOT / "start-codingagent.cmd").read_bytes())
    (copy / "scripts" / "start_windows.bat").write_text("@echo off\r\necho got %*\r\nexit /b 3\r\n")
    clicked = _start(["cmd", "/c", str(start)], copy)
    assert "got --last-project" in clicked.stdout and "stopped with an error" in clicked.stdout
    assert clicked.returncode == 1
    elsewhere = _start(["cmd", "/c", str(start)], tmp_path)
    assert "got --last-project" not in elsewhere.stdout, "in a project folder that project opens"


def test_a_start_in_a_part_of_a_project_opens_the_project(tmp_path: Path, monkeypatch):
    from src.cli.project_loop import project_of

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".git").mkdir()
    (tmp_path / "work" / ".git").mkdir(parents=True)
    (tmp_path / "work" / "scripts" / "deep").mkdir(parents=True)
    (tmp_path / "plain" / "notes").mkdir(parents=True)
    assert project_of(tmp_path / "work" / "scripts" / "deep") == (tmp_path / "work").resolve()
    assert project_of(tmp_path / "plain" / "notes") == (tmp_path / "plain" / "notes").resolve(), "the home folder is no project"
