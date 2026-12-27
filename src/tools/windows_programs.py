"""Find programs on Windows that ``CreateProcess`` does not find by their bare name (FA26-60).

``npm``, ``npx`` and ``tsc`` are ``.cmd`` files there, and ``ls`` or ``cat`` come with Git for
Windows in a folder that is not on ``PATH``.  Models use all of them.
"""

from __future__ import annotations

import os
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


def windows_program(cmd: List[str], environ: Optional[Mapping[str, str]] = None) -> List[str]:
    """*cmd* with the whole path of its program where the bare name would not start.

    Unlike ``shutil.which``, never looks in the current folder: a project must not replace ``npm``.
    """
    if not cmd or not cmd[0] or any(sign in cmd[0] for sign in "/\\:") or Path(cmd[0]).suffix.lower() in _ENDINGS:
        return cmd
    path = (os.environ if environ is None else environ).get("PATH", "")
    folders = [Path(part) for part in path.split(os.pathsep) if part and Path(part).is_absolute()]
    found = _in_folders(cmd[0], folders, _ENDINGS)
    if found is None:
        git = _in_folders("git", folders, (".exe",))
        # <Git>/cmd/git.exe, <Git>/bin/git.exe or <Git>/mingw64/bin/git.exe
        homes = list(git.parents)[1:3] if git and cmd[0] not in _NOT_FROM_GIT else []
        found = _in_folders(cmd[0], [home / "usr" / "bin" for home in homes], (".exe",))
        return [str(found), *cmd[1:]] if found else cmd
    if found.suffix == ".exe" or found.suffix == ".com":
        return cmd
    if any(_UNSAFE.intersection(argument) for argument in cmd[1:]):
        raise RuntimeError(f"{cmd[0]} is a {found.suffix} file; its arguments must not hold any of & | < > ^ % \" !")
    return [str(found), *cmd[1:]]


__all__ = ["windows_program"]
