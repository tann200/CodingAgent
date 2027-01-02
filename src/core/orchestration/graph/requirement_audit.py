"""SM-5 / TG-34 (V1): numbered-requirement completion audit.

The 4497 false-success family (analysis 2027-01-02, §4): a run completes
2/3 of a numbered spec and still yields a success receipt — the visible
tests cover requirement 1, and the outcome-shape requirement was never
produced.  This audit is the deterministic enforcement layer (TG-34
owner decision 2026-12-25, option (c)): structural extraction only, no
model calls, no extra verification.

Design (the TG-34 row and the SM-5 card, docs/TASKLIST.md):

- Numbered/enumerated items split deterministically: all lines of a
  numbered (``1.``/``1)``) or bulleted (``-``/``*``) list, in document
  order.  The numbered list wins when both are present.  No clear list
  (fewer than two items) → the audit no-ops (documented limitation;
  the existing contract still applies).
- File surfaces come from the existing filename-token regex plus the
  known-extension whitelist (O-C3: dotted identifiers like ``self.cache``
  or ``os.environ`` are never flagged).
- Unaddressed = the item's file surface ∩ ``modified_files`` is empty
  against an existing on-disk file.  The never-created case stays
  ``missing_named_deliverable``'s; the audit stays silent about it.
- Symbol-only surfaces (no file) are a recorded v2 follow-up.
- Behavioral satisfaction stays with the verifier.
- Background mentions are not requirements: ``without_background`` runs
  before extraction.

Rollout (the SM-5 first step): log-only by default — open items are
recorded on the success evidence, never blocking.  The hard block ships
after the dev-set false-alarm check: ``CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Collection, Dict, List, Optional, Set, Tuple

from src.core.orchestration.graph.completion_contract import (
    _FILENAME_TOKEN_RE,
    _KNOWN_FILE_EXTENSIONS,
    without_background,
)

#: Truthy value enables the hard block (default: log-only).
BLOCK_ENV = "CODINGAGENT_REQUIREMENT_AUDIT_BLOCK"

#: The new completion-contract error code (frontier_completion's
#: ``_TRANSIENT_CONTRACT_ERRORS`` and ``goes_on.WORDS`` carry it).
NUMBERED_REQUIREMENT_ERROR_CODE = "numbered_requirement_unaddressed"

_NUMBERED_ITEM_RE = re.compile(r"^\s*(\d{1,3})[.)]\s+(\S.*?)\s*$")
_BULLET_ITEM_RE = re.compile(r"^\s*[-*]\s+(\S.*?)\s*$")

_MIN_ITEMS = 2
_MAX_REPORTED = 3
_ITEM_TEXT_CHARS = 120


@dataclass
class OpenRequirement:
    """One numbered/enumerated item and its file surface."""

    label: str
    text: str
    files: List[str]

    def to_evidence(self) -> Dict[str, Any]:
        return {"item": self.label, "text": self.text, "files": list(self.files)}


@dataclass
class RequirementAudit:
    """The audit result: what was checked, what is open, what is symbol-only."""

    items_checked: int = 0
    open_items: List[OpenRequirement] = field(default_factory=list)
    symbol_only: List[OpenRequirement] = field(default_factory=list)


def blocking_enabled() -> bool:
    """True when ``CODINGAGENT_REQUIREMENT_AUDIT_BLOCK`` is set truthy."""
    return bool(os.environ.get(BLOCK_ENV, "").strip())


def _file_surfaces(text: str) -> List[str]:
    """The item's file tokens, normalized; known extensions only (O-C3)."""
    found: List[str] = []
    seen: Set[str] = set()
    for token in _FILENAME_TOKEN_RE.findall(text):
        norm = token.strip("`\"'.,;:()[]{}").lstrip("./")
        if not norm or "." not in norm:
            continue
        if norm.rsplit(".", 1)[-1].lower() not in _KNOWN_FILE_EXTENSIONS:
            continue
        if norm not in seen:
            seen.add(norm)
            found.append(norm)
    return found


def extract_list_items(task: str) -> List[Tuple[str, str]]:
    """Deterministically split the prompt's clear list into (label, text).

    Returns the numbered items (labelled by their own number) when there
    are at least two, otherwise the bulleted items (labelled by
    position), otherwise empty: no clear list → no items → the audit
    no-ops.  Blank lines and surrounding prose are ignored; a line is a
    list item only when the whole line matches the list shape.
    """
    text = (task or "").strip()
    if not text:
        return []
    numbered: List[Tuple[str, str]] = []
    bullets: List[Tuple[str, str]] = []
    for line in text.splitlines():
        numbered_match = _NUMBERED_ITEM_RE.match(line)
        if numbered_match:
            numbered.append((f"item {numbered_match.group(1)}", numbered_match.group(2)))
            continue
        bullet_match = _BULLET_ITEM_RE.match(line)
        if bullet_match:
            bullets.append((f"item {len(bullets) + 1}", bullet_match.group(1)))
    if len(numbered) >= _MIN_ITEMS:
        return numbered
    if len(bullets) >= _MIN_ITEMS:
        return bullets
    return []


def audit_numbered_requirements(
    task: str,
    modified_files: Optional[Collection[str]] = None,
    working_dir: Optional[str] = None,
) -> RequirementAudit:
    """Check each list item's file surface against what was modified.

    An item is open when none of its files were modified AND at least
    one of its files exists on disk (the never-created case belongs to
    ``missing_named_deliverable``).  Items without any file surface are
    recorded as symbol-only v2 follow-ups.  Background is stripped
    first: a background mention is not a requirement.
    """
    items = extract_list_items(without_background(task))
    audit = RequirementAudit(items_checked=len(items))
    if not items:
        return audit
    mod_norm = {str(m).replace("\\", "/").lstrip("./") for m in (modified_files or [])}
    mod_basenames = {Path(m).name for m in mod_norm}
    wd = Path(working_dir) if working_dir else None
    for label, text in items:
        files = _file_surfaces(text)
        item = OpenRequirement(label=label, text=text[:_ITEM_TEXT_CHARS], files=files)
        if not files:
            audit.symbol_only.append(item)
            continue
        if any(f in mod_norm or Path(f).name in mod_basenames for f in files):
            continue
        if wd is not None and any((wd / f).is_file() for f in files):
            audit.open_items.append(item)
    return audit


def describe_open_requirements(audit: RequirementAudit) -> str:
    """The failure reason: name the open items and their files (TG-34)."""
    parts = [
        f'{item.label} ("{item.text}") — {", ".join(item.files)} was never modified'
        for item in audit.open_items[:_MAX_REPORTED]
    ]
    said = "; ".join(parts)
    extra = len(audit.open_items) - _MAX_REPORTED
    if extra > 0:
        said += f"; and {extra} more"
    return (
        f"Numbered requirement(s) not addressed: {said}. "
        "Complete every numbered item (or record why not) before finishing."
    )
