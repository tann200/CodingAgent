"""Find programs on Windows that ``CreateProcess`` does not find by their bare name (FA26-60).

``npm``, ``npx`` and ``tsc`` are ``.cmd`` files there, and ``ls`` or ``cat`` come with Git for
Windows in a folder that is not on ``PATH``.  Models use all of them.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Iterable, List, Mapping, Optional

_ENDINGS = (".exe", ".com", ".cmd", ".bat")
#: ``cmd.exe`` runs a ``.cmd`` file and would read these in an argument as its own commands.
_UNSAFE = frozenset('&|<>^%"!\r\n')


#: A shell would open a way around the checks of single commands.
_NOT_FROM_GIT = frozenset({"bash", "sh", "dash", "env", "xargs"})


def _in_folders(name: str, folders: Iterable[Path], endings: Iterable[str]) -> Optional[Path]:
    for folder in folders:
        for ending in endings:
            path = folder / (name + ending)
            if path.is_file():
                return path
    return None


def _search_folders(environ: Mapping[str, str]) -> List[Path]:
    """The folders of ``PATH``, without relative ones and without the current folder."""
    here = Path.cwd().resolve()
    folders = [Path(part) for part in environ.get("PATH", "").split(os.pathsep) if part and Path(part).is_absolute()]
    return [folder for folder in folders if folder.resolve() != here]


def _check_batch_arguments(name: str, arguments: List[str]) -> None:
    if any(_UNSAFE.intersection(argument) for argument in arguments):
        raise RuntimeError(f"{name} is a batch file; its arguments must not hold any of & | < > ^ % \" !")


def windows_program(cmd: List[str], environ: Optional[Mapping[str, str]] = None) -> List[str]:
    """*cmd* with the whole path of its program.

    Unlike ``shutil.which`` and ``CreateProcess``, never looks in the current folder: a project
    must not replace ``npm`` or ``git``.
    """
    if not cmd or not cmd[0]:
        return cmd
    ending = Path(cmd[0]).suffix.lower()
    if ending in (".cmd", ".bat"):
        _check_batch_arguments(cmd[0], cmd[1:])
    if any(sign in cmd[0] for sign in "/\\:"):
        return cmd
    folders = _search_folders(os.environ if environ is None else environ)
    endings = ("",) if ending in _ENDINGS else _ENDINGS
    found = _in_folders(cmd[0], folders, endings)
    if found is None:
        git = _in_folders("git", folders, (".exe",))
        # <Git>/cmd/git.exe, <Git>/bin/git.exe or <Git>/mingw64/bin/git.exe
        homes = list(git.parents)[1:3] if git and cmd[0] not in _NOT_FROM_GIT else []
        found = _in_folders(cmd[0], [home / "usr" / "bin" for home in homes], (".exe",))
    if found is None:
        return cmd
    if found.suffix.lower() in (".cmd", ".bat"):
        _check_batch_arguments(cmd[0], cmd[1:])
    return [str(found), *cmd[1:]]


def trusted_program(name: str) -> str:
    """The whole path of *name* on ``PATH``; never a file of the current folder."""
    if os.name == "nt":
        return windows_program([name])[0]
    found = shutil.which(name, path=os.pathsep.join(map(str, _search_folders(os.environ))))
    return found or name


__all__ = ["trusted_program", "windows_program"]
