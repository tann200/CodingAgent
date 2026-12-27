from __future__ import annotations
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional
import re
import fnmatch
from itertools import islice

from src.tools._path_utils import safe_resolve as _safe_resolve
from src.tools._result import ToolResult, ErrorCode
from src.tools._tool import tool, PermissionKind
from src.core.security.redaction import is_secret_path, redact_secrets


def _parse_grep_output(raw: str) -> list:
    """Parse grep -r -n output into structured dicts. Context separator lines are skipped."""
    import os as _os

    results = []
    for line in raw.splitlines():
        # grep -n format: path:line_number:content
        # Skip binary-file notices and context separator lines (--)
        if line.startswith("--") or line.startswith("Binary file"):
            continue
        # Windows absolute paths start with a drive letter + colon
        # ("C:\dir\file.py:12:text"); keep the drive attached to the path so
        # the next colon still separates path from line number.
        prefix = ""
        if (
            _os.name == "nt"
            and len(line) > 2
            and line[0].isalpha()
            and line[1] == ":"
        ):
            prefix = line[:2]
            line = line[2:]
        parts = line.split(":", 2)
        if len(parts) == 3:
            try:
                results.append(
                    {
                        "file_path": prefix + parts[0],
                        "line_number": int(parts[1]),
                        "content": parts[2],
                    }
                )
            except (ValueError, IndexError):
                pass
    return results


def _relative_hits(raw: str, workdir: Path) -> str:
    """Search hits with paths relative to *workdir*, with forward slashes (FA26-38).

    Every line carried the full path; in one run that was 40% of all tool output.
    """
    import os as _os

    roots = sorted({str(workdir), str(workdir.resolve())}, key=len, reverse=True)
    prefixes = [r.rstrip("\\/") + _os.sep for r in roots]

    def shorten(line: str) -> str:
        for prefix in prefixes:
            if line.startswith(prefix):
                rest = line[len(prefix):]
                place = re.search(r"[:-]\d+[:-]", rest)
                end = place.start() if place else len(rest)
                return rest[:end].replace(_os.sep, "/") + rest[end:]
        return line

    return "\n".join(shorten(line) for line in raw.split("\n"))


@tool(tags=["coding"], permission_kind=PermissionKind.READ_FILE)
def grep(
    pattern: str,
    path: str = ".",
    workdir: Any = None,
    include: str = "",
    context: int = 0,
) -> Dict[str, Any]:
    """
    Regex search in the specified path.

    Args:
        pattern:  Regular expression to search for.
        path:     Directory or file to search within (relative to workdir).
        workdir:  Root directory (default: cwd).
        include:  Optional file-glob filter passed to --include (e.g. "*.py").
        context:  Number of lines of context to show before and after each match.

    Returns a dict with:
        output   - grep output, paths relative to workdir
        matches  - structured list of {file_path, line_number, content} dicts
                   (only the matching lines, not context lines)
    """
    if workdir is None:
        workdir = Path.cwd()
    elif isinstance(workdir, str):
        workdir = Path(workdir)

    try:
        search_path = _safe_resolve(path, workdir)
    except PermissionError as e:
        return ToolResult.failure(str(e), ErrorCode.PERMISSION).to_dict()

    from src.tools._workspace_guard import check_file_safety as _check_file_safety
    from src.core.security.redaction import (
        SECRET_SEARCH_EXCLUDE_DIRS,
        SECRET_SEARCH_EXCLUDE_GLOBS,
        is_git_internals_path,
    )

    safety_err = _check_file_safety(path, workdir=workdir, for_write=False)
    if safety_err is not None:
        return ToolResult.failure(
            str(safety_err.get("error") or "Access denied"),
            ErrorCode.PERMISSION,
        ).to_dict()

    if is_secret_path(search_path):
        return ToolResult.failure(
            f"Access denied: '{search_path.name}' is a protected secret file.",
            ErrorCode.PERMISSION,
        ).to_dict()

    _NOISE_EXCLUDE_DIRS = (
        ".codingAgent",
        ".codingagent",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "node_modules",
    )

    _GREP_MAX_MATCHES = 200
    # Cap per-file lines read by the Python fallback so one huge file cannot
    # exhaust memory; mirrors the caps enforced on the ripgrep path.
    _GREP_MAX_FALLBACK_FILE_LINES = 50_000

    try:
        import shutil as _shutil

        rg_bin = _shutil.which("rg")
        search_parts = set(search_path.parts)
        from src.tools.sandbox import run_sandboxed

        process = None
        if rg_bin:
            rg_cmd = [
                rg_bin,
                "--no-heading",
                "--line-number",
                "--with-filename",
                "--color=never",
                "--max-filesize=1M",
                "--max-count=50",
                "--no-ignore",
                "--hidden",
            ]
            if include:
                rg_cmd += ["--glob", include]
            # Always append negated secret & noise globs AFTER model-provided --glob (TASK-31 / OPT-02)
            for pat in SECRET_SEARCH_EXCLUDE_GLOBS:
                rg_cmd += ["--glob", f"!{pat}"]
            for d in SECRET_SEARCH_EXCLUDE_DIRS:
                rg_cmd += ["--glob", f"!{d}/**", "--glob", f"!**/{d}/**"]
            for d in _NOISE_EXCLUDE_DIRS:
                if d not in search_parts:
                    rg_cmd += ["--glob", f"!{d}/**", "--glob", f"!**/{d}/**"]
            if context > 0:
                rg_cmd += ["-C", str(context)]
            rg_cmd += ["-e", pattern, "--", str(search_path)]
            try:
                rg_proc = run_sandboxed(
                    rg_cmd,
                    cwd=workdir if isinstance(workdir, Path) else Path(workdir),
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                    network=False,
                )
                if rg_proc.returncode in (0, 1):
                    process = rg_proc
            except subprocess.TimeoutExpired:
                raise
            except Exception:
                process = None

        if process is None:
            cmd = [
                "grep",
                "-r",
                "-n",
                "-H",
                "-I",
            ]
            if include:
                cmd += [f"--include={include}"]
            # Always append negated secret globs AFTER model-provided --include globs (TASK-31)
            for pat in SECRET_SEARCH_EXCLUDE_GLOBS:
                cmd.append(f"--exclude={pat}")
            for d in SECRET_SEARCH_EXCLUDE_DIRS:
                cmd.append(f"--exclude-dir={d}")
            for d in _NOISE_EXCLUDE_DIRS:
                if d not in search_parts:
                    cmd.append(f"--exclude-dir={d}")
            if context > 0:
                cmd += ["-C", str(context)]
            cmd += ["-e", pattern, "--", str(search_path)]

            process = run_sandboxed(
                cmd,
                cwd=workdir if isinstance(workdir, Path) else Path(workdir),
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
                network=False,
            )

        if process.returncode == 0:
            # Redact once over raw stdout (avoiding redundant per-match regex passes; OPT-02)
            raw = redact_secrets(process.stdout)
            matches = _parse_grep_output(raw)
            filtered_matches = []
            for m in matches:
                if isinstance(m, dict):
                    f_path = Path(m.get("file_path", ""))
                    if is_secret_path(f_path):
                        continue
                    if include and not (
                        fnmatch.fnmatch(f_path.name, include)
                        or (include.startswith("*.") and f_path.name.endswith(include[1:]))
                    ):
                        continue
                    filtered_matches.append(m)
                    if len(filtered_matches) >= _GREP_MAX_MATCHES:
                        break
            raw_lines = []
            for raw_line in raw.splitlines():
                if raw_line.strip() == "--":
                    continue
                # R-H7: Handle BOTH match lines (`path:lineno:text`) and context lines (`path-lineno-text`)
                _path_part = re.split(r"[:-]\d+[:-]", raw_line, maxsplit=1)[0]
                line_p = Path(_path_part)
                if is_secret_path(line_p):
                    continue
                if include and not (
                    fnmatch.fnmatch(line_p.name, include)
                    or (include.startswith("*.") and line_p.name.endswith(include[1:]))
                ):
                    continue
                raw_lines.append(raw_line)
                if len(raw_lines) >= _GREP_MAX_MATCHES * (1 + max(0, context) * 2):
                    break
            raw = _relative_hits("\n".join(raw_lines), Path(workdir))
            return ToolResult.success(
                {"output": raw, "matches": filtered_matches}
            ).to_dict()
        elif process.returncode == 1:
            return ToolResult.success(
                {"output": "Pattern not found.", "matches": []}
            ).to_dict()
        else:
            pass  # fall through to Python fallback
    except subprocess.TimeoutExpired:
        return ToolResult.failure(
            "grep timed out after 30 seconds.", ErrorCode.TIMEOUT
        ).to_dict()
    except FileNotFoundError:
        pass  # grep binary not available — use Python fallback
    except Exception:
        pass

    # Python fallback
    try:
        suffix_filter = None
        if include and include.startswith("*."):
            suffix_filter = include[1:]  # e.g. ".py"

        regex = re.compile(pattern)
        out_lines: list[str] = []
        matches = []

        import os as _os

        def _iter_candidates():
            if search_path.is_file():
                yield search_path
                return
            pruned = set(_NOISE_EXCLUDE_DIRS) | set(SECRET_SEARCH_EXCLUDE_DIRS) | {".git"}
            pruned -= set(search_path.parts)
            for dirpath, dirnames, filenames in _os.walk(search_path, followlinks=False):
                dirnames[:] = [d for d in dirnames if d not in pruned]
                dp = Path(dirpath)
                for fn in filenames:
                    yield dp / fn

        candidates = _iter_candidates()
        for p in candidates:
            if not p.is_file():
                continue
            try:
                _safe_resolve(str(p), workdir)
            except (PermissionError, ValueError):
                continue
            if is_secret_path(p) or is_git_internals_path(p, for_write=False):
                continue
            if _check_file_safety(p, workdir=workdir, for_write=False) is not None:
                continue
            if include and not (
                fnmatch.fnmatch(p.name, include)
                or (suffix_filter and p.suffix == suffix_filter)
            ):
                continue
            try:
                with p.open("rb") as bfh:
                    if b"\x00" in bfh.read(8192):
                        continue
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    file_lines = list(islice(fh, _GREP_MAX_FALLBACK_FILE_LINES))
                root = Path(workdir).resolve()
                rel = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
                out_budget = _GREP_MAX_MATCHES * (1 + max(0, context) * 2)
                for i, line in enumerate(file_lines):
                    if len(out_lines) >= out_budget:
                        break  # mirror the ripgrep path's output cap
                    if regex.search(line):
                        line_clean = redact_secrets(line.rstrip())
                        matches.append(
                            {
                                "file_path": rel,
                                "line_number": i + 1,
                                "content": line_clean,
                            }
                        )
                        start = max(0, i - context)
                        end = min(len(file_lines), i + context + 1)
                        for j in range(start, end):
                            out_lines.append(
                                f"{rel}:{j + 1}:{redact_secrets(file_lines[j].rstrip())}"
                            )
                        if len(matches) >= _GREP_MAX_MATCHES:
                            break  # mirror the ripgrep path's match cap
            except Exception:
                continue

        if matches:
            return ToolResult.success(
                {"output": "\n".join(out_lines), "matches": matches}
            ).to_dict()
        return ToolResult.success(
            {"output": "Pattern not found.", "matches": []}
        ).to_dict()
    except Exception as e:
        return ToolResult.failure(str(e)).to_dict()


def summarize_structure(
    path: str = ".", workdir: Optional[Path] = None, max_entries: int = 50
) -> Dict[str, Any]:
    """
    Summarize the workspace structure at `path` relative to `workdir`.
    Returns counts and a short listing of top entries (name, is_dir, size_bytes).
    """
    # HIGH-12 fix: default arg was Path.cwd() which is evaluated once at import
    # time, not at call time, giving a stale working directory for the lifetime of
    # the process.  Defer to call time instead.
    if workdir is None:
        workdir = Path.cwd()
    try:
        try:
            root = _safe_resolve(path, workdir)
        except PermissionError as e:
            return {"status": "error", "error": str(e)}
        file_count = 0
        dir_count = 0
        total_size = 0
        for p in root.rglob("*"):
            try:
                if p.is_dir():
                    dir_count += 1
                else:
                    file_count += 1
                    try:
                        total_size += p.stat().st_size
                    except Exception:
                        pass
            except Exception:
                continue
        # top-level listing
        top = []
        for child in sorted(root.iterdir(), key=lambda x: (not x.is_dir(), x.name))[
            :max_entries
        ]:
            try:
                size = child.stat().st_size if child.is_file() else 0
            except Exception:
                size = 0
            top.append({"name": child.name, "is_dir": child.is_dir(), "size": size})
        return {
            "path": str(root),
            "file_count": file_count,
            "dir_count": dir_count,
            "total_size": total_size,
            "top": top,
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}
