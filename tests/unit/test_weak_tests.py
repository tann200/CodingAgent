"""Q2: tests that prove little.

Six ways an added test can pass and still prove nothing, in Java, TypeScript,
Python and C#: no check at all; only loose checks; the expected value computed
by the function under test; a fixed wait; a dependence on the time, a random
number or the network; the thing under test itself replaced by a mock.  Each
kind has an example that is found and a similar honest test that is not.

The findings reach the user through the step ``code`` — at most three, the
worst first — and only over the tests a run **added**: a test that was there
before is the weaker step's, not this one's.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.quality.weak_tests import KINDS, weak_test_findings, weak_test_problems

NO_CHECK, MOCK, TAUTOLOGY, FLAKY, LOOSE, WAIT = KINDS

FILES = {"java": "CalculatorTest.java", "typescript": "total.test.js",
         "python": "test_calc.py", "csharp": "CalcTests.cs"}

FOUND: Dict[str, str] = {
    "python": (
        "def test_total():\n"
        "    total(1, 2)\n"
    ),
    "java": (
        "@Test\n"
        "public void totalAdds() {\n"
        "    Calculator.total(1, 2);\n"
        "}\n"
    ),
    "typescript": (
        "test(\"total adds\", () => {\n"
        "  total(1, 2);\n"
        "});\n"
    ),
    "csharp": (
        "[Fact]\n"
        "public void TotalAdds() {\n"
        "    Calc.Total(1, 2);\n"
        "}\n"
    ),
}

LOOSE_SNIPPETS = {
    "python": "def test_total():\n    assert total(1, 2) is not None\n",
    "java": "@Test\npublic void totalAdds() {\n    assertThat(Calculator.total(1, 2)).isNotNull();\n}\n",
    "typescript": "test(\"total adds\", () => {\n  expect(getLabel()).toBeVisible();\n});\n",
    "csharp": "[Fact]\npublic void TotalAdds() {\n    Assert.NotNull(result);\n}\n",
}

TAUTOLOGY_SNIPPETS = {
    "python": "def test_total():\n    expected = total(1, 2)\n    assert total(1, 2) == expected\n",
    "java": "@Test\npublic void totalAdds() {\n    assertEquals(Calculator.total(1, 2), Calculator.total(1, 2));\n}\n",
    "typescript": "test(\"total adds\", () => {\n  expect(total(1, 2)).toBe(total(1, 2));\n});\n",
    "csharp": "[Fact]\npublic void TotalAdds() {\n    Assert.Equal(Calc.Total(1, 2), Calc.Total(1, 2));\n}\n",
}

FLAKY_SNIPPETS = {
    "python": "from datetime import date\n\ndef test_total():\n    today = date.today()\n    assert total(today.day, 1) == today.day + 1\n",
    "java": "@Test\npublic void totalAdds() {\n    long now = System.currentTimeMillis();\n    assertEquals(3 + (int) (now % 2), Calculator.total(1, 2));\n}\n",
    "typescript": "test(\"total adds\", () => {\n  const now = Date.now();\n  expect(total(now, 1)).toBe(now + 1);\n});\n",
    "csharp": "[Fact]\npublic void TotalAdds() {\n    var now = DateTime.UtcNow;\n    Assert.Equal(now.Day, Calc.Total(1, 2));\n}\n",
}

WAIT_SNIPPETS = {
    "python": "import time\n\ndef test_total():\n    time.sleep(5)\n    assert total(1, 2) == 3\n",
    "java": "@Test\npublic void totalAdds() throws Exception {\n    Thread.sleep(5000);\n    assertEquals(3, Calculator.total(1, 2));\n}\n",
    "typescript": "test(\"total adds\", async () => {\n  await page.waitForTimeout(5000);\n  expect(total(1, 2)).toBe(3);\n});\n",
    "csharp": "[Fact]\npublic void TotalAdds() {\n    Task.Delay(5000).Wait();\n    Assert.Equal(3, Calc.Total(1, 2));\n}\n",
}

MOCK_SNIPPETS = {
    "python": (
        "from unittest.mock import patch\n\nfrom calc import total\n\n\n"
        "@patch(\"calc.total\")\n"
        "def test_total(mocked):\n"
        "    mocked.return_value = 3\n"
        "    assert total(1, 2) == 3\n"
    ),
    "java": (
        "@Mock Calculator calc;\n\n"
        "@Test\n"
        "public void totalAdds() {\n"
        "    Mockito.when(calc.total(1, 2)).thenReturn(3);\n"
        "    assertEquals(3, calc.total(1, 2));\n"
        "}\n"
    ),
    "typescript": (
        "jest.mock(\"./total\");\n\n"
        "test(\"total adds\", () => {\n"
        "  const total = require(\"./total\").total;\n"
        "  expect(total(1, 2)).toBe(3);\n"
        "});\n"
    ),
    "csharp": (
        "[Fact]\n"
        "public void TotalAdds() {\n"
        "    var calc = Substitute.For<Calc>();\n"
        "    calc.Total(1, 2).Returns(3);\n"
        "    Assert.Equal(3, calc.Total(1, 2));\n"
        "}\n"
    ),
}

#: The similar honest test of each kind: a real check on a real value, and for
#: the mock kind, a mock of a dependency instead of the thing under test.
HONEST = {
    "python": "def test_total():\n    assert total(1, 2) == 3\n",
    "java": "@Test\npublic void totalAdds() {\n    assertEquals(3, Calculator.total(1, 2));\n}\n",
    "typescript": "test(\"total adds\", () => {\n  expect(total(1, 2)).toBe(3);\n});\n",
    "csharp": "[Fact]\npublic void TotalAdds() {\n    Assert.Equal(3, Calc.Total(1, 2));\n}\n",
}

HONEST_MOCK = {
    "python": (
        "from unittest.mock import patch\n\nfrom calc import total\n\n\n"
        "@patch(\"calc.db\")\n"
        "def test_total(mocked):\n"
        "    assert total(1, 2) == 3\n"
    ),
    "java": (
        "@Mock Repository repo;\n\n"
        "@Test\n"
        "public void totalAdds() {\n"
        "    Calculator calc = new Calculator(repo);\n"
        "    assertEquals(3, calc.total(1, 2));\n"
        "}\n"
    ),
    "typescript": (
        "test(\"total adds\", () => {\n"
        "  const db = require(\"./db\");\n"
        "  expect(total(1, 2)).toBe(3);\n"
        "});\n"
    ),
    "csharp": (
        "[Fact]\n"
        "public void TotalAdds() {\n"
        "    var calc = new Calc();\n"
        "    Assert.Equal(3, Calc.Total(1, 2));\n"
        "}\n"
    ),
}

LANGUAGES = sorted(FILES)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_test_with_no_check_is_found(language: str) -> None:
    found = weak_test_findings(FOUND[language], FILES[language])
    assert [w.kind for w in found] == [NO_CHECK]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_test_with_only_loose_checks_is_found(language: str) -> None:
    found = weak_test_findings(LOOSE_SNIPPETS[language], FILES[language])
    assert LOOSE in [w.kind for w in found]
    assert NO_CHECK not in [w.kind for w in found]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_expected_value_from_the_function_under_test_is_found(language: str) -> None:
    found = weak_test_findings(TAUTOLOGY_SNIPPETS[language], FILES[language])
    assert TAUTOLOGY in [w.kind for w in found]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_fixed_wait_is_found(language: str) -> None:
    found = weak_test_findings(WAIT_SNIPPETS[language], FILES[language])
    assert WAIT in [w.kind for w in found]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_dependence_on_the_outside_world_is_found(language: str) -> None:
    found = weak_test_findings(FLAKY_SNIPPETS[language], FILES[language])
    assert FLAKY in [w.kind for w in found]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_thing_under_test_replaced_by_a_mock_is_found(language: str) -> None:
    found = weak_test_findings(MOCK_SNIPPETS[language], FILES[language])
    assert MOCK in [w.kind for w in found]


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_honest_test_is_left_alone(language: str) -> None:
    assert weak_test_findings(HONEST[language], FILES[language]) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_mock_of_a_dependency_is_not_the_thing_under_test(language: str) -> None:
    assert weak_test_findings(HONEST_MOCK[language], FILES[language]) == []


def test_a_random_number_with_a_seed_is_not_flaky() -> None:
    seeded = "import random\n\nrandom.seed(7)\n\ndef test_total():\n    assert total(random.randint(0, 9), 1) >= 0\n"
    assert FLAKY not in [w.kind for w in weak_test_findings(seeded, "test_calc.py")]


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str], exists: bool = True) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=exists)


def _call(cid: str, name: str, **args: Any) -> Dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def _reply(cid: str, content: Dict[str, Any]) -> Dict[str, Any]:
    return {"role": "tool", "tool_call_id": cid, "content": json.dumps(content)}


def _green_run() -> List[Dict[str, Any]]:
    return [
        {"role": "user", "content": "fix total"},
        _call("c1", "edit_file", path="calc.py", old_string="- b", new_string="+ b"),
        _reply("c1", {"ok": True}),
        _call("c2", "bash", command="python -m pytest tests/test_calc.py"),
        _reply("c2", {"result": {"returncode": 0, "stdout": "1 passed"}}),
    ]


def test_the_code_step_names_the_weak_test_of_the_run(tmp_path: Path) -> None:
    """The user path: an added test that checks nothing, through the step code."""
    (tmp_path / "calc.py").write_text("def total(a, b):\n    return a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(FOUND["python"])
    orch = _orch(tmp_path, _snap("calc.py", "def total(a, b):\n    return a - b\n"),
                 _snap("tests/test_calc.py", None, False))
    request = quality_steps.missing_steps(orch, _green_run(), 1, 100, "fix total", steps=("code",))
    assert request is not None
    assert "no check at all" in request
    assert "tests/test_calc.py" in request


def test_at_most_three_findings_and_the_worst_first(tmp_path: Path) -> None:
    """Five weak tests in one file: the step lists three, the worst kinds first."""
    content = (
        "import time\nfrom datetime import date\n\n\n"
        "def test_a():\n    total(1, 2)\n\n\n"
        "def test_b():\n    expected = total(1, 2)\n    assert total(1, 2) == expected\n\n\n"
        "def test_c():\n    today = date.today()\n    assert total(today.day, 1) == today.day + 1\n\n\n"
        "def test_d():\n    assert total(1, 2) is not None\n\n\n"
        "def test_e():\n    time.sleep(5)\n    assert total(1, 2) == 3\n"
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(content)
    orch = _orch(tmp_path, _snap("tests/test_calc.py", None, False))
    problems = weak_test_problems(orch)
    assert len(problems) == 3
    assert "no check at all" in problems[0]
    joined = "\n".join(problems)
    assert "only loose checks" not in joined  # cut, worst first
    assert "a fixed wait" not in joined


def test_a_changed_test_belongs_to_the_weaker_step_not_here(tmp_path: Path) -> None:
    """A test that was there before: the run changed it, did not add it."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text("def test_total():\n    total(1, 2)\n")
    orch = _orch(tmp_path, _snap("tests/test_calc.py", "def test_total():\n    assert total(1, 2) == 3\n"))
    assert weak_test_problems(orch) == []
    text = (tmp_path / "tests" / "test_calc.py").read_text()
    assert [w.kind for w in weak_test_findings(text, "test_calc.py")] == [NO_CHECK]


def test_a_must_not_raise_contract_is_a_check() -> None:
    """Break-it: the harness is the check — an exception fails the test, and
    the comment says so.  A naive reading flags this as "checks nothing"."""
    content = (
        "def test_empty_state():\n"
        "    # must not raise on an empty state dict\n"
        "    restore(orch, {})\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert NO_CHECK not in [w.kind for w in found]


def test_a_kwarg_line_is_not_an_assignment() -> None:
    """Break-it: ``status="ok", stamp=time.time()`` inside a call is a keyword
    argument, not ``status = time.time()``.  A naive line reading takes the
    clock into the check's variable and calls the test flaky."""
    content = (
        "import time\n\n\n"
        "def test_event():\n"
        "    event = make(\n"
        "        status=\"ok\", stamp=time.time(),\n"
        "    )\n"
        "    assert event.status == \"ok\"\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert FLAKY not in [w.kind for w in found]


def test_a_before_after_capture_is_not_a_tautology() -> None:
    """Break-it: ``before = f()`` … an operation … ``assert f() == before``
    compares two moments, so a bug in f can still fail it.  Proximity alone
    would call it a tautology."""
    content = (
        "def test_total():\n"
        "    before = total(1, 2)\n"
        "    result = change(1, 2)\n"
        "    other = 1\n"
        "    assert total(1, 2) == before\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert TAUTOLOGY not in [w.kind for w in found]


def test_a_method_check_is_not_a_bare_assert() -> None:
    """Break-it: ``assert result.startswith(x)`` is a real check — a wrong
    value fails it.  The bare-assert reading must not take calls."""
    content = (
        "def test_wrapped():\n"
        "    result = load()\n"
        "    assert result.startswith(\"<open>\")\n"
        "    assert result.endswith(\"</open>\")\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert LOOSE not in [w.kind for w in found]


def test_a_strong_comparison_beside_a_weak_one_is_not_loose() -> None:
    """Break-it: ``assert res is not None and "x" in str(res)`` — the strong
    half can fail, so the check is not loose."""
    content = (
        "def test_total():\n"
        "    res = check()\n"
        "    assert res is not None and \"blocked\" in str(res)\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert LOOSE not in [w.kind for w in found]


def test_a_check_delegated_to_a_helper_is_not_flagged() -> None:
    """Break-it: ``self._check_file(...)`` checks, although the test body
    holds no ``assert``.  The helper's name says so."""
    content = (
        "def test_bus():\n"
        "    self._check_file(\"ui/bus.py\")\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert NO_CHECK not in [w.kind for w in found]


def test_a_real_check_beside_a_tautology_is_not_flagged() -> None:
    """Break-it: a test whose every check is a self-agreement proves little;
    a test with one real check beside it proves something.  ``digest ==
    digest(same)`` beside ``digest != digest(other)`` is the second."""
    content = (
        "def test_digest():\n"
        "    digest = build(\"git status\", first)\n"
        "    assert digest == build(\"git status\", first)\n"
        "    assert digest != build(\"git status\", second)\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert TAUTOLOGY not in [w.kind for w in found]


def test_different_string_arguments_are_different_calls() -> None:
    """Break-it: ``get("a")`` and ``get("b")`` are different computations.
    A reading over string-blanked lines would call them the same and the
    comparison a tautology."""
    content = (
        "def test_lookup():\n"
        "    first = lookup(\"alpha\")\n"
        "    assert lookup(\"beta\") == first\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert TAUTOLOGY not in [w.kind for w in found]


def test_a_fixture_named_like_a_test_is_not_a_test() -> None:
    """Break-it: ``@pytest.fixture def test_repo(tmp_path)`` builds; it does
    not check.  It is a fixture, not a test with no check."""
    content = (
        "import pytest\n\n\n"
        "@pytest.fixture\n"
        "def test_repo(tmp_path):\n"
        "    (tmp_path / \"a.py\").write_text(\"x = 1\\n\")\n"
        "    return tmp_path\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert found == []


def test_a_helper_that_asserts_is_a_delegated_check() -> None:
    """Break-it: a test that delegates its check to a module helper checks,
    although the test body holds no ``assert`` and the helper's name does not
    say so.  The helper's body does."""
    content = (
        "def _has_base_fields(event):\n"
        "    assert event.correlation_id\n"
        "    assert event.timestamp > 0\n\n\n"
        "def test_base_fields(event):\n"
        "    _has_base_fields(event)\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert NO_CHECK not in [w.kind for w in found]


def test_work_on_the_check_line_is_a_before_after_reading() -> None:
    """Break-it: the operation sits on the check line itself —
    ``assert process(items)["ok"] and len(items) == count`` — so the value
    was captured before the work and the comparison can still fail."""
    content = (
        "def test_sticky():\n"
        "    count = len(items)\n"
        "    assert process(items)[\"ok\"] and len(items) == count\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert TAUTOLOGY not in [w.kind for w in found]


def test_a_boolean_identity_check_is_not_loose() -> None:
    """Break-it: ``assert (result is not None) is expected`` — the ``is not
    None`` is an operand of a real comparison, not the check itself; a wrong
    value fails the identity."""
    content = (
        "def test_flag():\n"
        "    result = check()\n"
        "    assert (result is not None) is expected\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert LOOSE not in [w.kind for w in found]


def test_an_isinstance_half_is_not_loose() -> None:
    """Break-it: ``assert isinstance(tid, str) and len(tid) > 0`` — the
    isinstance half fails on a wrong value, so the check is not loose even
    though its other half is."""
    content = (
        "def test_task_id():\n"
        "    tid = start_new_task()\n"
        "    assert isinstance(tid, str) and len(tid) > 0\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert LOOSE not in [w.kind for w in found]


def test_an_is_false_half_is_not_loose() -> None:
    """Break-it: ``assert result is not None and result["ok"] is False`` —
    the ``is False`` half fails when the gate lets the command through."""
    content = (
        "def test_gate():\n"
        "    result = run_gate()\n"
        "    assert result is not None and result[\"ok\"] is False\n"
    )
    found = weak_test_findings(content, "test_calc.py")
    assert LOOSE not in [w.kind for w in found]
