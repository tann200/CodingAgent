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
