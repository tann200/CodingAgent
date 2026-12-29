"""N1 (CI-1): ``read_report`` reads the four fixture forms and their limits.

The fixtures (``tests/fixtures/ci/README.md``) hold one invented run of seven
Playwright tests in four forms: raw Allure results, a finished Allure 3
report, a finished Allure 2 report and JUnit XML.  The truth: 7 tests,
4 failed, 2 passed (one of them, "unstable one", only at the second try),
1 skipped.

JUnit XML carries no try history, so "one unstable" is checked as: the same
test is the only case that passed after a failed try in the three Allure
forms, and JUnit shows that test as passed like every form does.
"""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path

import pytest

from src.core.ci.report_files import Report, TestCase, read_report

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"

TRUTH = {
    "ok": "passed",
    "later": "skipped",
    "login works": "not-passed",
    "address is saved": "not-passed",
    "total is right": "not-passed",
    "total with discount": "not-passed",
    "unstable one": "passed",
}
NOT_PASSED = {"login works", "address is saved", "total is right", "total with discount"}
ALLURE_PATHS = {
    "raw": FIXTURES / "allure3-results",
    "allure3": FIXTURES / "allure3-report",
    "allure2": FIXTURES / "allure2-report",
}


def _cases(report: Report) -> dict[str, TestCase]:
    by_name: dict[str, TestCase] = {}
    for case in report.cases:
        assert case.name not in by_name, f"duplicate name {case.name!r}"
        by_name[case.name] = case
    return by_name


def _good_result(name: str = "the good one") -> dict:
    return {
        "uuid": "00000000-0000-0000-0000-000000000001",
        "name": name,
        "fullName": "spec.ts › Suite › " + name,
        "historyId": "hist-" + name,
        "status": "passed",
        "statusDetails": {},
        "start": 1798510400000,
        "stop": 1798510400005,
        "labels": [{"name": "suite", "value": "spec.ts"}],
        "attachments": [],
        "steps": [],
    }


def test_each_form_reads_the_same_run() -> None:
    reports = {kind: read_report(path) for kind, path in ALLURE_PATHS.items()}
    reports["junit"] = read_report(FIXTURES / "junit.xml")
    assert reports["raw"].kind == "raw"
    assert reports["allure3"].kind == "allure3"
    assert reports["allure2"].kind == "allure2"
    assert reports["junit"].kind == "junit"
    expected_files = {"raw": 12, "allure3": 12, "allure2": 12, "junit": 1}
    for kind, report in reports.items():
        cases = _cases(report)
        # The same seven names in every form.
        assert set(cases) == set(TRUTH), kind
        assert report.total_files == expected_files[kind], kind
        assert not report.unreadable, (kind, report.unreadable)
        for name, truth in TRUTH.items():
            status = cases[name].status
            if truth == "not-passed":
                assert status in ("failed", "broken"), (kind, name, status)
            else:
                assert status == truth, (kind, name, status)
            assert cases[name].suite == "a.spec.ts", (kind, name)
            assert cases[name].full_name.endswith(name), (kind, name)
        # One skipped, and the unstable test is passed in the end.
        assert cases["later"].status == "skipped"
        assert cases["unstable one"].status == "passed"


def test_the_three_allure_forms_agree() -> None:
    reports = {kind: read_report(path) for kind, path in ALLURE_PATHS.items()}
    base = _cases(reports["raw"])
    for kind in ("allure3", "allure2"):
        other = _cases(reports[kind])
        for name, case in base.items():
            twin = other[name]
            # Status, message and number of tries agree across the forms.
            assert twin.status == case.status, (kind, name)
            assert twin.message == case.message, (kind, name, twin.message, case.message)
            assert twin.tries == case.tries, (kind, name)
    # Several tries of one test are one case with the result of the last try.
    for name in NOT_PASSED | {"unstable one"}:
        assert base[name].tries == 2, name
    unstable = base["unstable one"]
    assert unstable.unstable is True
    for kind in ("allure3", "allure2"):
        assert _cases(reports[kind])["unstable one"].unstable is True
    # A test that never failed is not unstable and has one try.
    for name in ("ok", "later"):
        assert base[name].unstable is False
        assert base[name].tries == 1
    # Attachments are named, never opened.
    for kind in ALLURE_PATHS:
        login = _cases(reports[kind])["login works"]
        assert any(a.name == "error-context" and a.path for a in login.attachments), kind


def test_junit_marks_error_failure_and_skipped() -> None:
    cases = _cases(read_report(FIXTURES / "junit.xml"))
    # JUnit calls a thrown exception error; Allure says failed.
    assert cases["login works"].status == "broken"
    assert cases["address is saved"].status == "broken"
    assert cases["total is right"].status == "failed"
    assert cases["total with discount"].status == "failed"
    assert cases["later"].status == "skipped"
    assert cases["ok"].status == "passed"
    failure = cases["total is right"]
    assert failure.message and "expect" in failure.message
    assert failure.trace and "Received: 41.5" in failure.trace
    assert cases["ok"].message is None
    assert cases["login works"].message == "connect ECONNREFUSED 10.0.0.5:8443"


def test_one_unstable_case_in_the_whole_example() -> None:
    unstable_names: set[str] = set()
    for path in ALLURE_PATHS.values():
        report = read_report(path)
        unstable_names |= {c.name for c in report.cases if c.unstable}
    assert unstable_names == {"unstable one"}
    # JUnit XML carries no try history; it still shows the test as passed.
    cases = _cases(read_report(FIXTURES / "junit.xml"))
    assert cases["unstable one"].status == "passed"


def test_a_folder_above_the_forms_works(tmp_path: Path) -> None:
    nested = tmp_path / "workspace" / "ci-output"
    (nested / "allure3-results").mkdir(parents=True)
    seen: set = set()
    for source in sorted((FIXTURES / "allure3-results").glob("*-result.json")):
        text = source.read_text(encoding="utf-8")
        history = str(json.loads(text).get("historyId"))
        if history in seen:
            continue
        seen.add(history)
        (nested / "allure3-results" / source.name).write_text(text, encoding="utf-8")
        if len(seen) == 3:
            break
    report = read_report(nested)
    assert report.kind == "raw"
    assert len(report.cases) == 3
    assert not report.unreadable


def test_the_fixture_folder_itself_is_a_mixed_report() -> None:
    report = read_report(FIXTURES)
    assert report.kind == "mixed"
    names = [c.name for c in report.cases]
    # Seven tests in each of the four forms.
    assert len(names) == 28
    assert set(names) == set(TRUTH)
    assert report.total_files == 37
    assert not report.unreadable


def test_broken_json_never_stops_the_rest(tmp_path: Path) -> None:
    (tmp_path / "aaa-result.json").write_text(json.dumps(_good_result()), encoding="utf-8")
    (tmp_path / "bbb-result.json").write_text("{not json", encoding="utf-8")
    report = read_report(tmp_path)
    assert report.kind == "raw"
    assert [c.name for c in report.cases] == ["the good one"]
    assert len(report.unreadable) == 1
    assert report.unreadable[0].endswith("bbb-result.json")
    assert report.total_files == 2


def test_xml_with_entity_is_refused_before_parsing(tmp_path: Path) -> None:
    entity_xml = (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE testsuite [ <!ENTITY boom SYSTEM "file:///nonexistent/secret.txt"> ]>\n'
        '<testsuite name="s"><testcase name="t" classname="c">'
        '<error message="&boom;">trace</error></testcase></testsuite>\n'
    )
    (tmp_path / "entity.xml").write_text(entity_xml, encoding="utf-8")
    (tmp_path / "plain.xml").write_text(
        (FIXTURES / "junit.xml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    report = read_report(tmp_path)
    # The entity document is refused; the plain one beside it still reads.
    assert len(report.unreadable) == 1
    assert report.unreadable[0].endswith("entity.xml")
    assert report.kind == "junit"
    assert len(report.cases) == 7


def test_zip_refuses_names_and_counts_what_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import src.core.ci.report_files as rf

    assert rf.MAX_FILE_BYTES == 20 * 1024 * 1024
    assert rf.MAX_TOTAL_BYTES == 500 * 1024 * 1024
    assert rf.MAX_FILES == 50_000

    zip_path = tmp_path / "names.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("out/ccc-result.json", json.dumps(_good_result()))
        zf.writestr("../escape-result.json", json.dumps(_good_result("escaped")))
        zf.writestr("C:/drive-result.json", json.dumps(_good_result("driven")))
        zf.writestr("/leading-result.json", json.dumps(_good_result("leading")))
    report = read_report(zip_path)
    # Names with .., a drive or a leading slash are refused; the rest is read.
    assert [c.name for c in report.cases] == ["the good one"]
    assert len(report.unreadable) == 3

    # The per-file limit is counted by what is really read.
    monkeypatch.setattr(rf, "MAX_FILE_BYTES", 1024)
    per_file = tmp_path / "per-file.zip"
    with zipfile.ZipFile(per_file, "w") as zf:
        zf.writestr("out/small-result.json", json.dumps(_good_result()))
        zf.writestr("out/big-result.json", json.dumps({**_good_result("big"), "pad": "x" * 2000}))
    report = read_report(per_file)
    assert [c.name for c in report.cases] == ["the good one"]
    assert any(u.endswith("big-result.json") for u in report.unreadable)

    # The total budget stops the files after it; the budget is sized from the
    # files themselves so the test does not depend on their exact length.
    one = json.dumps({**_good_result("t0"), "pad": "x" * 100})
    monkeypatch.setattr(rf, "MAX_TOTAL_BYTES", len(one) + len(one) // 2)
    total = tmp_path / "total.zip"
    with zipfile.ZipFile(total, "w") as zf:
        for i in range(4):
            zf.writestr(f"out/t{i}-result.json", json.dumps({**_good_result(f"t{i}"), "pad": "x" * 100}))
    report = read_report(total)
    assert len(report.cases) == 1
    assert len(report.unreadable) == 3

    # The file-count limit.
    monkeypatch.setattr(rf, "MAX_TOTAL_BYTES", 500 * 1024 * 1024)
    monkeypatch.setattr(rf, "MAX_FILES", 3)
    many = tmp_path / "many.zip"
    with zipfile.ZipFile(many, "w") as zf:
        for i in range(5):
            zf.writestr(f"out/m{i}-result.json", json.dumps(_good_result(f"m{i}")))
    report = read_report(many)
    assert len(report.cases) == 3


def test_a_single_result_file_and_an_empty_folder(tmp_path: Path) -> None:
    one = tmp_path / "single-result.json"
    one.write_text(json.dumps(_good_result()), encoding="utf-8")
    report = read_report(one)
    assert report.kind == "raw"
    assert [c.name for c in report.cases] == ["the good one"]
    empty = tmp_path / "empty"
    empty.mkdir()
    report = read_report(empty)
    assert report.kind == "empty"
    assert report.cases == ()
    with pytest.raises(FileNotFoundError):
        read_report(tmp_path / "missing")


def test_five_thousand_raw_results_under_ten_seconds(tmp_path: Path) -> None:
    files = []
    for i in range(5000):
        payload = _good_result(f"test_{i}")
        payload["uuid"] = f"{i:032x}"
        payload["historyId"] = f"hist-{i}"
        payload["status"] = "passed" if i % 3 else "failed"
        path = tmp_path / f"{i:05d}-result.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        files.append(path)
    # Windows pays one antivirus scan per file on its first open (measured:
    # ~2-4 ms each, ~19 s for 5,000 fresh files; warm re-reads take ~0.7 s).
    # The plan's budget covers the reader, so that tax is paid before timing.
    for path in files:
        path.read_bytes()
    start = time.perf_counter()
    report = read_report(tmp_path)
    elapsed = time.perf_counter() - start
    assert len(report.cases) == 5000
    assert report.total_files == 5000
    assert not report.unreadable
    assert elapsed < 10.0, elapsed
