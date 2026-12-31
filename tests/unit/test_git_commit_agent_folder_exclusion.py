"""N4/TG-1: ``git_commit(add_all=True)`` leaves the agent folder alone.

The agent keeps its own state in the context folder (``.codingAgent`` by
default).  ``git add -A`` used to sweep that folder into the commit.  The
folder is now left out of the staging; a file there that the user committed
before stays as it is; when nothing else changed the answer is ``no_change``
and no empty commit is made.  Real git, real files, in ``tmp_path`` —
including a context folder below the root and a space in the name.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _git(folder: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(folder), capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A real repository: one user file and one file the user committed
    inside the agent folder."""
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    ctx = folder / ".codingAgent"
    ctx.mkdir()
    (ctx / "state.json").write_text('{"n": 1}\n')
    for words in (
        ["init", "-q"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.com"],
        ["add", "-A"],
        ["commit", "-qm", "init"],
    ):
        _git(folder, *words)
    return folder


def _committed_names(folder: Path) -> list[str]:
    return _git(folder, "show", "--name-only", "--format=", "HEAD").splitlines()


def test_add_all_commits_the_user_file_and_leaves_the_agent_folder(
    repo: Path,
) -> None:
    from src.tools.git_tools import git_commit

    (repo / "a.txt").write_text("two\n")
    (repo / ".codingAgent" / "new.json").write_text('{"n": 2}\n')
    (repo / ".codingAgent" / "state.json").write_text('{"n": 3}\n')

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "ok"
    assert _committed_names(repo) == ["a.txt"]
    status = _git(repo, "status", "--porcelain")
    # The untracked agent file is still untracked, and the change the user
    # made to the tracked agent file is still unstaged — it stays as it is.
    assert "?? .codingAgent/new.json" in status
    assert "M .codingAgent/state.json" in status


def test_only_the_agent_folder_changed_is_no_change_and_no_empty_commit(
    repo: Path,
) -> None:
    from src.tools.git_tools import git_commit

    head_before = _git(repo, "rev-parse", "HEAD")
    (repo / ".codingAgent" / "new.json").write_text("{}\n")
    (repo / ".codingAgent" / "state.json").write_text('{"n": 9}\n')

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "no_change"
    assert _git(repo, "rev-parse", "HEAD") == head_before  # no empty commit


def test_a_context_folder_below_the_root_is_left_out(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools import tools_config
    from src.tools.git_tools import git_commit

    monkeypatch.setattr(tools_config, "_CONTEXT_DIR", "state/agent")
    (repo / "state").mkdir()
    (repo / "state" / "agent").mkdir()
    (repo / "state" / "agent" / "x.json").write_text("{}\n")
    (repo / "a.txt").write_text("two\n")

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "ok"
    assert _committed_names(repo) == ["a.txt"]
    # -uall: do not let git collapse the untracked folder into "?? state/"
    assert "?? state/agent/x.json" in _git(repo, "status", "--porcelain", "-uall")


def test_a_space_in_the_folder_name_is_left_out(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools import tools_config
    from src.tools.git_tools import git_commit

    monkeypatch.setattr(tools_config, "_CONTEXT_DIR", "my agent dir")
    (repo / "my agent dir").mkdir()
    (repo / "my agent dir" / "x.json").write_text("{}\n")
    (repo / "a.txt").write_text("two\n")

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "ok"
    assert _committed_names(repo) == ["a.txt"]


def test_a_secret_inside_the_agent_folder_does_not_block_a_user_commit(
    repo: Path,
) -> None:
    from src.tools.git_tools import git_commit

    (repo / ".codingAgent" / "credentials.json").write_text("{}\n")
    (repo / "a.txt").write_text("two\n")

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "ok"
    assert _committed_names(repo) == ["a.txt"]


def test_a_secret_at_the_root_still_blocks(repo: Path) -> None:
    from src.tools.git_tools import git_commit

    (repo / ".env").write_text("KEY=1\n")
    (repo / "a.txt").write_text("two\n")

    result = git_commit("msg", workdir=repo, add_all=True)

    assert result["status"] == "error"
    assert "protected secret path" in result["error"]
