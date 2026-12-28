"""Formatting after an edit follows the project (FA26-76).

A formatter rewrites the whole file.  In a project that does not use it, or in a file that
was not formatted before, a one-line edit then changed lines all over the file of the user.
So it runs only when the project uses it, and only on files that were already in its form.
The text goes through the formatter's input, so no cache folder is left in the project.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_PRETTIER = frozenset({".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"})
_RUFF = ["ruff", "format", "--quiet", "--no-cache", "--stdin-filename", "{file}", "-"]
_BLACK = ["black", "--quiet", "--stdin-filename", "{file}", "-"]
_MOST_LEVELS = 12
KNOWN = _PRETTIER | {".py", ".go", ".rs"}


def formatter_of(path: Path) -> Optional[List[str]]:
    """The command of the formatter that the project of *path* uses, or None."""
    suffix = path.suffix.lower()
    if suffix == ".go":  # one official form, no settings
        return ["gofmt"]
    if suffix == ".rs":
        return ["rustfmt", "--edition", "2021"]
    if suffix != ".py" and suffix not in _PRETTIER:
        return None
    for folder in list(path.resolve().parents)[:_MOST_LEVELS]:
        found = _python(folder) if suffix == ".py" else _javascript(folder)
        if found:
            return found
        if (folder / ".git").exists():
            break
    return None


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        return ""


def _python(folder: Path) -> Optional[List[str]]:
    project, hooks = _text(folder / "pyproject.toml"), _text(folder / ".pre-commit-config.yaml")
    if "[tool.black]" in project or "id: black" in hooks:
        return _BLACK
    # Many projects use ruff only for its checks; the clean-file rule covers those.
    if "[tool.ruff" in project or "id: ruff-format" in hooks or any((folder / n).is_file() for n in ("ruff.toml", ".ruff.toml")):
        return _RUFF
    return None


def _javascript(folder: Path) -> Optional[List[str]]:
    names = [*folder.glob(".prettierrc*"), *folder.glob("prettier.config.*")]
    if names or '"prettier"' in _text(folder / "package.json"):
        return ["prettier", "--stdin-filepath", "{file}"]
    return None


def _formatted(command: List[str], path: Path, text: str) -> Optional[str]:
    from src.tools.verification_tools import _run_subprocess

    program = shutil.which(command[0])
    if program is None:
        return None
    words = [program, *(word.replace("{file}", str(path)) for word in command[1:])]
    done = _run_subprocess(words, cwd=path.parent, input=text, capture_output=True, text=True, encoding="utf-8", timeout=30)
    return str(done.stdout) if done.returncode == 0 else None


def _plain(text: str) -> str:
    return text.replace("\r\n", "\n")


def format_after_edit(path: str, before: str) -> Dict[str, Any]:
    """Format the file at *path*, whose content was *before*; empty for a new file."""
    target = Path(path)
    status, command = _allowed(target, before)
    if command is None:
        return {"status": "skipped", "reason": status}
    raw = target.read_bytes().decode("utf-8")
    result = _formatted(command, target, _plain(raw))
    if not result:
        return {"status": "error", "formatter": command[0]}
    result = _plain(result)
    if result != _plain(raw):
        target.write_bytes((result.replace("\n", "\r\n") if "\r\n" in raw else result).encode("utf-8"))
    return {"status": "ok", "formatter": command[0]}


def _allowed(path: Path, before: str) -> Tuple[str, Optional[List[str]]]:
    command = formatter_of(path)
    if command is None:
        return "the project uses no formatter for this file", None
    if before.strip() and _formatted(command, path, _plain(before)) != _plain(before):
        return "the file was not formatted before", None
    return "", command


__all__ = ["KNOWN", "format_after_edit", "formatter_of"]
