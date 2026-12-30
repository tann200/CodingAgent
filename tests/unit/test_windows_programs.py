"""FA26-60: npm, tsc, ls and cat start on Windows.

R1: a dead Store alias (WinError 1920) is passed by, not died on; the real
interpreter behind or beside it is used; with no real interpreter the command
is refused with a message that says what to install.
"""

import os
from pathlib import Path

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


# --- R1: a dead Store alias (WinError 1920) ---------------------------------


def _dead_alias(monkeypatch, path):
    """Make *path* raise the way a dead Store alias does: WinError 1920 on open."""
    real_is_file = Path.is_file

    def is_file(self):
        if self == path:
            raise OSError(1920, "The file cannot be accessed by the system")
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)


def test_a_dead_alias_does_not_stop_the_search(tmp_path, monkeypatch):
    """The real interpreter beside a dead alias is used, not the dead one."""
    dead, real = tmp_path / "dead", tmp_path / "real"
    dead.mkdir()
    real.mkdir()
    (real / "python.exe").touch()
    _dead_alias(monkeypatch, dead / "python.exe")
    env = {"PATH": os.pathsep.join([str(dead), str(real)])}
    assert windows_program(["python", "-c", "pass"], env) == [str(real / "python.exe"), "-c", "pass"]


def test_a_dead_alias_alone_is_refused_with_what_to_install(tmp_path, monkeypatch):
    """With no real interpreter the command is refused with a message that says what to install."""
    dead = tmp_path / "WindowsApps"
    dead.mkdir()
    _dead_alias(monkeypatch, dead / "python.exe")
    with pytest.raises(RuntimeError, match="(?i)install"):
        windows_program(["python"], {"PATH": str(dead)})


def test_the_real_interpreter_behind_an_alias_is_used(tmp_path, monkeypatch):
    """A live alias yields to the real program behind it."""
    alias_dir = tmp_path / "Microsoft" / "WindowsApps"
    target = tmp_path / "Program Files" / "WindowsApps" / "Python" / "python.exe"
    alias_dir.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    target.touch()
    alias = alias_dir / "python.exe"
    real_is_file = Path.is_file

    def is_file(self):
        if self == alias:
            return True  # the alias itself opens for its own user
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    real_resolve = Path.resolve

    def resolve(self, *args, **kwargs):
        if self == alias:
            return target
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    assert windows_program(["python"], {"PATH": str(alias_dir)}) == [str(target)]


def test_a_dead_alias_does_not_stop_the_search_of_a_git_tool(tmp_path, monkeypatch):
    """``cat`` is found in Git's folder although a dead alias for it sits on PATH."""
    (tmp_path / "dead").mkdir()
    for name in ("Git/cmd/git.exe", "Git/usr/bin/cat.exe"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    _dead_alias(monkeypatch, tmp_path / "dead" / "cat.exe")
    env = {"PATH": os.pathsep.join([str(tmp_path / "dead"), str(tmp_path / "Git/cmd")])}
    assert windows_program(["cat"], env) == [str(tmp_path / "Git/usr/bin/cat.exe")]


def test_the_refusal_names_the_program(tmp_path, monkeypatch):
    """The refusal message says which program cannot be opened."""
    dead = tmp_path / "dead"
    dead.mkdir()
    _dead_alias(monkeypatch, dead / "npm.cmd")
    with pytest.raises(RuntimeError, match="npm"):
        windows_program(["npm"], {"PATH": str(dead)})
