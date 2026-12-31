"""Tool calls in words a user can read (TUI-5)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping

_EDITS = {"write_file", "write", "edit_file", "edit_file_atomic", "edit", "edit_by_line_range", "multi_edit", "apply_patch"}
_MOST_LINES = 10


@dataclass
class ToolView:
    title: str
    note: str = ""
    body: list[str] = field(default_factory=list)


def short_path(path: Any, workdir: str = "") -> str:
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


def base_name(tool: str) -> str:
    return tool.lower().removesuffix("_atomic")


def inner(data: Any) -> dict[str, Any]:
    """The result of the tool itself, without the envelope around it."""
    result: Any = data if isinstance(data, Mapping) else {}
    deeper = result.get("result")
    return dict(deeper) if isinstance(deeper, Mapping) else dict(result)


def _count(number: int, word: str) -> str:
    return f"{number} {word}" + ("" if number == 1 else "s" if not word.endswith("ch") else "es")


def title_of(tool: str, args: Mapping[str, Any], workdir: str = "") -> str:
    """What the call does, before there is a result."""
    name, path = tool.lower(), short_path(args.get("path") or args.get("file_path"), workdir)
    if name in _EDITS:
        return f"{'Write' if name.startswith('write') else 'Edit'} {path}".rstrip()
    if name in ("read_file", "read"):
        return f"Read {path}".rstrip()
    if name == "delete_file":
        return f"Delete {path}".rstrip()
    if name in ("grep", "search_code", "codesearch"):
        words = args.get("pattern") or args.get("query") or ""
        return f'Grep "{words}"' + (f" in {path}" if path not in ("", ".") else "")
    if name == "glob":
        return f'Glob "{args.get("pattern", "")}"'
    if name == "manage_todo":
        return "Tasks"
    if name in ("list_files", "list_dir", "ls", "list"):
        return f"List {path or '.'}"
    return ""


def tasks_of(tool: str, args: Mapping[str, Any], data: Any) -> list[tuple[str, str]] | None:
    """The to-do list after the call as (state, text); None when the call does not show one."""
    if tool.lower() not in ("manage_todo", "todowrite") or not isinstance(data, Mapping) or error_of(data):
        return None
    if args.get("action") == "clear":
        return []
    steps = inner(data).get("steps") or inner(data).get("todos")
    if not isinstance(steps, list):
        return None
    rows = []
    for step in steps:
        if isinstance(step, Mapping):
            state = str(step.get("status") or "")
            state = "done" if step.get("done") or state in ("completed", "done", "verified") else state or "pending"
            rows.append((state, str(step.get("description") or step.get("content") or "")))
        else:
            rows.append(("pending", str(step)))
    return rows


def error_of(data: Any) -> str:
    """Why the tool failed, also when only the inner result says so."""
    result = inner(data)
    outer = data if isinstance(data, Mapping) else {}
    if str(result.get("status")) == "not_found":
        return str(result.get("error") or "not found")
    failed = outer.get("ok") is False or result.get("ok") is False or str(result.get("status")) in ("error", "rejected")
    return str(result.get("error") or outer.get("error") or "failed") if failed else ""


def lines_changed(data: Any) -> tuple[int, int]:
    result = inner(data)
    try:
        return int(result.get("lines_added") or 0), int(result.get("lines_removed") or 0)
    except (TypeError, ValueError):
        return 0, 0


def view_of(tool: str, args: Mapping[str, Any], data: Any, text: str, workdir: str = "") -> ToolView | None:
    """The finished call, or None when only the plain text can be shown."""
    if not isinstance(data, Mapping):
        return None
    result, name = inner(data), tool.lower()
    known = {**result, **args} if args else result
    title = title_of(tool, known, workdir)
    error = error_of(data)
    if error:
        return ToolView(title or tool, "failed", error.splitlines()[:_MOST_LINES])
    if not title:
        return None
    if name in _EDITS:
        added, removed = lines_changed(data)
        return ToolView(title, f"+{added} −{removed}")
    if name in ("read_file", "read") and isinstance(result.get("content"), str):
        return ToolView(title, _count(len(result["content"].splitlines()), "line"))
    if isinstance(result.get("output"), Mapping):  # grep
        result = result["output"]
    for key, word in (("matches", "match"), ("files", "file"), ("items", "entry"), ("entries", "entry")):
        if isinstance(result.get(key), list):
            number = len(result[key])
            return ToolView(title, f"{number} entries" if word == "entry" and number != 1 else _count(number, word))
    return ToolView(title)


def command_lines(data: Any, text: str) -> list[str]:
    """The output of a command: what it printed, then its errors, then why it failed."""
    result = inner(data)
    if not isinstance(data, Mapping) or not ({"stdout", "stderr", "error", "output"} & set(result)):
        return text.strip().splitlines()
    parts = [str(result.get(key) or "").strip("\n") for key in ("stdout", "output", "stderr")]
    error = error_of(data)
    if error and error != "failed" and not any(error in part for part in parts):
        parts.append(error)
    return "\n".join(part for part in parts if part).splitlines()


def command_state(data: Any, ok: bool) -> str:
    code = inner(data).get("returncode")
    if code in (0, None):
        return "✓" if ok and not error_of(data) else "✗"
    return f"✗ exit {code}"


__all__ = ["ToolView", "base_name", "command_lines", "command_state", "error_of", "lines_changed", "short_path", "tasks_of", "title_of", "view_of"]
