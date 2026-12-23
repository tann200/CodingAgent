"""Bounded prompt guidance from the installed skill, never workspace overrides."""

from functools import lru_cache
from pathlib import Path
import re

from src.core.context.quality_profiles import profile_rule

_PLAYBOOK = Path(__file__).resolve().parents[2] / "config/skills/engineering-lifecycle/SKILL.md"
PHASES = frozenset({"scope", "implement", "review", "repair", "approval", "resume", "acceptance", "security"})


@lru_cache(maxsize=1)
def _cards() -> dict[str, str]:
    try:
        sections = re.split(r"^## (\w+)\s*\n", _PLAYBOOK.read_text(encoding="utf-8"), flags=re.M)
    except OSError:
        return {}  # Optional guidance; do not discard the rest of the prompt.
    return {name.lower(): body.strip() for name, body in zip(sections[1::2], sections[2::2], strict=False)}


def quality_card(
    phase: str,
    *,
    brief: bool | None = None,
    profile: str = "standard",
) -> str:
    """Render one installed-bundle phase card.

    Explicit ``brief`` keeps the legacy caller contract.  When omitted, the
    fixed profile rule selects brief/full rendering and an optional installed
    ``Acceptance`` evidence footer.  No workspace file can supply card text.
    """
    if phase not in PHASES:
        return ""
    text = _cards().get(phase, "")
    if not text:
        return ""
    if brief is None:
        rule = profile_rule(profile)
        if rule.brief:
            text = text.partition("\n\n")[0]
        if rule.acceptance_footer and phase != "acceptance":
            footer = _cards().get("acceptance", "").partition("\n\n")[0]
            if footer:
                text = text + "\n\n" + footer
    elif brief:
        text = text.partition("\n\n")[0]
    return f'<engineering_phase name="{phase}">\n{text}\n</engineering_phase>'
