"""Say in plain words why a finished answer was sent back to the model (TUI-30).

The model gets its request in the history.  The window would otherwise show every try as
one more final answer.  The words come from this list only: no text of the model, of a
file or of a check gets into them.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping

from src.core.messaging.event_types import AgentGoesOn

logger = logging.getLogger(__name__)

#: The step that was missing, or the code of the answer that was not accepted.
WORDS = {
    "check": "nothing was run after the last edit",
    "weaker": "a test was made weaker",
    "conditions": "new special cases were not tried",
    "tests": "no test covers the change yet",
    "scenarios": "a case from the security review has no test",
    "packages": "a new package needs a look",
    "uncovered": "changed lines that no test reaches",
    "code": "the review of the code found places to improve",
    "scratch": "scratch files are left",
    "proof": "the new test has not been proven yet",
    "stable": "a new test is not stable",
    "scanners": "the installed scanners found something new",
    "mistakes": "a line of the change no test tries",
    "rules": "a rule of the project is not met",
    "review": "the review found something to look at",
    "security": "a required security point is open",
    "unverified_text_only_completion": "no file was changed yet",
    "unverified_mutation_missing": "no file was changed yet",
    "missing_named_deliverable": "a file that you asked for is missing",
    "numbered_requirement_unaddressed": "one of the numbered things you were asked to do was not done",
    "unpaid_red_green_validation_debt": "the fix is not proven by a test yet",
    "empty_response": "the answer was empty",
    "empty_inspection": "nothing was read yet",
    "mutation_failed": "an edit did not work",
}
_CHECKS = {
    "tests": "the tests fail", "js_tests": "the tests fail", "linter": "the linter found a problem", "eslint": "the linter found a problem",
    "syntax": "a file has a syntax error", "ts_check": "the type check fails", "security": "the security scan found a problem",
    "red_green_debt": "the fix is not proven by a test yet", "revision": "a file changed during the checks",
}
_NAME = re.compile(r"[a-z][a-z0-9 _-]{0,39}")
_FAILED = ("error", "fail", "failed")


def check_words(names: Iterable[str]) -> str:
    said = [_CHECKS.get(name) or (f"the check {name} fails" if _NAME.fullmatch(name) else "a check fails") for name in names]
    return ", ".join(list(dict.fromkeys(said))[:3]) or "a check fails"


def say_goes_on(orchestrator: Any, step: str, reason: str = "") -> None:
    """Never raises: a window that hears nothing must not stop a run."""
    try:
        bus = getattr(orchestrator, "event_bus", None)
        if bus is not None:
            bus.publish_typed(AgentGoesOn(step=step, reason=reason or WORDS.get(step, "a step is missing")))
    except Exception as exc:
        logger.debug("goes_on: not said: %s", type(exc).__name__)


def say_failed_checks(orchestrator: Any, results: Mapping[str, Any]) -> None:
    failed = [str(name) for name, result in results.items() if isinstance(result, Mapping) and result.get("status") in _FAILED]
    say_goes_on(orchestrator, "failed_checks", check_words(failed))


def note_nudge(orchestrator: Any, step: str, nudges: int) -> None:
    if orchestrator is not None:
        orchestrator._incomplete_nudge_retries = nudges
        say_goes_on(orchestrator, step)
