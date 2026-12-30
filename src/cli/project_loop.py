"""Open the TUI in a project, and in the next one after ``/project``.

Every project gets a process of its own: trust, permissions and settings of one project cannot reach the next.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Mapping

NEXT_PROJECT = "CODINGAGENT_NEXT_PROJECT_FILE"
_ROOT = str(Path(__file__).resolve().parents[2])
# Given for one project, so the next one does not get them.
_ONE_PROJECT = {"--trusted": 0, "--parallel": 0, "--continue": 0, "--plugin-dir": 1, "--workdir": 1, "--resume-session": 1}


def command_for(project: str, options: list[str]) -> list[str]:
    """Start CodingAgent from its own folder: a ``src`` in the project must not be taken for ours."""
    code = f"import sys; sys.path.insert(0, {_ROOT!r}); from src.main import main; raise SystemExit(main())"
    return [sys.executable, "-P", "-c", code, *options, "--workdir", project]


def options_for_next(options: list[str]) -> list[str]:
    kept: list[str] = []
    skip = 0
    for option in options:
        name, _, value = option.partition("=")
        if skip:
            skip -= 1
        elif name in _ONE_PROJECT:
            skip = 0 if value else _ONE_PROJECT[name]
        else:
            kept.append(option)
    return kept


def project_of(start: str | Path) -> Path:
    """The Git project that *start* is a part of, so that a start in ``scripts`` can read ``docs`` too.

    The home folder is no project, also when it is kept in Git.
    """
    folder = Path(start).resolve()
    for place in (folder, *folder.parents):
        if place in (Path.home().resolve(), Path(place.anchor)):
            break
        if (place / ".git").exists():
            return place
    return folder


def first_project(choose: Callable[[], str | None]) -> str | None:
    """The project of the last time, or the one the user chooses now."""
    from src.core.recent_projects import recent_projects

    recent = recent_projects()
    return recent[0] if recent else choose()


def open_projects(project: str | None, options: list[str], env: Mapping[str, str]) -> int:
    """Run the TUI until it ends without a next project."""
    code = 0
    with tempfile.TemporaryDirectory(prefix="codingagent-") as folder:
        answer = Path(folder) / "next"
        while project:
            answer.unlink(missing_ok=True)
            code = subprocess.call(command_for(project, options), cwd=project, env={**env, NEXT_PROJECT: str(answer)})  # noqa: S603
            project = answer.read_text(encoding="utf-8") if answer.exists() else None
            options = options_for_next(options)
    return code


def switch(project: str, argv: list[str], env: Mapping[str, str], answer: str | None) -> int:
    """The TUI ended with a next project: tell the loop, or become the loop."""
    if answer:
        Path(answer).write_text(project, encoding="utf-8")
        return 0
    return open_projects(project, options_for_next(argv), env)


def start_env() -> tuple[dict[str, str], str | None]:
    """The environment before settings of a project change it, and the file for the next project."""
    answer = os.environ.pop(NEXT_PROJECT, None)
    return dict(os.environ), answer
