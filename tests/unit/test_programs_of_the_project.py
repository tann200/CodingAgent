"""SEC-4: a program that lies in the project is never started because CodingAgent asks for "git" or "node"."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from src.core.quality import proof, project_copy
from src.tools.sandbox import _scrub_sandbox_env
from src.tools.windows_programs import ONLY_FROM_PATH, never_from_the_current_folder

windows = pytest.mark.skipif(os.name != "nt", reason="only Windows looks in the current folder")


@windows
def test_a_git_of_the_project_does_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ONLY_FROM_PATH, "")
    monkeypatch.delenv(ONLY_FROM_PATH)
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe", tmp_path / "git.exe")
    monkeypatch.chdir(tmp_path)

    def asked() -> str:
        return subprocess.run(["git", "--version"], capture_output=True, text=True, check=False).stdout

    assert "git version" not in asked(), "without the rule the file of the project runs: this test proves something"
    never_from_the_current_folder()
    assert "git version" in asked()


@windows
def test_a_folder_with_a_sign_of_the_shell_in_its_name_is_only_a_folder(tmp_path: Path) -> None:
    source = tmp_path / "a&mkdir made"
    source.mkdir()
    (source / "inside.txt").write_text("x")
    project_copy._junction(source, tmp_path / "link")
    assert (tmp_path / "link" / "inside.txt").is_file()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([source.name, "link"])


def test_the_shell_of_the_user_keeps_the_rule_of_windows() -> None:
    assert _scrub_sandbox_env({ONLY_FROM_PATH: "1", "PATH": "x"}) == {"PATH": "x"}


def test_node_is_asked_by_its_whole_path(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(proof, "trusted_program", lambda name: f"/safe/{name}")

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        asked.append(cmd[0])
        return subprocess.CompletedProcess(cmd, 0, "v22.1.0", "")

    monkeypatch.setattr(proof.subprocess, "run", run)
    assert proof._node_is_modern() and asked == ["/safe/node"]
