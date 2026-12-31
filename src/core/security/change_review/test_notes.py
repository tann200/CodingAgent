"""S4: test notes for each change.

After a run with changed source the harness writes what a tester needs and
nothing else: ``.codingAgent/test-notes/<task>.md`` and a short part in the
receipt.  The notes hold four parts and one: **What was asked** and which
test proves each point, from the ``CHECK:`` lines of the reviewer and the
tests that ran; **Tested** (scenario, test, result); **Not tested**, with
the reason; **Try by hand**, at most five steps, with what one should see.
Then the open questions of the design (A06): the questions the reviewer
left open, and the one question no line can answer — whether the design of
the change is the right one is a question for its owner, never a "passed".

Everything comes from what really happened: a test that did not run is not
"tested", a skipped test is not tested, and a claim without proof stays
open.  The words are for a tester who does not know the code.  Secrets are
removed.  The matching of a check to a test is crude — words in common
between the requirement and the test command — and is recorded as such.
"""

from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.core.io_utils import is_private_mode
from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_source, is_test
from src.core.quality.mistakes import _CACHE as _MISTAKES_CACHE
from src.core.quality.proof import _CACHE as _PROOF_CACHE
from src.core.quality.scanners import _CACHE as _SCANNERS_CACHE
from src.core.quality.stable import _CACHE as _STABLE_CACHE
from src.core.security.change_review.areas import areas_of_the_run
from src.core.security.change_review.scenarios import scenarios_of_the_run
from src.core.security.redaction import redact_secrets

#: At most five steps to try by hand.
_MOST_STEPS = 5
#: At most this many entries of one kind in the notes.
_MOST_LISTED = 8
#: The folder of the notes, inside the project.
_NOTES_FOLDER = (".codingAgent", "test-notes")
#: Words too common to match a check to a test.
_STOP = frozenset(
    {
        "that", "this", "with", "what", "when", "where", "which", "there", "their", "about",
        "from", "have", "been", "were", "does", "done", "only", "never", "exactly", "always",
        "again", "each", "into", "then", "than", "must", "should", "would", "could", "some",
        "other", "others", "someone", "anything", "something", "nothing", "everything",
        "test", "tests", "pytest", "code", "change", "changed", "run", "runs", "task", "line",
    }
)
_MIN_WORD = 4
_SKIPPED_LINE = re.compile(r"([\w./\\-]+\.py::[\w.:\[\]-]+)[^\n]*?SKIPPED", re.IGNORECASE)


@dataclass(frozen=True)
class TestNotes:
    """The notes of one run: the file they belong in, their text, the receipt part."""

    file: str
    markdown: str
    part: Dict[str, Any]


def _slug(task: str) -> str:
    """The file name of the notes: the first words of the task, or ``run``."""
    words = re.findall(r"[a-z0-9]+", task.lower())[:6]
    return "-".join(words)[:60] or "run"


def notes_dir(root: Path) -> Path:
    """The folder of the test notes of a project."""
    return root.joinpath(*_NOTES_FOLDER)


def latest_note(root: Path) -> Optional[Path]:
    """The last note of a project, by its time of writing; ``None`` when there is none."""
    try:
        found = [path for path in notes_dir(root).iterdir() if path.suffix == ".md" and path.is_file()]
    except OSError:
        return None
    if not found:
        return None
    return max(sorted(found), key=lambda path: path.stat().st_mtime)


def read_latest(root: Path) -> Optional[str]:
    """The text of the last note; ``None`` when there is no note to read."""
    path = latest_note(root)
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text or None


def jira_text(markdown: str) -> str:
    """The notes in the format of Jira: its headers and lists, nothing else."""
    out: List[str] = []
    for line in markdown.splitlines():
        if line.startswith("# "):
            out.append(line[2:])
        elif line.startswith("## "):
            out.append(f"h2. {line[3:]}")
        elif line.startswith("- "):
            out.append(f"* {line[2:]}")
        elif match := re.match(r"^(\d+)\. (.*)$", line):
            out.append(f"# {match.group(2)}")
        else:
            out.append(line)
    return "\n".join(out)


def _tokens(text: str) -> Set[str]:
    return {word for word in re.split(r"\W+", text.lower()) if len(word) >= _MIN_WORD and word not in _STOP}


def _split_check(line: str) -> Tuple[str, str, str]:
    """One ``CHECK:`` line as ``(requirement, what the code does, verdict)``."""
    parts = [part.strip() for part in line.split("|")]
    requirement = parts[0] if parts else ""
    does = parts[1] if len(parts) > 1 else ""
    verdict = parts[2] if len(parts) > 2 else ""
    if not verdict:
        low = " ".join(parts[1:]).lower()
        verdict = "breaks it" if "breaks" in low else ("does it" if "does it" in low else "")
    return requirement, does, verdict


def _field(block: str, name: str) -> str:
    match = re.search(rf"(?im)^\W*{name}\W*:(.*)$", block)
    return match.group(1).strip() if match else ""


def _counts(text: str) -> Dict[str, int]:
    """The summary counts of a test output, as much as the output says."""
    found: Dict[str, int] = {}
    for number, kind in re.findall(r"(\d+)\s+(passed|failed|skipped|errors?)\b", text, re.IGNORECASE):
        key = "errors" if kind.lower().startswith("error") else kind.lower()
        found[key] = found.get(key, 0) + int(number)
    return found


def _test_runs(history: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Each test run of the history: its command, whether it passed and what it says."""
    from src.core.orchestration.graph.quality_steps import _SHELLS, _TEST_COMMAND, _passed, _tool_calls

    runs: List[Dict[str, Any]] = []
    for name, arguments, reply in _tool_calls(history):
        command = " ".join(str(arguments.get("command") or "").split())
        if name in ("run_tests", "run_js_tests"):
            command = command or json.dumps(arguments, sort_keys=True)
        elif name not in _SHELLS or not (_TEST_COMMAND.search(command) or any(is_test(word) for word in command.split())):
            continue
        raw = json.dumps(reply, ensure_ascii=False).replace("\\n", "\n")
        runs.append(
            {
                "command": redact_secrets(command)[:300],
                "passed": _passed(name, arguments, reply),
                "counts": _counts(raw),
                "skipped": [match.group(1) for match in _SKIPPED_LINE.finditer(raw)],
            }
        )
    return runs


def build_test_notes(orchestrator: Any, *, task: str = "", history: Sequence[Mapping[str, Any]] = ()) -> Optional[TestNotes]:
    """The notes of one run, or ``None`` when the run changed no source.

    Everything is read from what really happened: the journal of the run for
    the change, the history for the tests that ran, the review of the last
    step for its checks, the answers of the questions for what is open.  A
    part that has no fact says so; nothing is invented.
    """
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    source: List[str] = []
    for name, before in files_of_the_run(orchestrator):
        if (root / name).is_file() or before is not None:
            if is_source(name) or is_test(name):
                source.append(name)
    if not source:
        return None  # a run without changed source has no test notes

    task = redact_secrets(str(task or "").strip())[:200]
    title = task or "this run"
    runs = _test_runs(history)
    scenarios = scenarios_of_the_run(orchestrator)
    review = getattr(orchestrator, "_quality_steps_reviewed", None)
    checks: Tuple[str, ...] = ()
    problems: Tuple[str, ...] = ()
    if isinstance(review, tuple) and len(review) >= 3:
        checks = tuple(getattr(review[2], "checks", ()) or ())
        problems = tuple(getattr(review[2], "problems", ()) or ())

    # What was asked, and which test proves each point.
    asked: List[str] = [task or "The task of this run was not recorded in the notes."]
    if checks:
        asked.append("")
        asked.append("The reviewer's checks:")
        for number, line in enumerate(checks, 1):
            requirement, does, verdict = _split_check(line)
            said = f"{number}. {redact_secrets(requirement)}"
            if does:
                said += f" — the changed code: {redact_secrets(does)}"
            if verdict:
                said += f" — the reviewer says: {redact_secrets(verdict)}"
            tokens = _tokens(requirement)
            named = [run for run in runs if tokens & _tokens(run["command"])]
            if named:
                proof = f"proved by {named[0]['command']}" + (" (passed)" if named[0]["passed"] else " (failed)")
            else:
                proof = "no test of this run names this point"
            asked.append(said)
            asked.append(f"   {proof}")
    else:
        asked.append("")
        asked.append("The reviewer left no checks for this run.")

    # Tested: the tests that ran, with their result as their own output says.
    tested: List[str] = []
    for run in runs:
        result = "passed" if run["passed"] else "failed"
        if run["counts"]:
            result += " (" + ", ".join(f"{count} {kind}" for kind, count in sorted(run["counts"].items())) + ")"
        tested.append(f"- Ran {run['command'] or 'the project tests'} — {result}")
    if not tested:
        tested.append("- No test ran in this run.")

    # Not tested, with the reason.
    not_tested: List[str] = []
    for scenario in scenarios[:_MOST_LISTED]:
        not_tested.append(f"- {redact_secrets(scenario.case.question)} — no test of the project covers it")
    skipped = [name for run in runs for name in run["skipped"]]
    if skipped:
        for name in skipped[:5]:
            not_tested.append(f"- {redact_secrets(name)} — it was skipped")
    else:
        total = sum(run["counts"].get("skipped", 0) for run in runs)
        if total:
            not_tested.append(f"- {total} test(s) were skipped — a test that did not run is not tested")
    plain = [name for name in source if is_source(name) and not is_test(name)]
    if plain:
        reason = "no test run of this run named it" if runs else "no test ran in this run"
        unnamed = [name for name in plain if not any(Path(name).stem in run["command"] for run in runs)]
        for name in unnamed[:_MOST_LISTED]:
            not_tested.append(f"- {redact_secrets(name)} — {reason}")
    # R1: a proof that was not checked is said here, in the result the user
    # reads — the model cannot repair it, so it is never a request.
    known = getattr(orchestrator, _PROOF_CACHE, None)
    if isinstance(known, tuple) and len(known) == 3 and known[0] == getattr(orchestrator, "_step_snapshot_id", None):
        result = known[2]
        status = str(getattr(result, "status", "") or "")
        if status in ("too_big", "no_runner", "not_checked", "error"):
            why = redact_secrets(str(getattr(result, "reason", "") or ""))[:300]
            not_tested.append(
                f"- The proof of this change was not checked ({status}): "
                f"{why or 'the reason was not recorded'} — the change stands without proof."
            )
    # D3: the stability of the new tests — what it found, or why it was not
    # checked.  Never a request: the model cannot repair a copy that is too
    # big or a run that was cancelled.
    known_stable = getattr(orchestrator, _STABLE_CACHE, None)
    if isinstance(known_stable, tuple) and len(known_stable) == 3 and known_stable[0] == getattr(orchestrator, "_step_snapshot_id", None):
        verdict = known_stable[2]
        stable_status = str(getattr(verdict, "status", "") or "")
        if stable_status == "stable":
            tested.append(
                f"- The new tests ran {int(getattr(verdict, 'runs', 0) or 0)} times, "
                "always the same — a different hash seed, test order and time zone each time."
            )
        elif stable_status in ("not_checked", "cancelled", "error"):
            why = redact_secrets(str(getattr(verdict, "reason", "") or ""))[:300]
            not_tested.append(
                f"- The stability of the new tests was not checked: "
                f"{why or 'the reason was not recorded'}."
            )
    # D6: the installed scanners — what they found, or why they did not run.
    # Never "no findings" for a program that did not run.
    known_scanners = getattr(orchestrator, _SCANNERS_CACHE, None)
    if isinstance(known_scanners, tuple) and len(known_scanners) == 3 and known_scanners[0] == getattr(orchestrator, "_step_snapshot_id", None):
        report = known_scanners[2]
        scanners_status = str(getattr(report, "status", "") or "")
        if scanners_status not in ("off", "idle"):
            scanners_ran = int(getattr(report, "ran", 0) or 0)
            if scanners_ran:
                tested.append(
                    f"- The installed scanners ran: {len(getattr(report, 'new', ()) or ())} "
                    f"new finding(s), {int(getattr(report, 'old', 0) or 0)} old."
                )
            unchecked_items = [
                redact_secrets(str(item))[:200]
                for item in list(getattr(report, "unchecked", ()) or ())[:5]
            ]
            if not scanners_ran and not unchecked_items:
                why = redact_secrets(str(getattr(report, "reason", "") or ""))[:300]
                not_tested.append(
                    f"- Not checked: the installed scanners — {why or 'they did not run'}."
                )
            for item in unchecked_items:
                not_tested.append(f"- Not checked: the installed scanners — {item}.")
    # D7: small mistakes on purpose — how many were tried and how many a test
    # noticed, or why the check did not run.  Never "every test notices" for
    # a check that did not run.
    known_mistakes = getattr(orchestrator, _MISTAKES_CACHE, None)
    if isinstance(known_mistakes, tuple) and len(known_mistakes) == 3 and known_mistakes[0] == getattr(orchestrator, "_step_snapshot_id", None):
        verdict = known_mistakes[2]
        mistakes_ran = int(getattr(verdict, "ran", 0) or 0)
        if mistakes_ran:
            why = redact_secrets(str(getattr(verdict, "reason", "") or ""))
            tested.append(
                f"- The small-mistake check tried {mistakes_ran} mistake(s): "
                f"{int(getattr(verdict, 'noticed', 0) or 0)} noticed by a test, "
                f"{len(list(getattr(verdict, 'unnoticed', ()) or ()))} that every test passed."
                + (f" {why}." if why else "")
            )
        elif str(getattr(verdict, "status", "") or "") not in ("off", "idle"):
            why = redact_secrets(str(getattr(verdict, "reason", "") or ""))[:300]
            not_tested.append(
                f"- Not checked: the small mistakes — {why or 'the check did not run'}."
            )
    if not not_tested:
        not_tested.append("- (none)")

    # Try by hand: the situations of the problems first, then the uncovered
    # scenarios, at most five steps, each with what one should see.
    steps: List[str] = []
    for problem in problems:
        when, expected = _field(problem, "WHEN"), _field(problem, "EXPECTED")
        if when:
            steps.append(f"{redact_secrets(when)} You should see: {redact_secrets(expected) or 'what the task requires then'}.")
    for scenario in scenarios[:_MOST_LISTED]:
        question = scenario.case.question
        head, sep, tail = question.partition(":")
        if sep and head.strip() and tail.strip():
            steps.append(f"{redact_secrets(tail.strip())} You should see: {redact_secrets(head.strip())}.")
        else:
            steps.append(f"{redact_secrets(question)} The answer must match what the task asks for.")
    steps = steps[:_MOST_STEPS] or ["Nothing to try by hand from this run."]

    # The open questions of the design: what the reviewer left open, and the
    # one question no line answers — A06 is a question for the owner.
    opened: List[str] = []
    stored = getattr(orchestrator, "_change_review_answers", None)
    if isinstance(stored, tuple) and len(stored) == 2 and isinstance(stored[1], (list, tuple)):
        for answer in stored[1]:
            if getattr(answer, "safe", True):
                continue
            question = getattr(getattr(answer, "question", None), "text", "") or "a question"
            doubt, detail = getattr(answer, "doubt", ""), getattr(answer, "detail", "")
            where = getattr(answer, "where", "")
            if doubt:
                opened.append(f"- {redact_secrets(question)} The reviewer claimed {redact_secrets(where)}, but {redact_secrets(doubt)}.")
            elif detail:
                opened.append(f"- {redact_secrets(question)} Missing: {redact_secrets(detail)}.")
            else:
                opened.append(f"- {redact_secrets(question)} The reviewer did not answer it.")
    if areas_of_the_run(orchestrator):
        opened.append(
            "- A06 Insecure Design cannot be seen in lines and is never answered here: "
            "whether the design of this change is the right one is a question for its owner."
        )
    if not opened:
        opened.append("- None from this run: no question is open.")

    run_id = str(getattr(orchestrator, "_current_task_id", "") or "")
    written = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    sections = [f"# Test notes for: {title}", "", f"Run: {run_id or 'this run'} · written {written}", ""]
    for header, lines in (
        ("What was asked", asked),
        ("Tested", tested),
        ("Not tested", not_tested),
        ("Try by hand", steps),
        ("Open design questions (A06)", opened),
    ):
        sections.append(f"## {header}")
        sections.extend(lines)
        sections.append("")
    markdown = "\n".join(sections).rstrip() + "\n"

    slug = _slug(task)
    part: Dict[str, Any] = {
        "file": "/".join(_NOTES_FOLDER) + f"/{slug}.md",
        "tested": len(runs),
        "not_tested": sum(1 for line in not_tested if line != "- (none)"),
        "open_questions": sum(1 for line in opened if not line.startswith("- None")),
    }
    return TestNotes(file=part["file"], markdown=markdown, part=part)


def write_test_notes(orchestrator: Any, *, task: str = "", history: Sequence[Mapping[str, Any]] = ()) -> Optional[TestNotes]:
    """Build the notes of one run and write them; ``None`` when there is nothing to write.

    The notes of the same task are written over: the last note is the last one.
    A failure to write never stops the run.
    """
    if is_private_mode():
        return None  # a private run leaves nothing behind
    notes = build_test_notes(orchestrator, task=task, history=history)
    if notes is None:
        return None
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    try:
        folder = notes_dir(root)
        folder.mkdir(parents=True, exist_ok=True)
        place = folder / Path(notes.file).name
        if place.is_symlink() or not folder.resolve().is_relative_to(root.resolve()):
            return None  # a link of the project does not lead the notes elsewhere
        place.write_text(notes.markdown, encoding="utf-8")
    except OSError:
        return None
    return notes


__all__ = ["TestNotes", "build_test_notes", "jira_text", "latest_note", "notes_dir", "read_latest", "write_test_notes"]
