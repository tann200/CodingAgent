"""Read-only, bounded public text resources for the stdio MCP server."""

import os
import stat
from contextlib import ExitStack
from pathlib import Path

from src.core.security.redaction import redact_secrets
from src.tools._workspace_guard import check_file_safety

_SKIP = {".git", "__pycache__", ".venv", "node_modules", ".codingagent", ".agent-context"}
_MAX_BYTES = 256 * 1024


def _admitted(base: Path, relative: Path) -> bool:
    return bool(
        base.is_absolute() and base.parent != base and relative.parts
        and not relative.is_absolute() and len(relative.parts) <= 8
        and all(p != ".." and p.casefold() not in _SKIP for p in relative.parts)
        and check_file_safety(relative, workdir=base) is None
    )


def list_resources(base: Path) -> list[dict[str, str]]:
    resources = []
    if base.parent == base:
        return []
    for root, dirs, files in os.walk(base, followlinks=False):
        folder = Path(root)
        dirs[:] = sorted(d for d in dirs if _admitted(base, (folder / d).relative_to(base))
                         and not (folder / d).is_symlink())
        for name in sorted(files):
            path = folder / name
            rel = path.relative_to(base)
            if not _admitted(base, rel):
                continue
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= _MAX_BYTES:
                label = rel.as_posix()
                if redact_secrets(label) != label:
                    continue
                resources.append({"uri": f"file://{label}", "name": label, "mimeType": "text/plain"})
                if len(resources) == 200:
                    return resources
    return resources


def read_resource(base: Path, relative: Path) -> str:
    if not _admitted(base, relative) or redact_secrets(str(relative)) != str(relative):
        raise ValueError("Unavailable resource")
    # Anchor every lookup at the directory already opened. If the OS cannot
    # enforce no-follow semantics, refuse the read rather than racing resolve/open.
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("Unavailable resource")
    with ExitStack() as stack:
        try:
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(base, directory_flags)
            stack.callback(os.close, directory)
            for part in relative.parts[:-1]:
                directory = os.open(part, directory_flags, dir_fd=directory)
                stack.callback(os.close, directory)
            fd = os.open(
                relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
            with os.fdopen(fd, "rb") as resource:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_size > _MAX_BYTES
                ):
                    raise ValueError("Unavailable resource")
                data = resource.read(_MAX_BYTES + 1)
        except OSError as exc:
            raise ValueError("Unavailable resource") from exc
    if len(data) > _MAX_BYTES or b"\0" in data:
        raise ValueError("Unavailable resource")
    return redact_secrets(data.decode("utf-8"))
