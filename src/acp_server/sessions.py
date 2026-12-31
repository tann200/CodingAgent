"""D5 (APP-3 first part): the ACP side of sessions.

The terminal keeps a session in two places: the canonical store
(``orch.session_store``, SQLite) and a redacted JSON projection
(``session_snapshot``) that ``/sessions`` and ``codingagent session list``
read.  This module does the same for the ACP window:

* after each run the session is saved as the terminal does it, named from the
  first words of the first prompt, so the terminal can list and resume it;
* ``list_sessions`` shows only this project's sessions, newest first, 50 at a
  time, the cursor a number as text;
* ``load_session`` follows the terminal's ``saved_messages`` rules — the same
  folder, a valid id, not while a run works — puts the messages into the
  engine, and sends the conversation back out with secrets removed (the words
  of the user and the answers, never a tool result).

A private run (``CODINGAGENT_PRIVATE``) writes nothing and lists nothing.  The
id in a request is text from outside: it is validated before any path is built
from it.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, List, Optional, Tuple

logger = logging.getLogger(__name__)

#: 50 at a time (D5 item 3); the cursor is a number as text.
_PAGE = 50
#: How far the project filter reaches when paging.
_SCAN_LIMIT = 500
#: The terminal's words when the session is for another folder.
_WRONG_FOLDER = "Open the saved workspace first"


def _request_error(text: str) -> Any:
    from acp import RequestError

    return RequestError(-32602, text)


def validate_id(session_id: Any) -> str:
    """The session id, validated before any path is built from it (D5 trap)."""
    from src.core.session_snapshot import _validate_session_id

    try:
        return _validate_session_id(session_id)
    except ValueError:
        raise _request_error(f"Unsafe session_id: {session_id!r}") from None


def saved_projection(session_id: str) -> Any:
    """The saved projection for *session_id*, or None (the id is already safe)."""
    from src.core.session_snapshot import load_session

    try:
        return load_session(session_id)
    except Exception:
        return None


def _same_folder(a: str, b: str) -> bool:
    try:
        return bool(a) and Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def check_saved_folder(projection: Any, folder: str) -> None:
    """Raise when the saved session is for another folder (D5 item 4).

    The terminal's rule, in the terminal's words.  A session with no recorded
    folder is taken as this project's (the store is per folder).
    """
    if projection is None:
        return
    wd = str(getattr(projection, "working_dir", "") or "")
    if not wd:
        return
    if not _same_folder(wd, folder):
        raise _request_error(_WRONG_FOLDER)


def list_project_sessions(folder: str, cursor: Any) -> Tuple[List[Any], Optional[str]]:
    """This project's sessions, newest first, 50 at a time (D5 item 3).

    A private run lists nothing.  *cursor* is a number as text (an offset);
    returns ``(page, next_cursor)`` where *next_cursor* is None at the end.
    """
    from src.core.io_utils import is_private_mode
    from src.core.session_snapshot import list_sessions

    if is_private_mode():
        return [], None
    resolved = str(Path(folder).resolve())
    try:
        all_sessions = list_sessions(limit=_SCAN_LIMIT)
    except Exception:
        return [], None
    mine = [s for s in all_sessions if _same_folder(getattr(s, "working_dir", ""), resolved)]
    start = 0
    text = str(cursor or "").strip()
    if text.isdigit():
        start = int(text)
    page = mine[start : start + _PAGE]
    next_cursor = str(start + _PAGE) if start + _PAGE < len(mine) else None
    return [_session_info(s) for s in page], next_cursor


def _session_info(session: Any) -> Any:
    from acp import schema

    updated = str(getattr(session, "created_at", "") or "")
    if not updated:
        try:
            updated = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(session.timestamp)))
        except Exception:
            updated = ""
    return schema.SessionInfo(
        session_id=str(session.session_id),
        cwd=str(getattr(session, "working_dir", "") or ""),
        title=str(getattr(session, "task_name", "") or ""),
        updated_at=updated,
    )


def load_messages(orchestrator: Any, session_id: str, projection: Any) -> List[dict]:
    """The conversation to put into the engine (D5 item 4).

    The canonical store is the source; the saved projection is the fallback.
    The folder rule was already checked by the caller.  Raises when the
    session is nowhere.
    """
    messages: List[dict] = []
    store = getattr(orchestrator, "session_store", None)
    if store is not None:
        try:
            messages = [
                {"role": str(m.get("role", "")), "content": m.get("content", "")}
                for m in (store.get_messages(session_id) or [])
                if isinstance(m, dict)
            ]
        except Exception:
            messages = []
    if not messages and projection is not None:
        messages = [
            {"role": str(m.get("role", "")), "content": m.get("content", "")}
            for m in (getattr(projection, "messages", None) or [])
            if isinstance(m, dict)
        ]
    if not messages:
        raise _request_error(f"Session '{session_id}' was not found in this project.")
    return messages


def hydrate(orchestrator: Any, session_id: str, messages: List[dict]) -> None:
    """Put the messages into the engine, as ``resume_session`` does (D5 item 4)."""
    try:
        start = getattr(orchestrator, "start_new_task", None)
        if callable(start):
            start()
    except Exception:
        pass
    try:
        orchestrator._current_task_id = session_id
    except Exception:
        pass
    msg_mgr = getattr(orchestrator, "msg_mgr", None) or getattr(
        orchestrator, "message_manager", None
    )
    if msg_mgr is None:
        return
    try:
        if hasattr(msg_mgr, "clear"):
            msg_mgr.clear()
        for m in messages:
            role = m.get("role")
            content = m.get("content")
            if role and content:
                msg_mgr.append(role, content)
    except Exception as exc:
        logger.debug("acp sessions: hydrate failed: %s", exc)


def emit_conversation(server: Any, session_id: str, messages: List[dict]) -> None:
    """Send the conversation back out: the user's words and the answers (D5 item 4).

    Tool results are not sent.  Secrets are removed.  The whole conversation
    goes out before ``load_session`` answers.
    """
    from acp import schema

    from src.core.security.redaction import redact_secrets

    for m in messages:
        role = str(m.get("role", "")).lower()
        content = m.get("content", "")
        if not isinstance(content, str) or not content.strip():
            continue
        if role in ("user", "human"):
            update: Any = schema.UserMessageChunk(
                content=schema.TextContentBlock(type="text", text=redact_secrets(content))
            )
        elif role in ("assistant", "ai"):
            update = schema.AgentMessageChunk(
                content=schema.TextContentBlock(type="text", text=redact_secrets(content))
            )
        else:
            continue  # a tool result or a system note: not part of the words
        server._emit(session_id, update)


def save_after_run(server: Any) -> None:
    """Save the session after a run, as the terminal does it (D5 item 2).

    Named from the first words of the first prompt, so ``/sessions`` and
    ``codingagent session list`` show it.  A private run writes nothing.
    """
    from src.core.io_utils import is_private_mode
    from src.core.session_snapshot import StoredSession, save_session

    if is_private_mode():
        return
    orchestrator = server._orchestrator
    session_id = server._session_id
    folder = server._session_dir
    if orchestrator is None or not session_id or not folder:
        return
    msg_mgr = getattr(orchestrator, "msg_mgr", None) or getattr(
        orchestrator, "message_manager", None
    )
    history = list(getattr(msg_mgr, "messages", []) or []) if msg_mgr is not None else []
    history = [m for m in history if isinstance(m, dict) and m.get("role") and m.get("content")]
    if not history:
        return
    first_user = next(
        (str(m["content"])[:60] for m in history if str(m.get("role", "")).lower() in ("user", "human")),
        "",
    )
    input_tokens, output_tokens = _usage_totals(orchestrator, session_id)
    try:
        save_session(
            StoredSession(
                version=1,
                session_id=str(session_id),
                task_name=first_user,
                working_dir=str(folder),
                messages=[{"role": str(m["role"]), "content": str(m["content"])} for m in history],
                message_count=len(history),
                turn_count=sum(1 for m in history if str(m.get("role", "")).lower() in ("user", "human")),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                timestamp=time.time(),
            )
        )
    except Exception as exc:
        logger.debug("acp sessions: snapshot save failed: %s", exc)


def _usage_totals(orchestrator: Any, session_id: str) -> Tuple[int, int]:
    """ ``(input_tokens, output_tokens)`` from the token monitor, else (0, 0)."""
    try:
        monitor = getattr(orchestrator, "token_monitor", None)
        if monitor is None:
            return (0, 0)
        budget = monitor.get_budget(session_id=session_id)
        return (int(budget.prompt_tokens), int(budget.completion_tokens))
    except Exception:
        return (0, 0)


__all__ = [
    "check_saved_folder",
    "emit_conversation",
    "hydrate",
    "list_project_sessions",
    "load_messages",
    "save_after_run",
    "saved_projection",
    "validate_id",
]
