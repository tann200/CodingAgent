"""repo_read_tools — read-only repository analysis tools.

Provides:
- ``find_symbol`` (@tool) — indexed + AST fallback symbol lookup
- ``read_tool_output`` (@tool) — paginated access to evicted tool outputs
- ``find_references`` — word-boundary reference lookup over indexed files
- ``repo_overview`` / ``find_files`` — lightweight read-only workspace inspection helpers
- ``analyze_repository`` — re-exported from ``src.tools._repo_analyzer``
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.tools._path_utils import safe_resolve as _safe_resolve
from src.tools._tool import tool, PermissionKind
from src.tools.tools_config import agent_context_path

# ---- Constants ----

# Directories always excluded from the walk / analysis
_EXCLUDE_DIRS: frozenset[str] = frozenset({
    ".venv", "venv", "__pycache__", ".git", "node_modules",
    ".mypy_cache", ".pytest_cache", "dist", "build", "target",
    ".tox", ".eggs", "*.egg-info", ".cache", ".idea", ".DS_Store",
})

# Files that indicate project type
_MANIFEST_FILES: tuple[str, ...] = (
    "package.json", "pyproject.toml", "setup.py", "setup.cfg",
    "Cargo.toml", "go.mod", "pom.xml", "build.gradle",
    "Makefile", "CMakeLists.txt", "requirements.txt",
    "Pipfile", "poetry.lock",
)

# TASK-17: Repo-scale glob limit — higher than the file_tools.glob limit (500)
# because repo-wide searches legitimately return tens of thousands of paths.
MAX_GLOB_RESULTS = 10_000

# ---- repo_overview helpers ----


def _walk_tree(
    root: Path,
    max_depth: int,
    max_files: int,
) -> List[Dict[str, Any]]:
    """Walk the directory tree and return a flat list of entry dicts."""
    entries: List[Dict[str, Any]] = []

    def _recurse(path: Path, depth: int) -> None:
        if depth > max_depth or len(entries) >= max_files:
            return
        try:
            children = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except PermissionError:
            return

        for child in children:
            if len(entries) >= max_files:
                break
            name = child.name
            # Skip excluded directories
            if child.is_dir() and name in _EXCLUDE_DIRS:
                continue
            rel = child.relative_to(root).as_posix()
            entry: Dict[str, Any] = {
                "path": rel,
                "type": "dir" if child.is_dir() else "file",
                "depth": depth,
            }
            if child.is_file():
                try:
                    entry["size"] = child.stat().st_size
                except OSError:
                    entry["size"] = -1
            entries.append(entry)
            if child.is_dir():
                _recurse(child, depth + 1)

    _recurse(root, 1)
    return entries


def _detect_project_type(root: Path) -> List[str]:
    """Return a list of detected project-type labels."""
    labels: List[str] = []
    for manifest in _MANIFEST_FILES:
        if (root / manifest).exists():
            labels.append(manifest)
    return labels


def repo_overview(
    workdir: Optional[str] = None,
    max_depth: int = 3,
    max_files: int = 200,
) -> Dict[str, Any]:
    """Return a lightweight directory tree and project metadata for *workdir*.

    Args:
        workdir: Root directory to inspect.  Defaults to the current working
            directory when omitted.
        max_depth: Maximum directory depth to traverse (default 3).
        max_files: Maximum total entries to include (default 200).

    Returns:
        A dict with keys:
          - ``root``: absolute path of the inspected directory
          - ``entries``: list of ``{path, type, depth[, size]}`` dicts
          - ``truncated``: True when the file cap was hit
          - ``manifests``: list of detected manifest/config filenames
          - ``total_entries``: count of entries before truncation cap
    """
    root = Path(workdir).resolve() if workdir else Path.cwd()
    if not root.is_dir():
        return {
            "ok": False,
            "error": f"Directory not found: {root}",
            "root": str(root),
            "entries": [],
            "truncated": False,
            "manifests": [],
        }

    entries = _walk_tree(root, max_depth=max_depth, max_files=max_files)
    manifests = _detect_project_type(root)

    return {
        "ok": True,
        "root": str(root),
        "entries": entries,
        "truncated": len(entries) >= max_files,
        "manifests": manifests,
        "total_entries": len(entries),
    }


# ---- repo_tools: internal & read-only helpers ----


def find_files(pattern: str, workdir: str) -> Dict[str, Any]:
    """Find files in the repository matching a glob pattern.

    Supports ** for recursive matching.  Returns up to MAX_GLOB_RESULTS (10 000)
    matches.  When truncated, the result includes ``truncated: True`` and
    ``total_found`` so callers know how many results were omitted.

    Returns::

        {"status": "ok", "files": [...], "truncated": bool, "total_found": int}
    """
    try:
        base = Path(workdir).resolve()
        # Reject patterns that would escape the working directory
        if ".." in pattern:
            return {
                "status": "error",
                "error": (
                    "Pattern must not contain '..'. "
                    "Path traversal outside the working directory is not allowed."
                ),
            }
        if "**" in pattern:
            raw = base.glob(pattern)
        else:
            raw = base.rglob(pattern)

        files: list[str] = []
        for p in raw:
            if not p.is_file():
                continue
            try:
                rel = p.resolve().relative_to(base).as_posix()
                files.append(rel)
            except ValueError:
                continue  # resolved outside base — skip

        total_found = len(files)
        truncated = total_found > MAX_GLOB_RESULTS
        files = sorted(files)[:MAX_GLOB_RESULTS]
        return {
            "status": "ok",
            "files": files,
            "truncated": truncated,
            "total_found": total_found,
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


@tool(tags=["coding"], permission_kind=PermissionKind.LSP_READ)
def find_symbol(name: str, workdir: str) -> Dict[str, Any]:
    """
    Finds a symbol (class or function) by its exact name.
    """
    import json

    index_path = agent_context_path(Path(workdir)) / "repo_index.json"
    if not index_path.exists():
        # In-memory AST fallback (works in --private mode and fresh repos without disk index)
        import ast
        from src.core.security.redaction import is_secret_path

        base = Path(workdir).resolve()
        results: list[dict[str, Any]] = []
        for py_file in base.rglob("*.py"):
            if any(part in {".git", ".venv", "venv", "node_modules", "__pycache__"} for part in py_file.parts):
                continue
            if py_file.is_symlink() or is_secret_path(py_file):
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
                rel = py_file.resolve().relative_to(base).as_posix()
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
                        results.append({
                            "symbol_name": node.name,
                            "symbol_type": "class" if isinstance(node, ast.ClassDef) else "function",
                            "file_path": rel,
                            "start_line": getattr(node, "lineno", 1),
                        })
            except Exception:
                continue
        return {"status": "ok", "results": results, "source": "ast_fallback"}

    with open(index_path, "r", encoding="utf-8") as f:
        repo_index = json.load(f)

    results = [s for s in repo_index["symbols"] if s["symbol_name"] == name]
    return {"status": "ok", "results": results}


def find_references(name: str, workdir: str) -> Dict[str, Any]:
    """Find references to a symbol by scanning indexed files for its name, with line numbers and snippets."""
    return first_references(name, workdir, 0)


def first_references(name: str, workdir: str, limit: int) -> Dict[str, Any]:
    """
    Find references to a symbol by scanning indexed files for occurrences of the symbol name.
    Uses word-boundary matching to avoid false positives (e.g. 'run' won't match 'running').
    Returns per-match line numbers and snippets. Stops after *limit* matches; 0 means all.
    """
    try:
        base = Path(workdir)
        index_path = agent_context_path(base) / "repo_index.json"
        if not index_path.exists():
            return {
                "status": "error",
                "error": "Repo index not found. Use `grep` or `lsp(action='references')` instead.",
            }
        with open(index_path, "r", encoding="utf-8") as f:
            repo_index = json.load(f)
        files = [f.get("path") for f in repo_index.get("files", [])]
        refs: list[Dict[str, Any]] = []
        pattern = re.compile(r"\b" + re.escape(name) + r"\b")
        from src.core.security.redaction import is_secret_path, redact_secrets

        for rel in files:
            if limit and len(refs) >= limit:
                break
            try:
                p = _safe_resolve(str(rel), base)
            except PermissionError:
                continue
            if is_secret_path(p):
                continue
            try:
                text = p.read_text(encoding="utf-8")
                lines = text.splitlines()
                for line_num, line in enumerate(lines, 1):
                    for m in pattern.finditer(line):
                        col = m.start() + 1
                        refs.append(
                            {
                                "file": str(rel),
                                "line": line_num,
                                "col": col,
                                "snippet": redact_secrets(line.strip()),
                            }
                        )
            except Exception:
                continue
        return {"status": "ok", "results": refs}
    except Exception as e:
        return {"status": "error", "error": str(e)}


# ---- repo_analysis_tools (extracted to _repo_analyzer.py; re-exported for compat) ----
from src.tools._repo_analyzer import (  # noqa: E402,F401
    _analyze_file,
    _analyze_go_files,
    _analyze_js_ts_files,
    _analyze_python_file,
    _analyze_python_files,
    _analyze_rust_files,
    analyze_repository,
)


@tool(
    side_effects=[],
    tags=["repo", "coding", "debug", "review", "planning"],
    permission_kind=PermissionKind.READ_FILE,
)
def read_tool_output(
    handle: str,
    offset: int = 0,
    limit: int = 8000,
) -> Dict[str, Any]:
    """Read a slice of raw (secret-redacted) tool output stored under *handle* (e.g. 'out_1')."""
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
    except Exception:
        orch = None

    if orch is None:
        return {
            "status": "error",
            "error": "No active session tool-output store is bound for this call.",
            "recoverable": True,
        }

    from src.core.orchestration.tool_output_reducer import get_or_create_output_store

    store = get_or_create_output_store(orch)
    if store is None:
        return {
            "status": "error",
            "error": "Tool-output store unavailable.",
            "recoverable": True,
        }
    return store.read(handle, offset=offset, limit=limit)
