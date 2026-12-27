"""Answers that end a run although the work is not finished (FA26-41, FA26-27)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Optional

from src.core.inference.thinking_utils import strip_thinking

#: Reminders in a row before the answer is accepted as it is.
_MOST_IN_A_ROW = {"announced_next_step": 2, "no_final_answer": 1}

_VERB = r"(?:run|re-?run|check|test|verify|look|read|edit|fix|add|update|create|write|clean|delete|remove|try|find|search|inspect|see|make|apply|confirm|reproduce)"
_ANNOUNCES = re.compile(
    rf"^(?:(?:now|next|then|first|finally|so|ok(?:ay)?),?\s+)*"
    rf"(?:let me(?: now| also)?\s+{_VERB}|let's\s+{_VERB}|"
    rf"i(?:'ll|’ll| will|'m going to|’m going to| am going to)(?: now| also| then)?\s+{_VERB}|"
    rf"(?<=now ){_VERB}|(?<=next, ){_VERB})\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def unfinished_reason(text: Optional[str], tool_calls: int) -> Optional[str]:
    """Why *text* cannot be the final answer of a run that used tools, or None."""
    if tool_calls <= 0:
        return None
    clean = strip_thinking(text or "").strip()
    if not clean:
        return "no_final_answer"
    last_line = clean.splitlines()[-1].strip()
    if _ANNOUNCES.match(_SENTENCE_END.split(last_line)[-1]):
        return "announced_next_step"
    return None


def should_ask_again(reason: Optional[str], reminders_in_a_row: int) -> bool:
    """A reminder is useful; after a few in a row the answer counts as it is."""
    return reason is not None and reminders_in_a_row < _MOST_IN_A_ROW[reason]


def answer_without_text(changed: Iterable[str], working_dir: Optional[str]) -> str:
    """What a run changed, for a model that ended without a word; "" if nothing."""
    root = Path(working_dir or ".").resolve()
    names = []
    for item in changed:
        path = Path(item) if Path(item).is_absolute() else root / item
        if path.is_file() and ".pytest_cache" not in path.parts:
            names.append(path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path))
    if not names:
        return ""
    return "The model ended without a final answer. Changed files: " + ", ".join(sorted(set(names))[:20])


__all__ = ["answer_without_text", "should_ask_again", "unfinished_reason"]
