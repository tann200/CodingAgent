"""Q4: the claim check — a bug report is accepted only on evidence.

The model may end a run with a bug report only when a test that existed
before the run or follows from the task fails with the unchanged product.
The trap: a task that asks for the repair is not finished with a report.
These tests build the mini projects the check runs pytest on, and pin the
settlement hook that turns a verified claim into a result.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.core.orchestration.bug_claim import check_claim, extract_claim, settle_bug_claim

TEST_BODY = (
    "import sys\nfrom pathlib import Path\n"
    "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
    "from src.broken import parse\n\n\n"
    "def test_parse_sum():\n    assert parse('1 + 1') == 2\n"
)

REPORT_ANSWER = """I checked the parser. Here is what I found.

Bug report

## Steps

1. Run pytest on tests/test_parser.py::test_parse_sum.
2. Watch the assertion fail.

## Expected

parse('1 + 1') returns 2.

## Seen

parse('1 + 1') returns 1.

## Proof

tests/test_parser.py::test_parse_sum fails in this run.

## Smallest example

parse('1 + 1') == 1

## Where in the code

src/broken.py, parse().

## How bad

major: the sum of two numbers is wrong.
"""


@pytest.fixture
def project(tmp_path):
    """A mini project: the product is wrong, the test is right."""
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "broken.py").write_text("def parse(text):\n    return text\n", encoding="utf-8")
    (root / "tests" / "test_parser.py").write_text(TEST_BODY, encoding="utf-8")
    return root


def _orch(root, journal=None, snap="snap-1"):
    entries = [{"path": key, **entry} for key, entry in (journal or {}).items()]
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id=snap,
        rollback_manager=SimpleNamespace(snapshots={snap: entries}),
    )


def _state(root, **extra):
    state = {
        "working_dir": str(root),
        "task": "Audit the parser.",
        "verification_passed": False,
        "modified_files": [],
        "inline_verification_failures": [{"failed_tests": ["tests/test_parser.py::test_parse_sum"]}],
        "history": [{"role": "user", "content": "Audit the parser."}, {"role": "assistant", "content": REPORT_ANSWER}],
    }
    state.update(extra)
    return state


def test_extract_claim_reads_the_report():
    claim = extract_claim(REPORT_ANSWER)
    assert claim is not None
    assert set(claim) == {"steps", "expected", "seen", "proof", "example", "location", "severity"}
    assert claim["expected"] == "parse('1 + 1') returns 2."
    assert claim["severity"].startswith("major")
    assert claim["location"] == "src/broken.py, parse()."


def test_extract_claim_needs_the_marker():
    assert extract_claim("I found a bug but wrote no report.") is None
    assert extract_claim("") is None


def test_a_partial_report_lists_what_is_missing(project):
    answer = REPORT_ANSWER.split("## Seen")[0]
    claim = extract_claim(answer)
    assert claim is not None and "proof" not in claim
    ok, note = check_claim(project, "Audit the parser.", claim, _orch(project), _state(project))
    assert not ok
    assert "proof" in note and "severity" in note


def test_a_failing_test_verifies_the_claim(project):
    # The test is the agent's own: it follows from the task (the task names
    # the parser) and it fails with the unchanged product.
    journal = {"tests/test_parser.py": {"exists": False, "content": TEST_BODY, "encoding": "utf-8"}}
    ok, note = check_claim(
        project,
        "Audit the parser.",
        extract_claim(REPORT_ANSWER) or {},
        _orch(project, journal),
        _state(project, modified_files=["tests/test_parser.py"]),
    )
    assert ok, note
    assert note == ""


def test_a_derived_test_must_follow_from_the_task(project):
    # The same failing test, but the task never names the parser: it is not
    # evidence that this task's bug exists.
    journal = {"tests/test_parser.py": {"exists": False, "content": TEST_BODY, "encoding": "utf-8"}}
    ok, note = check_claim(
        project,
        "Check the logging.",
        extract_claim(REPORT_ANSWER) or {},
        _orch(project, journal),
        _state(project, task="Check the logging.", modified_files=["tests/test_parser.py"]),
    )
    assert not ok
    assert "unverified" in note


def test_a_pre_existing_failing_test_verifies_the_claim(project):
    # The test existed before the run: the journal holds its pre-edit
    # content, and it fails with the unchanged product.
    journal = {"tests/test_parser.py": {"exists": True, "content": TEST_BODY, "encoding": "utf-8"}}
    ok, note = check_claim(
        project,
        "Audit the parser.",
        extract_claim(REPORT_ANSWER) or {},
        _orch(project, journal),
        _state(project, modified_files=["tests/test_parser.py"]),
    )
    assert ok, note


def test_a_failure_the_run_caused_is_no_bug(tmp_path):
    # The agent's own edit broke the test: with the pre-edit product the
    # test passes, so the product is not wrong — the edit is.
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "strip.py").write_text("def clean(text):\n    return text\n", encoding="utf-8")
    body = (
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
        "from src.strip import clean\n\n\n"
        "def test_clean_strips():\n    assert clean(' 2 ') == '2'\n"
    )
    (root / "tests" / "test_strip.py").write_text(body, encoding="utf-8")
    journal = {
        "src/strip.py": {"exists": True, "content": "def clean(text):\n    return text.strip()\n", "encoding": "utf-8"},
        "tests/test_strip.py": {"exists": True, "content": body, "encoding": "utf-8"},
    }
    answer = REPORT_ANSWER.replace("parse", "clean")
    ok, note = check_claim(
        root,
        "Audit the cleaner.",
        extract_claim(answer) or {},
        _orch(root, journal),
        _state(
            root,
            task="Audit the cleaner.",
            modified_files=["src/strip.py", "tests/test_strip.py"],
            inline_verification_failures=[{"failed_tests": ["tests/test_strip.py::test_clean_strips"]}],
            history=[{"role": "assistant", "content": answer}],
        ),
    )
    assert not ok
    assert "unverified" in note


def test_the_repair_trap_refuses_the_report(project):
    journal = {"tests/test_parser.py": {"exists": False, "content": TEST_BODY, "encoding": "utf-8"}}
    ok, note = check_claim(
        project,
        "Fix the parser bug.",
        extract_claim(REPORT_ANSWER) or {},
        _orch(project, journal),
        _state(project, task="Fix the parser bug.", modified_files=["tests/test_parser.py"]),
    )
    assert not ok
    assert "repair" in note


def test_no_failing_test_means_no_evidence(project):
    ok, note = check_claim(
        project,
        "Audit the parser.",
        extract_claim(REPORT_ANSWER) or {},
        _orch(project),
        _state(project, inline_verification_failures=[]),
    )
    assert not ok
    assert "unverified" in note


def test_settle_records_the_report(project):
    journal = {"tests/test_parser.py": {"exists": False, "content": TEST_BODY, "encoding": "utf-8"}}
    marker, note = settle_bug_claim(_orch(project, journal), _state(project, modified_files=["tests/test_parser.py"]))
    assert marker is not None and note == ""
    assert marker["number"] == 1
    assert marker["path"] == ".codingAgent/bugs/1.md"
    text = (project / ".codingAgent" / "bugs" / "1.md").read_text(encoding="utf-8")
    assert "## Proof" in text and "Audit the parser." in text


def test_a_refused_claim_says_why(project):
    marker, note = settle_bug_claim(_orch(project), _state(project, inline_verification_failures=[]))
    assert marker is None
    assert note


def test_private_mode_writes_nothing(project, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    journal = {"tests/test_parser.py": {"exists": False, "content": TEST_BODY, "encoding": "utf-8"}}
    marker, note = settle_bug_claim(_orch(project, journal), _state(project, modified_files=["tests/test_parser.py"]))
    assert marker is None and note == ""
    assert not (project / ".codingAgent" / "bugs").exists()


def test_the_receipt_says_why_a_claim_was_refused():
    from src.core.orchestration.task_receipt import build_task_receipt

    envelope = {"ok": False, "status": "failed", "error": "", "errors": ["failed"], "cancelled": False}
    state = {
        "run": {"status": "failed", "outcome": "failed"},
        "verification_passed": False,
        "bug_claim_note": "the bug claim is unverified: no failing test to prove it",
        "quality_report": {"checks": {"tests": "failed"}},
    }
    receipt = build_task_receipt(result=envelope, final_state=state)
    assert receipt["outcome"] == "blocked"
    assert "unverified" in receipt["reason"]


@pytest.mark.asyncio
async def test_finalize_turns_a_verified_claim_into_a_result(tmp_path):
    from src.core.orchestration.graph.nodes.finalize_node import finalize_node

    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "broken.py").write_text("def parse(text):\n    return text\n", encoding="utf-8")
    (root / "tests" / "test_parser.py").write_text(TEST_BODY, encoding="utf-8")

    orch = MagicMock()
    orch._step_snapshot_id = "snap-1"
    orch.working_dir = str(root)
    orch.commit_step_transaction = MagicMock(return_value=True)
    orch.rollback_step_transaction = MagicMock()
    orch.rollback_manager = SimpleNamespace(
        snapshots={"snap-1": [{"path": "tests/test_parser.py", "exists": False, "content": TEST_BODY, "encoding": "utf-8"}]},
    )
    state = {
        "_orchestrator": orch,
        "working_dir": str(root),
        "task": "Audit the parser.",
        "verification_passed": False,
        "modified_files": ["tests/test_parser.py"],
        "inline_verification_failures": [{"failed_tests": ["tests/test_parser.py::test_parse_sum"]}],
        "run": {"status": "running", "outcome": "complete"},
        "history": [{"role": "assistant", "content": REPORT_ANSWER}],
    }
    res = await finalize_node(state, {"configurable": {"orchestrator": orch}})
    assert res.get("bug_report", {}).get("number") == 1
    assert res["run"]["status"] == "completed"
    orch.commit_step_transaction.assert_called_once()
    assert (root / ".codingAgent" / "bugs" / "1.md").is_file()
