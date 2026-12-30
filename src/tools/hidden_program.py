"""A program that is installed, but in a folder that the sandbox does not show (TUI-31)."""

from __future__ import annotations

import subprocess
from typing import Any


def say_not_visible(result: "subprocess.CompletedProcess[Any]", program: str) -> None:
    """bwrap ends with 1 then, like a check that found something.  127 is the
    usual number for "no such program", and what macOS gets here too."""
    words = result.stderr or ""
    if isinstance(words, bytes):
        words = words.decode(errors="replace")
    if result.returncode == 1 and words.startswith(f"bwrap: execvp {program}: "):
        result.returncode = 127


def program_not_visible(proc: Any) -> bool:
    """Whether the check did not run because of that.  A script of the project
    that itself ends with 127 is no such case."""
    words = str(getattr(proc, "stderr", "") or "")
    return getattr(proc, "returncode", 0) == 127 and words.startswith(("bwrap: execvp ", "sandbox-exec: execvp()"))


__all__ = ["program_not_visible", "say_not_visible"]
