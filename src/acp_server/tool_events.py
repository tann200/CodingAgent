"""N2: tool calls and approvals over the protocol, for ``CodingAgentServer``.

Split out of ``agent.py`` to keep it inside the 800-LOC limit (AGENTS.md: new
monoliths are forbidden).  Every function works on the server through its
public state (``_emit``, ``_tool_calls``, ``_conn``, ``_loop``); the event
handlers run on the thread of the run and return at once — a question is
handed to the loop, and the gate waits by itself.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

# The untrusted-folder question (N2 item 5), asked once on the first prompt.
TRUST_QUESTION = "Do you trust this folder? Its settings, hooks and skills then count."

# A question waits at most this long; the approval gate itself gives up at 120s.
ASK_TIMEOUT = 150.0


def content_text(content: Any) -> str:
    """The text of a tool event's content (the events carry one text block)."""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "") or ""))
            else:
                text = getattr(item, "text", None)
                if text:
                    parts.append(str(text))
    return "\n".join(part for part in parts if part)


def _text_block(text: str) -> Any:
    """A text block the way a tool call update carries it (tag ``content``)."""
    from acp import schema

    return schema.ContentToolCallContent(
        type="content", content=schema.TextContentBlock(type="text", text=text)
    )


def failed_update(call_id: str, error: Any, info: dict) -> Any:
    """``failed`` with the first line of the error (N2 item 1)."""
    from src.acp_server import updates

    text = str(error or "")
    first = next((line for line in text.splitlines() if line.strip()), "") or "failed"
    fields: dict[str, Any] = {
        "status": "failed",
        "content": [_text_block(updates.bound_output(first))],
    }
    if info.get("title"):
        fields["title"] = info["title"]
    return _update(call_id, **fields)


def _update(call_id: str, **fields: Any) -> Any:
    """A tool call update that only replaces the fields given.

    ``ToolCallProgress`` is the wire shape of a tool call update: the plain
    ``ToolCallUpdate`` carries no ``sessionUpdate`` tag, and without it the
    client cannot route the notification.
    """
    from acp import schema

    clean = {k: v for k, v in fields.items() if v is not None}
    return schema.ToolCallProgress(tool_call_id=call_id, **clean)


def setup_tool_events(server: Any, session_id: str) -> None:
    """Subscribe to this run's tool events on the orchestrator's bus."""
    from acp import schema

    from src.acp_server import updates

    orchestrator = server._orchestrator
    if orchestrator is None:
        return
    workdir = str(server._session_dir or "")
    bus = orchestrator.event_bus

    def _data(payload: Any) -> dict:
        return payload if isinstance(payload, dict) else {}

    def _remember(call_id: str, tool: str, args: dict) -> dict:
        info = server._tool_calls.get(call_id) or {}
        if not info.get("title"):
            info["title"] = updates.title_of(tool, args, workdir)
            info["kind"] = updates.kind_of(tool)
        info["call_id"] = call_id
        info["tool"] = tool
        info["args"] = args
        info["session_id"] = session_id
        server._tool_calls[call_id] = info
        return info

    def _on_start(payload: Any) -> None:
        data = _data(payload)
        call_id = str(data.get("tool_call_id", "") or "")
        if not call_id:
            return
        tool = str(data.get("tool", "") or "")
        raw_args = data.get("args")
        args = raw_args if isinstance(raw_args, dict) else {}
        info = _remember(call_id, tool, args)
        if info.pop("asked", False):
            # The app already saw this call pending; the run goes on with it.
            server._emit(session_id, _update(call_id, status="in_progress"))
        else:
            server._emit(
                session_id,
                schema.ToolCallStart(
                    session_update="tool_call", tool_call_id=call_id, name=tool,
                    kind=info.get("kind"), title=str(info.get("title") or ""),
                    status="in_progress",
                ),
            )

    def _on_finish(payload: Any) -> None:
        data = _data(payload)
        call_id = str(data.get("tool_call_id", "") or "")
        if not call_id:
            return
        info = server._tool_calls.pop(call_id, {})
        tool = info.get("tool") or str(data.get("title", "") or "")
        kind = info.get("kind") or updates.kind_of(tool)
        title = info.get("title") or updates.title_of(tool, info.get("args") or {}, workdir)
        raw_output = data.get("raw_output")
        raw = raw_output if isinstance(raw_output, dict) else {}
        failed = raw.get("ok") is False or str(raw.get("status") or "") in ("error", "rejected")
        if failed:
            server._emit(session_id, failed_update(call_id, raw.get("error"), info))
            return
        title = updates.finish_title(tool, title, raw)
        blocks: list = []
        args = info.get("args") or {}
        path = args.get("path") or args.get("file_path")
        if path and kind in ("edit", "delete"):
            diff = updates.diff_for(orchestrator, path, workdir, deleted=kind == "delete")
            if diff:
                blocks.append(
                    schema.FileEditToolCallContent(
                        type="diff", path=diff[0], old_text=diff[1], new_text=diff[2]
                    )
                )
        bounded = updates.bound_output(content_text(data.get("content")))
        if bounded:
            blocks.append(_text_block(bounded))
        server._emit(
            session_id,
            _update(call_id, status="completed", title=title, content=blocks or None),
        )

    def _on_error(payload: Any) -> None:
        data = _data(payload)
        call_id = str(data.get("tool_call_id", "") or "")
        if not call_id:
            return
        info = server._tool_calls.pop(call_id, {})
        server._emit(session_id, failed_update(call_id, data.get("error"), info))

    def _on_tool_permission(payload: Any) -> None:
        data = _data(payload)
        call_id = str(data.get("tool_id", "") or "")
        tool = str(data.get("tool", "") or "")
        if not call_id or not tool:
            return
        raw_args = data.get("args")
        args = raw_args if isinstance(raw_args, dict) else {}
        digest = str(data.get("action_digest", "") or "")
        sid = str(data.get("session_id", "") or "") or session_id
        info = _remember(call_id, tool, args)
        if tool == "ask_user":
            # N7: the question itself is the interaction — a Yes/No gate in
            # front of it would ask twice.  The question bridge (questions.py)
            # asks the real question; this call is granted at once.
            info["gate"] = ("tool", call_id, digest, sid)
            resolve_gate(server, info, granted=True, option_id="")
            return
        info["gate"] = ("tool", call_id, digest, sid)
        info["asked"] = True
        server._emit(
            session_id,
            schema.ToolCallStart(
                session_update="tool_call", tool_call_id=call_id, name=tool,
                kind=info.get("kind"), title=str(info.get("title") or ""), status="pending",
            ),
        )
        ask_on_loop(server, info)

    def _on_bash_approval(payload: Any) -> None:
        data = _data(payload)
        tool_id = str(data.get("tool_id", "") or "")
        command = str(data.get("command", "") or "")
        if not tool_id:
            return
        digest = str(data.get("action_digest", "") or "")
        sid = str(data.get("session_id", "") or "") or session_id
        # The question is about the bash call running right now: attach it
        # to that call, so the app sees one call, not two.
        target: Optional[str] = None
        for cid, info in list(server._tool_calls.items()):
            if info.get("tool") == "bash" and not info.get("gate"):
                stored = str((info.get("args") or {}).get("command", ""))
                if command == stored or (stored and command.startswith(stored)):
                    target = cid
                    break
        if target is None:
            info = _remember(tool_id, "bash", {"command": command})
        else:
            info = server._tool_calls[target]
            info["session_id"] = sid
            info["args"] = {**(info.get("args") or {}), "command": command}  # the start event has 200 characters
        info["gate"] = ("bash", tool_id, digest, sid)
        info["asked"] = True
        ask_on_loop(server, info)

    server._tool_handlers = [
        ("tool.execute.start", _on_start),
        ("tool.execute.finish", _on_finish),
        ("tool.execute.error", _on_error),
        ("tool.permission_required", _on_tool_permission),
        ("bash.approval_required", _on_bash_approval),
    ]
    for name, handler in server._tool_handlers:
        try:
            bus.subscribe(name, handler)
        except Exception:
            pass


def teardown_tool_events(server: Any) -> None:
    """Unsubscribe this run's tool handlers."""
    orchestrator = server._orchestrator
    handlers, server._tool_handlers = server._tool_handlers, []
    if orchestrator is None:
        return
    for name, handler in handlers:
        try:
            orchestrator.event_bus.unsubscribe(name, handler)
        except Exception:
            pass


def ask_on_loop(server: Any, info: dict) -> None:
    """Give the question to the loop and return; the gate waits by itself."""
    loop = server._loop
    if loop is None:
        resolve_gate(server, info, granted=False, option_id="", timed_out=True)
        return
    try:
        asyncio.run_coroutine_threadsafe(ask_permission(server, info), loop)
    except Exception:
        resolve_gate(server, info, granted=False, option_id="", timed_out=True)


async def ask_permission(server: Any, info: dict) -> None:
    """One question on the loop thread. A failure, a raise or a timeout is a no."""
    from acp import schema

    from src.acp_server import approvals

    conn = server._conn
    session_id = info.get("session_id") or server._session_id or ""
    if conn is None or server._app_gone:
        resolve_gate(server, info, granted=False, option_id="", timed_out=True)
        return
    # Nobody says yes to a command that they cannot see: the title is short, so the whole goes below it.
    command = str((info.get("args") or {}).get("command") or "")
    whole = command and (len(command) > 100 or "\n" in command)
    tool_call = schema.ToolCallUpdate(
        tool_call_id=info.get("call_id", ""),
        kind=info.get("kind"),
        title=info.get("title"),
        status="pending",
        content=[_text_block(command)] if whole else None,
        raw_input=info.get("args") or None,
    )
    options = approvals.options_for(info.get("tool", ""), info.get("args") or {})
    try:
        resp = await asyncio.wait_for(
            conn.request_permission(session_id=session_id, tool_call=tool_call, options=options),
            timeout=ASK_TIMEOUT,
        )
    except asyncio.TimeoutError:
        resolve_gate(server, info, granted=False, option_id="", timed_out=True)
        return
    except Exception:
        resp = None  # a request that fails or raises is a no
    granted, option_id = approvals.decide(resp)
    resolve_gate(server, info, granted=granted, option_id=option_id)


def resolve_gate(
    server: Any,
    info: dict,
    *,
    granted: bool,
    option_id: str,
    timed_out: bool = False,
) -> None:
    """Publish the answer — the digest always goes back — and close the call."""
    from src.acp_server import approvals

    gate = info.get("gate") or (
        "tool", info.get("call_id", ""), "", info.get("session_id") or ""
    )
    gate_kind, tool_id, digest, sid = gate
    session_id = info.get("session_id") or server._session_id or ""
    # Was the gate still there when the answer arrived? An answer after the
    # time is over is a no, whatever the answer says.
    try:
        from src.core.orchestration.approval_gate import is_bash_pending, is_tool_pending

        pending = (
            is_bash_pending(tool_id) if gate_kind == "bash" else is_tool_pending(tool_id)
        )
    except Exception:
        pending = True
    granted = granted and pending
    orchestrator = server._orchestrator
    if granted and option_id == approvals.SESSION:
        # A yes for the session records its coverage before the grant.
        try:
            approvals.record_session(info.get("tool", ""), info.get("args") or {})
        except Exception:
            pass
    if orchestrator is not None:
        if gate_kind == "bash":
            names = ("bash.approval_granted", "bash.approval_denied")
        else:
            names = ("tool.permission_granted", "tool.permission_denied")
        try:
            orchestrator.event_bus.publish(
                names[0] if granted else names[1],
                {"tool_id": tool_id, "session_id": sid, "action_digest": digest},
            )
        except Exception:
            pass
    if gate_kind == "bash" or granted:
        # The bash call and every granted call are closed by their own
        # finish or error event; only a no needs a word here.
        return
    if not granted and pending and not timed_out:
        text = "Denied by the user; the tool did not run."
    else:
        text = "Nobody answered in time; the tool did not run."
    call_id = info.get("call_id", "")
    if call_id:
        server._emit(session_id, _update(call_id, status="failed", content=[_text_block(text)]))
    server._tool_calls.pop(call_id, None)


async def ask_trust(server: Any) -> None:
    """The untrusted-folder question: once, on the first prompt (N2 item 5).

    Without a yes the folder stays untrusted and the run works on.
    """
    from acp import schema

    conn = server._conn
    if conn is None or server._app_gone or server._session_id is None:
        return
    options = [
        schema.PermissionOption(
            option_id="trust", name="Yes, I trust this folder", kind="allow_once"
        ),
        schema.PermissionOption(option_id="keep", name="Not now", kind="reject_once"),
    ]
    tool_call = schema.ToolCallUpdate(
        tool_call_id="trust-folder", kind="other", title=TRUST_QUESTION, status="pending"
    )
    try:
        asked = asyncio.ensure_future(
            conn.request_permission(session_id=server._session_id, tool_call=tool_call, options=options)
        )
        while not asked.done():
            await asyncio.wait({asked}, timeout=0.2)
            if server._cancel.is_set() or server._app_gone:
                asked.cancel()
                return
        resp = asked.result()
    except Exception:
        resp = None
    outcome = getattr(resp, "outcome", None)
    if (
        getattr(outcome, "outcome", None) == "selected"
        and str(getattr(outcome, "option_id", "")) == "trust"
    ):
        server._trusted = True
        orchestrator = server._orchestrator
        if orchestrator is not None:
            try:
                orchestrator.trusted = True
            except Exception:
                pass
        # D5 item 1: a yes to the folder brings the project settings — the
        # trusted project's permissionMode and settings now count.
        from src.core.orchestration.project_settings import apply_project_settings

        try:
            apply_project_settings(server._session_dir, trusted=True)
        except Exception:
            pass


__all__ = [
    "ASK_TIMEOUT",
    "TRUST_QUESTION",
    "ask_on_loop",
    "ask_permission",
    "ask_trust",
    "content_text",
    "failed_update",
    "resolve_gate",
    "setup_tool_events",
    "teardown_tool_events",
]
