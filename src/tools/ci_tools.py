"""The `test_report` tool and its offer gate (CI-3, day ticket D2).

The tool reads a CI test report — raw or finished Allure 2/3 results, JUnit
XML — from a folder, one file or a zip, and answers with evidence:

* an overview with every total, the failure groups largest first, and how
  many files could not be read (at most 1,500 tokens for 3,000 tests with
  200 failed in 12 groups);
* the cases of one group (`group=<number>`);
* the full message and trace of one test and the command that runs it
  here (`test=<name>`, CI-8).

`status` and `team` narrow the report.  The message and the trace are
evidence from the file; the surroundings are hints, not a verdict.

The tool is offered only when it can be useful (CI-3 item 2): a CI report
in the project, or CI words such as "Allure", "Jenkins" or "JUnit", or a
Jenkins address in the task.  Otherwise it costs nothing: the gate below
keeps it out of the schema, so the number of tools a model always sees
does not grow.  The project scan is bounded and cached for 30 seconds;
the task words are checked on every call.  A source that is an address of
a Jenkins build is read through the Jenkins reader (CI-4, day ticket D3)
with the user's saved settings.
"""

from __future__ import annotations

import fnmatch
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.ci.overview import (
    FAILING_STATUSES,
    LISTING_STATUSES,
    build_overview,
    filter_by_team,
    groups_of,
)
from src.core.ci.report_files import TestCase, read_report
from src.core.ci.rerun import project_root_for, rerun_command
from src.tools._tool import PermissionKind, tool

# --------------------------------------------------------------------------
# The offer gate (CI-3 item 2).
# --------------------------------------------------------------------------

#: Words in the task that mean the tool can be useful (CI-3 item 2).
_TASK_WORDS: Tuple[str, ...] = (
    "allure",
    "jenkins",
    "junit",
    "surefire",
    "test report",
    "ci report",
    "test-results",
    "test results",
)

#: An address of a Jenkins server in the task, even without the word.
_JENKINS_ADDRESS = re.compile(r"https?://\S*/job/\S*", re.IGNORECASE)

#: Folder names that hold a CI test report.  Any folder whose name starts
#: with "allure" also counts (allure-results, allure2-results, ...).
_REPORT_FOLDERS: frozenset = frozenset(
    {
        "test-results",
        "playwright-report",
        "surefire-reports",
        "junit-reports",
        "test-reports",
        "cypress-results",
        "allure-results",
        "allure-report",
    }
)

#: File names that are a CI test report by themselves.
_REPORT_FILES: Tuple[str, ...] = ("junit*.xml", "TEST-*.xml", "*-result.json", "*-container.json")

#: Known report locations below the folders the walk skips (target/, build/).
_SKIPPED_REPORT_PATHS: Tuple[str, ...] = (
    "target/surefire-reports",
    "build/test-results",
    "build/reports/tests",
)

#: The walk skips these folders, as the pack detection does (N4 adds bin/obj).
_WALK_SKIP: frozenset = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "target",
        "dist",
        "build",
        ".tox",
        ".nox",
        "bin",
        "obj",
    }
)

#: The scan looks at the top folder and two levels below it, at most this
#: many entries — the same bounds as the pack skill scan (N4).
_MAX_DEPTH = 2
_MAX_ENTRIES = 2_000

#: The scan result is cached per folder for this long.
_GATE_TTL_S = 30.0
_scan_cache: Dict[str, Tuple[float, bool]] = {}


def reset_ci_gate_state() -> None:
    """Drop the cached project scans (test hygiene)."""
    _scan_cache.clear()


def _task_text(orchestrator: Any) -> str:
    """The text of the current task, best effort; empty when unknown."""
    try:
        manager = getattr(orchestrator, "session_mgr", None)
        if manager is None:
            return ""
        state = manager.get_session_state()
        text = getattr(state, "task", "")
        return text if isinstance(text, str) else ""
    except Exception:
        return ""


def _task_mentions_ci(task: str) -> bool:
    lowered = task.lower()
    if any(word in lowered for word in _TASK_WORDS):
        return True
    return bool(_JENKINS_ADDRESS.search(task))


def _is_report_folder(name: str) -> bool:
    lowered = name.lower()
    return lowered in _REPORT_FOLDERS or lowered.startswith("allure")


def _is_report_file(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in _REPORT_FILES)


def _project_has_report(root: Path) -> bool:
    """A bounded, cheap scan: does the project hold a CI test report?

    The top folder and two levels below it are looked at, without the
    folders the pack detection skips; the known report locations below
    ``target/`` and ``build/`` are checked by name.  At most ``_MAX_ENTRIES``
    entries are looked at.  An error reads as "no report" — the tool is
    offered on the task words alone in that case.
    """
    for relative in _SKIPPED_REPORT_PATHS:
        if (root / relative).is_dir():
            return True
    entries = 0
    stack: List[Tuple[Path, int]] = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            children = list(folder.iterdir())
        except OSError:
            continue
        for child in children:
            entries += 1
            if entries > _MAX_ENTRIES:
                return False
            name = child.name
            try:
                is_dir = child.is_dir()
            except OSError:
                continue
            if is_dir:
                if _is_report_folder(name):
                    return True
                if depth < _MAX_DEPTH and name.lower() not in _WALK_SKIP:
                    stack.append((child, depth + 1))
            elif _is_report_file(name):
                return True
    return False


def _scan_cached(workdir: str) -> bool:
    now = time.monotonic()
    hit = _scan_cache.get(workdir)
    if hit is not None and now - hit[0] < _GATE_TTL_S:
        return hit[1]
    try:
        found = _project_has_report(Path(workdir))
    except Exception:
        found = False  # A failed scan is retried on the next call, not cached.
        return found
    _scan_cache[workdir] = (now, found)
    return found


def ci_report_useful(orchestrator: Any = None) -> bool:
    """Can the `test_report` tool be useful right now?  (CI-3 item 2.)

    True when the task names a CI tool or holds a Jenkins address, or when
    the project holds a CI test report.  Fail closed: no orchestrator, no
    folder, no words — the tool is not offered and costs nothing.
    """
    if orchestrator is None:
        return False
    if _task_mentions_ci(_task_text(orchestrator)):
        return True
    workdir = getattr(orchestrator, "working_dir", None)
    if not workdir:
        return False
    return _scan_cached(str(workdir))


# --------------------------------------------------------------------------
# The tool.
# --------------------------------------------------------------------------

#: At most this many cases in a group answer.
_MAX_CASES_LISTED = 50
#: A message in the group answer is cut here; the full text is in the file.
_MAX_MESSAGE_CHARS = 300
#: The trace in a test answer is cut here, and says so.
_MAX_TRACE_CHARS = 4000


def _resolve_source(source: str) -> Path:
    """An absolute path, or one relative to the project folder."""
    candidate = Path(source)
    if candidate.is_absolute():
        return candidate
    from src.tools.tools_config import get_default_workdir

    return get_default_workdir() / candidate


def _jenkins_report(source: str) -> Dict[str, Any]:
    """Read the address of one Jenkins build (CI-4) with the saved settings.

    The overview has the same shape as a local one, so the agent asks for
    groups and tests exactly as it does with a downloaded report; the
    ``jenkins`` key names the build the numbers belong to.
    """
    from src.core.ci.jenkins_reader import load_jenkins_settings, read_build

    settings = load_jenkins_settings()
    if not settings.address:
        return _error(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment."
        )
    result = read_build(source, settings)
    if result.get("status") == "error":
        return _error(str(result.get("error", "The build could not be read.")))
    overview = dict(result["overview"])
    build = result.get("build") or {}
    overview["jenkins"] = {
        "number": build.get("number"),
        "result": build.get("result"),
        "duration_ms": build.get("duration_ms"),
        "url": build.get("url") or source,
    }
    return overview


def _jenkins_master(source: str) -> Dict[str, Any]:
    """The master build and its teams (CI-5): one line per team, then the
    groups over all teams; the answer says which model was found."""
    from src.core.ci.jenkins_reader import load_jenkins_settings
    from src.core.ci.jenkins_tree import read_master

    settings = load_jenkins_settings()
    if not settings.address:
        return _error(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment."
        )
    result = read_master(source, settings)
    if result.get("status") == "error":
        return _error(str(result.get("error", "The master build could not be read.")))
    answer = dict(result)
    answer["source"] = source
    return answer


def _error(message: str) -> Dict[str, Any]:
    return {"status": "error", "error": message}


def _test_names(cases: List[TestCase], limit: int = 10) -> str:
    names = sorted({case.name for case in cases})[:limit]
    return ", ".join(repr(name) for name in names)


@tool(tags=["coding"], permission_kind=PermissionKind.NONE)
def test_report(
    source: str,
    group: Optional[int] = None,
    test: Optional[str] = None,
    status: Optional[str] = None,
    team: Optional[str] = None,
    teams: Optional[bool] = None,
) -> Dict[str, Any]:
    """Read a CI test report (Allure 2/3 results or report, JUnit XML) from a folder, one file, a zip, or one Jenkins build.

    Without group or test the answer is a short overview: every total, the
    failure groups largest first, and how many files could not be read.
    group=<number> gives the cases of one group; test=<name> gives the full
    message and trace of one test, and the command that runs it here.
    status ("failed", "broken", "passed" or "skipped") and team narrow the
    report.  The message and the trace are evidence from the file; the
    surroundings are hints, not a verdict.

    source: the folder, report file or zip to read, absolute or relative to
    the project folder, or the address (http or https) of one Jenkins build.
    group: the number of one group from the overview, for its cases.
    test: the name of one test, for its full message and trace, and the
    command that runs it here.
    status: failed, broken, passed or skipped.
    team: a team, suite or part of a test name to narrow the report.
    teams: True reads the address as a master build and answers with its
    teams (CI-5): one line per team, then the groups over all teams.
    """
    text = (source or "").strip()
    if not text:
        return _error(
            "No source given. Point source at a CI test report: a folder "
            "(allure-results, test-results), one junit*.xml file, a zip of them, "
            "or the address of one Jenkins build."
        )
    if text.lower().startswith(("http://", "https://")):
        if teams:
            return _jenkins_master(text)
        return _jenkins_report(text)
    if teams:
        return _error(
            f"teams needs the address (http or https) of a master build, not "
            f"the local path {text!r}. Point source at a Jenkins build address "
            "or leave teams out for a local report."
        )
    try:
        resolved = _resolve_source(text)
    except OSError as exc:
        return _error(f"Cannot read {text!r}: {exc}")
    if not resolved.exists():
        return _error(
            f"No file or folder at {text!r}. Check the path, or point source "
            "at a CI test report: a folder (allure-results, test-results), "
            "one junit*.xml file, or a zip of them."
        )

    status_clean = (status or "").strip().lower() or None
    if status_clean is not None and status_clean not in FAILING_STATUSES + LISTING_STATUSES:
        return _error(
            f"status must be 'failed', 'broken', 'passed' or 'skipped', not {status!r}. "
            "Leave it out to see every failing test in the groups."
        )
    team_clean = (team or "").strip() or None
    if group is not None and group < 1:
        return _error(f"group must be a number from 1, not {group}. The overview numbers the groups from 1.")

    try:
        report = read_report(resolved)
    except Exception as exc:  # an unreadable source must not crash the agent
        return _error(f"The report at {text!r} could not be read: {exc}")

    cases = tuple(report.cases)
    if not cases and report.total_files and len(report.unreadable) == report.total_files:
        return _error(
            f"Nothing readable at {text!r}: {report.total_files} file(s) could not be "
            "read. Check that the folder holds a CI report (allure-results, "
            "test-results, junit*.xml) or that the files are not corrupt."
        )

    scoped = filter_by_team(cases, team_clean)
    filter_info: Dict[str, str] = {}
    if status_clean:
        filter_info["status"] = status_clean
    if team_clean:
        filter_info["team"] = team_clean

    if test is not None and test.strip():
        return _test_details(scoped, test.strip(), filter_info, cases, project_root_for(resolved))
    if group is not None:
        return _group_details(scoped, group, status_clean, filter_info, cases)

    return build_overview(report, text, status_clean, team_clean)


# The tool name starts with "test_": a test module that imports it would
# otherwise have pytest collect the import as a test.  Standard escape.
test_report.__test__ = False


def _group_details(
    scoped: List[TestCase],
    number: int,
    status_clean: Optional[str],
    filter_info: Dict[str, str],
    cases: Tuple[TestCase, ...],
) -> Dict[str, Any]:
    groups, failing = groups_of(scoped, status_clean)
    if not groups:
        return _error(
            f"No group {number}: this view has no failure group. The report has "
            f"{len(failing)} failing test(s); ask without group for the overview, "
            "or test=<name> for one test."
        )
    if number > len(groups):
        return _error(
            f"Group {number} is not in this view: it has {len(groups)} group(s), "
            "numbered 1 to that count. Ask without group for the overview."
        )
    item = groups[number - 1]
    members = item.cases[:_MAX_CASES_LISTED]
    entries = []
    for case in members:
        message = case.message or ""
        if len(message) > _MAX_MESSAGE_CHARS:
            message = message[:_MAX_MESSAGE_CHARS] + " … (cut; test=<name> gives the full text)"
        entries.append(
            {
                "name": case.name,
                "full_name": case.full_name,
                "suite": case.suite,
                "status": case.status,
                "tries": case.tries,
                "unstable": case.unstable,
                "message": message,
                "attachments": [attachment.name for attachment in case.attachments],
            }
        )
    result: Dict[str, Any] = {
        "status": "ok",
        "group": number,
        "cause": item.cause,
        "surroundings": list(item.surroundings),
        "cases": entries,
        "more_cases": max(len(item.cases) - len(members), 0),
        "next": "Ask for the full message and trace of one of these tests with test=<name>.",
    }
    if filter_info:
        result["filter"] = dict(filter_info)
    return result


def _find_tests(scoped: List[TestCase], name: str) -> List[TestCase]:
    lowered = name.lower()
    exact = [
        case
        for case in scoped
        if case.name.lower() == lowered or case.full_name.lower() == lowered
    ]
    if exact:
        return exact
    return [
        case for case in scoped
        if lowered in case.name.lower() or lowered in case.full_name.lower()
    ]


def _test_details(
    scoped: List[TestCase],
    name: str,
    filter_info: Dict[str, str],
    cases: Tuple[TestCase, ...],
    project: Path,
) -> Dict[str, Any]:
    matches = _find_tests(scoped, name)
    if not matches:
        return _error(
            f"No test named {name!r} in this view. The report holds: "
            f"{_test_names(list(cases))}. Ask without test for the overview, "
            "or narrow with status or team."
        )
    # The cause of a failing test comes from the groups of the whole view,
    # not from the status filter: the cause is the truth of the case.
    groups, _failing = groups_of(list(cases), None)
    cause_of: Dict[Tuple[str, str], Tuple[str, Tuple[str, ...]]] = {}
    for item in groups:
        for case in item.cases:
            cause_of[(case.name, case.full_name)] = (item.cause, item.surroundings)

    entries = []
    for case in matches:
        message = case.message or ""
        if len(message) > 2 * _MAX_MESSAGE_CHARS:
            message = message[: 2 * _MAX_MESSAGE_CHARS] + " … (cut; the file holds the rest)"
        trace = case.trace or ""
        if len(trace) > _MAX_TRACE_CHARS:
            trace = trace[:_MAX_TRACE_CHARS] + (
                "\n… (the trace is cut here; the full trace is in the report file)"
            )
        cause, surroundings = cause_of.get((case.name, case.full_name), ("", ()))
        entries.append(
            {
                "name": case.name,
                "full_name": case.full_name,
                "suite": case.suite,
                "status": case.status,
                "tries": case.tries,
                "unstable": case.unstable,
                "duration_ms": case.duration_ms,
                "message": message,
                "trace": trace,
                "attachments": [attachment.name for attachment in case.attachments],
                "cause": cause,
                "surroundings": list(surroundings),
                # CI-8 item 4: the command that runs this one test here, in
                # the project the report came from; an empty command names
                # itself in its message.
                "rerun": rerun_command(case, project),
            }
        )
    result: Dict[str, Any] = {
        "status": "ok",
        "test": name,
        "cases": entries,
        "next": (
            "The message and trace above come from the report file; the "
            "surroundings are hints, not a verdict. Every case carries a "
            "rerun command that runs that one test in this project; run it "
            "to confirm, then repair it or report with this proof."
        ),
    }
    if filter_info:
        result["filter"] = dict(filter_info)
    return result


# --------------------------------------------------------------------------
# The command for people: `codingagent ci report PATH` (CI-3, D2).
# --------------------------------------------------------------------------


def render_overview(data: Dict[str, Any]) -> str:
    """The overview as plain text for a person: what happened, what to do."""
    totals = data.get("totals") or {}
    kind = data.get("kind") or "?"
    lines = [
        f"CI test report ({kind}): {totals.get('tests', 0)} test(s) seen.",
        (
            f"{totals.get('passed', 0)} passed, {totals.get('failed', 0)} failed, "
            f"{totals.get('broken', 0)} broken, {totals.get('skipped', 0)} skipped; "
            f"{totals.get('unstable', 0)} unstable, {totals.get('extra_tries', 0)} extra try(ies)."
        ),
    ]
    groups = data.get("groups") or []
    if groups:
        lines.append(f"{len(groups)} failure group(s), largest first:")
        for entry in groups:
            hint = ""
            if entry.get("surroundings"):
                hint = " [" + ", ".join(entry["surroundings"]) + "]"
            lines.append(f"  {entry['number']}. {entry['cause']} — {entry['size']} test(s){hint}")
            if entry.get("examples"):
                lines.append(f"     examples: {', '.join(entry['examples'])}")
        more = data.get("more_groups") or 0
        if more:
            lines.append(f"  … and {more} more group(s).")
    else:
        lines.append("No failure group in this view.")
    unreadable = totals.get("unreadable_files", 0)
    line = f"{unreadable} file(s) could not be read."
    if data.get("unreadable_examples"):
        line += " Examples: " + ", ".join(data["unreadable_examples"]) + "."
    lines.append(line)
    lines.append(
        "For the data as JSON: codingagent ci report <path> --json. "
        "In an agent task, the test_report tool gives the cases of one group "
        "(group=<number>) and the full evidence of one test (test=<name>)."
    )
    return "\n".join(lines)
