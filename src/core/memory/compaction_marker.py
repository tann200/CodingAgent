"""One versioned, untrusted-data compaction marker for every compaction path.

All compaction summaries are data, never instructions. The canonical wire
format is a ``role="assistant"`` message: the live prompt assembler drops
system-role history, and an assistant marker preserves user/assistant
alternation when the next preserved turn is a user turn. Older marker shapes
are still recognised on read and migrated to the canonical shape without
trusting their contents.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from src.core.security.untrusted_envelopes import (
    escape_envelope_closers,
    wrap_untrusted,
)

logger = logging.getLogger(__name__)

COMPACTION_TAG = "compaction_summary"
COMPACTION_VERSION = 2
MAX_MARKER_BODY_CHARS = 6000

_OPEN_RE = re.compile(r"<\s*compaction_summary\b([^>]*)>", re.IGNORECASE)
_CLOSE_RE = re.compile(r"</\s*compaction_summary\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r'(\w+)\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
_LEGACY_COMPACTED_RE = re.compile(r"^\s*\[COMPACTED\]\s*", re.IGNORECASE)
_COMPACTED_CONTEXT_RE = re.compile(
    r"^\s*<compacted_context\b[^>]*>\s*(.*?)\s*</compacted_context\b[^>]*>\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CONTINUATION_PREFIX = "This session is being continued from a previous conversation"
_RECENT_NOTE = "Recent messages are preserved verbatim."
_RESUME_INSTRUCTION = "Continue the conversation from where it left off without asking the user any"
_FALLBACK_PREFIX = "Session Summary:"


@dataclass(frozen=True)
class CompactionMarker:
    """Parsed compaction marker. ``body`` is always untrusted data."""

    version: int
    source: str
    body: str
    preserved_count: int = 0
    raw: str = ""


def _message_text(message: Mapping[str, Any]) -> str:
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, (str, bytes)):
        parts: list[str] = []
        for block in content:
            if isinstance(block, Mapping):
                text = block.get("text") or block.get("content") or ""
                parts.append(str(text))
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return str(content or "")


def _attrs(raw_attrs: str) -> dict[str, str]:
    return {key.lower(): value for key, value in _ATTR_RE.findall(raw_attrs or "")}


def _unwrap(text: str) -> tuple[str, dict[str, str]] | None:
    opened = _OPEN_RE.search(text)
    if not opened:
        return None
    closed = _CLOSE_RE.search(text, opened.end())
    if not closed:
        return None
    return text[opened.end() : closed.start()].strip(), _attrs(opened.group(1))


def _normalize_body(body: str) -> str:
    value = body.strip()
    if value.startswith(_CONTINUATION_PREFIX):
        value = value[len(_CONTINUATION_PREFIX) :].lstrip()
    note_at = value.find(_RECENT_NOTE)
    if note_at >= 0:
        value = value[:note_at]
    instr_at = value.find(_RESUME_INSTRUCTION)
    if instr_at >= 0:
        value = value[:instr_at]
    value = value.strip()
    if value.startswith("[COMPACTED]"):
        value = _LEGACY_COMPACTED_RE.sub("", value).strip()
    if value.startswith(_FALLBACK_PREFIX):
        value = value[len(_FALLBACK_PREFIX) :].lstrip()
    compacted_context = _COMPACTED_CONTEXT_RE.match(value)
    if compacted_context:
        value = compacted_context.group(1).strip()
    if not value.startswith("<summary>") and not value.startswith("<context_checkpoint>"):
        value = f"<summary>\nConversation summary:\n{value}\n</summary>"
    return value


def parse_compaction_summary(message: Mapping[str, Any]) -> CompactionMarker | None:
    """Parse canonical or legacy compaction markers. Never interpret the body."""
    if not isinstance(message, Mapping):
        return None
    # M-M1: Tool messages are untrusted ingress — never hijack them into assistant
    # compaction summaries; for other roles, require the marker to span the full message.
    role = str(message.get("role") or "").strip().lower()
    if role == "tool":
        return None
    raw = _message_text(message)
    stripped_raw = raw.strip()
    unwrapped = _unwrap(stripped_raw)
    if unwrapped is not None and role == "user":
        if not _OPEN_RE.match(stripped_raw):
            unwrapped = None
    if unwrapped is not None:
        body, attrs = unwrapped
        try:
            version = int(attrs.get("version", "1"))
        except (TypeError, ValueError):
            version = 1
        source = attrs.get("origin") or attrs.get("source") or "unknown"
        try:
            preserved = int(attrs.get("preserved", "0"))
        except (TypeError, ValueError):
            preserved = 0
        return CompactionMarker(
            version=version,
            source=source,
            body=_normalize_body(body),
            preserved_count=max(0, preserved),
            raw=raw,
        )

    legacy_body: str | None = None
    stripped = raw.strip()
    legacy_system = str(message.get("role") or "") == "system"
    if legacy_system and stripped.startswith(_CONTINUATION_PREFIX):
        legacy_body = raw
    elif legacy_system and stripped.startswith("<summary>"):
        legacy_body = raw
    elif legacy_system and _LEGACY_COMPACTED_RE.search(raw) and "<summary>" in raw:
        legacy_body = _LEGACY_COMPACTED_RE.sub("", raw.strip())
    elif legacy_system and stripped.startswith(_FALLBACK_PREFIX):
        legacy_body = raw
    compacted_context = _COMPACTED_CONTEXT_RE.match(raw)
    if compacted_context is not None:
        legacy_body = compacted_context.group(1)
    if legacy_body is None:
        return None
    return CompactionMarker(
        version=1,
        source="legacy",
        body=_normalize_body(legacy_body),
        raw=raw,
    )


def is_compaction_summary(message: Mapping[str, Any]) -> bool:
    return parse_compaction_summary(message) is not None


def serialize_compaction_summary(
    body: str,
    *,
    source: str = "unknown",
    preserved_count: int = 0,
) -> dict[str, Any]:
    """Serialize untrusted summary data into the single canonical marker."""
    clean = escape_envelope_closers(
        str(body),
        extra_tags=("summary", "context_checkpoint", "compacted_context"),
    )
    if clean != clean.strip():
        clean = clean.strip()
    if len(clean) > MAX_MARKER_BODY_CHARS:
        clean = clean[:MAX_MARKER_BODY_CHARS].rstrip()
    envelope = wrap_untrusted(
        COMPACTION_TAG,
        clean,
        attrs={
            "version": str(COMPACTION_VERSION),
            "source": "data",
            "origin": str(source),
            "preserved": str(max(0, int(preserved_count))),
        },
    )
    # Assistant role keeps the task-user -> summary -> recent-user alternation
    # intact after ContextBuilder prepends the task prompt as a user turn.
    return {"role": "assistant", "content": envelope}


def migrate_history(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Normalize all known markers to v2 and collapse adjacent duplicates."""
    migrated: list[dict[str, Any]] = []
    for message in messages:
        entry = dict(message)
        marker = parse_compaction_summary(entry)
        if marker is None:
            migrated.append(entry)
            continue
        if migrated and is_compaction_summary(migrated[-1]):
            previous = parse_compaction_summary(migrated[-1])
            assert previous is not None  # noqa: S101 -- internal invariant: previous marker checked before use
            merged_body = f"{previous.body}\n{marker.body}"
            if len(merged_body) > MAX_MARKER_BODY_CHARS:
                merged_body = merged_body[:MAX_MARKER_BODY_CHARS].rstrip()
            migrated[-1] = serialize_compaction_summary(
                merged_body,
                source="migrated",
                preserved_count=max(previous.preserved_count, marker.preserved_count),
            )
            continue
        migrated.append(
            serialize_compaction_summary(
                marker.body,
                source=marker.source if marker.version >= COMPACTION_VERSION else "migrated",
                preserved_count=marker.preserved_count,
            )
        )
    return migrated
