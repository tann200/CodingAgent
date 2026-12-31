"""Pure formatting helpers for TUI tool/plan/question rendering."""

from __future__ import annotations

from typing import Any

# Per-tool icons matching OpenCode's InlineTool icons.
TOOL_ICONS: dict[str, str] = {
    "read_file": "→",
    "read": "→",
    "write_file": "←",
    "write": "←",
    "edit_file": "←",
    "edit": "←",
    "apply_patch": "%",
    "bash": "#",
    "run_bash": "#",
    "glob": "✱",
    "grep": "✱",
    "list_files": "→",
    "ls": "→",
    "list": "→",
    "webfetch": "%",
    "websearch": "◈",
    "codesearch": "◇",
    "todowrite": "⚙",
    "manage_todo": "⚙",
    "delete_file": "✗",
    "question": "→",
    "skill": "→",
}


def fmt_args(tool_args: dict[str, Any]) -> str:
    """Format tool args per spec: truncate >120 chars; omit content/patch."""
    parts = []
    for k, v in list(tool_args.items())[:5]:
        if k in ("content", "patch", "new_string", "old_string"):
            parts.append(f"{k}=<{len(str(v))} chars>")
        else:
            sv = str(v)
            if len(sv) > 120:
                sv = sv[:117] + "…"
            parts.append(f'{k}="{sv}"')
    return "  ".join(parts)


def whole_args(tool_args: dict[str, Any]) -> str:
    """What a user is asked to allow, with nothing cut off; a file text is named by its length."""
    rest = {key: value for key, value in tool_args.items() if key not in ("command", "description")} if "command" in tool_args else tool_args
    words = "  ".join(
        f"{key}=<{len(str(value))} chars>" if key in ("content", "patch", "new_string", "old_string") else f'{key}="{value}"'
        for key, value in rest.items()
    )
    if "command" not in tool_args:
        return words
    said = str(tool_args.get("description") or "").strip()
    return "\n".join(part for part in (f"$ {tool_args['command']}", words, f"# {said}" if said else "") if part)


def plan_bar(step: int, total: int) -> str:
    """ASCII progress bar."""
    if total <= 0:
        return ""
    filled = int(10 * step / total)
    bar = "▓" * filled + "▒" * (10 - filled)
    return bar


def render_question_block(args: dict[str, Any], result_text: str) -> str:
    """Render question / ask_user call as a '# Questions' Q&A block."""
    import json as _json

    questions = args.get("questions")
    if questions and isinstance(questions, list):
        lines = ["[bold]# Questions[/]"]
        try:
            result_obj = (
                _json.loads(result_text) if result_text.strip().startswith("{") else {}
            )
        except Exception:
            result_obj = {}
        for q in questions:
            if isinstance(q, dict):
                header = q.get("header", "")
                qtext = q.get("question", "")
                answer = result_obj.get(header, result_obj.get(qtext, ""))
                lines.append(f"  [dim]{qtext}[/]")
                if answer:
                    lines.append(f"  {answer}")
        return "\n".join(lines)

    question = args.get("question", "")
    if question:
        lines = ["[bold]# Questions[/]", f"  [dim]{question}[/]"]
        try:
            result_obj = (
                _json.loads(result_text) if result_text.strip().startswith("{") else {}
            )
            answer = result_obj.get("answer", "")
        except Exception:
            answer = result_text.strip()
        if answer:
            lines.append(f"  {answer}")
        return "\n".join(lines)
    return ""


def safe_dom_id(raw_id: str) -> str:
    """Return a DOM-safe widget ID suffix for an arbitrary tool/approval id."""
    import hashlib
    import re

    raw_str = str(raw_id or "")
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", raw_str)
    if not cleaned or cleaned != raw_str or not (cleaned[0].isalpha() or cleaned[0] == "_"):
        digest = hashlib.sha256(raw_str.encode("utf-8")).hexdigest()[:8]
        prefix = cleaned if (cleaned and (cleaned[0].isalpha() or cleaned[0] == "_")) else f"id_{cleaned}"
        return f"{prefix}_{digest}"
    return cleaned
