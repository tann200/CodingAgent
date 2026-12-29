"""tests/unit/test_ci_tool.py — CI-3 (day ticket D2): the `test_report` tool.

The tool reads a CI test report (Allure 2/3, JUnit XML) from a folder, one
file or a zip and answers with evidence: an overview with every total, the
failure groups largest first, the cases of one group, the full message and
trace of one test.  It is offered only when it can be useful — a report in
the project or CI words in the task — and otherwise costs nothing: the
number of tools a model always sees does not grow.

The command for people, `codingagent ci report PATH` (with `--json`),
prints the same overview.  The skill `ci_failure_triage` is extended, not
replaced.  The `ci` pack recognises a project that holds a report.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.context.token_truncation import estimate_text_tokens
from src.tools.ci_tools import ci_report_useful, reset_ci_gate_state, test_report

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"
JUNIT = FIXTURES / "junit.xml"


@pytest.fixture
def clean_gate():
    """The gate caches its project scan; every test starts from a clean one."""
    reset_ci_gate_state()
    yield
    reset_ci_gate_state()


def _orch(working_dir=None, task=None):
    """A minimal orchestrator: the gate reads working_dir and the task text."""
    state = SimpleNamespace(task=task or "")
    return SimpleNamespace(
        working_dir=str(working_dir) if working_dir is not None else None,
        session_mgr=SimpleNamespace(get_session_state=lambda: state),
    )


# ---------------------------------------------------------------- the gate


def test_gate_opens_when_a_report_is_in_the_project(clean_gate, tmp_path) -> None:
    (tmp_path / "allure-results").mkdir()
    (tmp_path / "allure-results" / "a-result.json").write_text("{}", encoding="utf-8")
    assert ci_report_useful(_orch(tmp_path)) is True


def test_gate_opens_for_junit_and_test_results(clean_gate, tmp_path) -> None:
    (tmp_path / "junit.xml").write_text("<testsuite/>", encoding="utf-8")
    assert ci_report_useful(_orch(tmp_path)) is True
    reset_ci_gate_state()
    (tmp_path / "junit.xml").unlink()
    (tmp_path / "test-results").mkdir()
    assert ci_report_useful(_orch(tmp_path)) is True


def test_gate_stays_closed_without_a_report(clean_gate, tmp_path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
    assert ci_report_useful(_orch(tmp_path)) is False


def test_gate_opens_for_ci_words_in_the_task(clean_gate, tmp_path) -> None:
    for task in (
        "the Jenkins build is red",
        "Allure says two tests failed",
        "look at the junit results",
        "the CI report has failures",
    ):
        assert ci_report_useful(_orch(tmp_path, task=task)) is True, task


def test_gate_opens_for_a_jenkins_address_in_the_task(clean_gate, tmp_path) -> None:
    # An address of a Jenkins server even when the word is not in the task.
    task = "see http://ci.internal.example.com/job/shop/job/main/12/ for the failure"
    assert ci_report_useful(_orch(tmp_path, task=task)) is True


def test_gate_fails_closed_without_anything(clean_gate) -> None:
    assert ci_report_useful(_orch(None)) is False
    assert ci_report_useful(None) is False
    assert ci_report_useful(SimpleNamespace()) is False


def test_the_conditional_tool_switch_follows_the_gate(clean_gate, tmp_path) -> None:
    from src.core.orchestration.graph.runtime_policy import _is_conditionally_active_tool

    (tmp_path / "allure-results").mkdir()
    assert _is_conditionally_active_tool("test_report", _orch(tmp_path)) is True
    reset_ci_gate_state()
    (tmp_path / "allure-results").rmdir()
    assert _is_conditionally_active_tool("test_report", _orch(tmp_path)) is False
    # A tool without a gate of its own stays active, as before.
    assert _is_conditionally_active_tool("read_file", _orch(tmp_path)) is True


# ------------------------------------------------------------- the overview


def test_the_overview_says_every_total(clean_gate) -> None:
    result = test_report(str(JUNIT))
    assert result["status"] == "ok", result
    totals = result["totals"]
    # The truth of the fixture, in its JUnit form: 7 tests, 2 failed,
    # 2 broken (JUnit calls a thrown exception an error), 2 passed,
    # 1 skipped.
    assert totals["tests"] == 7
    assert totals["failed"] == 2
    assert totals["broken"] == 2
    assert totals["passed"] == 2
    assert totals["skipped"] == 1
    assert totals["groups"] == 3
    assert totals["unreadable_files"] == 0
    assert result["kind"] == "junit"
    assert result["next"], "the answer must say what to do now"


def test_the_overview_groups_largest_first(clean_gate) -> None:
    result = test_report(str(JUNIT))
    groups = result["groups"]
    assert [g["size"] for g in groups] == sorted((g["size"] for g in groups), reverse=True)
    largest = groups[0]
    assert largest["size"] == 2
    assert "ECONNREFUSED" in largest["cause"]
    assert "refused or reset connection" in largest["surroundings"]
    assert largest["number"] == 1
    assert len(largest["examples"]) <= 2


def test_a_3000_test_overview_stays_under_1500_tokens(clean_gate, tmp_path) -> None:
    # The done-when of the day plan: 3,000 tests, 200 failed in 12 groups.
    causes = [f"charge refused by brand {word} at the gateway" for word in
              ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
               "golf", "hotel", "india", "juliett", "kilo", "lima")]
    per_cause = [17] * 8 + [16] * 4  # 136 + 64 = 200
    cases = []
    index = 0
    for cause, count in zip(causes, per_cause):
        for _ in range(count):
            index += 1
            cases.append(
                f'<testcase name="Checkout › test {index}" classname="shop.spec.ts" time="0.1">'
                f'<failure message="Error: {cause}" type="Error">stack</failure></testcase>'
            )
    for i in range(2800):
        cases.append(f'<testcase name="Checkout › ok {i}" classname="shop.spec.ts" time="0.01"/>')
    xml = "<testsuites><testsuite name=\"shop.spec.ts\">" + "".join(cases) + "</testsuite></testsuites>"
    path = tmp_path / "big.xml"
    path.write_text(xml, encoding="utf-8")

    result = test_report(str(path))
    assert result["status"] == "ok", result
    assert result["totals"]["tests"] == 3000
    assert result["totals"]["failed"] == 200
    assert result["totals"]["groups"] == 12
    text = json.dumps(result, ensure_ascii=False)
    tokens = estimate_text_tokens(text)
    assert tokens <= 1500, f"the overview is {tokens} tokens"
    # Every total is said, and the unreadable count too.
    assert "unreadable_files" in result["totals"]


# ------------------------------------------------------- group and test detail


def test_group_details_name_the_cases_and_the_place_in_the_code(clean_gate) -> None:
    overview = test_report(str(JUNIT))
    number = overview["groups"][0]["number"]
    detail = test_report(str(JUNIT), group=number)
    assert detail["status"] == "ok", detail
    assert detail["group"] == number
    assert detail["cause"] == overview["groups"][0]["cause"]
    assert len(detail["cases"]) == 2
    for case in detail["cases"]:
        assert case["name"]
        assert case["suite"]  # the place in the code: the test file
        assert case["status"] in ("failed", "broken")
        assert "message" in case
    assert detail["next"]


def test_one_test_details_carry_the_full_evidence(clean_gate) -> None:
    result = test_report(str(JUNIT), test="address is saved")
    assert result["status"] == "ok", result
    assert len(result["cases"]) == 1
    case = result["cases"][0]
    assert case["suite"] == "a.spec.ts"
    assert "ECONNREFUSED" in case["message"]
    assert case["trace"]  # the report carries the trace
    assert case["cause"]  # the group it belongs to
    assert result["next"]


def test_a_missing_source_says_what_to_do(clean_gate) -> None:
    result = test_report("no-such-place-anywhere")
    assert result["status"] == "error"
    assert "no-such-place-anywhere" in result["error"]
    # What to do now: what source accepts.
    assert "zip" in result["error"] or "folder" in result["error"]


def test_an_unknown_group_number_says_how_many_there_are(clean_gate) -> None:
    result = test_report(str(JUNIT), group=99)
    assert result["status"] == "error"
    assert "3" in result["error"]
    result0 = test_report(str(JUNIT), group=0)
    assert result0["status"] == "error"


def test_an_unknown_test_name_lists_what_is_there(clean_gate) -> None:
    result = test_report(str(JUNIT), test="no such test")
    assert result["status"] == "error"
    assert "address is saved" in result["error"]


def test_a_status_filter_narrows_the_groups(clean_gate) -> None:
    only_broken = test_report(str(JUNIT), status="broken")
    assert only_broken["status"] == "ok", only_broken
    assert only_broken.get("filter", {}).get("status") == "broken"
    # The two ECONNREFUSED errors are one group; the two assertion
    # failures are excluded by the filter.
    assert only_broken["totals"]["groups"] == 1
    number = only_broken["groups"][0]["number"]
    detail = test_report(str(JUNIT), group=number, status="broken")
    assert detail["status"] == "ok", detail
    for case in detail["cases"]:
        assert case["status"] == "broken"
    bad = test_report(str(JUNIT), status="purple")
    assert bad["status"] == "error"
    assert "failed" in bad["error"]


def test_a_team_filter_narrows_by_suite(clean_gate) -> None:
    account = test_report(str(JUNIT), team="Account")
    assert account["status"] == "ok", account
    names = [name for group in account["groups"] for name in group.get("examples", [])]
    assert any("address is saved" in name for name in names)
    none = test_report(str(JUNIT), team="no-such-team")
    assert none["status"] == "ok"
    assert none["totals"]["groups"] == 0


# ------------------------------------------------------------------ the CLI


def test_the_command_for_people_prints_the_same_overview(clean_gate, capsys) -> None:
    from src.cli.ci_cmd import run_ci

    args = SimpleNamespace(ci_action="report", path=str(JUNIT), json=False)
    assert run_ci(args) == 0
    out = capsys.readouterr().out
    assert "7" in out  # every total is said
    assert "ECONNREFUSED" in out
    assert "--json" in out or "test_report" in out  # what to do now


def test_the_command_for_people_gives_the_data_as_json(clean_gate, capsys) -> None:
    from src.cli.ci_cmd import run_ci

    args = SimpleNamespace(ci_action="report", path=str(JUNIT), json=True)
    assert run_ci(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["totals"]["tests"] == 7
    assert data["groups"][0]["size"] == 2


def test_the_command_for_people_reports_a_missing_path(clean_gate, capsys) -> None:
    from src.cli.ci_cmd import run_ci

    args = SimpleNamespace(ci_action="report", path="no-such-file.xml", json=False)
    assert run_ci(args) != 0
    assert "no-such-file.xml" in capsys.readouterr().err


def test_the_parser_knows_the_ci_command() -> None:
    from src.cli.arg_parser import parse_args

    args = parse_args(["ci", "report", "some/report.xml", "--json"])
    assert args.subcommand == "ci"
    assert args.ci_action == "report"
    assert args.path == "some/report.xml"
    assert args.json is True


def test_the_whole_command_path_works(clean_gate, capsys) -> None:
    from src.main import main

    rc = main(["ci", "report", str(JUNIT), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["totals"]["tests"] == 7


# ------------------------------------------------- skill, pack, dead code


def test_the_skill_knows_test_report_and_jenkins() -> None:
    path = Path(__file__).resolve().parents[2] / "src" / "config" / "agent-brain" / "skills" / "ci_failure_triage.md"
    text = path.read_text(encoding="utf-8").lower()
    assert "test_report" in text
    assert "jenkins" in text
    assert "allure" in text
    # The GitHub Actions knowledge is extended, not replaced.
    assert "github actions" in text or "gh run" in text


def test_the_ci_pack_recognises_a_project_with_a_report(tmp_path) -> None:
    from src.core.packs.detect import packs_for

    (tmp_path / "junit.xml").write_text("<testsuite/>", encoding="utf-8")
    names = [pack.name for pack, _folder in packs_for(tmp_path, [])]
    assert "ci" in names


def test_the_ci_modules_are_no_longer_dead_code() -> None:
    # The dead-code ratchet demands it: once `src.tools.ci_tools` imports
    # them, the baselined entries must be removed (test_dead_code enforces).
    from tests.unit.test_dead_code import _KNOWN_DEAD

    for module in ("src.core.ci", "src.core.ci.failure_groups", "src.core.ci.report_files"):
        assert module not in _KNOWN_DEAD, f"{module} is reachable now; remove the baseline entry"


# ------------------------------------------------ day rule 2: break inputs


def test_break_a_zip_of_results_is_read(clean_gate, tmp_path) -> None:
    # A real user downloads the report zip from their CI server: the raw
    # Allure results of the fixture, zipped as they arrive.
    import zipfile

    zip_path = tmp_path / "report.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for source in sorted((FIXTURES / "allure3-results").glob("*-result.json")):
            zf.write(source, f"allure-results/{source.name}")
    result = test_report(str(zip_path))
    assert result["status"] == "ok", result
    assert result["totals"]["tests"] == 7  # the truth of the fixture


def test_break_a_relative_source_is_read_from_the_project(clean_gate, tmp_path, monkeypatch) -> None:
    import src.tools.tools_config as tools_config

    first = sorted((FIXTURES / "allure3-results").glob("*-result.json"))[0]
    report = json.loads(first.read_text(encoding="utf-8"))
    (tmp_path / "allure-results").mkdir()
    (tmp_path / "allure-results" / "a-result.json").write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(tools_config, "_DEFAULT_WORKDIR", tmp_path)
    result = test_report("allure-results")
    assert result["status"] == "ok", result
    assert result["totals"]["tests"] == 1  # read from the project, not the process folder


def test_break_an_all_green_report_says_so(clean_gate, tmp_path) -> None:
    xml = (
        '<testsuites><testsuite name="s">'
        '<testcase name="ok one" classname="c" time="0.1"/>'
        '<testcase name="ok two" classname="c" time="0.1"/>'
        "</testsuite></testsuites>"
    )
    path = tmp_path / "green.xml"
    path.write_text(xml, encoding="utf-8")
    result = test_report(str(path))
    assert result["status"] == "ok", result
    assert result["totals"]["passed"] == 2
    assert result["totals"]["groups"] == 0
    assert result["next"]


def test_break_unreadable_files_are_counted(clean_gate, tmp_path) -> None:
    xml = (
        '<testsuites><testsuite name="s">'
        '<testcase name="ok one" classname="c" time="0.1"/>'
        "</testsuite></testsuites>"
    )
    (tmp_path / "good.xml").write_text(xml, encoding="utf-8")
    (tmp_path / "broken.xml").write_text("<testsuite name=", encoding="utf-8")
    result = test_report(str(tmp_path))
    assert result["status"] == "ok", result
    assert result["totals"]["unreadable_files"] >= 1
    assert any(name.endswith("broken.xml") for name in result.get("unreadable_examples", []))


def test_break_a_huge_trace_is_capped_and_says_so(clean_gate, tmp_path) -> None:
    line = "line\n"
    xml = (
        '<testsuites><testsuite name="s">'
        '<testcase name="big" classname="c" time="0.1">'
        f'<failure message="boom">{line * 2000}</failure>'
        "</testcase></testsuite></testsuites>"
    )
    path = tmp_path / "big-trace.xml"
    path.write_text(xml, encoding="utf-8")
    result = test_report(str(path), test="big")
    assert result["status"] == "ok", result
    case = result["cases"][0]
    assert len(case["trace"]) <= 4200
    assert "cut" in case["trace"].lower() or "cut" in result["next"].lower()


def test_break_the_gate_words_are_case_insensitive(clean_gate, tmp_path) -> None:
    assert ci_report_useful(_orch(tmp_path, task="The JENKINS file is broken")) is True
    assert ci_report_useful(_orch(tmp_path, task="check ALLURE results")) is True
    reset_ci_gate_state()
    assert ci_report_useful(_orch(tmp_path, task="refactor the parser")) is False


# ------------------------------------------------- the rerun command (D5)


def test_a_failed_test_carries_the_command_that_runs_it_here(clean_gate, tmp_path) -> None:
    # A real user's project: a Node project with a Playwright report inside
    # it.  The answer of one test names the command that runs it here.
    project = tmp_path / "shop"
    reports = project / "allure-results"
    reports.mkdir(parents=True)
    (project / "package.json").write_text('{"name": "shop"}', encoding="utf-8")
    (project / "package-lock.json").write_text("{}", encoding="utf-8")
    (reports / "junit.xml").write_text(
        '<testsuites><testsuite name="a.spec.ts" tests="1">'
        '<testcase name="Checkout › total is right" classname="a.spec.ts" time="0.1">'
        '<failure message="boom">the trace</failure>'
        "</testcase></testsuite></testsuites>",
        encoding="utf-8",
    )
    result = test_report(str(reports / "junit.xml"), test="total is right")
    assert result["status"] == "ok", result
    case = result["cases"][0]
    rerun = case["rerun"]
    assert rerun["framework"] == "playwright"
    # npm reaches the local Playwright; the file and the title are the
    # last arguments, the title lost the file prefix of the report, and
    # D9b item 2 escaped it for --grep (a JavaScript expression).
    assert rerun["command"][:3] == ["npx", "playwright", "test"]
    assert rerun["command"][-3:] == ["a.spec.ts", "--grep", "Checkout › total is right$"]
    assert rerun["cwd"] == str(project)
    assert "rerun" in result["next"]  # the answer says what the field is for


def test_a_java_report_carries_the_maven_command(clean_gate, tmp_path) -> None:
    project = tmp_path / "service"
    reports = project / "surefire-reports"
    reports.mkdir(parents=True)
    (project / "pom.xml").write_text("<project/>", encoding="utf-8")
    (reports / "TEST-cart.xml").write_text(
        '<testsuite name="com.shop.CartTest" tests="1">'
        '<testcase name="checkout" classname="com.shop.CartTest" time="0.1">'
        '<failure message="boom">the trace</failure>'
        "</testcase></testsuite>",
        encoding="utf-8",
    )
    result = test_report(str(reports / "TEST-cart.xml"), test="checkout")
    assert result["status"] == "ok", result
    case = result["cases"][0]
    rerun = case["rerun"]
    assert rerun["framework"] == "java"
    assert rerun["command"][-1] == "-Dtest=com.shop.CartTest#checkout"
    assert rerun["cwd"] == str(project)


def test_a_test_that_is_neither_framework_says_so(clean_gate, tmp_path) -> None:
    # A report of something else: the answer names the case and says that
    # no command fits, instead of inventing one.
    xml = (
        '<testsuites><testsuite name="s">'
        '<testcase name="some case" classname="c" time="0.1">'
        '<failure message="boom">the trace</failure>'
        "</testcase></testsuite></testsuites>"
    )
    path = tmp_path / "other.xml"
    path.write_text(xml, encoding="utf-8")
    result = test_report(str(path), test="some case")
    assert result["status"] == "ok", result
    rerun = result["cases"][0]["rerun"]
    assert rerun["framework"] is None
    assert rerun["command"] == []
    assert rerun["message"]
