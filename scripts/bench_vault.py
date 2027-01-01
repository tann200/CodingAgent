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
from typing import Dict, Iterator, List, Optional, Tuple

STORE_DIRNAME = "ca-bench-store"
# Holds no answers (editable install) and is large: stays where it is, at any
# depth.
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
            root = _os_path(path)
            if os.path.isdir(root):
                _pack(tar, root, "d")
            else:
                _add(tar, root, "f")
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
            failed = self._extract(path)
            if failed:
                raise OSError(f"cannot open packed files: {failed[:3]}")
        try:
            yield path
        finally:
            if archived:
                self._delete(path)

    def restore_all(self) -> List[str]:
        """Put everything back; returns what could not be restored.

        One bad file or archive never stops the rest.  Its archive stays in
        the store, so nothing is lost and a later start tries again.
        """
        failed: List[str] = []
        for key in list(self._index):
            try:
                problems = self._extract(Path(key))
            except Exception as exc:  # damaged archive: any reader error
                problems = [f"{key}: {type(exc).__name__}: {exc}"]
            if problems:
                failed += problems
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

    def _extract(self, path: Path) -> List[str]:
        """Write the archive of *path* back; returns the files that failed."""
        root = _os_path(path)
        failed: List[str] = []
        folders: List[Tuple[str, tarfile.TarInfo]] = []
        with tarfile.open(self.store / self._index[str(path)], "r:gz") as tar:
            for member in tar:
                try:
                    target = _member_target(root, member.name)
                    if member.isdir():
                        os.makedirs(target, exist_ok=True)
                        folders.append((target, member))
                    else:
                        _write_member(tar, member, root, target)
                except (OSError, ValueError, KeyError) as exc:
                    failed.append(f"{path}: {member.name}: {type(exc).__name__}: {exc}")
        for target, member in reversed(folders):  # last: read-only folders
            with contextlib.suppress(OSError):
                os.chmod(target, member.mode & 0o777)
                os.utime(target, (member.mtime, member.mtime))
        return failed

    def _delete(self, path: Path) -> None:
        """Delete *path* except its venvs; remember what is still readable."""
        root = _os_path(path)
        for attempt in range(5):  # Windows: a killed agent can hold handles
            if not _remove(root):
                return
            time.sleep(0.5 * (attempt + 1))
        self.not_hidden.append(str(path))


def _os_path(path: Path) -> str:
    """Absolute path; on Windows in the form that takes any file name.

    Agents create files such as ``nul`` (``> nul`` in a POSIX shell).  Without
    the prefix, Windows opens the device of that name instead of the file.
    """
    full = os.path.abspath(path)
    if os.name != "nt" or full.startswith("\\\\?\\"):
        return full
    if full.startswith("\\\\"):
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


def _stays(entry: "os.DirEntry[str]") -> bool:
    return entry.name == KEEP_IN_PLACE and entry.is_dir(follow_symlinks=False)


def _pack(tar: tarfile.TarFile, folder: str, name: str) -> None:
    """Add *folder* without its venvs (at any depth)."""
    tar.addfile(tar.gettarinfo(folder, arcname=name))
    with os.scandir(folder) as found:
        entries = sorted(found, key=lambda entry: entry.name)
    for entry in entries:
        if _stays(entry):
            continue
        if entry.is_dir(follow_symlinks=False):
            _pack(tar, entry.path, f"{name}/{entry.name}")
        else:
            _add(tar, entry.path, f"{name}/{entry.name}")


def _add(tar: tarfile.TarFile, source: str, name: str) -> None:
    """Add one file.  Hard links become full copies: uv links files between
    venvs, and the other name may not be in this archive."""
    info = tar.gettarinfo(source, arcname=name)
    if info.issym():
        tar.addfile(info)
        return
    with open(source, "rb") as handle:
        info.type, info.linkname = tarfile.REGTYPE, ""
        info.size = os.fstat(handle.fileno()).st_size
        tar.addfile(info, handle)


def _member_target(root: str, name: str) -> str:
    """Where a member belongs: "f" is the file itself, "d/..." is below it."""
    first, *parts = name.split("/")
    if first not in ("f", "d") or (first == "f" and parts):
        raise ValueError("unknown member")
    if any(part in ("", ".", "..") or os.sep in part for part in parts):
        raise ValueError("unsafe member name")
    return os.path.join(root, *parts)


def _write_member(
    tar: tarfile.TarFile, member: tarfile.TarInfo, root: str, target: str
) -> None:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.lexists(target):
        os.chmod(os.path.dirname(target), 0o700)
        if not os.path.islink(target):
            os.chmod(target, 0o600)
        os.unlink(target)
    if member.issym():
        os.symlink(member.linkname, target)
        return
    if member.islnk():  # archive written before hard links became copies
        shutil.copy2(_member_target(root, member.linkname), target)
        return
    source = tar.extractfile(member)
    if source is None:
        raise ValueError("not a regular file")
    with open(target, "wb") as handle:
        shutil.copyfileobj(source, handle)
    os.chmod(target, member.mode & 0o777)
    os.utime(target, (member.mtime, member.mtime))


def _remove(target: str) -> bool:
    """Delete *target* but keep venvs; True when something else is left."""
    if not os.path.lexists(target):
        return False
    if os.path.islink(target) or not os.path.isdir(target):
        for _ in range(2):
            with contextlib.suppress(OSError):
                os.unlink(target)
                return False
            with contextlib.suppress(OSError):
                os.chmod(target, 0o600)  # read-only files (Windows)
        return os.path.lexists(target)
    with contextlib.suppress(OSError):
        os.chmod(target, 0o700)
    left = keep = False
    try:
        with os.scandir(target) as found:
            entries = list(found)
    except OSError:
        return True
    for entry in entries:
        if _stays(entry):
            keep = True
        elif _remove(entry.path):
            left = True
        elif os.path.lexists(entry.path):
            keep = True  # a folder that holds a venv
    if not left and not keep:
        try:
            os.rmdir(target)
        except OSError:
            return True
    return left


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
        hits.append(line.strip())
    return hits


_SHELL_ENTRIES = frozenset({".venv"})


def _carried_nothing(path: Path) -> bool:
    """True when *path* carries no readable content: it is absent, empty,
    or an empty ``.venv`` shell.

    ``AnswerVault.hide`` archives a finished cell's content and keeps its
    venvs, so a completed sibling sits on disk as a shell with nothing
    readable inside it; an agent's own exploration (or a race between the
    command and the scan) can leave an empty directory.  Both read nothing.
    """
    if not path.exists():
        return True
    try:
        with os.scandir(path) as found:
            return all(entry.name in _SHELL_ENTRIES for entry in found)
    except OSError:
        return False  # unreadable: cannot prove it carried nothing


def hit_references_missing_sibling(hit: str, own_cell: str,
                                   workspace_base: Optional[Path]) -> bool:
    """True when *hit* only references sibling cell directories under
    *workspace_base* that carried no content (and quotes no answer marker).

    SM-3 2027-01-01: the run journal records a tool call's command but not
    its result, so ``scan_log_for_foreign_files`` cannot apply its "printed
    nothing" rule to journal lines.  A bench agent that ``ls``'d a sibling
    the vault had packed away -- or that was not yet created -- saw "No such
    file": the reference carried no content, yet the scan counted it.  The
    vault guarantees the inference: a finished cell's workspace is hidden
    right after the cell, so at scan time an absent sibling directory means
    the agent could not have read it.  The rerun of the same day added the
    rest of the shapes: ``hide()`` keeps each finished cell's venv, so a
    sibling can exist on disk as an empty ``.venv`` shell -- and an agent's
    own exploration can create an empty directory -- both read nothing
    either.  Lines that quote an answer marker keep their hit (conservative):
    a marker line carries content, and its path may live outside the
    workspace base.  A sibling carrying content beside its venv keeps the
    hit too: it may have been read.
    """
    if workspace_base is None:
        return False
    if any(marker in hit for marker in _ANSWER_MARKERS):
        return False
    names = [name for name in _CELL_NAME.findall(hit)
             if name.lower() != own_cell.lower()]
    if not names:
        return False
    return all(_carried_nothing(workspace_base / name) for name in names)


__all__ = [
    "AnswerVault", "KEEP_IN_PLACE", "STORE_DIRNAME", "default_store",
    "hit_references_missing_sibling", "scan_log_for_foreign_files",
]
