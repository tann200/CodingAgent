"""Steps that every change needs, whatever the model (FA26-49).

A prompt can ask for these steps, but a model may skip them and still say "done".
Here the harness looks at what really happened and does not accept the answer while a
step is missing.  Each request names facts from this run; what is done is not
mentioned, so a careful model never sees any of it.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.orchestration.graph.code_findings import code_problems
from src.core.orchestration.graph.goes_on import say_goes_on
from src.core.orchestration.graph.second_opinion import after_review, remember_version
from src.core.orchestration.graph.test_weakening import request_text, weakened_since_the_start
from src.core.orchestration.graph.untried_conditions import (
    added_lines,
    changed_conditions,
    files_of_the_run,
    is_scratch,
    is_source,
    is_test,
)
from src.core.orchestration.run_log import log_event
from src.core.quality.coverage_files import uncovered_request
from src.core.quality.mistakes import mistakes_step
from src.core.quality.new_packages import packages_request
from src.core.quality.proof import proof_step
from src.core.quality.scanners import scanners_step
from src.core.quality.stable import stable_step
from src.core.security.change_review.questions import _ANSWERS_ATTR, _ATTR as _REVIEW_AREAS, ask_about_the_change
from src.core.security.change_review.rule_enforcement import rule_steps
from src.core.security.change_review.scenarios import request_text as scenarios_request, scenarios_of_the_run

logger = logging.getLogger(__name__)

ERROR_CODE = "quality_steps_missing"
_ATTR = "_quality_steps_asked"
_WANTED = "_quality_steps_wanted"
_REVIEWED = "_quality_steps_reviewed"
#: How often one run is asked for a step.  An unchecked edit may happen again.
_MOST_REQUESTS = {"check": 2, "weaker": 1, "conditions": 1, "tests": 1, "scenarios": 1, "packages": 1, "uncovered": 1, "proof": 1, "stable": 1, "scanners": 1, "mistakes": 1, "code": 1, "scratch": 1, "rules": 2}
#: Facts that need no model.  "conditions" is only asked when the reviewer cannot answer.
_FACTS = ("check", "weaker", "tests", "scenarios", "packages", "uncovered", "code", "scratch", "proof", "stable", "scanners", "mistakes", "rules")
_TINY_LINES = 3
_NO_NEW_TESTS = re.compile(
    r"\b(?:do not|don't|never|no need to|without)\b[^.\n]{0,40}\btests?\b|\bnot the (?:unit |existing )?tests?\b"
    r"|\bleave the (?:unit |existing )?tests?\b", re.IGNORECASE
)
_EDITS = frozenset({"write_file", "edit_file", "edit_file_atomic", "apply_patch", "create_file", "lsp_rename"})
_SHELLS = frozenset({"bash", "run_bash", "execute_bash", "run_command", "execute_command"})
_RUNS_CODE = re.compile(
    r"\b(pytest|unittest|tox|nox|python[\d.]*|py|node|deno|bun|npm|pnpm|yarn|npx|jest|vitest|go|cargo|dotnet|mvn|gradlew?"
    r"|make|ctest|ruby|rspec|rake|php|phpunit|swift|godot|bash|sh)\b",
    re.IGNORECASE,
)
_TEST_COMMAND = re.compile(
    r"\b(?:pytest|unittest|jest|vitest|mocha|rspec|phpunit|ctest)\b|\b(?:go|cargo|dotnet|npm|pnpm|yarn|bun|deno|mvn|make) (?:run )?test\b"
)


def _tool_calls(history: Sequence[Mapping[str, Any]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
    """``(tool, arguments, reply)`` of each finished call, in order."""
    asked: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    calls: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
    for message in history:
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except (TypeError, ValueError):
                arguments = {}
            asked[str(call.get("id"))] = (str(function.get("name")), arguments if isinstance(arguments, dict) else {})
        if message.get("role") == "tool":
            name, arguments = asked.get(str(message.get("tool_call_id")), (str(message.get("name")), {}))
            try:
                reply = json.loads(str(message.get("content") or ""))
            except ValueError:
                reply = {}
            calls.append((name, arguments, reply if isinstance(reply, dict) else {}))
    return calls


def _passed(name: str, arguments: Mapping[str, Any], reply: Mapping[str, Any]) -> bool:
    """Whether this call ran code successfully: a test, a script or a build."""
    inner = reply.get("result")
    result: Mapping[str, Any] = inner if isinstance(inner, Mapping) else reply
    if reply.get("ok") is False:
        return False
    if name in _SHELLS:
        return result.get("returncode") == 0 and bool(_RUNS_CODE.search(str(arguments.get("command") or "")))
    return name in ("run_tests", "run_js_tests") and result.get("status") in ("ok", "passed", "success")


def unchecked_edit(history: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The source file edited last, if no code ran successfully after that edit."""
    last: Optional[str] = None
    for name, arguments, reply in _tool_calls(history):
        path = str(arguments.get("path") or arguments.get("file_path") or "")
        if name in _EDITS and reply.get("ok") is not False and is_source(path):
            last = path
        elif last is not None and _passed(name, arguments, reply):
            last = None
    return last


def scratch_files(orchestrator: Any, task: str = "") -> List[str]:
    """Scratch files that this run made and that are still there."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    return [n for n, before in files_of_the_run(orchestrator) if before is None and is_scratch(n) and (root / n).is_file()
            and Path(n).name not in task]  # a file that the task names is wanted


def _root(orchestrator: Any) -> Path:
    return Path(str(getattr(orchestrator, "working_dir", "") or "."))


def is_small_change(orchestrator: Any) -> bool:
    """At most two source files and 40 new lines; ``False`` when that cannot be told."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    try:
        changed = [(n, b) for n, b in files_of_the_run(orchestrator) if is_source(n) and (root / n).is_file()]
        size = sum(
            len(added_lines(before or "", (root / name).read_text(encoding="utf-8", errors="replace")))
            for name, before in changed
        )
    except Exception:
        return False
    return 1 <= len(changed) <= 2 and size <= 40


def verification_scope(mode: str, orchestrator: Any, changed: List[str]) -> Tuple[str, List[str]]:
    """The mode of the check after a run, and the files that it may be narrowed to.

    The size of the change decides: a large model on a small change needs no whole suite.
    A command that failed before is only settled by the same command, so nothing is
    narrowed while a failure is open.
    """
    debt = getattr(orchestrator, "_validation_debt_tracker", None)
    if debt is not None and debt.unpaid_debt():
        return mode, []
    if mode == "full" and is_small_change(orchestrator):
        mode = "targeted"
    return mode, changed if mode == "targeted" else []


def _has_tests(root: Path) -> bool:
    return any((root / folder).is_dir() for folder in ("tests", "test", "testing", "__tests__", "spec"))


def _is_tiny(orchestrator: Any) -> bool:
    """A few lines in a project without tests: the checks after the run are enough."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    if _has_tests(root):
        return False
    size = 0
    for name, before in files_of_the_run(orchestrator):
        if is_source(name) and (root / name).is_file():
            size += len(added_lines(before or "", (root / name).read_text(encoding="utf-8", errors="replace")))
    return size <= _TINY_LINES


def turned_green(history: Sequence[Mapping[str, Any]]) -> bool:
    """A test of the project failed before the first edit and passes after the last one."""
    red: set[str] = set()
    green = edited = False
    for name, arguments, reply in _tool_calls(history):
        if name in _EDITS and reply.get("ok") is not False:
            edited, green = True, False
            continue
        inner = reply.get("result")
        result = inner if isinstance(inner, Mapping) else reply
        command = " ".join(str(arguments.get("command") or "").split())
        if name in _SHELLS:
            if not (_TEST_COMMAND.search(command) or any(is_test(word) for word in command.split())):
                continue
            failed = result.get("returncode") not in (0, None)
        elif name in ("run_tests", "run_js_tests"):
            command = json.dumps(arguments, sort_keys=True)
            failed = result.get("status") in ("fail", "failed")
        else:
            continue
        if failed and not edited:
            red.add(command)
        elif edited and command in red:
            green = _passed(name, arguments, reply)
    return green


def untested_change(orchestrator: Any, task: str) -> List[str]:
    """Changed source files, if the project has tests but this run touched none."""
    if _NO_NEW_TESTS.search(task):
        return []
    changed = files_of_the_run(orchestrator)
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    if any(is_test(name) and not is_scratch(name) and (root / name).is_file() for name, _before in changed):
        return []
    if not _has_tests(root):
        return []
    return [name for name, _before in changed if is_source(name) and (root / name).is_file()]


def _missing(orchestrator: Any, history: Sequence[Mapping[str, Any]], task: str) -> Dict[str, str]:
    """Every missing step with its request, in the order in which they make sense."""
    missing: Dict[str, str] = {}
    edited = unchecked_edit(history)
    if edited and not _is_tiny(orchestrator):
        missing["check"] = (
            f"No test or script has run successfully since your last edit of {edited}. "
            "Run the related tests now, or a small script that shows the result."
        )
    weaker = weakened_since_the_start(files_of_the_run(orchestrator), _root(orchestrator))
    if weaker:
        missing["weaker"] = request_text(weaker)
    conditions = changed_conditions(orchestrator)
    if conditions:
        missing["conditions"] = (
            "Your change added these places where the code does less or stops:\n"
            + "\n".join(condition.describe() for condition in conditions)
            + "\nFor each one, think of a realistic situation that gets there, and what must happen then "
            "according to the task, not according to your code. Run the situations that you have not run yet, "
            "together in one small script. Fix what is wrong and run the related tests again."
        )
    proven = is_small_change(orchestrator) and turned_green(history)
    untested = [] if proven else untested_change(orchestrator, task)
    if untested:
        missing["tests"] = (
            f"No test covers your change in {', '.join(untested[:5])}. Add tests next to the project's existing ones, "
            "in their style: one for each behavior that you added or fixed, and one for a case at its edge. "
            "Check that they would fail without your change, then run them."
        )
    scenarios = [] if _NO_NEW_TESTS.search(task) else scenarios_of_the_run(orchestrator)
    if scenarios:
        missing["scenarios"] = scenarios_request(scenarios)
    # N6: changed lines that a fresh coverage report never reached; no report, no words.
    uncovered = uncovered_request(_root(orchestrator), files_of_the_run(orchestrator))
    if uncovered:
        missing["uncovered"] = uncovered
    # N5: a new package is looked at, without network; no finding, no words.
    packages = packages_request(_root(orchestrator), files_of_the_run(orchestrator))
    if packages:
        missing["packages"] = packages
    proof = proof_step(orchestrator, history)  # never raises; cached once per run and per set of facts
    if proof is not None:
        missing["proof"] = proof
    # D3: the stability of the new tests, on the proof that just ran; it
    # never raises and is cached once per run and per set of facts.
    unstable = stable_step(orchestrator, history, task)
    if unstable is not None:
        missing["stable"] = unstable
    # D6: the installed scanners over the changed files, compared with the
    # texts before; it never raises and is cached once per run and per set of
    # facts.
    scanner_request = scanners_step(orchestrator, task)
    if scanner_request is not None:
        missing["scanners"] = scanner_request
    # D7: small mistakes on purpose — a line of the change every test passes
    # unchanged; thorough effort only; it never raises and is cached once per
    # run and per set of facts.
    mistake_request = mistakes_step(orchestrator, history, task)
    if mistake_request is not None:
        missing["mistakes"] = mistake_request
    problems = code_problems(orchestrator)
    if problems:
        missing["code"] = "Improve these places in your change, then run the related tests again:\n" + "\n".join(problems)
    left = scratch_files(orchestrator, task)
    if left:
        missing["scratch"] = "Delete the scratch files that you made: " + ", ".join(left[:10]) + "."
    rules_request = rule_steps(orchestrator, history, task)  # S9: never raises; the open rules end as Not finished
    if rules_request:
        missing["rules"] = rules_request
    return missing


def _switched_on() -> bool:
    from src.core import config_loader

    return config_loader.get("quality_steps", True) is not False


def _too_late(turns_taken: int, turn_limit: int) -> bool:
    """Less than ten turns are left, or a quarter when there are few."""
    return turn_limit - turns_taken < min(10, turn_limit // 4)


def missing_steps(
    orchestrator: Any,
    history: Sequence[Mapping[str, Any]],
    turns_taken: int,
    turn_limit: int,
    task: str = "",
    steps: Sequence[str] = _FACTS,
) -> Optional[str]:
    """The next missing step, or ``None`` when the answer of the model can be accepted.

    One step at a time: a small model does one clear thing better than a list.

    Nothing is asked when the turns run out: a run that reaches the limit loses its
    changes, and that would cost more than a skipped step.
    """
    step = getattr(orchestrator, "_step_snapshot_id", None)
    if not step or _too_late(turns_taken, turn_limit):
        return None
    try:
        missing = _missing(orchestrator, history, task) if _switched_on() else {}
    except Exception as exc:  # never stop a finished run over this
        logger.warning("quality_steps: could not look at the run: %s", exc)
        return None
    known = getattr(orchestrator, _ATTR, None)
    asked: Dict[str, int] = known[1] if isinstance(known, tuple) and known[0] == step else {}
    wanted = next((name for name in missing if name in steps and asked.get(name, 0) < _MOST_REQUESTS[name]), None)
    if wanted is None:
        return None
    asked[wanted] = asked.get(wanted, 0) + 1
    setattr(orchestrator, _ATTR, (step, asked))
    logger.info("quality_steps: missing: %s", wanted)
    log_event(orchestrator, "quality_step", missing=wanted)
    setattr(orchestrator, _WANTED, wanted)
    return _not_finished(missing[wanted])


def _not_finished(request: str) -> str:
    return f"Not finished yet. {request}\nThen give your complete final answer."


async def _areas_check(orchestrator: Any, *, required_retry: bool = False) -> Optional[str]:
    """S2's second, small call; its failure never takes a review request with it."""
    try:
        return await ask_about_the_change(orchestrator, required_retry=required_retry)
    except Exception as exc:  # the change review never stops a finished run
        logger.warning("quality_steps: no areas check: %s", type(exc).__name__)
        return None


#: S7: the gate of the required points — how often it asked, and what stayed
#: open when the run wanted to end (the settlement keeps the work then).
_S7_GATE = "_security_required_gate"
_S7_OPEN = "_security_required_open"


def _asked_this_step(orchestrator: Any, attribute: str, step: Any) -> bool:
    known = getattr(orchestrator, attribute, None)
    return isinstance(known, tuple) and known[0] == step


def _required_still_open(orchestrator: Any, answers: Sequence[Any]) -> List[Any]:
    """S7: the open answers whose place is a required point of this project."""
    from src.core.security.change_review.profiles import required_point_of

    root = str(getattr(orchestrator, "working_dir", "") or ".")
    return [answer for answer in answers if not answer.safe and required_point_of(answer.question.area, root)]


async def _required_gate(orchestrator: Any, turns_taken: int, turn_limit: int) -> Optional[str]:
    """S7: the required points of this project — asked twice, then the run ends.

    A required point still open when the run wants to end is checked once
    more: the model may have repaired it since the last check, so the areas
    are read again and the reviewer answers again.  After the second ask —
    the request of S2 and this one — the run ends that way: the flag tells
    the settlement to keep the work as unfinished, with a follow-up task.
    Nothing is asked when the turns run out; the run ends that way anyway.
    """
    step = getattr(orchestrator, "_step_snapshot_id", None)
    stored = getattr(orchestrator, _ANSWERS_ATTR, None)
    if not (isinstance(stored, tuple) and stored[0] == step and isinstance(stored[1], (list, tuple))):
        return None
    opened = _required_still_open(orchestrator, stored[1])
    if not opened:
        setattr(orchestrator, _S7_OPEN, (step, []))
        return None
    if _too_late(turns_taken, turn_limit):
        setattr(orchestrator, _S7_OPEN, (step, [answer.question.text for answer in opened]))
        return None
    # The stored answers are from the last check; the model may have repaired
    # since.  Read the areas again and ask the reviewer again.
    request = await _areas_check(orchestrator, required_retry=True)
    fresh = getattr(orchestrator, _ANSWERS_ATTR, None)
    if isinstance(fresh, tuple) and fresh[0] == step and isinstance(fresh[1], (list, tuple)):
        opened = _required_still_open(orchestrator, fresh[1])
    if not opened:
        setattr(orchestrator, _S7_OPEN, (step, []))
        return None  # repaired — the run may end as done
    known = getattr(orchestrator, _S7_GATE, None)
    gate_asks = known[1] if isinstance(known, tuple) and known[0] == step else 0
    s2_asked = 1 if _asked_this_step(orchestrator, _REVIEW_AREAS, step) else 0
    if s2_asked + gate_asks >= 2:
        setattr(orchestrator, _S7_OPEN, (step, [answer.question.text for answer in opened]))
        return None  # asked twice — the run ends Not finished
    setattr(orchestrator, _S7_GATE, (step, gate_asks + 1))
    return request  # the ask for the required points that are still open


async def _review(orchestrator: Any, task: str) -> Optional[str]:
    """The request that follows from a review; ``None`` when there is nothing to do.

    The reviewer looks again after a round with problems, until its rounds are used up.
    """
    from src.core.orchestration.graph.reviewer import request_for, review_change, reviewer_settings

    settings = reviewer_settings()
    step = getattr(orchestrator, "_step_snapshot_id", None)
    known = getattr(orchestrator, _REVIEWED, None)
    rounds, earlier = known[1:] if isinstance(known, tuple) and known[0] == step else (0, None)
    if not _switched_on() or not settings.enabled or rounds >= settings.rounds:
        return None
    review = await review_change(orchestrator, task, earlier)
    again = review is not None and bool(review.problems)
    setattr(orchestrator, _REVIEWED, (step, rounds + 1 if again else settings.rounds, review))
    if review is None:
        return missing_steps(orchestrator, [], 0, 1, task, steps=("conditions",)) if rounds == 0 else None
    if not review.problems:
        areas_request = await _areas_check(orchestrator)
        return _not_finished(areas_request) if areas_request else None
    remember_version(orchestrator)
    request = _not_finished(request_for(review))
    areas_request = await _areas_check(orchestrator)
    return f"{request}\n\n{areas_request}" if areas_request else request


async def accept_or_ask(
    verdict: Dict[str, Any],
    orchestrator: Any,
    *,
    task: str,
    history: Sequence[Mapping[str, Any]],
    turns_taken: int,
    turn_limit: int,
) -> Dict[str, Any]:
    """Return *verdict*, or a request for the model when a finished change lacks a step.

    First a check must have passed after the last edit, then the change is reviewed, then
    come tests, principles and scratch files.
    """
    if not verdict.get("ok") or verdict.get("task_type") != "mutating" or orchestrator is None:
        return verdict
    setattr(orchestrator, _WANTED, "")
    otherwise = "review"
    request = missing_steps(orchestrator, history, turns_taken, turn_limit, task, steps=("check",))
    if request is None and getattr(orchestrator, "_step_snapshot_id", None) and not _too_late(turns_taken, turn_limit):
        try:
            opinion = await after_review(orchestrator, task, history)
            request = _not_finished(opinion) if opinion else await _review(orchestrator, task)
        except Exception as exc:  # never stop a finished run over this
            logger.warning("quality_steps: no review: %s", type(exc).__name__)
    request = request or missing_steps(orchestrator, history, turns_taken, turn_limit, task)
    if request is None:
        # S7: a required point still open is asked twice, then the run ends.
        try:
            gate = await _required_gate(orchestrator, turns_taken, turn_limit)
        except Exception as exc:  # never stop a finished run over this
            logger.warning("quality_steps: no required gate: %s", type(exc).__name__)
            gate = None
        request = _not_finished(gate) if gate else None
        otherwise = "security"
    if request is None:
        return verdict
    say_goes_on(orchestrator, getattr(orchestrator, _WANTED, "") or otherwise)
    return {"ok": False, "error": request, "error_code": ERROR_CODE, "_completion_detected": False}


__all__ = ["ERROR_CODE", "accept_or_ask", "is_small_change", "missing_steps", "scratch_files", "unchecked_edit", "untested_change", "verification_scope"]
