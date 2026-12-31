"""S7 item 4: the part of the skill that fits, at most 30 lines.

When an area is found, the request to the model carries the fitting part of
the security-review skill — not the whole skill.  The skill is the
``security_review`` skill of the agent brain (Q9 replaced its content); this
module reads whatever skill file is there and picks the sections that fit
the OWASP categories of the open questions.  The section-to-category table
is updated together with the skill it reads.

The reading is crude and is recorded as such: sections are the numbered
steps of the skill's execution list; a section that does not fit is not
sent.  A skill that cannot be read sends no excerpt, and the request is the
request.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Sequence, Set

#: The security-review skill of the agent brain (PLAN.md Q9 replaced its
#: content with the short Top 10:2025 skill).
_SKILL = Path(__file__).resolve().parents[3] / "config" / "agent-brain" / "skills" / "security_review.md"

#: At most thirty lines ride in the request — not the whole skill.
_MOST_LINES = 30

#: A numbered step of the execution list: ``3. **Injection & traversal checks.**``
_STEP = re.compile(r"^\s*(\d+)\.\s+\*\*(.+?)\*\*")
#: Which step of the current skill fits which category.  Updated with the
#: Q9 replacement of the skill content (PLAN.md Q9).
_STEP_OF: Dict[str, str] = {
    "A01": "4",  # rights: authentication, authorization & cryptography
    "A02": "2",  # misconfiguration: trust boundaries
    "A03": "1",  # supply chain: packages trusted and pinned
    "A04": "4",  # secrets: value strong, kept out of the log
    "A05": "3",  # injection: text that becomes a command
    "A07": "4",  # sign-in: what happens when it fails
    "A08": "3",  # integrity: foreign data, kind checked before use
    "A09": "5",  # logging: failures without leaking a secret
    "A10": "5",  # errors: the failure path keeps its limits
}


def _sections(text: str) -> List[tuple[str, List[str]]]:
    """The numbered steps of the skill, as ``(number, lines)`` pairs.  The
    front matter and the prose before the first step are not steps."""
    found: List[tuple[str, List[str]]] = []
    current: List[str] | None = None
    number = ""
    for line in text.splitlines():
        match = _STEP.match(line)
        if match:
            if current is not None:
                found.append((number, current))
            number, current = match.group(1), [line.strip()]
        elif current is not None:
            current.append(line)
    if current is not None:
        found.append((number, current))
    return found


def excerpt_for(categories: Sequence[str]) -> str:
    """The part of the skill that fits *categories*, at most 30 lines, or
    ``""`` when the skill cannot be read or nothing fits."""
    wanted: Set[str] = set()
    for category in categories:
        step = _STEP_OF.get(str(category)[:3])
        if step:
            wanted.add(step)
    if not wanted:
        return ""
    try:
        text = _SKILL.read_text(encoding="utf-8")
    except OSError:
        return ""
    lines: List[str] = []
    for number, section in _sections(text):
        if number in wanted:
            lines.extend(section)
            lines.append("")
    if not lines:
        return ""
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines[:_MOST_LINES])


__all__ = ["_MOST_LINES", "excerpt_for"]
