"""``@file`` in the message box: finding the name that is being typed, and the names in a message (TUI-35)."""

from __future__ import annotations

import re

#: ``@name`` or ``@"name with spaces"``. Not in the middle of a word: an address is no file.
MENTION = re.compile(r'(?<![\w.])@(?:"([^"\n]+)"|(\S+))')
_TYPING = re.compile(r'(?<![\w.])@(?:"([^"\n]*)|([^\s"]*))$')


def being_typed(text: str) -> tuple[int, str] | None:
    """Where the mention at the end of *text* begins, and its letters so far."""
    found = _TYPING.search(text)
    return (found.start(), found.group(1) or found.group(2) or "") if found else None


def as_mention(name: str) -> str:
    return f'@"{name}"' if re.search(r"\s", name) else f"@{name}"


def candidates(name: str) -> list[str]:
    """The name as typed, then without the comma or full stop that belongs to the sentence."""
    bare = name.rstrip(".,;:!?)]}'\"")
    return [name] if bare == name or not bare else [name, bare]
