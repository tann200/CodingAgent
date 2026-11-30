"""``codingagent session`` — list, show, export, and inspect session records.

Mirrors the TUI ``/sessions`` list, ``/timeline`` view, and ``/share`` export
as headless subcommands so sessions are browsable from scripts or CI. ``errors``
reads redacted recovery metadata from the canonical SQLite store.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Optional

from src.cli._helpers import print_json, render_content


def run_session(args: Any) -> int:
    action = getattr(args, "session_action", "list") or "list"
    if action == "list":
        return _list_sessions(args)
    if action == "show":
        return _show_session(args)
    if action == "export":
        return _export_session(args)
    if action == "errors":
        return _session_errors(args)
    print(f"Error: unknown session action '{action}'", file=__import__("sys").stderr)
    return 2


def _to_json(s: Any) -> dict:
    return {
        "session_id": s.session_id,
        "task_name": s.task_name,
        "working_dir": s.working_dir,
        "message_count": s.message_count,
        "turn_count": s.turn_count,
        "input_tokens": s.input_tokens,
        "output_tokens": s.output_tokens,
        "created_at": s.created_at,
        "timestamp": getattr(s, "timestamp", None),
    }


def _list_sessions(args: Any) -> int:
    from src.core.session_snapshot import list_sessions

    sessions = list_sessions(limit=args.limit or 50)
    if getattr(args, "json", False):
        print_json({"count": len(sessions), "sessions": [_to_json(s) for s in sessions]})
        return 0
    if not sessions:
        print("No saved sessions found.")
        return 0
    print(f"{'SESSION ID':<38} {'MSGS':>5} {'TURNS':>5}  CREATED_AT                TASK")
    for s in sessions:
        created = s.created_at[:19] if s.created_at else ""
        task = (s.task_name or "")[:40]
        print(
            f"{s.session_id:<38} {s.message_count:>5} {s.turn_count:>5}  "
            f"{created:<26} {task}"
        )
    return 0


def _show_session(args: Any) -> int:
    from src.core.session_snapshot import load_session

    s = load_session(args.session_id)
    if s is None:
        print(f"Error: session '{args.session_id}' not found", file=__import__("sys").stderr)
        return 1
    if getattr(args, "json", False):
        print_json(_to_json(s))
        return 0
    print(f"# Session {s.session_id}")
    print(f"Task:    {s.task_name}")
    print(f"Created: {s.created_at}")
    print(f"Workdir: {s.working_dir}")
    print(f"Messages: {s.message_count} | Turns: {s.turn_count} | "
          f"Tokens: {s.input_tokens} in / {s.output_tokens} out")
    print("\nTimeline:")
    for msg in s.messages:
        role = str(msg.get("role", "unknown")) if isinstance(msg, dict) else "unknown"
        content = render_content(msg.get("content", "") if isinstance(msg, dict) else msg)
        print("\n" + "-" * 60)
        print(f"**{role.upper()}**  {content}")
    return 0


def _session_errors(args: Any) -> int:
    """Read redacted errors from the canonical SQLite session store."""
    import json

    from src.core.memory.session_store import get_session_store
    from src.core.security.redaction import redact_secrets

    store = get_session_store(workdir=getattr(args, "workdir", None))
    try:
        rows = list(store.get_errors(args.session_id) or [])
    finally:
        try:
            store.close()
        except Exception:
            pass

    safe_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        redacted_context = redact_secrets(
            json.dumps(row.get("context"), ensure_ascii=False, default=str)
        )
        try:
            context: Any = json.loads(redacted_context)
        except Exception:
            context = redacted_context[:1000]
        safe_rows.append(
            {
                "error_type": redact_secrets(str(row.get("error_type") or "")),
                "error_message": redact_secrets(str(row.get("error_message") or "")),
                "context": context,
            }
        )
    if getattr(args, "json", False):
        print_json({"session_id": args.session_id, "count": len(safe_rows), "errors": safe_rows})
        return 0
    if not safe_rows:
        print(f"No recorded errors for session '{args.session_id}'.")
        return 0
    for row in safe_rows:
        print(f"{row['error_type']}: {row['error_message']}")
        ctx = row.get("context")
        if isinstance(ctx, dict):
            snapshot_id = ctx.get("snapshot_id")
            residual_files = ctx.get("residual_files")
            settlement = ctx.get("settlement")
            if settlement:
                print(f"  settlement: {redact_secrets(str(settlement))[:120]}")
            if snapshot_id:
                print(f"  snapshot_id: {redact_secrets(str(snapshot_id))[:200]}")
            if isinstance(residual_files, list) and residual_files:
                shown = [redact_secrets(str(p))[:300] for p in residual_files[:20]]
                suffix = "" if len(residual_files) <= 20 else f" (+{len(residual_files) - 20} more)"
                print(f"  residual_files: {', '.join(shown)}{suffix}")
            extra = {
                k: v
                for k, v in ctx.items()
                if k not in {"snapshot_id", "residual_files", "settlement"}
            }
            if extra:
                rendered = json.dumps(extra, ensure_ascii=False, default=str)
                print(f"  context: {rendered[:500]}")
        elif ctx and ctx != "null":
            rendered = (
                ctx
                if isinstance(ctx, str)
                else json.dumps(ctx, ensure_ascii=False, default=str)
            )
            print(f"  context: {rendered[:500]}")
    return 0


def _export_session(args: Any) -> int:
    from pathlib import Path

    from src.core.session_snapshot import load_session

    s = load_session(args.session_id)
    if s is None:
        print(f"Error: session '{args.session_id}' not found", file=__import__("sys").stderr)
        return 1

    lines = [
        "# Conversation Export",
        f"_Exported: {_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_",
        f"_Session: {s.session_id}_",
        "",
    ]
    for msg in s.messages:
        role = str(msg.get("role", "unknown")) if isinstance(msg, dict) else "unknown"
        content = render_content(msg.get("content", "") if isinstance(msg, dict) else msg)
        lines.append(f"**{role.upper()}**\n\n{content}\n\n---\n")

    md_text = "\n".join(lines) + "\n"

    out_path: Optional[Path] = None
    if getattr(args, "out", None):
        out_path = Path(args.out)
    else:
        from src.core.paths import get_data_dir

        out_path = get_data_dir() / f"export_{s.session_id[:8]}.md"
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            import tempfile
            import os

            fd, tmp = tempfile.mkstemp(dir=str(out_path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(md_text)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, str(out_path))
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        except Exception:
            out_path.write_text(md_text, encoding="utf-8")
    except Exception as exc:
        print(f"Error: export failed: {exc}", file=__import__("sys").stderr)
        return 1

    if getattr(args, "json", False):
        print_json({"session_id": s.session_id, "exported_to": str(out_path)})
    else:
        print(f"Exported {s.message_count} messages -> {out_path}")
    return 0
