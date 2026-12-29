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


# --------------------------------------------------------------------------
# D1 (CI-1 second round): the review found these wrong. Each test below is
# one row of the ticket; the night tests above must keep passing.
# --------------------------------------------------------------------------


def _result(
    name: str = "pays",
    status: str = "passed",
    parameters: list | None = None,
    history_id: str = "hist-1",
    full_name: str = "shop.PayTest \u203a pays",
    message: str | None = None,
    start: int = 1_798_510_400_000,
    stop: int = 1_798_510_400_005,
) -> dict:
    """One raw Allure 3 result file, shaped like the fixtures."""
    return {
        "uuid": "00000000-0000-0000-0000-000000000002",
        "name": name,
        "fullName": full_name,
        "historyId": history_id,
        "status": status,
        "statusDetails": {"message": message} if message else {},
        "parameters": parameters or [],
        "labels": [{"name": "suite", "value": "shop.spec.ts"}],
        "attachments": [],
        "steps": [],
        "start": start,
        "stop": stop,
    }


def test_parameters_belong_to_the_identity(tmp_path: Path) -> None:
    # Row 1: shop.PayTest.pays with currency=EUR failed and currency=USD
    # passed, both not a retry: two cases, one failed -- in the raw form.
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "a-result.json").write_text(
        json.dumps(_result(status="failed", parameters=[{"name": "currency", "value": "EUR"}], message="wrong amount")),
        encoding="utf-8",
    )
    (raw / "b-result.json").write_text(
        json.dumps(_result(status="passed", parameters=[{"name": "currency", "value": "USD"}])),
        encoding="utf-8",
    )
    report = read_report(raw)
    assert len(report.cases) == 2, [c.status for c in report.cases]
    assert sorted(case.status for case in report.cases) == ["failed", "passed"]
    assert all(case.tries == 1 and not case.unstable for case in report.cases)

    # The finished Allure 3 report form: testCaseHash plus parameters.
    a3 = tmp_path / "a3" / "data" / "test-results"
    a3.mkdir(parents=True)
    base = {
        "name": "pays",
        "fullName": "shop.PayTest \u203a pays",
        "status": "failed",
        "testCaseHash": "hash-1",
        "error": {"message": "wrong amount", "trace": "t"},
        "start": 1,
        "stop": 2,
        "isRetry": False,
        "labels": [{"name": "suite", "value": "shop.spec.ts"}],
    }
    (a3 / "x.json").write_text(
        json.dumps({**base, "parameters": [{"name": "currency", "value": "EUR", "hidden": False, "excluded": False, "masked": False}]}),
        encoding="utf-8",
    )
    (a3 / "y.json").write_text(
        json.dumps({**base, "status": "passed", "error": {}, "parameters": [{"name": "currency", "value": "USD", "hidden": False, "excluded": False, "masked": False}]}),
        encoding="utf-8",
    )
    report = read_report(tmp_path / "a3")
    assert report.kind == "allure3"
    assert len(report.cases) == 2, [c.status for c in report.cases]
    assert sorted(case.status for case in report.cases) == ["failed", "passed"]

    # The finished Allure 2 report form: fullName plus parameters.
    a2 = tmp_path / "a2" / "data" / "test-cases"
    a2.mkdir(parents=True)
    old = {
        "name": "pays",
        "fullName": "shop.PayTest \u203a pays",
        "status": "failed",
        "statusMessage": "wrong amount",
        "statusTrace": "t",
        "time": {"start": 1, "stop": 2},
        "hidden": False,
        "labels": [{"name": "suite", "value": "shop.spec.ts"}],
    }
    (a2 / "x.json").write_text(
        json.dumps({**old, "parameters": [{"name": "currency", "value": "EUR"}]}),
        encoding="utf-8",
    )
    (a2 / "y.json").write_text(
        json.dumps({**old, "status": "passed", "statusMessage": "", "parameters": [{"name": "currency", "value": "USD"}]}),
        encoding="utf-8",
    )
    report = read_report(tmp_path / "a2")
    assert report.kind == "allure2"
    assert len(report.cases) == 2, [c.status for c in report.cases]
    assert sorted(case.status for case in report.cases) == ["failed", "passed"]


def test_the_retry_and_excluded_parameters_do_not_split_a_case(tmp_path: Path) -> None:
    # Row 1, other half: the Retry parameter (Playwright) and excluded
    # parameters do not belong to the identity, so the tries still merge.
    first = _result(status="failed", parameters=[{"name": "currency", "value": "EUR"}], message="wrong amount", start=1, stop=2)
    second = _result(
        status="passed",
        parameters=[
            {"name": "currency", "value": "EUR"},
            {"name": "Retry", "value": "1", "hidden": False, "excluded": True, "masked": False},
        ],
        start=3,
        stop=4,
    )
    (tmp_path / "a-result.json").write_text(json.dumps(first), encoding="utf-8")
    (tmp_path / "b-result.json").write_text(json.dumps(second), encoding="utf-8")
    report = read_report(tmp_path)
    assert len(report.cases) == 1
    case = report.cases[0]
    assert case.status == "passed" and case.unstable is True and case.tries == 2


def test_junit_two_suites_are_two_cases(tmp_path: Path) -> None:
    # Row 2: the same class and name in two suites (hostname chromium and
    # firefox), one failed: two cases. Today one, passed and unstable.
    xml = (
        '<?xml version="1.0"?>\n'
        "<testsuites>\n"
        '  <testsuite name="shop" hostname="chromium" tests="1">\n'
        '    <testcase name="pays" classname="Shop.PayTest" time="0.1">\n'
        '      <failure message="wrong amount">boom</failure>\n'
        "    </testcase>\n"
        "  </testsuite>\n"
        '  <testsuite name="shop" hostname="firefox" tests="1">\n'
        '    <testcase name="pays" classname="Shop.PayTest" time="0.1">\n'
        "    </testcase>\n"
        "  </testsuite>\n"
        "</testsuites>\n"
    )
    (tmp_path / "j.xml").write_text(xml, encoding="utf-8")
    report = read_report(tmp_path / "j.xml")
    assert report.kind == "junit"
    assert len(report.cases) == 2, [c.status for c in report.cases]
    assert sorted(case.status for case in report.cases) == ["failed", "passed"]
    assert all(case.tries == 1 and not case.unstable for case in report.cases)


def test_junit_only_the_four_markers_are_tries(tmp_path: Path) -> None:
    # Row 2, definitional half: rerunFailure, flakyFailure, rerunError and
    # flakyError are the only try markers of the JUnit form.
    xml = (
        "<testsuite name=\"s\">\n"
        '  <testcase name="a" classname="c">\n'
        '    <failure message="first">t</failure>\n'
        '    <flakyFailure message="second">t2</flakyFailure>\n'
        "  </testcase>\n"
        '  <testcase name="b" classname="c">\n'
        '    <rerunFailure message="once">t</rerunFailure>\n'
        "  </testcase>\n"
        '  <testcase name="d" classname="c">\n'
        '    <error message="e">t</error>\n'
        '    <rerunError message="e2">t2</rerunError>\n'
        "  </testcase>\n"
        "</testsuite>\n"
    )
    (tmp_path / "j.xml").write_text(xml, encoding="utf-8")
    report = read_report(tmp_path / "j.xml")
    by_name = {case.name: case for case in report.cases}
    assert by_name["a"].status == "failed" and by_name["a"].tries == 2
    # A record whose only child is a rerun marker shows the test as passed
    # after a failed try: unstable, two tries.
    assert by_name["b"].status == "passed" and by_name["b"].tries == 2 and by_name["b"].unstable
    assert by_name["d"].status == "broken" and by_name["d"].tries == 2


def test_deeply_nested_json_is_unreadable_not_fatal(tmp_path: Path) -> None:
    # Row 3: a zip with JSON nested 200,000 levels deep ended the program
    # with a RecursionError; the file belongs in unreadable.
    deep = "[" * 200_000 + "]" * 200_000
    zip_path = tmp_path / "deep.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("out/deep-result.json", deep)
        zf.writestr("out/good-result.json", json.dumps(_good_result()))
    report = read_report(zip_path)
    assert [case.name for case in report.cases] == ["the good one"]
    assert any(name.endswith("deep-result.json") for name in report.unreadable)
    # The same file in a folder is unreadable too.
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "deep-result.json").write_text(deep, encoding="utf-8")
    report = read_report(folder)
    assert report.cases == ()
    assert len(report.unreadable) == 1


def test_no_colour_codes_in_any_text_of_a_case(tmp_path: Path) -> None:
    # Row 9: no colour codes in any text of a case.
    colored = _good_result(name="colored one")
    colored["name"] = "\x1b[31mcolored one\x1b[39m"
    colored["fullName"] = "\x1b[31mshop.PayTest \u203a pays\x1b[39m"
    colored["statusDetails"] = {
        "message": "\x1b[31mTimeoutError\x1b[39m: slow",
        "trace": "\x1b[33m  at nowhere\x1b[39m",
    }
    colored["labels"] = [{"name": "suite", "value": "\x1b[36mshop.spec.ts\x1b[39m"}]
    colored["attachments"] = [{"name": "\x1b[31mshot.png\x1b[39m", "source": "s1", "type": "image/png"}]
    (tmp_path / "c-result.json").write_text(json.dumps(colored), encoding="utf-8")
    report = read_report(tmp_path)
    case = report.cases[0]
    texts = [case.name, case.full_name, case.suite, case.message or "", case.trace or "", case.history_id or ""]
    texts += [value for values in case.labels.values() for value in values]
    texts += [item.name for item in case.attachments]
    texts += [item.path for item in case.attachments]
    assert "\x1b" not in "\n".join(texts)
    assert case.message == "TimeoutError: slow"
    assert case.name == "colored one"


def test_a_finished_allure_file_alone_is_read_as_what_it_is(tmp_path: Path) -> None:
    # Also: a finished Allure 2 or 3 file that is given alone is read as
    # what it is, not forced into the raw form.
    a3 = {
        "name": "pays",
        "fullName": "shop.PayTest \u203a pays",
        "status": "failed",
        "testCaseHash": "hash-1",
        "error": {"message": "boom", "trace": "t"},
        "start": 1,
        "stop": 2,
        "isRetry": False,
    }
    (tmp_path / "alone3.json").write_text(json.dumps(a3), encoding="utf-8")
    report = read_report(tmp_path / "alone3.json")
    assert report.kind == "allure3", report.kind
    assert report.cases[0].message == "boom"

    a2 = {
        "name": "pays",
        "fullName": "shop.PayTest \u203a pays",
        "status": "failed",
        "statusMessage": "bang",
        "statusTrace": "t",
        "time": {"start": 1, "stop": 2},
        "hidden": False,
    }
    (tmp_path / "alone2.json").write_text(json.dumps(a2), encoding="utf-8")
    report = read_report(tmp_path / "alone2.json")
    assert report.kind == "allure2", report.kind
    assert report.cases[0].message == "bang"


def test_files_in_a_folder_have_the_same_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Also: files in a folder have the same 20 MB limit as in a zip.
    import src.core.ci.report_files as rf

    monkeypatch.setattr(rf, "MAX_FILE_BYTES", 1024)
    (tmp_path / "small-result.json").write_text(json.dumps(_good_result()), encoding="utf-8")
    (tmp_path / "big-result.json").write_text(
        json.dumps({**_good_result("big"), "pad": "x" * 2000}), encoding="utf-8"
    )
    report = read_report(tmp_path)
    assert [case.name for case in report.cases] == ["the good one"]
    assert any(name.endswith("big-result.json") for name in report.unreadable)


# --------------------------------------------------------------------------
# Day rule 2: inputs of my own that a real user would have and the ticket
# does not name. Each one is a test; findings go into the report.
# --------------------------------------------------------------------------


def test_break_parameter_order_does_not_split_a_case(tmp_path: Path) -> None:
    # The identity of parameters is sorted: currency then region and
    # region then currency are the same case. A value of None is the
    # empty string, not a crash.
    first = _result(status="passed", parameters=[{"name": "currency", "value": "EUR"}, {"name": "region", "value": "EE"}], start=1, stop=2)
    second = _result(status="passed", parameters=[{"name": "region", "value": "EE"}, {"name": "currency", "value": "EUR"}], start=3, stop=4)
    third = _result(name="null one", status="failed", parameters=[{"name": "flag", "value": None}], message="boom", start=5, stop=6)
    (tmp_path / "a-result.json").write_text(json.dumps(first), encoding="utf-8")
    (tmp_path / "b-result.json").write_text(json.dumps(second), encoding="utf-8")
    (tmp_path / "c-result.json").write_text(json.dumps(third), encoding="utf-8")
    report = read_report(tmp_path)
    names = sorted(case.name for case in report.cases)
    assert names == ["null one", "pays"], names
    pays = next(case for case in report.cases if case.name == "pays")
    assert pays.tries == 2


def test_break_the_folder_size_limit_is_the_zip_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A file of exactly the limit is read; one byte more is unreadable.
    import src.core.ci.report_files as rf

    limit = 1024
    monkeypatch.setattr(rf, "MAX_FILE_BYTES", limit)
    exact = json.dumps(_good_result("exact"), ensure_ascii=False)
    assert len(exact.encode("utf-8")) <= limit
    pad = limit - len(exact.encode("utf-8"))
    (tmp_path / "exact-result.json").write_text(
        exact[:-1] + "," + f'"pad": "{"x" * (pad - 10)}"' + "}", encoding="utf-8"
    )
    (tmp_path / "over-result.json").write_text(
        json.dumps({**_good_result("over"), "pad": "x" * (pad + 10)}), encoding="utf-8"
    )
    report = read_report(tmp_path)
    assert [case.name for case in report.cases] == ["exact"], [case.name for case in report.cases]
    assert any(name.endswith("over-result.json") for name in report.unreadable)


def test_break_deeply_nested_xml_does_not_stop_the_read(tmp_path: Path) -> None:
    # Measured: expat parses nested XML iteratively, so a deeply nested
    # XML is read, not refused -- unlike deeply nested JSON (row 3).
    # Either way the rest of the zip is still read.
    deep = "<a>" * 200_000 + "</a>" * 200_000
    zip_path = tmp_path / "deepxml.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("out/deep.xml", f'<?xml version="1.0"?>\n<testsuite name="s"><testcase name="t" classname="c">{deep}</testcase></testsuite>')
        zf.writestr("out/good.xml", (FIXTURES / "junit.xml").read_text(encoding="utf-8"))
    report = read_report(zip_path)
    assert report.kind == "junit"
    assert len(report.cases) == 8  # the seven of junit.xml plus the deep one
    assert any(case.name == "t" for case in report.cases)
    assert report.unreadable == ()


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
