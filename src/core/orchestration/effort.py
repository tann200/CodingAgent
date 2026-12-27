"""How much time a run may spend on quality: ``"effort"`` in the user config (FA26-52).

A limit that cuts off a model in the middle of good work costs more than the turns it
saves.  So the number of turns is only a safety net; a run that makes no progress is
stopped by :mod:`src.core.orchestration.progress` instead.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Dict

if TYPE_CHECKING:
    from src.core.orchestration.graph.runtime_policy import ModelRuntimePolicy

#: Room has to be made about once in 26 turns (FA26-31); this leaves some spare.
_TURNS_PER_COMPACTION = 20


@dataclass(frozen=True)
class Effort:
    name: str
    #: Safety net for the turns of a run; 0 keeps the limits of the model's tier.
    turns: int
    #: The same for models below 8.5B, which rarely recover once they are lost.
    turns_nano: int
    extra_recoveries: int
    #: The reviewer looks again after fixes, up to this many times in all.
    review_rounds: int
    review_seconds: float
    review_tokens: int
    review_chars: int
    #: A change with more new lines than this is always reviewed.
    review_from_lines: int


_LEVELS: Dict[str, Effort] = {
    "fast": Effort("fast", 0, 0, 0, 1, 180.0, 8_000, 40_000, 10),
    "normal": Effort("normal", 500, 100, 0, 1, 900.0, 24_000, 100_000, 10),
    "thorough": Effort("thorough", 2_000, 300, 2, 2, 3_600.0, 48_000, 200_000, 0),
}


def current_effort() -> Effort:
    from src.core import config_loader

    value = config_loader.get("effort", None)
    return _LEVELS.get(value.strip().lower() if isinstance(value, str) else "", _LEVELS["normal"])


def with_effort(policy: "ModelRuntimePolicy") -> "ModelRuntimePolicy":
    """*policy* with the room of the chosen effort; a limit that was set by hand stays."""
    from src.core.orchestration.graph.runtime_policy import get_runtime_policy_for_tier

    effort = current_effort()
    turns = effort.turns_nano if policy.policy_tier == "nano" else effort.turns
    if turns <= policy.turn_limit or policy.turn_limit != get_runtime_policy_for_tier(policy.policy_tier).turn_limit:
        return policy
    return replace(
        policy,
        turn_limit=turns,
        compaction_limit=max(policy.compaction_limit, turns // _TURNS_PER_COMPACTION),
        recovery_limit=policy.recovery_limit + effort.extra_recoveries,
    )


__all__ = ["Effort", "current_effort", "with_effort"]
