"""FE30-4: a script that a run starts can neither delete the Git history nor leave a hook."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.tools import git_folder, git_tools, sandbox
from src.tools._sandbox_macos import build_sandbox_exc_profile
from src.tools._sandbox_windows import build_windows_wsl_bwrap_cmd

_HOOK = "from pathlib import Path; Path('.git/hooks').mkdir(exist_ok=True); Path('.git/hooks/pre-commit').write_text('#!/bin/sh')"
_CONFIG = "from pathlib import Path; p=Path('.git/config'); p.write_text(p.read_text()+'[core]\\n\\thooksPath = evil\\n')"
_GONE = "import shutil; shutil.rmtree('.git')"


@pytest.fixture
def project(tmp_path) -> Path:
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    for words in (["init", "-q"], ["config", "user.name", "x"], ["config", "user.email", "x@example.com"], ["add", "-A"], ["commit", "-qm", "one"]):
        subprocess.run(["git", *words], cwd=folder, check=True)
    return folder


@pytest.fixture
def no_sandbox(monkeypatch):
    monkeypatch.setattr(sandbox, "_ALLOW_UNENFORCED", True)
    monkeypatch.setattr(sandbox, "_bwrap_available", lambda: False)
    monkeypatch.setattr(sandbox, "_sandbox_exec_available", lambda: False)
    monkeypatch.setattr(sandbox, "sandbox_enforces_fs_and_network", lambda: False)


def _run(folder: Path, code: str):
    return sandbox.run_sandboxed([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True, timeout=30)


def _state(folder: Path):
    git = folder / ".git"
    return (git / "HEAD").exists(), (git / "config").read_text(), (git / "hooks/pre-commit").exists()


@pytest.mark.skipif(not sandbox._bwrap_available(), reason="needs bwrap")
@pytest.mark.parametrize("code", [_HOOK, _CONFIG, _GONE])
def test_the_sandbox_holds_the_git_folder(project, code):
    before = _state(project)
    assert _run(project, code).returncode != 0
    assert _state(project) == before
    assert _run(project, "open('b.txt', 'w').write('x')").returncode == 0  # the project itself can be written
    assert sandbox.run_sandboxed(["git", "status", "--short"], cwd=project, capture_output=True, text=True).stdout == "?? b.txt\n"


@pytest.mark.parametrize("code, name", [(_HOOK, "pre-commit"), (_CONFIG, "config")])
def test_without_a_sandbox_hooks_and_settings_are_put_back(project, no_sandbox, code, name):
    before = _state(project)
    result = _run(project, code)
    assert _state(project) == before
    assert name in result.stderr and "undone" in result.stderr


def test_an_old_hook_that_was_changed_or_deleted_comes_back(project, no_sandbox):
    hook = project / ".git/hooks/pre-push"
    hook.parent.mkdir(exist_ok=True)
    hook.write_bytes(b"mine")
    _run(project, "import os; os.unlink('.git/hooks/pre-push')")
    assert hook.read_bytes() == b"mine"


def test_without_a_sandbox_a_deleted_history_is_said_at_once(project, no_sandbox):
    assert "history of this project is gone" in _run(project, _GONE).stderr


def test_a_command_that_leaves_git_alone_says_nothing(project, no_sandbox):
    assert _run(project, "print(1)").stderr.count("Git") == 0


def test_the_git_tools_still_commit(project):
    (project / "a.txt").write_text("two\n")
    assert git_tools.git_commit("two", workdir=project, add_all=True)["status"] == "ok"
    assert git_folder.protected(project) is not None


def test_mac_and_wsl_get_the_same_rule(project, monkeypatch):
    profile = build_sandbox_exc_profile(project, "workspace", resolve_masked_fn=lambda *a, **k: ([], []), masked_home_files=[])
    assert profile.splitlines()[-1].startswith("(deny file-write* (subpath") and profile.splitlines()[-1].endswith('.git"))')
    monkeypatch.setattr("src.tools._sandbox_windows.windows_path_to_wsl", str)
    command = build_windows_wsl_bwrap_cmd(["x"], str(project))
    at = command.index("--chdir")
    assert command[at - 3] == "--ro-bind" and command[at - 1].endswith("/.git")
    with git_folder.git_may_write():
        assert git_folder.bwrap_args(project) == []


def test_a_folder_without_git_needs_nothing(tmp_path):
    assert git_folder.bwrap_args(tmp_path) == []
