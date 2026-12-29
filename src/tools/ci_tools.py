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
Jenkins address in the task.  Otherwise it costs nothing: the gate
(`src/tools/_ci_gate.py`) keeps it out of the schema, so the number of
tools a model always sees does not grow.  A source that is an address of
a Jenkins build is read through the Jenkins reader (CI-4, day ticket D3)
with the user's saved settings.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.ci.attachments import attachment_entries
from src.core.ci.history import (
    BuildSnapshot,
    compare_builds,
    compare_with_allure_history,
    load_history_builds,
)
from src.core.ci.overview import (
    FAILING_STATUSES,
    LISTING_STATUSES,
    build_overview,
    filter_by_team,
    groups_of,
)
from src.core.ci.report_files import Report, TestCase, read_report
from src.core.ci.rerun import project_root_for, rerun_command
from src.tools._ci_gate import ci_report_useful, reset_ci_gate_state  # noqa: F401 -- re-export: the gate lives in _ci_gate.py; runtime_policy and the tests import these names from here
from src.tools._tool import PermissionKind, tool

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


def _clean_filters(
    status: Optional[str], team: Optional[str], group: Optional[int]
) -> Tuple[Optional[str], Optional[str], Optional[Dict[str, str]]]:
    """The cleaned status and team of a filter, or the error answer.

    D9b item 1: the address of a build is filtered with the same words as
    a folder, so both paths clean the filters through this one helper and
    can never disagree about what a bad ``status`` or ``group`` means.
    """
    status_clean = (status or "").strip().lower() or None
    if status_clean is not None and status_clean not in FAILING_STATUSES + LISTING_STATUSES:
        return None, None, _error(
            f"status must be 'failed', 'broken', 'passed' or 'skipped', not {status!r}. "
            "Leave it out to see every failing test in the groups."
        )
    team_clean = (team or "").strip() or None
    if group is not None and group < 1:
        return None, None, _error(
            f"group must be a number from 1, not {group}. The overview numbers the groups from 1."
        )
    return status_clean, team_clean, None


def _jenkins_report(
    source: str,
    group: Optional[int],
    test: Optional[str],
    status_clean: Optional[str],
    team_clean: Optional[str],
) -> Dict[str, Any]:
    """Read the address of one Jenkins build (CI-4) with the saved settings.

    The overview has the same shape as a local one, so the agent asks for
    groups and tests exactly as it does with a downloaded report; the
    ``jenkins`` key names the build the numbers belong to.  D9b item 1:
    ``group``, ``test``, ``status`` and ``team`` work for the address too,
    with the same words as for a folder.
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
    build = result.get("build") or {}
    jenkins_key = {
        "number": build.get("number"),
        "result": build.get("result"),
        "duration_ms": build.get("duration_ms"),
        "url": build.get("url") or source,
    }
    asked = group is not None or bool(test and test.strip()) or status_clean or team_clean
    if not asked:
        overview = dict(result["overview"])
        overview["jenkins"] = jenkins_key
        return overview

    # D9b item 1: a filter was asked for — apply it to the build's cases,
    # the same way a downloaded report is filtered.
    try:
        report = read_report(Path(result["cache_dir"]))
    except Exception as exc:  # an unreadable cache must not crash the agent
        return _error(f"The report of the build at {source} could not be read: {exc}")
    cases = tuple(report.cases)
    scoped = filter_by_team(cases, team_clean)
    filter_info: Dict[str, str] = {}
    if status_clean:
        filter_info["status"] = status_clean
    if team_clean:
        filter_info["team"] = team_clean
    from src.core.ci.jenkins_tree import _team_name_from_url

    team_name = _team_name_from_url(source)
    build_url = str(jenkins_key["url"])
    if test is not None and test.strip():
        return _test_details(
            scoped,
            test.strip(),
            filter_info,
            cases,
            Path(result["cache_dir"]),
            team_build=lambda case: (team_name, build_url),
            rerun_of=lambda case: _jenkins_rerun(case, source),
            # CI-7: the attachments of a build are kept in its cache folder.
            attachment_base=Path(result["cache_dir"]),
        )
    if group is not None:
        return _group_details(scoped, group, status_clean, filter_info, cases)
    overview = build_overview(report, source, status_clean, team_clean)
    overview["jenkins"] = jenkins_key
    return overview


def _jenkins_rerun(case: Any, source: str) -> Dict[str, Any]:
    """The rerun of a test of a Jenkins build (D9b item 1).

    The command is named only when the project of the test is on this
    computer — its test file is under the project folder.  Else the answer
    says so and gives no command, instead of inventing a folder.
    """
    from src.core.ci.rerun import local_project_for, rerun_command
    from src.tools.tools_config import get_default_workdir

    workdir = get_default_workdir()
    project = local_project_for(case, workdir)
    if project is not None:
        return rerun_command(case, project)
    base = rerun_command(case, workdir)
    if base.get("framework") is None:
        return base  # neither framework: its own message stands
    return {
        "framework": base["framework"],
        "command": [],
        "cwd": str(workdir),
        "message": (
            "The project of this test is not on this computer: the report "
            f"came from {source}. Run the test in the project's own folder, "
            "or point the tool at a local report of the same project."
        ),
    }


def _jenkins_master(
    source: str,
    group: Optional[int],
    test: Optional[str],
    status_clean: Optional[str],
    team_clean: Optional[str],
) -> Dict[str, Any]:
    """The master build and its teams (CI-5): one line per team, then the
    groups over all teams; the answer says which model was found.

    D9b item 1: ``group``, ``test``, ``status`` and ``team`` look at the
    cases of all teams when they are given.
    """
    from src.core.ci.jenkins_reader import load_jenkins_settings
    from src.core.ci.jenkins_tree import read_master

    settings = load_jenkins_settings()
    if not settings.address:
        return _error(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment."
        )
    filtered = (
        group is not None or bool(test and test.strip()) or bool(status_clean) or bool(team_clean)
    )
    result = read_master(source, settings, include_cases=bool(filtered))
    if result.get("status") == "error":
        return _error(str(result.get("error", "The master build could not be read.")))
    if not filtered:
        answer = dict(result)
        answer["source"] = source
        return answer
    return _master_filtered(result, source, group, test, status_clean, team_clean)


def _master_filtered(
    result: Dict[str, Any],
    source: str,
    group: Optional[int],
    test: Optional[str],
    status_clean: Optional[str],
    team_clean: Optional[str],
) -> Dict[str, Any]:
    """Apply group/test/status/team to the cases of all teams (D9b item 1).

    ``team`` narrows by the team's name or by the report's own team rule
    (a suite, full name or label holding it); the other filters then work
    on the cases that remain, with the same builders as a folder.
    """
    cases_by_team = result.pop("cases_by_team", None) or {}
    # (team, build address, case) for every case of every readable team.
    triples: List[Tuple[str, str, TestCase]] = []
    for team, info in cases_by_team.items():
        address = str((info or {}).get("address") or "")
        for case in (info or {}).get("cases") or []:
            triples.append((str(team), address, case))

    needle = (team_clean or "").strip().lower()
    if needle:
        kept = [
            triple
            for triple in triples
            if needle in triple[0].lower() or bool(filter_by_team((triple[2],), team_clean))
        ]
    else:
        kept = triples
    cases = tuple(case for _, _, case in kept)
    filter_info: Dict[str, str] = {}
    if status_clean:
        filter_info["status"] = status_clean
    if team_clean:
        filter_info["team"] = team_clean

    if test is not None and test.strip():
        team_build = {id(case): (team, address) for team, address, case in kept}
        return _test_details(
            list(cases),
            test.strip(),
            filter_info,
            cases,
            Path("."),
            team_build=lambda case: team_build.get(id(case)),
            rerun_of=lambda case: _jenkins_rerun(case, source),
        )
    if group is not None:
        return _group_details(list(cases), group, status_clean, filter_info, cases)
    # A narrowed overview over the cases of all teams.
    report = Report(kind="jenkins", cases=cases, unreadable=(), total_files=len(cases_by_team))
    overview = build_overview(report, source, status_clean, team_clean)
    overview["teams_from"] = result.get("teams_from")
    overview["teams"] = result.get("teams")
    return overview


def _error(message: str) -> Dict[str, Any]:
    return {"status": "error", "error": message}


def _report_has_allure_history(report: Report) -> bool:
    """True when the report itself records earlier results for a test."""
    return any(case.history_statuses for case in report.cases)


def _history_section(
    report: Report,
    history_text: Optional[str],
    source_text: str,
    team_clean: Optional[str],
) -> Optional[Dict[str, Any]]:
    """The history of the failing tests of *report* against earlier builds.

    An explicit *history* folder of earlier builds is compared with the
    report at source (the newest build).  Else the report's own Allure
    history is used.  ``None`` when there is nothing to compare.
    """
    current_cases = tuple(filter_by_team(report.cases, team_clean))
    current = BuildSnapshot(source_text or "current", current_cases)
    if history_text is not None and history_text.strip():
        resolved = _resolve_source(history_text.strip())
        if not resolved.exists():
            return _error(
                f"No history folder at {history_text!r}. Point history at a folder "
                "whose subfolders are earlier builds, each holding a CI report."
            )
        if not resolved.is_dir():
            return _error(
                f"The history at {history_text!r} is not a folder. Point history "
                "at a folder whose subfolders are earlier builds, one build each."
            )
        past = load_history_builds(resolved)
        past = [
            BuildSnapshot(snapshot.label, tuple(filter_by_team(snapshot.cases, team_clean)))
            for snapshot in past
        ]
        if not past:
            comparison = compare_builds([current])
            comparison["note"] = (
                "No earlier build could be read in the history folder, so the "
                "failures below are new against this single build."
            )
            return comparison
        return compare_builds([*past, current])
    # No explicit history folder: use the report's own Allure history.
    scoped = Report(
        kind=report.kind,
        cases=current_cases,
        unreadable=report.unreadable,
        total_files=report.total_files,
    )
    return compare_with_allure_history(scoped)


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
    history: Optional[str] = None,
) -> Dict[str, Any]:
    """Read a CI test report (Allure 2/3 results or report, JUnit XML) from a folder, one file, a zip, or one Jenkins build.

    Without group or test the answer is a short overview: every total, the
    failure groups largest first, and how many files could not be read.
    group=<number> gives the cases of one group; test=<name> gives the full
    message and trace of one test, the evidence of its attachments, and the
    command that runs it here.
    status ("failed", "broken", "passed" or "skipped") and team narrow the
    report.  The message and the trace are evidence from the file; the
    surroundings are hints, not a verdict.

    history=<folder> compares the failing tests with earlier builds (CI-6):
    a folder whose subfolders are earlier builds, oldest to newest, one
    build each.  Every failing test of the newest build is then new,
    failing since a build, or flapping, new failures first.  Without a
    history folder the report's own Allure history is used when it keeps
    one.  History compares a local report; a Jenkins address is read on
    its own.

    source: the folder, report file or zip to read, absolute or relative to
    the project folder, or the address (http or https) of one Jenkins build.
    group: the number of one group from the overview, for its cases.
    test: the name of one test, for its full message and trace, the
    evidence of its attachments, and the command that runs it here.
    status: failed, broken, passed or skipped.
    team: a team, suite or part of a test name to narrow the report.
    teams: True reads the address as a master build and answers with its
    teams (CI-5): one line per team, then the groups over all teams.
    history: a folder of earlier builds to compare the failures with (CI-6);
    each subfolder is one build, named so the order is oldest to newest.
    """
    text = (source or "").strip()
    if not text:
        return _error(
            "No source given. Point source at a CI test report: a folder "
            "(allure-results, test-results), one junit*.xml file, a zip of them, "
            "or the address of one Jenkins build."
        )
    if text.lower().startswith(("http://", "https://")):
        # D9b item 1: the filters work for the address of a build too,
        # cleaned with the same words as for a folder.
        status_clean, team_clean, filter_err = _clean_filters(status, team, group)
        if filter_err is not None:
            return filter_err
        if teams:
            result = _jenkins_master(text, group, test, status_clean, team_clean)
        else:
            result = _jenkins_report(text, group, test, status_clean, team_clean)
        # CI-6: a history folder compares local reports; a Jenkins build is
        # read on its own, so say so instead of ignoring the history.
        if (
            history is not None
            and history.strip()
            and isinstance(result, dict)
            and result.get("status") == "ok"
        ):
            result["history_note"] = (
                "The history folder compares local reports; this source is a "
                "Jenkins build, read on its own. Point source at a local report "
                "and history at a folder of earlier builds to compare them."
            )
        return result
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

    status_clean, team_clean, filter_err = _clean_filters(status, team, group)
    if filter_err is not None:
        return filter_err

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
        result = _test_details(
            scoped,
            test.strip(),
            filter_info,
            cases,
            project_root_for(resolved),
            # CI-7: attachment addresses are relative to the report folder.
            attachment_base=resolved if resolved.is_dir() else resolved.parent,
        )
    elif group is not None:
        result = _group_details(scoped, group, status_clean, filter_info, cases)
    else:
        result = build_overview(report, text, status_clean, team_clean)

    # CI-6: the history of the failing tests, when a history folder is
    # given or the report itself keeps an Allure history.
    if (history is not None and history.strip()) or _report_has_allure_history(report):
        history_section = _history_section(report, history, text, team_clean)
        if history_section is not None and result.get("status") == "ok":
            result["history"] = history_section
    return result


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
                **({"with": dict(case.parameters)} if case.parameters else {}),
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
    *,
    team_build: Optional[Callable[[TestCase], Optional[Tuple[str, str]]]] = None,
    rerun_of: Optional[Callable[[TestCase], Dict[str, Any]]] = None,
    attachment_base: Optional[Path] = None,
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

    from src.core.mcp.mcp_content import PICTURES

    entries = []
    all_pictures: List[Any] = []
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
        # CI-7: the attachments of the test as evidence — a text with its
        # end and the lines around its error, a picture for a seeing model,
        # a video or a trace only named with its address.
        att_entries, att_pictures, att_more = attachment_entries(case, attachment_base)
        all_pictures.extend(att_pictures)
        entry: Dict[str, Any] = {
            "name": case.name,
            "full_name": case.full_name,
            **({"with": dict(case.parameters)} if case.parameters else {}),
            "suite": case.suite,
            "status": case.status,
            "tries": case.tries,
            "unstable": case.unstable,
            "duration_ms": case.duration_ms,
            "message": message,
            "trace": trace,
            "attachments": att_entries,
            "cause": cause,
            "surroundings": list(surroundings),
        }
        if att_more:
            entry["more_attachments"] = att_more
        if team_build is not None:
            tagged = team_build(case)
            if tagged:
                # D9b item 1: the answer for one test names the team and
                # the build the test came from.
                entry["team"] = tagged[0]
                entry["build"] = tagged[1]
        # CI-8 item 4: the command that runs this one test here, in
        # the project the report came from; an empty command names
        # itself in its message.  D9b item 1: a Jenkins test's rerun
        # says so when the project of the test is not on this computer.
        entry["rerun"] = (
            rerun_of(case) if rerun_of is not None else rerun_command(case, project)
        )
        entries.append(entry)
    result: Dict[str, Any] = {
        "status": "ok",
        "test": name,
        "cases": entries,
        "next": (
            "The message and trace above come from the report file; the "
            "surroundings are hints, not a verdict. Each case lists its "
            "attachments with it: a text comes with its end and "
            "the lines around its error, a picture is shown to a model that "
            "can see, a video and a trace are named with their address. Every "
            "case carries a rerun command that runs that one test in this "
            "project; run it to confirm, then repair it or report with this "
            "proof."
        ),
    }
    if filter_info:
        result["filter"] = dict(filter_info)
    if all_pictures:
        # CI-7 / PK-10: the pictures travel next to the text; the tool
        # pipeline stores them below the project and a seeing model sees
        # them from there (image_messages).
        result[PICTURES] = all_pictures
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
