"""What a build leaves behind is no change of the code (FA26-59).

``dotnet run`` fills ``bin/`` and ``obj/``, ``gcc`` writes a program.  These files used to
count as edits of the run.  The security scan cannot read them, so it failed, and correct work
was undone.  ``target/``, ``build/`` and ``dist/`` were already left out; this adds the other
stacks.  A file that git tracks always counts.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from src.tools.windows_programs import trusted_program

#: Folders that only tools write.
_FOLDERS = frozenset({
    ".next", ".nuxt", ".svelte-kit", ".angular", ".turbo", ".parcel-cache", ".gradle", ".vs", ".godot", ".dart_tool",
    ".tox", ".nox", ".nyc_output", "htmlcov", "CMakeFiles", "DerivedData",
})
_PROJECTS = ("*.csproj", "*.fsproj", "*.vbproj", "*.vcxproj")
#: How compiled files begin: Linux, Windows, macOS, static library, Java class, WebAssembly, debug symbols.
_COMPILED = (
    b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"!<arch>\n", b"\0asm", b"BSJB",
    b"Microsoft C/C++ MSF",
)
#: CMake can build inside the source folder, so a source file there always counts.
_SOURCES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".cs", ".py", ".js", ".ts", ".go", ".rs", ".java", ".kt", ".sh", ".ps1", ".bat", ".cmd", ".rb", ".php", ".lua", ".gd", ".env"})
_OBJECT_FILES = frozenset({".o", ".obj", ".pyc", ".class", ".ilk", ".exp"})


def _in_build_folder(root: Path, path: Path, known: Dict[Tuple[Path, bool], bool]) -> bool:
    try:
        parts = path.relative_to(root).parts[:-1]
    except ValueError:
        return False
    folder = root
    for name in parts:
        parent, folder = folder, folder / name
        key = (folder, path.suffix.lower() in _SOURCES or path.name.startswith(".env"))
        if key not in known:
            known[key] = (
                name in _FOLDERS
                or name.endswith(".egg-info")
                or (name.lower() in ("bin", "obj") and any(next(parent.glob(pattern), None) for pattern in _PROJECTS))
                or (not key[1] and (folder / "CMakeCache.txt").is_file())
            )
        if known[key]:
            return True
    return False


_CACHES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})


def is_build_folder(root: Path, folder: Path) -> bool:
    """*folder* in *root* holds only what tools make again, and git tracks none of it."""
    if folder == root or not folder.is_relative_to(root):
        return False
    if folder.name not in _CACHES and not _in_build_folder(root, folder / "x", {}):
        return False
    return not any(path.is_relative_to(folder) for path in _tracked(root, [folder]))


def _is_compiled(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            start = stream.read(24)
    except OSError:
        return False
    # Text never holds a zero byte, so a renamed source file does not pass as an object file.
    return start.startswith(_COMPILED) and b"\0" in start or (path.suffix.lower() in _OBJECT_FILES and b"\0" in start)


def _tracked(root: Path, paths: Sequence[Path]) -> set[Path]:
    """Those of *paths* that git tracks; all of them when git does not answer in a repository."""
    if not any((folder / ".git").exists() for folder in (root, *root.parents)):
        return set()
    try:
        done = subprocess.run([trusted_program("git"), "ls-files", "-z"], cwd=root, capture_output=True, timeout=20)  # noqa: S603 -- fixed arguments, no shell
    except (OSError, subprocess.TimeoutExpired):
        return set(paths)
    if done.returncode != 0:
        return set(paths)
    return {root / name for name in done.stdout.decode("utf-8", errors="replace").split("\0") if name}


def without_build_output(workdir: str, changed: List[str]) -> List[str]:
    """*changed* (resolved paths) without the files that a build made."""
    root = Path(workdir).resolve()
    known: Dict[Tuple[Path, bool], bool] = {}
    made = [path for path in map(Path, changed) if path.is_relative_to(root) and (_in_build_folder(root, path, known) or _is_compiled(path))]
    if not made:
        return changed
    left_out = {str(path) for path in set(made) - _tracked(root, made)}
    return [name for name in changed if str(Path(name)) not in left_out]


__all__ = ["is_build_folder", "without_build_output"]
