"""Project-agnostic goal intake + planning (AU-7): the planning prompt.

The plan (docs/analysis/2026-12-23-autonomy-plugin-architecture.md, AU-7):
the planning prompt accepts any goal domain (not just code), reads the
supplied materials (docs, specs, code) before decomposing, self-determines
the required tools, additions and checks from the goal + materials,
produces quality-first acceptance criteria, and asks no mid-run questions —
blocking only on structural impossibility.  No domain-specific hardcoding:
the goal and the materials decide the toolchain, not the prompt.

This module owns the planning prompt's vocabulary so the driver stays a
loop and the intake contract lives in one place.  ``ticket_plan.py`` keeps
its own split-vocabulary rules (re-splitting a too-big ticket is a
different prompt with a different job).  Self-contained at import time
beyond the shared planning mark; all offline.
"""

from __future__ import annotations

from typing import Optional

from src.core.orchestration.graph.completion_contract import PLANNING_MARK

#: The ticket-dict schema the planning run is taught.  Public name: the
#: driver and the split prompt consume it through this module.
TICKET_SCHEMA = (
    "Each step MUST be a ticket dict — a bare string is rejected by validation. Schema:\n"
    "  {\n"
    "    \"description\": \"one concrete outcome\",\n"
    "    \"acceptance_criteria\": [\"objectively checkable statement\", ...],\n"
    "    \"verify\": [\"exact shell command proving completion\", ...],\n"
    "    \"deliverables\": [\"file or artifact\", ...],\n"
    "    \"assumptions\": [\"assumption\", ...],\n"
    "    \"evidence\": \"artifact path proving completion (must exist at closure)\",\n"
    "    \"research_mode\": \"repo\"\n"
    "  }\n"
    "Rules for verify entries: exact commands only (no wildcards, no pipes,\n"
    "no &&); they become the exact-match bash allowlist for that ticket.\n"
)

#: The planning rules.  Domain-agnostic (AU-7): the goal + supplied
#: materials decide the toolchain.  Carries the phrases the driver and
#: split tests pin ("look at the project", "Do not split a single fix",
#: "must fail now") and the intake contract: read materials first,
#: self-determine tools/additions/checks, quality-first criteria, no
#: mid-run questions, block only on structural impossibility.
PLANNING_PROMPT_RULES = """\
Before you plan, look at the project and the supplied materials — the
docs, specs, and code the goal points at — before decomposing. Only read;
change nothing.

How to plan:
- The goal decides the domain, not this prompt: any domain, not only code.
  Self-determine the tools, additions, checks the work needs, and name
  them in the tickets you create.
- One ticket is one outcome that can be finished and checked on its own.
- A small goal is one ticket. Do not split a single fix.
- Acceptance criteria are quality-first: what must hold for the goal to be
  true, not what is easy to check.
- A verify command must fail now and pass when the ticket is done. If no
  test covers the outcome yet, the ticket also writes it. Run only the
  related tests.
- Every ticket names the artifact that proves it done ("evidence"); the
  file must exist at closure.
- Put a ticket after the ones it builds on (depends_on), and the riskiest
  one early. Name the files in "deliverables". Each ticket runs without
  seeing this plan's reasoning, so its description must say everything it
  needs.
- There are no questions mid-run: never ask, never stall. Record every
  judgement call in the ticket's assumptions; block only on
  structural impossibility, never on a question you could decide
  yourself.
"""


def build_planning_prompt(goal_text: str, workdir: str, rejection: Optional[str] = None) -> str:
    """Task text for the one-shot planning run that creates the tickets.

    When ``rejection`` is given, the previous plan was structurally invalid;
    the prompt tells the agent exactly what was wrong and requires a full
    re-create with properly typed ticket dicts.
    """
    correction = ""
    if rejection:
        correction = (
            "\nA previous planning attempt was REJECTED by schema validation:\n"
            f"{rejection}\n"
            "Call manage_todo(action=\"create\", ...) again with the FULL corrected\n"
            "ticket list. Every step MUST be a JSON object (never a bare string).\n"
        )
    return (
        f"{PLANNING_MARK} There is no user available during this run.\n"
        f"Working directory: {workdir}\n\n"
        "Read the goal below and create a small ticket plan (1-8 tickets) with\n"
        "manage_todo(action=\"create\", workdir=..., goal=..., steps=[...], depends_on=[...])."
        f"{correction}"
        f"\n{TICKET_SCHEMA}\n{PLANNING_PROMPT_RULES}\n"
        "Do NOT execute the work yet; only create the plan.\n\n"
        f"GOAL:\n{goal_text}"
    )
