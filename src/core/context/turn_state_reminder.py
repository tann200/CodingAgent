"""Trailing ``<turn_state>`` reminder assembly (TG-9 prefix-cache stability).

The system message (msg[0]) is the first token block of every LLM request,
so ANY change to it drops the provider's prefix/KV cache to zero and forces
a full re-prefill of the whole prompt on the next turn.  Several dynamic
context blocks are volatile — they change turn-to-turn as the plan advances
(``<task_progress>`` on every manage_todo rewrite of TODO.md,
``<session_summary>``/``<past_mistakes>`` toggling off after the first tool
result) — and the engineering-phase quality card is recomputed per turn.

This module splits the assembled dynamic prompt parts into:

* **stable** — stays in the system message (user preferences, repository
  intelligence, LSP context, prior context), and
* **volatile** — relocated to a trailing ``<turn_state>`` user message
  appended AFTER the full conversation history.

The split keeps msg[0] (system) and msg[1] (task + workspace bootstrap)
byte-stable across turns.  That alone is not enough: a reminder that moves to
the new end on every turn still changes text that was already sent.
``prompt_ledger.keep_sent_notes`` therefore leaves each reminder where it was
sent and adds a new one only when its text changes (FA26-F4).

Security: relocated blocks are sanitized at fetch
(``context_memory_mixin._sanitize_context_block``: ``scan_memory_content`` +
``escape_envelope_closers`` + ``redact_secrets``), so moving them does not
weaken the trust model.  ``turn_state`` is registered in
``src.core.security.untrusted_envelopes._STRUCTURAL_PROMPT_TAGS`` so a forged
closer inside the reminder is escaped like every other structural tag.
"""

from __future__ import annotations

import re
from typing import Callable, List, Optional, Sequence, Tuple

# Dynamic context blocks that change turn-to-turn; they must NOT live in the
# system message (prefix-cache stability).  Matched against the head of each
# assembled block part.
VOLATILE_DYNAMIC_BLOCK_TAGS: Tuple[str, ...] = (
    "task_progress",
    "session_summary",
    "past_mistakes",
)


def split_stable_volatile(
    dynamic_parts: Sequence[str],
) -> Tuple[List[str], List[str]]:
    """Split assembled dynamic prompt parts into ``(stable, volatile)``."""
    stable: List[str] = []
    volatile: List[str] = []
    for part in dynamic_parts:
        head = part[:64]
        if any(f"<{tag}>" in head for tag in VOLATILE_DYNAMIC_BLOCK_TAGS):
            volatile.append(part)
        else:
            stable.append(part)
    return stable, volatile


def select_phase_card(
    *,
    quality_phase: Optional[str],
    quality_profile: Optional[str],
    model_tier: Optional[str],
    base_system: str,
    max_tokens: int,
    token_estimator: Callable[[str], int],
) -> str:
    """Select the engineering-phase quality card for this turn (``""`` if none).

    Selection semantics are identical to the inline logic this replaced in
    ``ContextBuilder.build_prompt``: profile fallbacks, the per-profile token
    cap, and the 85% system-budget guard — omit rather than truncate a card
    mid-rule.  The card is returned to the caller so it can be routed to the
    trailing ``<turn_state>`` reminder (TG-9) instead of mutating the system
    message every turn.
    """
    if not quality_phase:
        return ""
    from src.core.context.quality_cards import quality_card
    from src.core.context.quality_profiles import (
        normalize_quality_profile,
        profile_fallbacks,
        profile_rule,
        quality_profile_for_model_tier,
    )

    selected = (
        normalize_quality_profile(quality_profile)
        or quality_profile_for_model_tier(model_tier)
    )
    # Keep the stable prefix cacheable, leave room for the task/history,
    # and omit optional guidance rather than truncate a card mid-rule.
    for candidate in profile_fallbacks(selected):
        card = quality_card(quality_phase, profile=candidate)
        if not card:
            break
        cap = profile_rule(candidate).token_cap
        if (
            token_estimator(card) <= cap
            and token_estimator(base_system + "\n\n" + card)
            <= max_tokens * 0.85
        ):
            return card
    return ""


def build_turn_state_reminder(volatile_parts: Sequence[str]) -> str:
    """Wrap volatile blocks in the trailing ``<turn_state>`` envelope.

    Returns ``""`` when there is nothing volatile to remind about.  The
    envelope is appended AFTER the conversation history so it never
    rewrites the cacheable prefix.
    """
    if not volatile_parts:
        return ""
    return "<turn_state>\n" + "\n\n".join(volatile_parts) + "\n</turn_state>"


# ---------------------------------------------------------------------------
# AU-10: small-tier requirements-grill trigger (TG-27 lesson, TG-9 route)
# ---------------------------------------------------------------------------

# Deterministic multi-part detection: small tiers collapse the bundled skill
# catalog to one line (TG-27), so catalog-only guidance under-fires on 9-15B
# models.  The harness itself detects multi-part task text and injects a
# compact, self-contained grill contract on the trailing <turn_state> route
# (TG-9): it never touches the system message (TG-23 ceilings stay green),
# and its text is turn-invariant for keep_sent_notes (FA26-F4).

_LIST_ITEM_RE = re.compile(r"^[ \t]*(?:\d+[.)]|[-*])[ \t]+\S", re.M)
_CHANGE_VERB_RE = re.compile(
    r"\b(?:add|fix|create|update|remove|delete|replace|implement|rewrite|"
    r"split|move|extend|refactor|rename|convert|migrate|build|write|change|improve)\b",
    re.IGNORECASE,
)

_GRILL_TRIGGER_TEMPLATE = (
    "<grill_trigger>\n"
    "MULTI-PART TASK DETECTED ({parts} parts). Requirements grill before executing:\n"
    "- Ask only behavior-changing questions the codebase cannot answer, one at a "
    "time, each with a recommended answer.\n"
    "- No user available? Pre-answer every qualifying question yourself with a "
    "documented assumption - never stall mid-run.\n"
    "- Record each decision (question, answer, rationale, assumed defaults, open "
    "risks) in the session decision store; secrets never enter.\n"
    "- Then churn away: work the small focused tickets in order.\n"
    "</grill_trigger>"
)


def count_task_parts(task_description: Optional[str]) -> int:
    """Count the actionable parts of a task description (AU-10 trigger input).

    Numbered/bulleted list items are explicit parts.  Otherwise the count is
    the number of change-verb occurrences: two or more distinct asks make a
    prompt multi-part.  A single-focus task ("Fix the bug in app.py") counts 1.
    """
    text = task_description or ""
    items = len(_LIST_ITEM_RE.findall(text))
    if items >= 2:
        return items
    return len(_CHANGE_VERB_RE.findall(text))


def select_grill_trigger(
    task_description: Optional[str],
    model_tier: Optional[str],
) -> str:
    """Return the ``<grill_trigger>`` block for this turn (``""`` when it must not fire).

    AU-10 (owner decision 2026-12-25): fires only on the SMALL tier — the
    deterministic trigger for the tier-differentiated grill contract.
    MEDIUM/FRONTIER keep leanness and reach the grill through the skill
    catalog.  Single-focus tasks never fire.
    """
    if (model_tier or "").strip().lower() != "small":
        return ""
    parts = count_task_parts(task_description)
    if parts < 2:
        return ""
    return _GRILL_TRIGGER_TEMPLATE.format(parts=parts)
