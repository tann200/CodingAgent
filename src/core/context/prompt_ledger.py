"""Append-only prompts: each request extends the previous one (FA26-F4).

Local engines reuse only an unchanged beginning of the prompt.  Two things used
to change text that had already been sent:

* the trailing ``<turn_state>`` note and the plan anchor moved to the new end on
  every turn, so the request never extended the previous one;
* pruning rewrote one more old tool output on every turn once the history passed
  its limit.

The ledger remembers what was sent.  A note stays where it was sent and is sent
again only when its text changes.  Old tool outputs are shortened in one larger
step, and the result is kept.

It lives on the orchestrator and is only a cache aid: whenever the history does
not match what was recorded (compaction, another session), it starts over and
the prompt is built as before.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.context.token_truncation import estimate_text_tokens

_ATTR = "_prompt_ledger"
_NOTE_KINDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("turn state", ("<turn_state>",)),
    ("plan", ("ACTIVE PLAN (step", "GOAL: ")),
)
_STEP_AT = 0.46
_STEP_KEEPS = 0.38
_REPLACES = "(This replaces the earlier {kind} note.)\n"
_WITHDRAWN = "(The earlier {kind} note no longer applies.)"

Message = Dict[str, Any]
Signature = Tuple[str, str]


@dataclass
class _Note:
    kind: str
    text: str  # as built, "" when withdrawn
    sent: str  # as sent
    history_length: int
    after: Signature  # the message it was sent behind


@dataclass
class PromptLedger:
    notes: List[_Note] = field(default_factory=list)
    shortened: Dict[str, str] = field(default_factory=dict)
    history_length: int = 0

    def clear_notes(self) -> None:
        self.notes.clear()


def _ledger(orchestrator: Any) -> Optional[PromptLedger]:
    if orchestrator is None:
        return None
    ledger = getattr(orchestrator, _ATTR, None)
    if isinstance(ledger, PromptLedger):
        return ledger
    ledger = PromptLedger()
    try:
        setattr(orchestrator, _ATTR, ledger)
    except (AttributeError, TypeError):
        return None
    return ledger


def _signature(message: Mapping[str, Any]) -> Signature:
    """Identity that survives shortening of the content."""
    calls = message.get("tool_calls")
    first = calls[0] if isinstance(calls, list) and calls else None
    call_id = first.get("id") if isinstance(first, Mapping) else message.get("tool_call_id")
    return str(message.get("role") or ""), str(call_id or "")


def _note_kind(message: Mapping[str, Any]) -> Optional[str]:
    content = message.get("content")
    if message.get("role") != "user" or not isinstance(content, str):
        return None
    for kind, starts in _NOTE_KINDS:
        if content.startswith(starts):
            return kind
    return None


def keep_sent_notes(
    orchestrator: Any, history: Sequence[Mapping[str, Any]], messages: List[Message],
) -> List[Message]:
    """Put earlier notes back where they were sent; add only changed ones."""
    ledger = _ledger(orchestrator)
    if ledger is None or len(messages) < 2:
        return messages
    base = list(messages)
    fresh: Dict[str, str] = {}
    while len(base) > 2 and (kind := _note_kind(base[-1])) is not None and kind not in fresh:
        fresh[kind] = str(base.pop()["content"])

    length = len(history)
    if length < ledger.history_length:
        ledger.clear_notes()  # compacted or replaced
    ledger.history_length = length

    def place(note: _Note) -> int:
        """Index in *base* that the note was sent at, counted from the end."""
        return len(base) - (length - note.history_length)

    for note in ledger.notes:
        index = place(note)
        if index > len(base) or (index >= 2 and _signature(base[index - 1]) != note.after):
            ledger.clear_notes()
            break

    current = {note.kind: note.text for note in ledger.notes}  # the last one wins
    for kind, _starts in _NOTE_KINDS:
        text = fresh.get(kind, "")
        if text == current.get(kind, ""):
            continue
        if not text:
            sent = _WITHDRAWN.format(kind=kind)
        else:
            sent = (_REPLACES.format(kind=kind) if current.get(kind) else "") + text
        ledger.notes.append(_Note(kind, text, sent, length, _signature(base[-1])))

    out: List[Message] = []
    waiting = [(place(note), note) for note in ledger.notes]
    for index in range(len(base) + 1):
        # Below 2 the note stood in a part of the history that was dropped.
        out += [{"role": "user", "content": note.sent}
                for at, note in waiting if at == index and at >= 2]
        if index < len(base):
            out.append(base[index])
    return out


def _content_key(message: Mapping[str, Any]) -> str:
    content = str(message.get("content") or "")
    digest = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
    return f"{message.get('role')}|{message.get('tool_call_id')}|{digest}"


def shorten_old_outputs(
    orchestrator: Any,
    history: List[Message],
    *,
    token_budget: int,
    shorten: Callable[[List[Message], int], List[Message]],
    most: int = 40_000,
    step_at: Optional[float] = None,
) -> List[Message]:
    """Shorten old tool outputs in steps instead of every turn; keep the result.

    A step starts at ``_STEP_AT`` of the budget and leaves ``_STEP_KEEPS`` (at
    most *most* tokens) untouched.  It has to start below 50%: there the prompt
    builder clears every output older than three turns, again on every turn.
    With *step_at*, which the builder then gets too, the step starts there.
    """
    keep = max(4_000, min(most, int(token_budget * _STEP_KEEPS)))
    ledger = _ledger(orchestrator)
    if ledger is None:
        return shorten(history, keep)
    known = [
        {**message, "content": ledger.shortened[key]}
        if (key := _content_key(message)) in ledger.shortened else message
        for message in history
    ]
    limit = max(keep, min(keep + keep // 2, int(token_budget * _STEP_AT)))
    if step_at is not None:
        limit = max(keep, int(token_budget * step_at))
    if sum(estimate_text_tokens(str(m.get("content") or "")) for m in known) <= limit:
        return known
    result = shorten(known, keep)
    for original, before, after in zip(history, known, result, strict=True):
        if after.get("content") != before.get("content"):
            ledger.shortened[_content_key(original)] = str(after.get("content") or "")
    return result


__all__ = ["PromptLedger", "keep_sent_notes", "shorten_old_outputs"]
