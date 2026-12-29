"""Compare the failing tests of a build with earlier builds (CI-6).

A CI failure is only useful with its history: is it new, has it been
failing for a while, or does it keep coming back?  This module answers,
for each failing test of the newest build, one of three things:

* ``new``           — it was not failing in the build before this one
                      (it passed, or it was not there): the failure began
                      in the newest build;
* ``failing_since`` — it has failed in every build since build N and was
                      not failing before N: a regression that began at
                      build N;
* ``flapping``      — its result keeps changing between builds (it
                      failed, passed, and failed again): an unstable
                      test, not a clean regression.

New failures come first, and every failure names the build in which the
current streak of failures began.

The history comes from two places.  A finished Allure report records the
earlier results of each test in its ``history`` array;
``compare_with_allure_history`` reads that.  Else ``compare_builds``
compares a series of builds — a folder of build folders
(``load_history_builds``) or Jenkins builds — oldest to newest, at most
the last ten.

The identity of a test across builds is its Allure ``historyId`` when
there is one, else its full name, and the values that it ran with: "pays" with
EUR may fail while "pays" with USD passes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.core.ci.report_files import Report, TestCase, read_report

#: The statuses that count as failing.
FAILING = ("failed", "broken")
#: At most this many builds are compared, the newest ones.
MAX_BUILDS = 10

#: The order the failures are listed in: new failures first.
_KIND_ORDER = {"new": 0, "failing_since": 1, "flapping": 2}


@dataclass(frozen=True)
class BuildSnapshot:
    """One build: a label (a build number or name) and its test cases."""

    label: str
    cases: Tuple[TestCase, ...]


def identity_of(case: TestCase) -> str:
    """The key that recognises one test across builds."""
    values = ", ".join(f"{name}={value}" for name, value in case.parameters)
    return (case.history_id or case.full_name or case.name) + (f" [{values}]" if values else "")


def _status_map(cases: Sequence[TestCase]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for case in cases:
        # One name may stand for several results, as in two browsers. A failure is never hidden by them.
        if out.get(identity_of(case)) not in FAILING:
            out[identity_of(case)] = case.status
    return out


def _classify(statuses: Sequence[Optional[str]]) -> Tuple[str, int]:
    """Classify one failing test from its status timeline.

    ``statuses`` runs oldest to newest and its last entry is the current
    (failing) build; ``None`` is a build the test was not in.  Returns
    ``(kind, run_start)`` where ``run_start`` is the index of the build
    where the current streak of failures began.
    """
    n = len(statuses)
    run_start = n - 1
    while run_start > 0 and statuses[run_start - 1] in FAILING:
        run_start -= 1
    prior = statuses[: n - 1]
    prior_failed = any(status in FAILING for status in prior)
    if run_start == n - 1:
        # The current build is the only failing build of the streak.
        if prior_failed:
            return "flapping", run_start  # failed before, passed, failed again
        return "new", run_start  # the first failure now
    # Failing for two or more builds in a row.
    before_run = statuses[:run_start]
    if any(status in FAILING for status in before_run):
        return "flapping", run_start  # fail ... pass ... fail: back and forth
    return "failing_since", run_start  # a clean regression from run_start


def _entry(
    case: Optional[TestCase],
    ident: str,
    kind: str,
    since_build: Optional[str],
    seen: int,
) -> Dict[str, Any]:
    return {
        "name": case.name if case else ident,
        "full_name": case.full_name if case else ident,
        **({"with": dict(case.parameters)} if case and case.parameters else {}),
        "kind": kind,
        "since_build": since_build,
        "builds_seen": seen,
    }


def _counts(failures: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "new": sum(1 for item in failures if item["kind"] == "new"),
        "failing_since": sum(1 for item in failures if item["kind"] == "failing_since"),
        "flapping": sum(1 for item in failures if item["kind"] == "flapping"),
    }


def _next_text(counts: Dict[str, int], builds: int) -> str:
    if not any(counts.values()):
        return (
            "Nothing failing in the newest build, so there is no history to "
            "compare. The totals above are the whole report."
        )
    return (
        f"Compared {builds} build(s). {counts['new']} new failure(s) come first: "
        "they began in the newest build and are the first to repair. A test "
        "failing since an earlier build is a regression from that build; a "
        "flapping test is unstable, not a clean regression. Ask for one test "
        "with test=<name> for its full message and trace."
    )


def compare_builds(builds: Sequence[BuildSnapshot]) -> Dict[str, Any]:
    """Compare the failing tests of the newest build with earlier builds.

    *builds* runs oldest to newest; the last is the current build.  At
    most the newest ``MAX_BUILDS`` are compared.  The answer lists every
    failing test of the current build, new failures first, each naming
    the build in which its current streak of failures began.
    """
    ordered = list(builds)[-MAX_BUILDS:]
    labels = [build.label for build in ordered]
    if not ordered:
        return {
            "status": "ok",
            "history_from": "builds",
            "current": None,
            "builds": [],
            "builds_compared": 0,
            "failures": [],
            "counts": {"new": 0, "failing_since": 0, "flapping": 0},
            "next": (
                "No builds to compare: point source at the newest report and "
                "history at a folder of earlier builds, one subfolder each."
            ),
        }
    per_build = [_status_map(build.cases) for build in ordered]
    current_map = per_build[-1]
    names: Dict[str, TestCase] = {}
    for build in ordered:
        for case in build.cases:
            names.setdefault(identity_of(case), case)
    failing_ids = [ident for ident, status in current_map.items() if status in FAILING]

    failures: List[Dict[str, Any]] = []
    for ident in failing_ids:
        timeline = [status_map.get(ident) for status_map in per_build]
        kind, run_start = _classify(timeline)
        seen = sum(1 for status in timeline if status is not None)
        failures.append(_entry(names.get(ident), ident, kind, labels[run_start], seen))
    failures.sort(key=lambda item: (_KIND_ORDER.get(str(item["kind"]), 9), str(item["name"])))
    counts = _counts(failures)
    return {
        "status": "ok",
        "history_from": "builds",
        "current": labels[-1],
        "builds": labels,
        "builds_compared": len(ordered),
        "failures": failures,
        "counts": counts,
        "next": _next_text(counts, len(ordered)),
    }


def _runs_ago(count: int) -> str:
    if count <= 0:
        return "this build"
    if count == 1:
        return "the build before this one"
    return f"{count} builds ago"


def compare_with_allure_history(report: Report) -> Optional[Dict[str, Any]]:
    """Classify the failing tests from the history the report itself keeps.

    A finished Allure report records the earlier results of a test in its
    ``history`` array.  Returns ``None`` when no failing test carries such
    a history, so the caller can fall back to a series of builds.  A test
    whose history is empty is new: the report records no earlier result.

    The report keeps no build labels, so ``since_build`` is a relative
    answer ("this build", "the build before this one", "N builds ago").
    """
    failing = [case for case in report.cases if case.status in FAILING]
    if not failing:
        return None
    if not any(case.history_statuses for case in failing):
        return None
    failures: List[Dict[str, Any]] = []
    longest = 0
    for case in failing:
        # The Allure history is the earlier runs, oldest first; the current
        # result is the last entry of the timeline.
        timeline = list(case.history_statuses) + [case.status]
        longest = max(longest, len(timeline))
        kind, run_start = _classify(timeline)
        runs = (len(timeline) - 1) - run_start
        failures.append(_entry(case, identity_of(case), kind, _runs_ago(runs), len(timeline)))
    failures.sort(key=lambda item: (_KIND_ORDER.get(str(item["kind"]), 9), str(item["name"])))
    counts = _counts(failures)
    return {
        "status": "ok",
        "history_from": "allure-history",
        "current": "this build",
        "builds": [],
        "builds_compared": longest,
        "failures": failures,
        "counts": counts,
        "next": (
            f"The history comes from the report itself (Allure): {counts['new']} "
            "new failure(s) come first, then regressions, then tests that keep "
            "changing. For a longer history, point history at a folder of "
            "earlier builds. Ask for one test with test=<name> for its evidence."
        ),
    }


def _natural_key(name: str) -> Tuple[Any, ...]:
    """Sort build folders by number when they are named by number (2 < 10)."""
    parts = re.split(r"(\d+)", name)
    return tuple(int(part) if part.isdigit() else part.lower() for part in parts if part != "")


def load_history_builds(folder: Path) -> List[BuildSnapshot]:
    """The earlier builds in *folder*: one subfolder per build, oldest first.

    Each immediate subfolder that holds a readable CI report is one
    build; the subfolder's name is its label.  Subfolders are read in
    name order, so name them so that the order is oldest to newest
    (build numbers sort naturally).  A subfolder with no readable report
    is skipped.
    """
    root = Path(folder)
    if not root.is_dir():
        return []
    try:
        children = sorted(
            (child for child in root.iterdir() if child.is_dir()),
            key=lambda child: _natural_key(child.name),
        )
    except OSError:
        return []
    snapshots: List[BuildSnapshot] = []
    for child in children:
        try:
            report = read_report(child)
        except Exception:
            continue
        if report.cases:
            snapshots.append(BuildSnapshot(child.name, tuple(report.cases)))
    return snapshots


__all__ = [
    "BuildSnapshot",
    "MAX_BUILDS",
    "compare_builds",
    "compare_with_allure_history",
    "identity_of",
    "load_history_builds",
]
