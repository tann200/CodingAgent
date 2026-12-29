"""tests/unit/test_ci_history.py — CI-6 (day ticket D13): earlier builds.

A CI failure is only useful with its history: is it new, has it been
failing for a while, or does it keep coming back?  ``src.core.ci.history``
compares the failing tests of the newest build with earlier builds — from
the history the Allure report keeps, else from a series of builds — and
answers, for each failing test, one of three things: new, failing since
build N, or flapping.  New failures come first, each naming the build in
which its current streak of failures began.

The tool reaches it through ``test_report(source, history=<folder>)`` and
through the report's own Allure history.  Nothing here needs a network,
a browser or a real CI server: the builds are JUnit and Allure files in
a temporary folder.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.ci.history import (
    BuildSnapshot,
    MAX_BUILDS,
    compare_builds,
    compare_with_allure_history,
    load_history_builds,
)
from src.core.ci.report_files import read_report
from src.tools.ci_tools import test_report


# --------------------------------------------------------------------------
# Building reports in a temporary folder.
# --------------------------------------------------------------------------


def _junit(folder: Path, name: str, cases) -> Path:
    """A JUnit report; *cases* are ``(test, classname, status)`` tuples."""
    folder.mkdir(parents=True, exist_ok=True)
    parts = []
    for test, classname, status in cases:
        if status == "passed":
            body = ""
        elif status == "skipped":
            body = "<skipped/>"
        else:
            body = '<failure message="boom">the trace</failure>'
        parts.append(f'<testcase name="{test}" classname="{classname}" time="0.1">{body}</testcase>')
    path = folder / "junit.xml"
    path.write_text(
        '<testsuites><testsuite name="s">' + "".join(parts) + "</testsuite></testsuites>",
        encoding="utf-8",
    )
    return path


def _allure3(folder: Path, name: str, status: str, history) -> Path:
    """A finished Allure 3 result; *history* is the Allure ``history`` array."""
    folder.mkdir(parents=True, exist_ok=True)
    data = {
        "name": name,
        "fullName": f"a.spec.ts › {name}",
        "status": status,
        "testCaseHash": "hash-" + name,
        "history": history,
        "start": 1,
        "stop": 2,
    }
    if status != "passed":
        data["error"] = {"message": "boom", "trace": "the trace"}
    path = folder / f"{name}-result.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _cases_report(cases):
    import tempfile

    folder = Path(tempfile.mkdtemp())
    _junit(folder, "r", cases)
    return read_report(folder)


# --------------------------------------------------------------------------
# compare_builds: the three answers, and the order they come in.
# --------------------------------------------------------------------------


def test_a_new_failure_comes_first() -> None:
    # B fails for the first time; A has been failing since build-2.
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "passed"), ("B", "s", "passed")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("A", "s", "failed"), ("B", "s", "passed")]).cases)),
        BuildSnapshot("build-3", tuple(_cases_report([("A", "s", "failed"), ("B", "s", "failed")]).cases)),
    ]
    answer = compare_builds(builds)
    kinds = {item["name"]: item["kind"] for item in answer["failures"]}
    assert kinds == {"A": "failing_since", "B": "new"}
    # New failures come first.
    assert [item["name"] for item in answer["failures"]] == ["B", "A"]
    assert answer["counts"] == {"new": 1, "failing_since": 1, "flapping": 0}


def test_a_test_failing_since_a_build_names_that_build() -> None:
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "passed")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("A", "s", "failed")]).cases)),
        BuildSnapshot("build-3", tuple(_cases_report([("A", "s", "failed")]).cases)),
    ]
    answer = compare_builds(builds)
    item = answer["failures"][0]
    assert item["kind"] == "failing_since"
    assert item["since_build"] == "build-2"
    assert item["builds_seen"] == 3


def test_a_flapping_test_is_named() -> None:
    # fail, pass, fail: back and forth, not a clean regression.
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "failed")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("A", "s", "passed")]).cases)),
        BuildSnapshot("build-3", tuple(_cases_report([("A", "s", "failed")]).cases)),
    ]
    answer = compare_builds(builds)
    item = answer["failures"][0]
    assert item["kind"] == "flapping"


def test_a_test_absent_from_history_is_new() -> None:
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "passed")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("B", "s", "passed")]).cases)),
        BuildSnapshot("build-3", tuple(_cases_report([("A", "s", "passed"), ("B", "s", "failed")]).cases)),
    ]
    answer = compare_builds(builds)
    item = answer["failures"][0]
    assert item["name"] == "B"
    assert item["kind"] == "new"


def test_a_single_build_makes_every_failure_new() -> None:
    answer = compare_builds([BuildSnapshot("only", tuple(_cases_report([("A", "s", "failed")]).cases))])
    assert answer["failures"][0]["kind"] == "new"
    assert answer["builds_compared"] == 1


def test_nothing_failing_says_so() -> None:
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "passed")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("A", "s", "passed")]).cases)),
    ]
    answer = compare_builds(builds)
    assert answer["failures"] == []
    assert answer["counts"] == {"new": 0, "failing_since": 0, "flapping": 0}
    assert "Nothing failing" in answer["next"]


def test_empty_builds_answer_says_what_to_do() -> None:
    answer = compare_builds([])
    assert answer["status"] == "ok"
    assert answer["failures"] == []
    assert answer["current"] is None
    assert "history" in answer["next"]


def test_more_than_ten_builds_compare_the_newest_ten() -> None:
    # A test failing in every one of twelve builds: only the newest ten
    # are compared, so the streak is reported from the oldest of those.
    builds = [
        BuildSnapshot(f"build-{i}", tuple(_cases_report([("A", "s", "failed")]).cases))
        for i in range(1, 13)
    ]
    answer = compare_builds(builds)
    assert answer["builds_compared"] == MAX_BUILDS
    assert answer["builds"] == [f"build-{i}" for i in range(3, 13)]
    item = answer["failures"][0]
    assert item["kind"] == "failing_since"
    assert item["since_build"] == "build-3"


def test_identity_uses_the_history_id_when_there_is_one() -> None:
    # Two cases share one full name but have different history ids, so they
    # are two tests; each is followed across builds by its history id.
    from src.core.ci.report_files import TestCase

    def case(name: str, history_id: str, status: str) -> TestCase:
        return TestCase(
            name=name,
            full_name="same full name",
            suite="s",
            status=status,
            message=None,
            trace=None,
            duration_ms=None,
            start_ms=None,
            labels={},
            history_id=history_id,
            tries=1,
            unstable=False,
            attachments=(),
        )

    builds = [
        BuildSnapshot("build-1", (case("x", "id-1", "failed"), case("y", "id-2", "passed"))),
        BuildSnapshot("build-2", (case("x", "id-1", "failed"), case("y", "id-2", "failed"))),
    ]
    answer = compare_builds(builds)
    # id-1 (x) failed in both builds: failing_since build-1.
    # id-2 (y) passed then failed: new.
    kinds = {item["name"]: item["kind"] for item in answer["failures"]}
    assert kinds == {"x": "failing_since", "y": "new"}


# --------------------------------------------------------------------------
# load_history_builds: a folder of build folders.
# --------------------------------------------------------------------------


def test_load_history_builds_reads_subfolders_in_order(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "s", "passed")])
    _junit(history / "build-2", "r", [("A", "s", "failed")])
    snapshots = load_history_builds(history)
    assert [snapshot.label for snapshot in snapshots] == ["build-1", "build-2"]
    assert [snapshot.cases[0].status for snapshot in snapshots] == ["passed", "failed"]


def test_load_history_builds_sorts_numbers_naturally(tmp_path: Path) -> None:
    history = tmp_path / "history"
    for name in ("build-10", "build-2", "build-1"):
        _junit(history / name, "r", [("A", "s", "passed")])
    snapshots = load_history_builds(history)
    assert [snapshot.label for snapshot in snapshots] == ["build-1", "build-2", "build-10"]


def test_load_history_builds_skips_a_folder_without_a_report(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "s", "passed")])
    (history / "build-2").mkdir()  # empty: not a build
    (history / "loose.txt").write_text("not a build", encoding="utf-8")
    snapshots = load_history_builds(history)
    assert [snapshot.label for snapshot in snapshots] == ["build-1"]


def test_load_history_builds_of_a_missing_folder_is_empty(tmp_path: Path) -> None:
    assert load_history_builds(tmp_path / "nope") == []


# --------------------------------------------------------------------------
# compare_with_allure_history: the history the report itself keeps.
# --------------------------------------------------------------------------


def test_allure_history_classifies_new_and_old(tmp_path: Path) -> None:
    report_dir = tmp_path / "allure-report"
    _allure3(report_dir / "data" / "test-results", "A", "failed", [{"status": "passed"}])
    _allure3(report_dir / "data" / "test-results", "B", "failed", [{"status": "failed"}])
    report = read_report(report_dir)
    answer = compare_with_allure_history(report)
    assert answer is not None
    assert answer["history_from"] == "allure-history"
    kinds = {item["name"]: item["kind"] for item in answer["failures"]}
    assert kinds == {"A": "new", "B": "failing_since"}
    # The report keeps no build labels: the answer is relative.
    since = {item["name"]: item["since_build"] for item in answer["failures"]}
    assert since["A"] == "this build"
    assert since["B"] == "the build before this one"


def test_allure_history_names_a_flapping_test(tmp_path: Path) -> None:
    report_dir = tmp_path / "allure-report"
    # Allure lists history newest first: passed, then failed, then the
    # current failure — back and forth.
    _allure3(report_dir / "data" / "test-results", "C", "failed", [{"status": "passed"}, {"status": "failed"}])
    report = read_report(report_dir)
    assert report.cases[0].history_statuses == ("failed", "passed")  # oldest first
    answer = compare_with_allure_history(report)
    assert answer["failures"][0]["kind"] == "flapping"


def test_allure_history_returns_none_without_history(tmp_path: Path) -> None:
    report_dir = tmp_path / "allure-report"
    _allure3(report_dir / "data" / "test-results", "A", "failed", [])
    report = read_report(report_dir)
    assert compare_with_allure_history(report) is None


# --------------------------------------------------------------------------
# The tool: test_report with a history folder, and with Allure history.
# --------------------------------------------------------------------------


def test_the_tool_compares_with_a_history_folder(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "s.spec.ts", "passed"), ("B", "s.spec.ts", "passed")])
    _junit(history / "build-2", "r", [("A", "s.spec.ts", "failed"), ("B", "s.spec.ts", "passed")])
    current = _junit(tmp_path / "now", "r", [("A", "s.spec.ts", "failed"), ("B", "s.spec.ts", "failed")])
    result = test_report(str(current), history=str(history))
    assert result["status"] == "ok"
    history_answer = result["history"]
    assert history_answer["history_from"] == "builds"
    kinds = {item["name"]: item["kind"] for item in history_answer["failures"]}
    assert kinds == {"A": "failing_since", "B": "new"}
    assert [item["name"] for item in history_answer["failures"]] == ["B", "A"]
    assert result["next"]  # the overview still says what to do


def test_the_tool_uses_allure_history_when_the_report_keeps_one(tmp_path: Path) -> None:
    report_dir = tmp_path / "allure-report"
    _allure3(report_dir / "data" / "test-results", "A", "failed", [{"status": "passed"}])
    result = test_report(str(report_dir))
    assert result["status"] == "ok"
    assert result["history"]["history_from"] == "allure-history"
    assert result["history"]["failures"][0]["kind"] == "new"


def test_a_missing_history_folder_says_what_to_do(tmp_path: Path) -> None:
    current = _junit(tmp_path / "now", "r", [("A", "s", "failed")])
    result = test_report(str(current), history=str(tmp_path / "nope"))
    assert result["status"] == "ok"
    assert result["history"]["status"] == "error"
    assert "history" in result["history"]["error"].lower()


def test_a_history_folder_with_no_readable_build_says_so(tmp_path: Path) -> None:
    history = tmp_path / "history"
    history.mkdir()  # no subfolders at all
    current = _junit(tmp_path / "now", "r", [("A", "s", "failed")])
    result = test_report(str(current), history=str(history))
    assert result["status"] == "ok"
    assert "No earlier build" in result["history"].get("note", "")
    assert result["history"]["failures"][0]["kind"] == "new"


def test_a_team_filter_narrows_the_history_too(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "shop.spec.ts", "passed"), ("B", "pay.spec.ts", "passed")])
    current = _junit(
        tmp_path / "now", "r", [("A", "shop.spec.ts", "failed"), ("B", "pay.spec.ts", "failed")]
    )
    result = test_report(str(current), history=str(history), team="shop")
    history_answer = result["history"]
    names = [item["name"] for item in history_answer["failures"]]
    assert names == ["A"]  # only the shop team is compared


# --------------------------------------------------------------------------
# Day rule 2: inputs a real user has that the ticket does not name.
# --------------------------------------------------------------------------


def test_break_a_skipped_test_that_now_fails_is_new(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "s", "skipped")])
    current = _junit(tmp_path / "now", "r", [("A", "s", "failed")])
    result = test_report(str(current), history=str(history))
    # Skipped is not failing: the failure is new.
    assert result["history"]["failures"][0]["kind"] == "new"


def test_break_a_broken_test_counts_as_failing(tmp_path: Path) -> None:
    builds = [
        BuildSnapshot("build-1", tuple(_cases_report([("A", "s", "broken")]).cases)),
        BuildSnapshot("build-2", tuple(_cases_report([("A", "s", "broken")]).cases)),
    ]
    answer = compare_builds(builds)
    assert answer["failures"][0]["kind"] == "failing_since"


def test_break_a_history_path_that_is_a_file_says_so(tmp_path: Path) -> None:
    current = _junit(tmp_path / "now", "r", [("A", "s", "failed")])
    a_file = tmp_path / "not-a-folder.xml"
    a_file.write_text("<testsuite/>", encoding="utf-8")
    result = test_report(str(current), history=str(a_file))
    assert result["history"]["status"] == "error"
    assert "not a folder" in result["history"]["error"]


def test_break_the_same_test_in_two_suites_stays_two(tmp_path: Path) -> None:
    # The same class and name in two suites are two tests (D1); history
    # follows each by its own full name.
    history = tmp_path / "history"
    _junit(
        history / "build-1",
        "r",
        [("pays", "shop.spec.ts", "passed"), ("pays", "pay.spec.ts", "passed")],
    )
    current = _junit(
        tmp_path / "now",
        "r",
        [("pays", "shop.spec.ts", "failed"), ("pays", "pay.spec.ts", "passed")],
    )
    result = test_report(str(current), history=str(history))
    # Only the shop one fails; the pay one still passes, so one failure.
    assert len(result["history"]["failures"]) == 1
    assert result["history"]["failures"][0]["full_name"].endswith("pays")


def test_break_an_unreadable_history_build_is_skipped(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("A", "s", "passed")])
    (history / "build-2").mkdir()
    (history / "build-2" / "junit.xml").write_text("<testsuite name=", encoding="utf-8")  # corrupt
    snapshots = load_history_builds(history)
    # The corrupt build still has a file but no readable case: it is skipped.
    assert [snapshot.label for snapshot in snapshots] == ["build-1"]


def test_break_unicode_test_names_survive_history(tmp_path: Path) -> None:
    history = tmp_path / "history"
    _junit(history / "build-1", "r", [("pays café àlies ñ", "s", "passed")])
    current = _junit(tmp_path / "now", "r", [("pays café àlies ñ", "s", "failed")])
    result = test_report(str(current), history=str(history))
    item = result["history"]["failures"][0]
    assert item["kind"] == "new"
    assert "café" in item["name"]
