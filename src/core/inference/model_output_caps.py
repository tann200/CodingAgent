"""FA26-3 (audit 2026-12-26): per-tier model-call output caps.

One faceoff call generated 200,919 tokens in ~452 s at 444 t/s -- half of
the 15471 cell's wall budget -- because no per-call output cap existed
anywhere (server log ``basalt_facoff3.log``; the runaway then erased the
conversation via FA26-4).  The card fix: set ``max_tokens`` on every model
call from the policy tier -- 16,384 for ``standard``, no more for smaller
tiers.  The adapters already forward the value (``openai_compat`` puts it
in the payload and clamps it to the context window via
``_clamp_payload_response_tokens``; ``anthropic`` pops it and defaults to
its own), so the cap is enforced server-side and window-bounded.

Trap honoured: an operator-configured cap (anything already present in the
call kwargs) is never overridden -- the tier cap only fills the gap.

Tier ladder rationale: the card fixes ``standard`` at 16,384 and bounds
smaller tiers by it; ``frontier`` conservatively matches ``standard``
(one number for the whole ladder until evidence says cloud-frontier
deliverables need more -- the context-window clamp bounds it either way).
"""

from __future__ import annotations

from typing import Any, Dict

#: Per-``PolicyTier`` output caps (tokens).  Keys mirror
#: ``src.core.orchestration.graph.runtime_policy.PolicyTier``.
TIER_OUTPUT_CAPS: Dict[str, int] = {
    "nano": 4_096,
    "compact": 8_192,
    "standard": 16_384,
    "frontier": 16_384,
}

_DEFAULT_CAP: int = TIER_OUTPUT_CAPS["standard"]


def resolve_tier_output_cap(policy_tier: object) -> int:
    """Return the output cap (tokens) for *policy_tier*.

    ``None`` and unknown tier values fall back to the ``standard`` cap --
    an uncapped call is the failure mode this module exists to prevent, so
    the default is the card's number, never "no limit".
    """
    if policy_tier is None:
        return _DEFAULT_CAP
    return TIER_OUTPUT_CAPS.get(str(policy_tier).strip().lower(), _DEFAULT_CAP)


def apply_tier_call_policy(call_kwargs: Dict[str, Any], policy_tier: object) -> None:
    """Apply the policy tier to model-call kwargs, in place.

    Two responsibilities, both tier policy:

    1. the ``policy_tier`` marker (set only when truthy -- preserving the
       exact semantics of the ``if _pol_tier:`` block this replaced in
       ``call_llm_for_turn_impl``);
    2. the ``max_tokens`` output cap -- only when no cap is already
       present, so an operator-configured cap always wins.
    """
    if policy_tier:
        call_kwargs["policy_tier"] = str(policy_tier)
    if "max_tokens" not in call_kwargs:
        call_kwargs["max_tokens"] = resolve_tier_output_cap(policy_tier)
