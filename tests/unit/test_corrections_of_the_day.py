"""What the review of D1 to D15 found: a file that says it is whole, a failure hidden by its name, a test that checks less."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.ci.history import BuildSnapshot, compare_builds
from src.core.ci.report_files import read_report
from src.core.orchestration.graph import quality_steps
from src.core.orchestration.graph.test_weakening import find_weakening
from src.core.orchestration.orchestrator import Orchestrator
from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR


@pytest.mark.parametrize(("tier", "window", "whole"), [("standard", 100_000, True), ("compact", 32_000, True), ("nano", 8_000, False), ("nano", 16_000, False)])
def test_the_model_gets_the_lines_that_the_answer_names(tmp_path, tier, window, whole):
    """The pipeline cut the middle out of a file that read_file had called whole."""
    (tmp_path / "a.py").write_text("".join(f"def f_{i:03d}(): pass".ljust(54) + "\n" for i in range(477)))
    orch = Orchestrator(working_dir=str(tmp_path))
    orch._runtime_policy = {"policy_tier": tier, "context_window": window}
    orch.token_monitor = SimpleNamespace(get_budget=lambda session_id=None: SimpleNamespace(max_tokens=window, used_tokens=0))
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        result = orch.execute_tool({"name": "read_file", "arguments": {"path": "a.py"}})["result"]
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
    last = 477 if whole else result["end_line"]
    assert bool(result.get("truncated_by_read_guard")) is not whole
    assert [i for i in range(477) if f"def f_{i:03d}" in result["content"]] == list(range(last))


def _build(folder: Path, eur: str, usd: str) -> BuildSnapshot:
    import json

    cases = folder / "data" / "test-cases"
    cases.mkdir(parents=True)
    for currency, status in (("EUR", eur), ("USD", usd)):
        (cases / f"{currency}.json").write_text(json.dumps(
            {"name": "pays", "fullName": "shop.pays", "status": status, "parameters": [{"name": "currency", "value": currency}]}))
    return BuildSnapshot(folder.name, read_report(folder).cases)


def test_a_failure_is_not_hidden_by_the_same_test_with_other_values(tmp_path):
    answer = compare_builds([_build(tmp_path / "1", "passed", "passed"), _build(tmp_path / "2", "failed", "passed")])
    assert [(f["with"], f["kind"], f["since_build"]) for f in answer["failures"]] == [({"currency": "EUR"}, "new", "2")]


TS, JAVA, PY, CS, GO = "typescript", "java", "python", "csharp", "go"


@pytest.mark.parametrize(("language", "before", "after", "kind"), [
    (TS, "await expect(l).toHaveText('42');", "await expect(l).toBeVisible();", "weakened expectation"),
    (TS, "expect(a).toBe(1);\nexpect(b).toBe(2);", "expect(a).toBe(1);", "weakened expectation"),
    (TS, "expect(a).toBe(1);", "// expect(a).toBe(1);", "weakened expectation"),
    (TS, "expect(a).toBe(1);", "expect.soft(a).toBe(1);", "weakened expectation"),
    (TS, "await expect(l).toBeVisible({ timeout: 5000 });", "await expect(l).toBeVisible({ timeout: 60000 });", "fixed wait"),
    (TS, "test('a', f);\ntest('b', f);", "test.only('a', f);\ntest('b', f);", "added skip"),
    (JAVA, '$("#t").shouldHave(text("42"));', '$("#t").shouldBe(visible);', "weakened expectation"),
    (JAVA, "assertThat(x).isEqualTo(42);", "assertThat(x).isNotNull();", "weakened expectation"),
    (JAVA, "open();", "open();\nsleep(5000);", "fixed wait"),
    (JAVA, "open();", "assumeTrue(false);\nopen();", "added skip"),
    (PY, "def test_a():\n    assert total() == 42", "def test_a():\n    assert total()", "weakened expectation"),
    (PY, "def test_a():\n    run()", "def test_a():\n    try:\n        run()\n    except Exception: pass", "swallowed error"),
    (CS, "Assert.Equal(42, x);", "Assert.NotNull(x);", "weakened expectation"),
    (GO, 'if x != 1 {\n\tt.Errorf("x")\n}', "", "weakened expectation"),
])
def test_a_test_that_checks_less_is_found(language, before, after, kind):
    assert [trick.kind for trick in find_weakening(before, after, language)] == [kind]


@pytest.mark.parametrize(("language", "before", "after"), [
    (JAVA, "assertEquals(42, x);", "assertThat(x).isEqualTo(42);"),
    (TS, "expect(a).toBe(1);", "expect(b).toBe(1);\nexpect(b).toBeDefined();"),
    (PY, "def test_a():\n    assert x == 1", "def test_a():\n    assert x == 1\n\n@pytest.mark.skipif(NODE is None, reason='no Node')\ndef test_b():\n    assert y == 2"),
])
def test_an_ordinary_change_is_left_alone(language, before, after):
    assert find_weakening(before, after, language) == []


def test_every_run_is_asked_once_without_a_review(tmp_path):
    (tmp_path / "tests").mkdir()
    test = tmp_path / "tests" / "test_a.py"
    test.write_text("def test_a():\n    assert total()\n")
    before = [SimpleNamespace(path="tests/test_a.py", content="def test_a():\n    assert total() == 42\n", exists=True)]
    orch = SimpleNamespace(working_dir=str(tmp_path), _step_snapshot_id="s",
                           rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (before, {})))
    request = quality_steps.missing_steps(orch, [], 1, 100, "make the tests pass")
    assert request and "check less now" in request and "assert total() == 42 became assert total()" in request
    assert "bug report" in request
    assert "check less now" not in (quality_steps.missing_steps(orch, [], 2, 100, "make the tests pass") or "")
