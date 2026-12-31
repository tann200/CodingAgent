"""N2: tool calls in words a client can read — kind, a short title, bounded output, the diff.

The terminal already titles a call this way (``$ git status``, ``Read src/a.py``);
this is the same idea for an app window.  Nothing here imports the UI: ``src``
does not reach into ``tui`` (AGENTS.md).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping, Optional

# Which tools belong to which ACP kind, and what their titles are.
_READ = {
    "read_file", "read", "read_tool_output", "read_file_chunk", "read_file_bytes",
    "tail_log_file", "repo_overview", "find_symbol", "lsp_diagnostics", "lsp_references",
    "lsp_definition", "lsp_symbols", "lsp_hover", "git_read", "get_memory",
    "load_skill", "load_tool_group", "list_skills", "summarize_structure",
}
_EDIT = {
    "write_file", "edit_file", "edit_file_atomic", "edit_code_block", "apply_patch",
    "multiedit", "edit_by_line_range", "format_file", "rename_file",
}
_DELETE = {"delete_file"}
_GREP = {"grep", "search_code", "codesearch"}
_GLOB = {"glob"}
_LIST = {"find_files", "list_files", "list_dir", "ls", "list"}
_SEARCH = _GREP | _GLOB | _LIST
_EXECUTE = {"bash", "run_bash", "bash_readonly", "run_tests", "run_js_tests"}
_THINK = {"manage_todo", "todowrite"}
_FETCH = {"read_web_page", "web_search", "web_fetch", "fetch"}
# The git tools as the terminal shows them.
_GIT_TITLE = {
    "git_status": "$ git status",
    "git_log": "$ git log",
    "git_diff": "$ git diff",
    "git_commit": "$ git commit",
    "git_stash": "$ git stash",
    "git_restore": "$ git restore",
}


def kind_of(tool: str) -> str:
    """The kind of a tool call, for the protocol's ``kind`` field."""
    name = tool.lower()
    if name in _READ:
        return "read"
    if name in _EDIT:
        return "edit"
    if name in _DELETE:
        return "delete"
    if name in _SEARCH:
        return "search"
    if name in _EXECUTE:
        return "execute"
    if name in _THINK:
        return "think"
    if name in _FETCH:
        return "fetch"
    return "other"


def _short_path(path: Any, workdir: str) -> str:
    """*path* as seen from the project."""
    text = str(path or "")
    try:
        if workdir and os.path.isabs(text):
            inside = os.path.relpath(os.path.realpath(text), os.path.realpath(workdir))
            if not inside.startswith(".."):
                return inside.replace("\\", "/")
    except (OSError, ValueError):
        pass
    return text


def _clip(text: Any, width: int = 120) -> str:
    text = str(text or "")
    return text if len(text) <= width else text[: width - 1] + "…"


def title_of(tool: str, args: Mapping[str, Any], workdir: str = "") -> str:
    """What the call does, in the terminal's words, before there is a result."""
    name = tool.lower()
    args = args if isinstance(args, Mapping) else {}
    path = _short_path(args.get("path") or args.get("file_path"), workdir)
    if name in ("run_tests", "run_js_tests"):
        return "Run tests"
    if name in _EXECUTE:
        return f"$ {_clip(args.get('command', ''))}".rstrip()
    if name in _GIT_TITLE:
        return _GIT_TITLE[name]
    if name in _EDIT:
        verb = "Write" if name.startswith("write") else "Edit"
        return f"{verb} {path}".rstrip()
    if name in ("read_file", "read"):
        return f"Read {path}".rstrip()
    if name in _DELETE:
        return f"Delete {path}".rstrip()
    if name in _GREP:
        words = args.get("pattern") or args.get("query") or ""
        return f'Search "{_clip(words, 60)}"' + (f" in {path}" if path not in ("", ".") else "")
    if name in _GLOB:
        return f'Glob "{_clip(args.get("pattern", ""), 60)}"'
    if name in _LIST:
        return f"List {path or '.'}"
    if name in _FETCH:
        return f"Fetch {_clip(args.get('url', '') or path, 80)}".rstrip()
    if name in _THINK:
        return "Tasks"
    return name


def finish_title(tool: str, base: str, raw_output: Any) -> str:
    """``Search "greet" (3)``: the count the result knows, when it knows one."""
    name = tool.lower()
    if name not in _GREP:
        return base
    result = raw_output if isinstance(raw_output, Mapping) else {}
    inner_value = result.get("result")
    inner = inner_value if isinstance(inner_value, Mapping) else result
    number: Optional[int] = None
    for key in ("matches", "files", "items", "entries"):
        value = inner.get(key)
        if isinstance(value, list):
            number = len(value)
            break
    if number is None:
        for key in ("count", "match_count", "total"):
            value = inner.get(key)
            if isinstance(value, int):
                number = value
                break
    return f"{base} ({number})" if number is not None else base


def bound_output(text: str) -> str:
    """At most 60 lines or 8,000 characters, then how many lines were left out."""
    text = str(text or "")
    if not text:
        return ""
    lines = text.splitlines()
    out = "\n".join(lines[:60])
    if len(out) > 8000:
        out = out[:8000]
    dropped = len(lines) - (out.count("\n") + 1 if out else 0)
    if dropped > 0:
        out = f"{out}\n… {dropped} more line" + ("" if dropped == 1 else "s")
    return out


def _read_text(path: Any) -> Optional[str]:
    """The file's text, or None when it is not text or is over one megabyte."""
    try:
        p = Path(str(path))
        if not p.is_file() or p.stat().st_size > 1_000_000:
            return None
        with open(p, "r", encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def diff_for(
    orchestrator: Any,
    path: Any,
    workdir: str,
    *,
    deleted: bool = False,
) -> Optional[tuple]:
    """``(absolute path, old text, new text)`` of a changed file, or None.

    The old text comes from ``files_of_the_run`` (None when the file is new);
    the new text from the disk (``""`` for a deleted file).  None when the file
    is over a megabyte, is not text, or the run did not change it — then only
    words can be shown.
    """
    from src.core.orchestration.graph.untried_conditions import files_of_the_run

    target = _short_path(path, workdir).replace("\\", "/")
    target = target[2:] if target.startswith("./") else target
    if not target:
        return None
    old: Optional[str] = None
    seen = False
    try:
        for name, before in files_of_the_run(orchestrator):
            if name == target:
                old = before
                seen = True
                break
    except Exception:
        return None
    if not seen:
        return None
    absolute = path if os.path.isabs(str(path)) else os.path.join(workdir, str(path))
    new = "" if deleted else _read_text(absolute)
    if new is None:
        return None
    return str(absolute), old, new


__all__ = ["bound_output", "diff_for", "finish_title", "kind_of", "title_of"]
