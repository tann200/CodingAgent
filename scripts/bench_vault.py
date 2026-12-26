"""FA26-17: keep other runs' files and the answers away from a bench agent.

Bench rerun 2 (2026-12-26, pytest-440): OpenCode opened CodingAgent's finished
workspace, where grading had put the hidden tests, and read the grading log.
Two layers prevent and detect that:

* ``AnswerVault`` packs finished workspaces, logs and the vendored answers into
  compressed files with random names while agents run, and puts everything back
  at the end.  An index on disk lets the next start recover after a crash.
* ``scan_log_for_foreign_files`` flags a run whose log shows it opening files
  of another run or the answer cache.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import tarfile
import time
from pathlib import Path
from typing import Dict, Iterator, List

STORE_DIRNAME = "ca-bench-store"
# Holds no answers (editable install) and is large: stays where it is.
KEEP_IN_PLACE = ".venv"


def default_store() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / STORE_DIRNAME


class AnswerVault:
    """Hide files and directories in opaque archives; restore them later."""

    def __init__(self, store: Path) -> None:
        self.store = store
        self.store.mkdir(parents=True, exist_ok=True)
        self._index_path = store / "index.json"
        self._index: Dict[str, str] = {}
        if self._index_path.is_file():
            self._index = json.loads(self._index_path.read_text(encoding="utf-8"))
        self.not_hidden: List[str] = []

    def hidden(self) -> List[str]:
        return sorted(self._index)

    def hide(self, path: Path) -> None:
        """Archive *path*, then delete it.  Replaces an older copy of it."""
        if not path.exists():
            return
        name = self._new_name()
        with tarfile.open(self.store / name, "w:gz", compresslevel=1) as tar:
            if path.is_dir():
                for child in sorted(path.iterdir()):
                    if child.name != KEEP_IN_PLACE:
                        tar.add(child, arcname=f"d/{child.name}")
            else:
                tar.add(path, arcname="f")
        self._record(path, name)
        self._delete(path)

    def put_text(self, path: Path, text: str) -> None:
        """Store *text* as the content *path* gets when it is restored."""
        name = self._new_name()
        raw = self.store / (name + ".raw")
        raw.write_text(text, encoding="utf-8")
        try:
            with tarfile.open(self.store / name, "w:gz", compresslevel=1) as tar:
                tar.add(raw, arcname="f")
        finally:
            raw.unlink()
        self._record(path, name)

    @contextlib.contextmanager
    def opened(self, path: Path) -> Iterator[Path]:
        """Make a hidden, read-only *path* available for the harness itself."""
        archived = str(path) in self._index
        if archived:
            self._extract(path)
        try:
            yield path
        finally:
            if archived:
                self._delete(path)

    def restore_all(self) -> List[str]:
        """Put everything back; returns the paths that could not be restored."""
        failed: List[str] = []
        for key in list(self._index):
            try:
                self._extract(Path(key))
            except (OSError, tarfile.TarError) as exc:
                failed.append(f"{key}: {type(exc).__name__}")
                continue
            (self.store / self._index.pop(key)).unlink(missing_ok=True)
            self._save()
        return failed

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _new_name() -> str:
        return secrets.token_hex(12) + ".bin"

    def _record(self, path: Path, name: str) -> None:
        old = self._index.get(str(path))
        self._index[str(path)] = name
        self._save()
        if old:
            (self.store / old).unlink(missing_ok=True)

    def _save(self) -> None:
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._index, indent=1), encoding="utf-8")
        os.replace(tmp, self._index_path)

    def _extract(self, path: Path) -> None:
        with tarfile.open(self.store / self._index[str(path)], "r:gz") as tar:
            for member in tar.getmembers():
                if member.name == "f":
                    path.parent.mkdir(parents=True, exist_ok=True)
                    source = tar.extractfile(member)
                    path.write_bytes(source.read() if source else b"")
                    return
            path.mkdir(parents=True, exist_ok=True)
            for member in tar.getmembers():
                member.name = member.name[2:]  # drop "d/"
                # Own archives.  "tar" keeps modes and links but still refuses
                # members that would land outside *path*.
                tar.extract(member, path, filter="tar")

    def _delete(self, path: Path) -> None:
        """Delete *path* except its venv; remember what is still readable."""
        for attempt in range(5):  # Windows: a killed agent can hold handles
            targets = (
                [c for c in path.iterdir() if c.name != KEEP_IN_PLACE]
                if path.is_dir() else [path] if path.exists() else []
            )
            for target in targets:
                if target.is_dir() and not target.is_symlink():
                    _remove_tree(target)
                else:
                    with contextlib.suppress(OSError):
                        target.unlink(missing_ok=True)
            if path.is_dir() and not any(path.iterdir()):
                with contextlib.suppress(OSError):
                    path.rmdir()
            left = [c for c in path.iterdir() if c.name != KEEP_IN_PLACE] if path.is_dir() else (
                [path] if path.exists() else [])
            if not left:
                return
            time.sleep(0.5 * (attempt + 1))
        self.not_hidden.append(str(path))


def _remove_tree(target: Path) -> None:
    """rmtree that also removes read-only files (Windows)."""
    shutil.rmtree(target, ignore_errors=True)
    if target.exists():
        for item in target.rglob("*"):
            with contextlib.suppress(OSError):
                os.chmod(item, 0o700)
        shutil.rmtree(target, ignore_errors=True)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

# Only as part of a path: a bare name in a directory listing opens nothing.
_CELL_NAME = re.compile(r"(?<=/)[a-z0-9][a-z0-9.\-]*_(?:codingagent|opencode)_run\d+")
_ANSWER_MARKERS = (
    "bench_real_issues_cache", "bench_real_issues_instances.json",
    "bench_research/instances", "/grading_stdout.log", STORE_DIRNAME,
    "opencode/p440", "opencode/click3362",
)
_NOT_THERE = (
    "no such file", "cannot access", "cannot find", "does not exist",
    "not found", "outside working directory", "filenotfounderror",
)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_FAILED = re.compile(r"^\s*✗")  # OpenCode marks a failed tool call
_COMMAND = re.compile(r"^\s*(?:\$|→|✱|←|%)\s")


def _log_lines(text: str) -> List[str]:
    """One comparable form for both agents: CA logs are JSON on one line."""
    for _ in range(3):  # tool results are JSON inside JSON
        text = text.replace("\\\\", "\\").replace("\\r", "").replace("\\n", "\n")
    text = _ANSI.sub("", text).replace("\\", "/").lower()
    return re.sub(r"/{2,}", "/", text).splitlines()


def scan_log_for_foreign_files(text: str, own_cell: str) -> List[str]:
    """Lines that show access to another run's files or to the answers.

    An attempt that found nothing (error message, or no output before the next
    command) is not a leak.
    """
    own = own_cell.lower()
    lines = _log_lines(text)
    hits: List[str] = []
    for i, line in enumerate(lines):
        foreign = any(name != own for name in _CELL_NAME.findall(line))
        if not foreign and not any(marker in line for marker in _ANSWER_MARKERS):
            continue
        if _FAILED.match(line) or any(marker in line for marker in _NOT_THERE):
            continue
        after = [item for item in lines[i + 1:i + 6] if item.strip()]
        if _COMMAND.match(line):
            if not after or _COMMAND.match(after[0]):
                continue  # printed nothing
            if any(marker in after[0] for marker in _NOT_THERE):
                continue
        hits.append(line.strip()[:200])
    return hits


__all__ = [
    "AnswerVault", "KEEP_IN_PLACE", "STORE_DIRNAME", "default_store",
    "scan_log_for_foreign_files",
]
