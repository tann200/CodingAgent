"""N7 item 1: ``ask_user`` over the protocol — one question, one window.

The tool publishes ``agent.waiting_for_user`` (``request_id``,
``raw_question``, ``choices``) on the run's event bus and waits for
``user.response`` (``request_id``, ``answer``, ``cancelled``).  This module
is the window's side of that exchange:

* **With choices**: one ``request_permission`` with one option for each
  choice and a Skip.  The chosen option is the answer; a Skip, a no, a
  timeout or a failure is ``cancelled: true``.
* **Without choices**: the question as a message, then ``cancelled: true``
  at once, so the run goes on with an assumption — the user's next prompt
  is the answer.  No forms tonight.

The handlers run on the thread of the run and return at once; a question
with choices is handed to the loop and the gate waits by itself (the N2
pattern).  Setup and teardown ride the run's subscription list: every
handler appended to ``server._tool_handlers`` is unsubscribed by
``tool_events.teardown_tool_events``.
"""
from __future__ import annotations

import asyncio
from typing import Any, List, Tuple

#: The option that is not a choice: the user declines to choose.
SKIP_OPTION_ID = "skip"
SKIP_OPTION_NAME = "Skip"


def _publish_response(server: Any, request_id: str, answer: str, cancelled: bool) -> None:
    """One ``user.response`` on the run's bus — the tool's gate wakes."""
    orchestrator = server._orchestrator
    if orchestrator is None:
        return
    try:
        orchestrator.event_bus.publish(
            "user.response",
            {"request_id": request_id, "answer": answer, "cancelled": cancelled},
        )
    except Exception:
        pass


def _redact(server: Any, text: str) -> str:
    """The question is model text: secrets never leave through it."""
    try:
        from src.core.security.redaction import redact_secrets

        return redact_secrets(text)
    except Exception:
        return "(The question could not be shown.)"


def _decide(resp: Any, choices: List[str]) -> Tuple[str, bool]:
    """The chosen option is the answer; a Skip, a no or nothing is cancelled."""
    outcome = getattr(resp, "outcome", None)
    if getattr(outcome, "outcome", None) != "selected":
        return "", True
    option_id = str(getattr(outcome, "option_id", ""))
    if option_id == SKIP_OPTION_ID:
        return "", True
    if option_id.startswith("choice-"):
        try:
            index = int(option_id[len("choice-") :])
        except ValueError:
            return "", True
        if 0 <= index < len(choices):
            return choices[index], False
    return "", True


async def ask_question(server: Any, request_id: str, question: str, choices: List[str]) -> None:
    """One question on the loop thread. A failure, a raise, a timeout or a
    Skip is a cancelled answer: the run goes on with an assumption."""
    from acp import schema

    from src.acp_server.tool_events import ASK_TIMEOUT

    conn = server._conn
    if conn is None or server._app_gone or server._session_id is None:
        _publish_response(server, request_id, "", True)
        return
    try:
        options = [
            schema.PermissionOption(
                option_id=f"choice-{index}", name=choice, kind="allow_once"
            )
            for index, choice in enumerate(choices)
        ]
        options.append(
            schema.PermissionOption(option_id=SKIP_OPTION_ID, name=SKIP_OPTION_NAME, kind="reject_once")
        )
        tool_call = schema.ToolCallUpdate(
            tool_call_id=f"ask-user-{request_id}",
            kind="other",
            title=question,
            status="pending",
        )
        resp = await asyncio.wait_for(
            conn.request_permission(
                session_id=server._session_id, tool_call=tool_call, options=options
            ),
            timeout=ASK_TIMEOUT,
        )
    except asyncio.TimeoutError:
        _publish_response(server, request_id, "", True)
        return
    except Exception:
        # A request that fails or raises — even while the options are built —
        # is a cancelled answer: the tool's gate always wakes.
        resp = None
    answer, cancelled = _decide(resp, choices)
    _publish_response(server, request_id, answer, cancelled)


def _on_waiting(server: Any, payload: Any) -> None:
    """The tool thread: answer at once without choices, or ask with them."""
    info = payload if isinstance(payload, dict) else {}
    request_id = str(info.get("request_id") or "")
    question = _redact(server, str(info.get("raw_question") or ""))
    try:
        choices = [
            _redact(server, str(choice))
            for choice in (info.get("choices") or [])
            if str(choice)
        ]
    except Exception:
        choices = []
    if not choices:
        # The question as a message, then cancelled at once: the run goes on
        # with an assumption and the user's next prompt is the answer.
        try:
            server._emit(server._session_id or "", server._message(question))
        except Exception:
            pass
        _publish_response(server, request_id, "", True)
        return
    _schedule(server, request_id, question, choices)


def _schedule(server: Any, request_id: str, question: str, choices: List[str]) -> None:
    loop = server._loop
    if loop is None:
        _publish_response(server, request_id, "", True)
        return
    try:
        asyncio.run_coroutine_threadsafe(ask_question(server, request_id, question, choices), loop)
    except Exception:
        _publish_response(server, request_id, "", True)


def setup_questions(server: Any) -> None:
    """Subscribe the question bridge for one run (the N2 subscription pattern)."""
    orchestrator = server._orchestrator
    if orchestrator is None:
        return

    def _handler(payload: Any) -> None:
        _on_waiting(server, payload)

    try:
        orchestrator.event_bus.subscribe("agent.waiting_for_user", _handler)
        server._tool_handlers.append(("agent.waiting_for_user", _handler))
    except Exception:
        pass


__all__ = ["SKIP_OPTION_ID", "SKIP_OPTION_NAME", "ask_question", "setup_questions"]
