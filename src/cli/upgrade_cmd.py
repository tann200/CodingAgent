"""``codingagent upgrade``: the newest version in place of this one (TUI-19)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from src.core import releases
from src.core.releases import MAIN, REPOSITORY

_WINDOWS_LINE = 'powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/tann200/CodingAgent/main/install.ps1 | iex"'


def _fetch(url: str) -> bytes:
    import httpx

    answer = httpx.get(url, timeout=60, follow_redirects=True)
    answer.raise_for_status()
    return answer.content


def checked_wheel(version: str, folder: Path) -> Path:
    """Download the package of *version*; raises when it is not the one that was published."""
    name = f"codingagent-{version}-py3-none-any.whl"
    base = f"{REPOSITORY}/releases/download/v{version}"
    sums = _fetch(f"{base}/SHA256SUMS").decode("ascii", "replace")
    wanted = {parts[1].lstrip("*"): parts[0].lower() for line in sums.splitlines() if len(parts := line.split()) == 2}
    package = _fetch(f"{base}/{name}")
    if hashlib.sha256(package).hexdigest() != wanted.get(name):
        raise ValueError("the package is not the one that was published (its SHA-256 sum differs)")
    (folder / name).write_bytes(package)
    return folder / name


def run_upgrade() -> int:
    from src.tools.windows_programs import trusted_program

    installed, how = releases.installed_version(), releases.how_installed()
    print(f"Installed: {installed or 'unknown'}")
    if how == "source":
        print("This CodingAgent runs from a copy of the repository. Update it there: git pull")
        return 0
    try:
        newest = releases.newest_version()
    except Exception as exc:
        print(f"The newest version is not known: github.com does not answer ({type(exc).__name__}). Nothing was changed.", file=sys.stderr)
        return 1
    print(f"Newest:    {newest or 'no release yet, so the current state of the main branch'}")
    if newest and not releases.is_newer(newest, installed):
        print("Nothing to do.")
        return 0
    if how != "uv":
        print(f"It was not installed with uv, so it is not updated from here. With pip: pip install --upgrade {MAIN}")
        return 0
    if os.name == "nt":  # a program cannot be replaced while it runs, and half an install is worse than an old one
        print(f"Windows cannot replace a program that runs. Close every CodingAgent, then run this line:\n\n  {_WINDOWS_LINE}")
        return 0
    with tempfile.TemporaryDirectory(prefix="codingagent-") as folder:
        try:
            source = str(checked_wheel(newest, Path(folder))) if newest else MAIN
            uv = trusted_program("uv")
        except Exception as exc:
            print(f"The update did not work: {exc}. Nothing was changed.", file=sys.stderr)
            return 1
        done = subprocess.run([uv, "tool", "install", "--force", source], cwd=folder, check=False).returncode  # noqa: S603 -- the full path of uv, and a file that was checked
    print("Updated. Windows that are open still run the old version." if done == 0 else "uv could not install it; its message is above.")
    return 0 if done == 0 else 1


__all__ = ["checked_wheel", "run_upgrade"]
