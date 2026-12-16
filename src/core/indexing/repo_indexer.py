import ast
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime

from src.core.security.redaction import is_secret_path

logger = logging.getLogger(__name__)

try:
    from src.tools.tools_config import get_context_dir_name as _get_ctx_dir_name
except Exception:
    def _get_ctx_dir_name() -> str:  # type: ignore[misc]
        return ".codingAgent"

try:
    from src.core.io_utils import atomic_write_json as _atomic_write_json
except Exception:
    _atomic_write_json = None  # type: ignore[assignment]

# Multi-language support
INDEX_VERSION = "3.0"  # Multi-language indexing version
_INDEX_WRITE_LOCK = threading.RLock()

# File extension to language mapping
LANGUAGE_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".swift": "swift",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
}

# Language-specific patterns for function/method detection
LANGUAGE_PATTERNS = {
    "javascript": {
        "function": r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\(|(\w+)\s*:\s*(?:async\s*)?\()",
        "class": r"class\s+(\w+)",
    },
    "typescript": {
        "function": r"(?:function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\(|(\w+)\s*\([^)]*\)\s*(?::\s*\w+)?\s*{)",
        "class": r"class\s+(\w+)",
    },
    "go": {
        "function": r"func\s+(?:\([^)]+\)\s+)?(\w+)\s*\(",
        "struct": r"type\s+(\w+)\s+struct",
    },
    "rust": {
        "function": r"fn\s+(\w+)",
        "struct": r"struct\s+(\w+)",
        "impl": r"impl\s+(?:<[^>]+>\s+)?(\w+)",
    },
    "java": {
        "function": r"(?:public|private|protected)?\s+(?:static\s+)?(?:void|int|String|\w+)\s+(\w+)\s*\(",
        "class": r"class\s+(\w+)",
    },
}


def get_imports(node: ast.Module) -> List[str]:
    imports = []
    for item in node.body:
        if isinstance(item, ast.Import):
            for alias in item.names:
                imports.append(alias.name)
        elif isinstance(item, ast.ImportFrom):
            if item.module:
                for alias in item.names:
                    imports.append(f"{item.module}.{alias.name}")
    return imports


def get_language(path: Path) -> Optional[str]:
    """Get the language for a file based on its extension."""
    ext = path.suffix.lower()
    return LANGUAGE_EXTENSIONS.get(ext)


def parse_file(path: Path) -> Dict[str, Any]:
    """
    Parse a file based on its language.
    For Python, uses AST. For other languages, uses regex patterns.
    """
    language = get_language(path)

    if language == "python":
        return parse_python_file(path)

    if language:
        return parse_with_regex(path, language)

    return {}


def parse_with_regex(path: Path, language: str) -> Dict[str, Any]:
    """
    Parse non-Python files using regex patterns.
    """
    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return {}

    symbols = []
    patterns = LANGUAGE_PATTERNS.get(language, {})

    # Find functions/methods
    func_pattern = patterns.get("function")
    if func_pattern:
        for match in re.finditer(func_pattern, content):
            # Use lastindex to avoid IndexError on patterns with fewer than 3 groups
            name = next(
                (
                    match.group(i)
                    for i in range(1, (match.lastindex or 0) + 1)
                    if match.group(i)
                ),
                None,
            )
            if name:
                symbols.append(
                    {
                        "name": name,
                        "type": "function",
                        "language": language,
                    }
                )

    # Find classes/structs/impls - iterate over all type patterns
    for type_key in ["class", "struct", "impl"]:
        type_pattern = patterns.get(type_key)
        if not type_pattern:
            continue
        for match in re.finditer(type_pattern, content):
            name = match.group(1)
            if name:
                symbols.append(
                    {
                        "name": name,
                        "type": type_key,
                        "language": language,
                    }
                )

    return {
        "file_path": str(path),
        "language": language,
        "symbols": symbols,
    }


def compute_file_hash(path: Path) -> str:
    """Compute SHA-256 hash of file content for change detection."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def parse_python_file(path: Path) -> Dict[str, Any]:
    """
    Parses a Python file to extract file-level info, classes, functions, and imports.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
            tree = ast.parse(content)
    except Exception as exc:
        # RA-VOL23-1: log the exception type and path so index gaps are diagnosable
        logger.debug(
            "parse_python_file: skipping %s (%s: %s)", path, type(exc).__name__, exc
        )
        return {}

    classes = []
    functions = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            classes.append(
                {
                    "name": node.name,
                    "type": "class",
                    "start_line": node.lineno,
                    "end_line": node.end_lineno,
                    "docstring": ast.get_docstring(node),
                }
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(
                {
                    "name": node.name,
                    "type": "function",
                    "start_line": node.lineno,
                    "end_line": node.end_lineno,
                    "docstring": ast.get_docstring(node),
                }
            )

    return {
        "file_path": str(path),
        "imports": get_imports(tree),
        "classes": classes,
        "functions": functions,
    }


def _load_index_metadata(base_path: Path) -> Dict[str, Any]:
    """Load existing index metadata for incremental updates."""
    meta_path = base_path / _get_ctx_dir_name() / "repo_index_meta.json"
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            logger.debug("repo_indexer: failed to load index metadata: %s", exc)
    return {}


def _save_index_metadata(base_path: Path, metadata: Dict[str, Any]) -> None:
    """Save index metadata for incremental updates (no-op in --private mode)."""
    from src.core.io_utils import is_private_mode

    if is_private_mode():
        return
    meta_path = base_path / _get_ctx_dir_name() / "repo_index_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    if _atomic_write_json is not None:
        if not _atomic_write_json(meta_path, metadata, logger=logger):
            logger.warning("repo_indexer: failed to write metadata to %s", meta_path)
    else:
        try:
            meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        except Exception:
            logger.exception("repo_indexer: failed to write metadata to %s", meta_path)



#: Directories never descended into during discovery (P4.1).  Pruned *before*
#: descending, not filtered after the walk — otherwise a repository containing
#: ``.venv``/``.git``/``node_modules`` pays to walk them once per extension.
DEFAULT_IGNORE_DIRS: frozenset = frozenset(
    {
        ".git",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".venv",
        ".codingAgent",
        ".agent-context",
    }
)


def _entry_st_nlink(entry: "os.DirEntry") -> int:
    """Return a reliable hard-link count for a directory entry.

    ``os.DirEntry.stat()`` does not populate ``st_nlink`` on Windows (it is
    always 0 there), while ``os.stat()`` does.  Fall back to ``os.stat`` when
    the DirEntry value is missing so hard-link detection works everywhere.
    """
    try:
        nlink = entry.stat(follow_symlinks=False).st_nlink
    except OSError:
        return 0
    if nlink:
        return nlink
    try:
        return os.stat(entry.path).st_nlink
    except OSError:
        return 0


def walk_language_files(
    base_path: Path,
    ignore_dirs: frozenset | set = DEFAULT_IGNORE_DIRS,
) -> Dict[str, Path]:
    """Discover indexable source files in one pruned traversal (P4.1).

    Returns ``{relative_path: Path}`` for files whose suffix is in
    ``LANGUAGE_EXTENSIONS``.

    This replaces one ``rglob("*" + ext)`` per extension — 17 full-tree walks on
    this repository, each descending into ``.venv`` (23k entries), ``.git`` (2.6k)
    and ``.codingAgent`` because the old code filtered on ``path.parts`` *after*
    ``rglob`` had already enumerated everything.  Measured on this repo: 3.87 s →
    44 ms for an identical file set (P4.1).

    Two deliberate behaviour differences:

    * Ignored directories are pruned below ``base_path`` only.  The old
      ``any(part in ignore_dirs for part in path.parts)`` test also inspected
      ancestors of the base, so a repository living under e.g.
      ``~/projects/build/myrepo`` indexed *nothing at all*.  Symlinked
      directories are not followed, matching ``rglob``.
    * Results are sorted, so the index is deterministic regardless of filesystem
      enumeration order.
    """
    suffixes = tuple(LANGUAGE_EXTENSIONS.keys())
    base_str = str(base_path)
    found: Dict[str, Path] = {}
    stack: list = [base_path]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            logger.debug("repo_indexer: cannot scan %s: %s", current, exc)
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name in ignore_dirs or is_secret_path(entry.path):
                        continue
                    stack.append(Path(entry.path))
                elif (
                    entry.name.endswith(suffixes)
                    and entry.is_file(follow_symlinks=False)
                    and _entry_st_nlink(entry) == 1
                    and not is_secret_path(entry.path)
                ):
                    rel_path = os.path.relpath(entry.path, base_str)
                    found[rel_path] = Path(entry.path)
            except OSError as exc:
                logger.debug("repo_indexer: skipping %s: %s", entry.path, exc)
                continue
    return {k: found[k] for k in sorted(found)}


def index_repository(workdir: str, incremental: bool = True) -> Dict[str, Any]:
    """
    Walks through the repository, parses files, and builds an index.
    Supports Python, JavaScript, TypeScript, Go, Rust, Java, and more.

    Args:
        workdir: Path to the repository to index
        incremental: If True, only re-index changed files (default: True)

    Returns:
        Repository index with files and symbols
    """

    with _INDEX_WRITE_LOCK:
        return _index_repository_unlocked(Path(workdir), incremental)


def _index_repository_unlocked(base_path: Path, incremental: bool) -> Dict[str, Any]:
    # Load existing index for incremental updates
    existing_index: Dict[str, Any] = {"files": [], "symbols": []}
    index_path = base_path / _get_ctx_dir_name() / "repo_index.json"
    if index_path.exists():
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                existing_index = json.load(f)
        except Exception as exc:
            logger.debug("repo_indexer: failed to load existing index: %s", exc)

    # Load metadata for change detection
    metadata = _load_index_metadata(base_path)
    existing_hashes = metadata.get("file_hashes", {})

    # Build set of current files for all supported languages (P4.1: one pruned
    # walk instead of one full-tree rglob per extension).
    current_files: Dict[str, Path] = walk_language_files(base_path)

    # Determine files to index (new or changed)
    files_to_index: Dict[str, str] = {}
    deleted_files = set(existing_hashes.keys()) - set(current_files.keys())

    for rel_path, path in current_files.items():
        file_hash = compute_file_hash(path)
        if (
            not incremental
            or rel_path not in existing_hashes
            or existing_hashes.get(rel_path) != file_hash
        ):
            files_to_index[rel_path] = file_hash

    # If incremental and nothing changed, return existing index
    if incremental and not files_to_index and not deleted_files:
        # Update metadata timestamp
        metadata["last_indexed"] = datetime.now().isoformat()
        _save_index_metadata(base_path, metadata)
        return existing_index

    # Start building index
    repo_index: Dict[str, Any] = {"files": [], "symbols": []}
    new_hashes: Dict[str, str] = {}

    # Process files to index
    for rel_path, file_hash in files_to_index.items():
        path = current_files[rel_path]
        language = get_language(path)
        file_data = parse_file(path)

        if file_data:
            file_entry = {"path": rel_path, "language": language}

            # Add imports for Python files
            if "imports" in file_data:
                file_entry["imports"] = file_data["imports"]

            repo_index["files"].append(file_entry)

            # Add symbols (shared shape with refresh_file_in_index).
            repo_index["symbols"].extend(
                _flat_symbols_for_file(file_data, rel_path, language)
            )

            new_hashes[rel_path] = file_hash

    # Reuse the last good parse (and its hash) for unchanged or unparseable
    # files. A broken edit must be retried, never recorded as indexed.
    existing_files_set = sorted(current_files.keys() - new_hashes.keys())
    existing_file_data = {f["path"]: f for f in existing_index.get("files", [])}
    existing_symbols_by_file: dict[str, list] = {}
    for sym in existing_index.get("symbols", []):
        fp = sym.get("file_path")
        if fp:
            if fp not in existing_symbols_by_file:
                existing_symbols_by_file[fp] = []
            existing_symbols_by_file[fp].append(sym)

    for rel_path in existing_files_set:
        if rel_path in existing_file_data:
            repo_index["files"].append(existing_file_data[rel_path])
        if rel_path in existing_symbols_by_file:
            repo_index["symbols"].extend(existing_symbols_by_file[rel_path])

    # Add hashes for unchanged files
    for rel_path in existing_files_set:
        if rel_path in existing_hashes:
            new_hashes[rel_path] = existing_hashes[rel_path]

    # Save updated index (skip disk writes in --private mode)
    from src.core.io_utils import is_private_mode

    if not is_private_mode():
        index_path.parent.mkdir(parents=True, exist_ok=True)
        if _atomic_write_json is not None:
            _atomic_write_json(index_path, repo_index)
        else:
            with open(index_path, "w", encoding="utf-8") as f:
                json.dump(repo_index, f, indent=2)

    # Save metadata for next incremental update
    metadata = {
        "index_version": INDEX_VERSION,
        "last_indexed": datetime.now().isoformat(),
        "file_count": len(repo_index["files"]),
        "symbol_count": len(repo_index["symbols"]),
        "file_hashes": new_hashes,
        "incremental": incremental,
        "files_indexed": len(files_to_index),
        "files_deleted": len(deleted_files),
    }
    _save_index_metadata(base_path, metadata)

    return repo_index


def get_index_stats(workdir: str) -> Dict[str, Any]:
    """Get statistics about the current index."""
    base_path = Path(workdir)
    meta_path = base_path / _get_ctx_dir_name() / "repo_index_meta.json"
    index_path = base_path / _get_ctx_dir_name() / "repo_index.json"

    stats = {
        "index_exists": index_path.exists(),
        "indexed_files": 0,
        "indexed_symbols": 0,
        "last_indexed": None,
        "index_version": None,
        "is_incremental": False,
    }

    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
                stats["last_indexed"] = meta.get("last_indexed")
                stats["index_version"] = meta.get("index_version")
                stats["is_incremental"] = meta.get("incremental", False)
                stats["files_indexed_last"] = meta.get("files_indexed", 0)
                stats["files_deleted_last"] = meta.get("files_deleted", 0)
        except Exception as exc:
            logger.debug("repo_indexer: failed to read index metadata stats: %s", exc)

    if index_path.exists():
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                idx = json.load(f)
                stats["indexed_files"] = len(idx.get("files", []))
                stats["indexed_symbols"] = len(idx.get("symbols", []))
        except Exception as exc:
            logger.debug("repo_indexer: failed to read index stats: %s", exc)

    return stats


def force_full_reindex(workdir: str) -> Dict[str, Any]:
    """Force a full reindex ignoring incremental updates."""
    return index_repository(workdir, incremental=False)


def get_symbols_for_task(
    workdir: str, task: str, max_results: int = 5
) -> List[Dict[str, Any]]:
    """RA-1: Return symbols relevant to *task* from the repo index.

    Extracts candidate identifier tokens from *task* (camelCase split, snake_case
    split, plain words ≥ 4 chars) then matches them against indexed symbols.
    Falls back to an empty list on any error so callers never need to handle
    exceptions.

    Parameters
    ----------
    workdir:
        Repository root to load index from.
    task:
        Natural-language task description (e.g. "refactor authentication module").
    max_results:
        Maximum number of symbol hits to return.

    Returns
    -------
    list of dicts, each with keys: ``name``, ``type``, ``file_path``,
    and optionally ``start_line`` / ``docstring``.
    """
    try:
        index_path = Path(workdir) / _get_ctx_dir_name() / "repo_index.json"
        if not index_path.exists():
            # RA-VOL22-1: Log explicitly so developers can distinguish "no matches"
            # from "index not yet built" when fast-path tasks return empty symbols.
            logger.debug(
                "get_symbols_for_task: repo_index.json not found at %s — "
                "run analysis_node or index_repository() to build it",
                index_path,
            )
            return []
        with open(index_path, "r", encoding="utf-8") as _f:
            repo_index = json.load(_f)

        # Extract candidate tokens from task description.
        # Split on whitespace, underscores, camelCase boundaries, and non-word chars.
        token_set: set[str] = set()
        for word in re.findall(r"[^\W_]+", task):
            parts = re.split(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", word)
            token_set.update(p.lower() for p in (word, *parts) if len(p) >= 4)

        if not token_set:
            return []

        hits: List[Dict[str, Any]] = []
        # BUG FIX (CODE_QUALITY_AUDIT #8): symbols are stored in the top-level
        # repo_index["symbols"] flat list (keys: symbol_name, symbol_type,
        # file_path), NOT nested under individual file entries.  The previous
        # code iterated repo_index["files"] and called file_entry.get("symbols")
        # which always returned [] — effectively making this function a no-op.
        for sym in repo_index.get("symbols", []):
            sym_name = (sym.get("symbol_name") or sym.get("name") or "").lower()
            file_path = sym.get("file_path", "")
            # A symbol matches if any task token appears in the symbol name.
            if any(t in sym_name for t in token_set):
                hits.append(
                    {
                        "name": sym.get("symbol_name") or sym.get("name"),
                        "type": sym.get("symbol_type") or sym.get("type"),
                        "file_path": file_path,
                        "start_line": sym.get("start_line"),
                        "docstring": sym.get("docstring"),
                    }
                )
                if len(hits) >= max_results:
                    return hits
        return hits
    except Exception:
        return []


def _flat_symbols_for_file(
    file_data: Dict[str, Any], rel_path: str, language: Optional[str]
) -> List[Dict[str, Any]]:
    """Build the flat ``symbols`` records for one parsed file.

    Single source of truth for the symbol shape so ``index_repository`` and
    ``refresh_file_in_index`` cannot drift.  Covers the three shapes a parsed
    file can have: AST (``classes``/``functions``) and regex (``symbols``).
    """
    out: List[Dict[str, Any]] = []
    for class_data in file_data.get("classes") or []:
        if isinstance(class_data, dict) and class_data.get("name"):
            out.append(
                {
                    "symbol_name": class_data["name"],
                    "symbol_type": "class",
                    "file_path": rel_path,
                    "language": language,
                    "start_line": class_data.get("start_line") or class_data.get("line"),
                    "end_line": class_data.get("end_line"),
                    "docstring": class_data.get("docstring"),
                }
            )
    for func_data in file_data.get("functions") or []:
        if isinstance(func_data, dict) and func_data.get("name"):
            out.append(
                {
                    "symbol_name": func_data["name"],
                    "symbol_type": "function",
                    "file_path": rel_path,
                    "language": language,
                    "start_line": func_data.get("start_line") or func_data.get("line"),
                    "end_line": func_data.get("end_line"),
                    "docstring": func_data.get("docstring"),
                }
            )
    for sym in file_data.get("symbols") or []:
        if isinstance(sym, dict) and sym.get("name"):
            out.append(
                {
                    "symbol_name": sym["name"],
                    "symbol_type": sym.get("type", "symbol"),
                    "file_path": rel_path,
                    "language": language,
                    "start_line": sym.get("start_line") or sym.get("line"),
                    "end_line": sym.get("end_line"),
                    "docstring": sym.get("docstring"),
                }
            )
    return out


def refresh_file_in_index(file_path: str, working_dir: str) -> bool:
    """Re-parse a single file and update its entry in the on-disk index."""
    with _INDEX_WRITE_LOCK:
        return _refresh_file_in_index_unlocked(file_path, working_dir)


def _refresh_file_in_index_unlocked(file_path: str, working_dir: str) -> bool:
    """Unlocked implementation of refresh_file_in_index (called under _INDEX_WRITE_LOCK)."""
    try:
        p = Path(file_path)
        if not p.is_absolute():
            p = Path(working_dir) / file_path
        root = Path(working_dir).resolve()
        from src.tools._workspace_guard import check_file_safety

        if p.is_symlink() or check_file_safety(p.absolute(), workdir=root):
            return False
        p = p.resolve()
        try:
            rel = str(p.relative_to(root))
        except ValueError:
            return False

        # Load existing index, update the file entry, save atomically.
        ctx_dir = Path(working_dir) / _get_ctx_dir_name()
        index_path = ctx_dir / "repo_index.json"
        if not index_path.exists():
            return False
        data = json.loads(index_path.read_text(encoding="utf-8"))

        if not p.exists():
            # SPEC-13: Handle deleted file - prune from files and symbols lists
            # and metadata.  delete_file can remove a whole directory, in which
            # case every indexed path *under* the removed directory is stale
            # too; prune by prefix so the index never keeps deleted files.
            stale_prefixes = (rel + os.sep, rel + "/")

            def _is_stale(entry_path: object) -> bool:
                if not isinstance(entry_path, str):
                    return False
                if entry_path == rel:
                    return True
                return entry_path.startswith(stale_prefixes)

            files_list = data.get("files", [])
            if isinstance(files_list, list):
                data["files"] = [
                    f for f in files_list
                    if not (isinstance(f, dict) and _is_stale(f.get("path")))
                ]
            symbols_list = data.get("symbols", [])
            if isinstance(symbols_list, list):
                data["symbols"] = [
                    s for s in symbols_list
                    if not (isinstance(s, dict) and _is_stale(s.get("file_path")))
                ]
            meta = _load_index_metadata(Path(working_dir))
            if meta:
                for hashes_key in ("file_hashes", "hashes"):
                    hashes = meta.get(hashes_key)
                    if isinstance(hashes, dict):
                        for stale_rel in [k for k in hashes if _is_stale(k)]:
                            hashes.pop(stale_rel, None)
                _save_index_metadata(Path(working_dir), meta)

            from src.core.io_utils import is_private_mode

            if is_private_mode():
                return True
            if _atomic_write_json is not None:
                return bool(_atomic_write_json(index_path, data))
            index_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return True

        parsed = parse_file(p)
        if not parsed:
            return False
        files_list = data.get("files", [])
        if not isinstance(files_list, list):
            files_list = []

        language = parsed.get("language") or get_language(p) or ""
        file_entry: Dict[str, Any] = {"path": rel, "language": language}
        if "imports" in parsed:
            file_entry["imports"] = parsed["imports"]

        # Update existing entry or append new one
        for i, entry in enumerate(files_list):
            if isinstance(entry, dict) and entry.get("path") == rel:
                files_list[i] = file_entry
                break
        else:
            files_list.append(file_entry)
        data["files"] = files_list

        # Replace this file's symbols: drop the stale ones, re-add from the
        # freshly parsed source.  Without this the symbol list keeps pointing
        # at pre-edit definitions and symbol search silently returns deleted
        # names while missing newly added ones.
        symbols_list = data.get("symbols", [])
        if not isinstance(symbols_list, list):
            symbols_list = []
        retained = [
            s
            for s in symbols_list
            if not (isinstance(s, dict) and s.get("file_path") == rel)
        ]
        retained.extend(_flat_symbols_for_file(parsed, rel, language))
        data["symbols"] = retained

        # Update metadata hashes if metadata exists
        meta = _load_index_metadata(Path(working_dir))
        if meta is not None:
            if "file_hashes" in meta and isinstance(meta["file_hashes"], dict):
                meta["file_hashes"][rel] = compute_file_hash(p)
            elif "hashes" in meta and isinstance(meta["hashes"], dict):
                meta["hashes"][rel] = compute_file_hash(p)
            else:
                meta.setdefault("file_hashes", {})[rel] = compute_file_hash(p)
            _save_index_metadata(Path(working_dir), meta)

        from src.core.io_utils import is_private_mode

        if is_private_mode():
            return True
        if _atomic_write_json is not None:
            return bool(_atomic_write_json(index_path, data))
        # Fallback: plain write (no atomicity guarantee)
        index_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except Exception as exc:
        logger.debug("repo_indexer.refresh_file_in_index: %s", exc)
        return False


if __name__ == "__main__":
    # Example usage
    # Replace '.' with your repository path
    index = index_repository(".")
    print(f"Indexed {len(index['files'])} files and {len(index['symbols'])} symbols.")

    stats = get_index_stats(".")
    print(f"Last indexed: {stats.get('last_indexed')}")
