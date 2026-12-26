"""
Interaction tools for the coding agent.

Provides:
- ``ask_user`` — pause and ask the user a clarifying question (wired to TUI
  ``QuestionPromptBar`` and omitted in headless/autonomous runs).
"""

import logging
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from src.core.orchestration import event_bus as _event_bus_module
from src.tools._tool import tool, PermissionKind

logger = logging.getLogger(__name__)

_USER_RESPONSE_TIMEOUT = 300  # 5 minutes
_WAIT_POLL_SLICE = 0.25


def _is_active_run_cancelled() -> bool:
    """Return True if the active orchestrator run has been cancelled."""
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
        cancel_ev = getattr(orch, "cancel_event", None) if orch is not None else None
        return bool(cancel_ev is not None and hasattr(cancel_ev, "is_set") and cancel_ev.is_set())
    except Exception:
        return False


def _run_declares_answers_possible() -> bool:
    """HL-2: True unless the active run's caller declared nobody can answer.

    The caller declares it on the orchestrator (``answers_possible``): the
    TUI and the worker say yes, ``--task`` headless says no.  Guessing from
    event-bus subscribers is NOT the mechanism — the HL-2 trap: the guess
    still waited wherever a subscriber existed but nobody could answer.
    An undeclared context keeps the legacy wait.
    """
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
        if orch is not None:
            return bool(getattr(orch, "answers_possible", True))
    except Exception:
        pass
    return True


@tool(tags=["coding", "planning", "debug", "review"], permission_kind=PermissionKind.NONE)
def ask_user(question: str, choices: Optional[List[str]] = None) -> Dict[str, Any]:
    """Pause and ask the user a clarifying question.

    Use when requirements are ambiguous, when a destructive action needs
    confirmation, or when multiple valid approaches exist and the user
    should choose. Do NOT use for routine status updates.

    Args:
        question: The question to present to the user.
        choices: Optional list of choice strings for multiple-choice questions.
                 Put the recommended option first when applicable. The TUI
                 displays selectable options plus a free-text fallback.

    Returns:
        status, question, answer (string from user), choice_index (int, if choices given).
    """
    if not question or not question.strip():
        return {"status": "error", "error": "question must be non-empty"}

    if choices is not None:
        if not isinstance(choices, list) or len(choices) < 2:
            return {
                "status": "error",
                "error": "choices must be a list with at least 2 items",
            }
        # Append options to the displayed question so TUI/fallback shows them
        options_str = "\n".join(f"  {i + 1}. {c}" for i, c in enumerate(choices))
        display_question = f"{question}\n\nOptions:\n{options_str}"
    else:
        display_question = question

    request_id = uuid.uuid4().hex[:12]
    reply_event = threading.Event()
    reply_container: Dict[str, Any] = {}

    def _on_user_response(payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        resp_id = str(payload.get("request_id") or "")
        if resp_id and resp_id != request_id:
            return
        reply_container["answer"] = str(payload.get("answer", ""))
        reply_container["cancelled"] = bool(payload.get("cancelled", False))
        reply_event.set()

    bus = None
    try:
        from src.tools.tools_config import is_autonomous
        if is_autonomous():
            return {
                "status": "error",
                "question": question,
                "answer": "",
                "error": "ask_user is unavailable in autonomous/headless mode; proceed with best-effort assumptions.",
            }
        if not _run_declares_answers_possible():
            return {
                "status": "error",
                "question": question,
                "answer": "",
                "error": (
                    "Nobody can answer questions in this run: no listener is "
                    "attached. Proceed with best-effort assumptions."
                ),
            }
        bus = _event_bus_module.get_event_bus()
        bus.subscribe("user.response", _on_user_response)
        bus.publish(
            "agent.waiting_for_user",
            {
                "request_id": request_id,
                "question": display_question,
                "raw_question": question,
                "choices": list(choices) if choices else [],
            },
        )

        deadline = time.monotonic() + _USER_RESPONSE_TIMEOUT
        replied = False
        while True:
            if _is_active_run_cancelled():
                return {
                    "status": "cancelled",
                    "question": question,
                    "answer": "",
                    "error": "Question cancelled because the run was interrupted.",
                }
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if reply_event.wait(timeout=min(_WAIT_POLL_SLICE, remaining)):
                replied = True
                break

        if not replied:
            return {
                "status": "timeout",
                "question": question,
                "answer": "",
                "error": f"No user response within {_USER_RESPONSE_TIMEOUT}s",
            }

        if reply_container.get("cancelled"):
            return {
                "status": "cancelled",
                "question": question,
                "answer": "",
                "error": "User dismissed the question without answering.",
            }

        answer = str(reply_container.get("answer", ""))
        result: Dict[str, Any] = {
            "status": "ok",
            "question": question,
            "answer": answer,
        }

        if choices:
            # Try numeric index first, then case-insensitive match
            choice_index = None
            try:
                idx = int(answer.strip()) - 1
                if 0 <= idx < len(choices):
                    choice_index = idx
                    answer = choices[idx]
            except (ValueError, TypeError):
                for i, c in enumerate(choices):
                    if c.strip().lower() == answer.strip().lower():
                        choice_index = i
                        break
            result["answer"] = answer
            result["choice_index"] = choice_index

        return result
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    finally:
        if bus is not None:
            try:
                bus.unsubscribe("user.response", _on_user_response)
            except Exception:
                pass
