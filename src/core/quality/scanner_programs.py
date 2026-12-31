"""Where an installed scanner lives, so the sandbox can show it (D6).

The sandbox shows the project and the folders of the system.  ``pipx``,
``pip --user``, ``go install`` and ``nvm`` put programs below the home folder,
where the sandbox sees nothing: the scanner was "not installed" although it
is.  Only the folders of the program are shown, read-only, never the home
folder or ``~/.local`` as a whole: there are keys and tokens in them.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple

_SYSTEM = ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/opt")


def _in_the_system(path: Path) -> bool:
    return any(path == Path(base) or Path(base) in path.parents for base in _SYSTEM)


def _interpreter(program: Path) -> str:
    """The program of the first line of a script: ``#!/home/a/venv/bin/python``."""
    try:
        with program.open("rb") as handle:
            line = handle.readline(300)
    except OSError:
        return ""
    if not line.startswith(b"#!"):
        return ""
    words = line[2:].decode("utf-8", "replace").split()
    return words[0] if words and os.path.isabs(words[0]) else ""


def _folders(program: Path) -> List[Path]:
    """The folders that belong to *program* alone."""
    if _in_the_system(program) or not program.is_file():
        return []
    root = program.parent.parent
    home = Path.home()
    if root in (home, home / ".local", Path(root.anchor)) or root in home.parents:
        # Shared with everything else of the user: the file and its packages only.
        packages = root / "lib"
        return [program, packages] if root == home / ".local" and packages.is_dir() else [program]
    return [root]


def visible(program: str) -> Tuple[str, List[str]]:
    """``(the program to start, the folders the sandbox has to show for it)``."""
    path = Path(program)
    if os.name == "nt" or not path.is_absolute():
        return program, []
    shown = _folders(path)
    real = path.resolve()
    if path in shown and path.is_symlink():
        # ``~/.local/bin/semgrep`` points into the folder of pipx.
        program, shown = str(real), []
    for other in (real, Path(_interpreter(real) or real), Path(_interpreter(real) or real).resolve()):
        shown += [folder for folder in _folders(other) if folder not in shown]
    return program, [str(folder) for folder in shown]


__all__ = ["visible"]
