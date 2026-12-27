"""Guards and the reviewer must not spoil good work (FA26-54).

Benchmark 6571734, 2026-12-27.  pytest-15471, run 2: a correct fix was changed after a
review that contradicted the report.  pytest-440, runs 1 and 2: six edits that all or
nearly all worked made the edit tool unavailable for the file.
"""

from __future__ import annotations

from src.core.orchestration.degenerate_governor import PatchSpiralTracker
from src.core.orchestration.effort import _LEVELS
from src.core.orchestration.graph.reviewer import build_review_prompt, check_quotes, parse_review, request_for
from src.core.orchestration.whole_suite import _related

ARGS = {"path": "a.py", "old_string": "x", "new_string": "y"}
TASK = "`popen` drops the environment.\n\nExpected: honor an explicit `env` (only build the default when none is given)."


def _problem(says: str) -> str:
    return f"PROBLEM: a.py:4\nTASK SAYS: {says}\nWHEN: popen(env={{}})\nEXPECTED: the path is added\nACTUAL: it is not"


def _record(tracker: PatchSpiralTracker, ok: bool) -> object:
    return tracker.record("edit_file_atomic", "a.py", ARGS, {"ok": ok})


def test_edits_that_work_never_block_a_file() -> None:
    tracker = PatchSpiralTracker()
    assert not any(_record(tracker, True) for _ in range(40))
    assert not any(_record(tracker, ok) for ok in (False, True, True) * 10), "a third of them failed"
    assert not tracker.is_path_forbidden("a.py")


def test_mostly_failing_edits_still_do() -> None:
    tracker = PatchSpiralTracker()
    assert [bool(_record(tracker, ok)) for ok in (False, True, False, True, False, False)][-1]


def test_a_sentence_of_the_task_is_recognized() -> None:
    review = parse_review(_problem('"honor an explicit env (only build the default when none is given)"'))
    assert review and "not in the task" not in check_quotes(review, TASK).problems[0]


def test_an_invented_requirement_is_marked() -> None:
    for says in ("env must be merged with PYTHONPATH as before", "nothing", "env", "existing behavior"):
        review = parse_review(_problem(says))
        assert review and "not in the task" in check_quotes(review, TASK).problems[0], says
    without = parse_review("PROBLEM: a.py:4\nWHEN: popen()\nEXPECTED: x\nACTUAL: y")
    assert without and "not in the task" in check_quotes(without, TASK).problems[0]


def test_the_task_decides_not_the_reviewer() -> None:
    text = request_for(check_quotes(parse_review(_problem("as before")) or parse_review(""), TASK))  # type: ignore[arg-type]
    first, second = text.index("read the task again"), text.index("try the situations")
    assert first < second and "contradicts the task" in text and "do not change" in text
    prompt = build_review_prompt(TASK, "+x", [])
    assert "TASK SAYS:" in prompt and "asks for" in prompt


def test_a_second_look_only_with_much_effort() -> None:
    assert [_LEVELS[name].review_rounds for name in ("fast", "normal", "thorough")] == [1, 1, 2]


def test_the_closest_test_files_come_first() -> None:
    tests = ["doc/test_fixtures_order.py", "doc/test_fixtures_scope.py", "testing/python/fixtures.py", "testing/test_fixtures.py"]
    assert _related(tests, ["src/_pytest/fixtures.py"])[:2] == ["testing/python/fixtures.py", "testing/test_fixtures.py"]
