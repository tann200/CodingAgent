"""The overview shape shared by the `test_report` tool and the Jenkins reader.

One builder, two callers: `src.tools.ci_tools.test_report` (a local report)
and `src.core.ci.jenkins_reader.read_build` (a build of a Jenkins server,
CI-4).  The done-when of CI-4 is that the address of a build gives the
same overview as its downloaded report, so both must go through this
module — they can never disagree about the shape or the numbers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.ci.failure_groups import group_failures
from src.core.ci.report_files import Report, TestCase

#: The overview lists at most this many groups, largest first.
MAX_GROUPS_LISTED = 12
#: At most this many example test names per group in the overview.
MAX_EXAMPLES = 2
#: At most this many unreadable file names are listed.
MAX_UNREADABLE_EXAMPLES = 5

#: The statuses that narrow the groups, and the ones that list cases.
FAILING_STATUSES = ("failed", "broken")
LISTING_STATUSES = ("passed", "skipped")


def filter_by_team(cases: Tuple[TestCase, ...], team: Optional[str]) -> List[TestCase]:
    """The cases of *team*: a substring of the suite, the full name, or a label."""
    needle = (team or "").strip().lower()
    if not needle:
        return list(cases)

    def match(case: TestCase) -> bool:
        if needle in (case.suite or "").lower():
            return True
        if needle in (case.full_name or "").lower():
            return True
        return any(needle in str(value).lower() for value in case.labels.get("team", []))

    return [case for case in cases if match(case)]


def totals_of(
    cases: Tuple[TestCase, ...], report_files: int, unreadable: int, groups: int
) -> Dict[str, int]:
    return {
        "tests": len(cases),
        "passed": sum(1 for case in cases if case.status == "passed"),
        "failed": sum(1 for case in cases if case.status == "failed"),
        "broken": sum(1 for case in cases if case.status == "broken"),
        "skipped": sum(1 for case in cases if case.status == "skipped"),
        "unstable": sum(1 for case in cases if case.unstable),
        "extra_tries": sum(max(case.tries - 1, 0) for case in cases),
        "groups": groups,
        "files": report_files,
        "unreadable_files": unreadable,
    }


def groups_of(cases: List[TestCase], status: Optional[str]):
    """The ranked failure groups of *cases*, narrowed by *status*."""
    failing = [
        case
        for case in cases
        if case.status in FAILING_STATUSES and (status is None or case.status == status)
    ]
    return group_failures(failing), failing


def build_overview(
    report: Report,
    source_text: str,
    status_clean: Optional[str] = None,
    team_clean: Optional[str] = None,
) -> Dict[str, Any]:
    """The short overview: every total, the groups largest first, what to do.

    At most 1,500 tokens even for thousands of tests: at most
    ``MAX_GROUPS_LISTED`` groups with ``MAX_EXAMPLES`` names each.
    """
    cases = tuple(report.cases)
    scoped = filter_by_team(cases, team_clean)
    filter_info: Dict[str, str] = {}
    if status_clean:
        filter_info["status"] = status_clean
    if team_clean:
        filter_info["team"] = team_clean

    groups, failing = groups_of(scoped, status_clean)
    listed = groups[:MAX_GROUPS_LISTED]
    group_entries = [
        {
            "number": index + 1,
            "cause": item.cause,
            "size": len(item.cases),
            "surroundings": list(item.surroundings),
            "examples": [case.name for case in item.cases[:MAX_EXAMPLES]],
        }
        for index, item in enumerate(listed)
    ]
    unreadable_examples = [
        Path(name).name for name in report.unreadable[:MAX_UNREADABLE_EXAMPLES]
    ]
    totals = totals_of(cases, report.total_files, len(report.unreadable), len(groups))
    if not failing:
        next_step = (
            "Nothing failing in this view; the totals above are the whole report. "
            "Ask for one test with test=<name> to see its full message and trace."
        )
    elif not groups:
        next_step = (
            "The report has failing tests but no group was formed under the filter; "
            "drop the status or team filter to see them, or ask test=<name>."
        )
    else:
        next_step = (
            "Ask for the cases of one group with group=<number>, or the full "
            "message and trace of one test with test=<name>."
        )
    result: Dict[str, Any] = {
        "status": "ok",
        "source": source_text,
        "kind": report.kind,
        "totals": totals,
        "unreadable_examples": unreadable_examples,
        "groups": group_entries,
        "more_groups": max(len(groups) - len(listed), 0),
        "next": next_step,
    }
    if filter_info:
        result["filter"] = filter_info
    return result
