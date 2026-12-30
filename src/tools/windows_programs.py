"""Find programs on Windows that ``CreateProcess`` does not find by their bare name (FA26-60).

``npm``, ``npx`` and ``tsc`` are ``.cmd`` files there, and ``ls`` or ``cat`` come with Git for
Windows in a folder that is not on ``PATH``.  Models use all of them.

A Store alias that is dead — the App Execution Alias of an install that is gone, such as the
``python.exe`` of a former user — raises ``OSError`` (WinError 1920, "the file cannot be
accessed by the system") when the system is asked to open it (R1).  Such an alias is passed by,
not died on: the search goes on to the real interpreter behind or beside it, and a live alias
yields to the real program behind it.  When a dead alias is the only copy of the program, the
command is refused with a ``RuntimeError`` that says what to install; it never falls back to
running outside the sandbox.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

_ENDINGS = (".exe", ".com", ".cmd", ".bat")
#: ``cmd.exe`` runs a ``.cmd`` file and would read these in an argument as its own commands.
_UNSAFE = frozenset('&|<>^%"!\r\n')

#: A shell would open a way around the checks of single commands.
_NOT_FROM_GIT = frozenset({"bash", "sh", "dash", "env", "xargs"})

#: What to install when the only copy of a program is a dead Store alias (R1).
_INSTALL_WHAT: Dict[str, str] = {
    "python": "Install Python — from python.org, with ``winget install Python.Python.3.13``, or from the Microsoft Store — and put it on PATH.",
    "python3": "Install Python — from python.org, with ``winget install Python.Python.3.13``, or from the Microsoft Store — and put it on PATH.",
    "node": "Install Node.js — from nodejs.org or with ``winget install OpenJS.NodeJS.LTS`` — and put it on PATH.",
    "npm": "Install Node.js — from nodejs.org or with ``winget install OpenJS.NodeJS.LTS`` — and put it on PATH.",
}


def _openable(path: Path) -> bool:
    """Whether the system can open *path* as a file.

    A dead Store alias raises ``OSError`` (WinError 1920) instead of answering; it is not a
    usable program, but it is not absent either — the refusal says what to install.
    """
    try:
        return path.is_file()
    except OSError:
        return False


def _in_folders(name: str, folders: Iterable[Path], endings: Iterable[str]) -> Tuple[Optional[Path], bool]:
    """The first openable *name* in *folders*, and whether a dead alias was passed by.

    A dead alias raises on ``is_file``; the search must pass it by, not die on it (R1).
    """
    dead = False
    for folder in folders:
        for ending in endings:
            path = folder / (name + ending)
            try:
                if path.is_file():
                    return path, dead
            except OSError:
                dead = True
    return None, dead


def _search_folders(environ: Mapping[str, str]) -> List[Path]:
    """The folders of ``PATH``, without relative ones and without the current folder."""
    here = Path.cwd().resolve()
    folders = [Path(part) for part in environ.get("PATH", "").split(os.pathsep) if part and Path(part).is_absolute()]
    return [folder for folder in folders if folder.resolve() != here]


def _check_batch_arguments(name: str, arguments: List[str]) -> None:
    if any(_UNSAFE.intersection(argument) for argument in arguments):
        raise RuntimeError(f"{name} is a batch file; its arguments must not hold any of & | < > ^ % \" !")


def _behind_alias(path: Path) -> Path:
    """The real program behind a Store alias, when it can be opened (R1).

    ``...\\Microsoft\\WindowsApps\\python.exe`` is a reparse point into the Store package; the
    real interpreter behind it is one less thing to fail inside the sandbox.  When the target
    cannot be opened, the alias stays — it works for its own user.
    """
    if not any(part.lower() == "windowsapps" for part in path.parts):
        return path
    try:
        target = path.resolve()
    except OSError:
        return path
    if target != path and _openable(target):
        return target
    return path


def _install_hint(name: str) -> str:
    what = _INSTALL_WHAT.get(name.lower())
    gone = f"{name} was found on PATH but the system cannot open it: it is a Store alias of an install that is gone."
    return f"{gone} {what}" if what else f"{gone} Put a real {name} on PATH, or install {name}."


def windows_program(cmd: List[str], environ: Optional[Mapping[str, str]] = None) -> List[str]:
    """*cmd* with the whole path of its program.

    Unlike ``shutil.which`` and ``CreateProcess``, never looks in the current folder: a project
    must not replace ``npm`` or ``git``.  A dead Store alias is passed by and a live one yields
    to the real program behind it (R1); when the dead alias is the only copy, a ``RuntimeError``
    says what to install.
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
    found, dead = _in_folders(cmd[0], folders, endings)
    if found is None:
        git, _dead = _in_folders("git", folders, (".exe",))
        # <Git>/cmd/git.exe, <Git>/bin/git.exe or <Git>/mingw64/bin/git.exe
        homes = list(git.parents)[1:3] if git and cmd[0] not in _NOT_FROM_GIT else []
        found, dead_git = _in_folders(cmd[0], [home / "usr" / "bin" for home in homes], (".exe",))
        dead = dead or dead_git
    if found is None:
        if dead:
            raise RuntimeError(_install_hint(cmd[0]))
        return cmd
    if found.suffix.lower() in (".cmd", ".bat"):
        _check_batch_arguments(cmd[0], cmd[1:])
    return [str(_behind_alias(found)), *cmd[1:]]


def trusted_program(name: str) -> str:
    """The whole path of *name* on ``PATH``; never a file of the current folder."""
    if os.name == "nt":
        return windows_program([name])[0]
    found = shutil.which(name, path=os.pathsep.join(map(str, _search_folders(os.environ))))
    return found or name


#: Windows then starts a program that is given by its name only from ``PATH``.
ONLY_FROM_PATH = "NoDefaultCurrentDirectoryInExePath"


def never_from_the_current_folder() -> None:
    """Windows looks in the current folder first, and that is the project: its
    ``git.exe`` would run whenever CodingAgent asks git something.  The commands
    of the user's shell keep the rule of Windows (``_scrub_sandbox_env``)."""
    if os.name == "nt":
        os.environ[ONLY_FROM_PATH] = "1"


__all__ = ["ONLY_FROM_PATH", "never_from_the_current_folder", "trusted_program", "windows_program"]
