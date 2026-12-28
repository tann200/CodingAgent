"""FA26-60: npm, tsc, ls and cat start on Windows."""

import os

import pytest

from src.tools.windows_programs import windows_program


@pytest.fixture
def computer(tmp_path):
    for name in ("node/npm.cmd", "node/node.exe", "Git/cmd/git.exe", "Git/usr/bin/ls.exe", "Git/usr/bin/bash.exe", "project/npm.cmd", "project/ls.exe"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return tmp_path, {"PATH": os.pathsep.join([str(tmp_path / "node"), str(tmp_path / "Git/cmd"), "."])}


def test_cmd_files_get_their_whole_path(computer):
    root, env = computer
    assert windows_program(["npm", "run", "test"], env) == [str(root / "node/npm.cmd"), "run", "test"]


def test_tools_of_git_are_found(computer):
    root, env = computer
    assert windows_program(["ls", "-R", "src"], env) == [str(root / "Git/usr/bin/ls.exe"), "-R", "src"]


@pytest.mark.parametrize("cmd", [["unknown"], ["bash", "x.sh"], ["C:\\x\\npm"], ["./npm"], []])
def test_everything_else_stays(computer, cmd):
    assert windows_program(cmd, computer[1]) == cmd


def test_the_project_cannot_replace_a_program(computer, monkeypatch):
    root, env = computer
    monkeypatch.chdir(root / "project")
    env = {"PATH": os.pathsep.join([str(root / "project"), env["PATH"]])}
    assert windows_program(["npm"], env) == [str(root / "node/npm.cmd")]
    assert windows_program(["ls"], env) == [str(root / "Git/usr/bin/ls.exe")]


@pytest.mark.parametrize("argument", ["a&calc", "%PATH%", 'x" & calc', "a|b", "a\nb", "^x", ">out"])
def test_no_commands_hidden_in_arguments_of_a_cmd_file(computer, argument):
    with pytest.raises(RuntimeError, match="must not hold"):
        windows_program(["npm", "run", argument], computer[1])
    for name in ("npm.cmd", str(computer[0] / "node/npm.cmd")):
        with pytest.raises(RuntimeError, match="must not hold"):
            windows_program([name, argument], computer[1])
    assert windows_program(["node", argument], computer[1]) == [str(computer[0] / "node/node.exe"), argument]
