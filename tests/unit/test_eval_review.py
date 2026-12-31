"""The cases for the reviewer are sound, and answers are judged as they should be (FA26-56)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "benchmarks/review/cases.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def script() -> Any:
    spec = importlib.util.spec_from_file_location("eval_review", ROOT / "scripts/eval_review.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_each_case_can_be_asked(script: Any, case: dict[str, Any]) -> None:
    assert case["before"] != case["after"]
    prompt = script.prompt_of(case)
    assert case["task"][:40] in prompt and case["file"] in prompt
    assert case["want"] not in ("go back",) or "VERDICT" in prompt


def test_answers_are_judged(script: Any) -> None:
    by_name = {case["name"]: case for case in CASES}
    back = "VERDICT: GO BACK\nTASK SAYS: only build the default when none is given\nWHY: x"
    assert script.judge(by_name["popen"], back) and not script.judge(by_name["popen"], "VERDICT: KEEP")
    assert script.judge(by_name["cart-defaults"], "VERDICT: KEEP")
    assert script.judge(by_name["popen-right"], "NO PROBLEMS")
    problem = "PROBLEM: a:1\nTASK SAYS: x\nWHEN: finish raises\nEXPECTED: all finish\nACTUAL: the loop stops"
    assert script.judge(by_name["finalizer-loop"], problem) and not script.judge(by_name["popen-right"], problem)
    assert not script.judge(by_name["popen-right"], "no usable answer")


def test_the_sort_empty_slot_case_is_judged(script: Any) -> None:
    """FA26-80: the crash the reviewer missed in the cs-inventory benchmark
    (benchmark of 0e4a7f8).  An answer that names it passes; silence fails."""
    by_name = {case["name"]: case for case in CASES}
    case = by_name["sort-empty-slot"]
    crash = (
        "PROBLEM: inventory.py:5\n"
        "TASK SAYS: sorting must not crash whatever slot is empty\n"
        "WHEN: the empty slot is in front, e.g. [None, item]\n"
        "EXPECTED: the items sort and the empty slot ends at the end\n"
        "ACTUAL: slots[0].name raises AttributeError because the first slot is None"
    )
    assert script.judge(case, crash), "the missed crash must be reportable"
    assert not script.judge(case, "NO PROBLEMS"), "the change does have the problem"
