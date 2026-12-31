"""Q4: a bug report is a result — ``.codingAgent/bugs/``, ``--bugs``, ``--jira``.

When a test is right and the product is wrong, a run may end with a bug
report instead of a fix, and the receipt says "Bug found", not "failed".
The report lives in ``.codingAgent/bugs/<number>.md`` with the fields the
quality plan names: steps, expected, seen, proof, the smallest example,
where in the code, and how bad it is.  A report with a missing field is
not a result: recording it is refused (fail closed).
"""

from __future__ import annotations

import json

import pytest

from src.cli.arg_parser import parse_args
from src.core.orchestration.bugs import answer, close, list_bugs, overview, record_bug, task_of

REPORT = {
    "steps": "1. Run pytest on tests/unit/test_x.py::test_y.\n2. Watch the assertion fail.",
    "expected": "test_y passes: parse('1 + 1') returns 2.",
    "seen": "test_y fails: parse('1 + 1') returns 1.",
    "proof": "tests/unit/test_x.py::test_y failed in this run and in the pre-edit copy of the product.",
    "example": "parse('1 + 1') == 1",
    "location": "src/parsing.py, parse(), line 12",
    "severity": "major: a common input gives the wrong answer",
}


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return project


def test_record_writes_the_whole_report(root):
    number = record_bug(root, REPORT, task="Fix the parser.")
    assert number == 1
    text = (root / ".codingAgent/bugs/1.md").read_text(encoding="utf-8")
    for part in (
        "# Bug report 1",
        "## Steps",
        "## Expected",
        "## Seen",
        "## Proof",
        "## Smallest example",
        "## Where in the code",
        "## How bad",
        "Fix the parser.",
        "parse('1 + 1') == 1",
        "src/parsing.py",
    ):
        assert part in text
    item = json.loads((root / ".codingAgent/bugs/1.json").read_text(encoding="utf-8"))
    assert item["number"] == 1
    assert item["seen"] == REPORT["seen"]
    assert item["task"] == "Fix the parser."
    assert item["when"]


@pytest.mark.parametrize("field", sorted(REPORT))
def test_a_report_without_a_field_is_refused(root, field):
    broken = {key: value for key, value in REPORT.items() if key != field}
    with pytest.raises(ValueError) as excinfo:
        record_bug(root, broken)
    assert field in str(excinfo.value)
    folder = root / ".codingAgent" / "bugs"
    assert not folder.exists() or list(folder.glob("*")) == []


def test_a_blank_field_is_refused(root):
    with pytest.raises(ValueError):
        record_bug(root, dict(REPORT, proof="   "))
    with pytest.raises(ValueError):
        record_bug(root, dict(REPORT, seen=42))


def test_numbers_increase_past_closed_ones(root):
    assert record_bug(root, REPORT) == 1
    assert record_bug(root, dict(REPORT, seen="parse() raises on empty input.")) == 2
    assert close(root, 1)
    assert record_bug(root, dict(REPORT, seen="parse() drops the sign.")) == 3


def test_list_and_overview(root):
    assert overview(root) == "There are no bug reports in this project."
    record_bug(root, REPORT)
    record_bug(root, dict(REPORT, seen="parse() raises on empty input."))
    items = list_bugs(root)
    assert [item["number"] for item in items] == [1, 2]
    text = overview(root)
    assert "1  " in text and "2  " in text
    assert "There are no bug reports" not in text


def test_task_of_gives_the_follow_up(root):
    record_bug(root, REPORT, task="Fix the parser.")
    task = task_of(root, "1")
    assert task is not None
    for part in ("bug 1", "Repair the product, not the test", "## Steps", "parse('1 + 1') == 1"):
        assert part in task
    assert task_of(root, "9") is None


def test_answer_lists_continues_and_closes(root):
    record_bug(root, REPORT)
    task, text = answer(root, "")
    assert task is None and "Bug reports:" in text
    task, text = answer(root, "1")
    assert task is not None and text == ""
    task, text = answer(root, "1 done")
    assert task is None and "closed" in text
    task, text = answer(root, "99")
    assert task is None and "There is no bug report 99." in text


def test_close_moves_the_files(root):
    record_bug(root, REPORT)
    assert close(root, 1)
    assert not (root / ".codingAgent/bugs/1.md").exists()
    assert (root / ".codingAgent/bugs/done/1.md").is_file()
    assert (root / ".codingAgent/bugs/done/1.json").is_file()
    assert not close(root, 7)


def test_a_secret_in_a_report_does_not_survive(root):
    secret = "sk-" + "a1" * 12
    record_bug(root, dict(REPORT, seen=f"parse() returns 1. The key in the log: {secret}"))
    text = (root / ".codingAgent/bugs/1.md").read_text(encoding="utf-8")
    assert secret not in text


def test_the_bugs_flag_parses():
    args = parse_args(["--bugs"])
    assert args.bugs == "" and args.jira is False
    args = parse_args(["--bugs", "3"])
    assert args.bugs == "3"
    args = parse_args(["--bugs", "3", "--jira"])
    assert args.bugs == "3" and args.jira is True


def test_jira_text_is_the_report_in_jira_format(root):
    from src.core.orchestration.bugs import jira_of

    record_bug(root, REPORT)
    text = jira_of(root, "1")
    assert text is not None
    assert "h2. Steps" in text
    assert "# Run pytest" in text
    assert jira_of(root, "9") is None
