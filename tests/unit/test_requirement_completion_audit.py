"""SM-5 / TG-34 (V1): numbered-requirement completion audit — red-first pins.

Acceptance (docs/TASKLIST.md, SM-5; TG-34 owner decision 2026-12-25, option
(c)): a run that completes only part of a numbered spec must NOT yield a
success receipt — block with a new error code naming the open item and its
file.  The design is structural extraction only: numbered/enumerated items
split deterministically; file surfaces via the existing filename-token +
known-extension whitelist (O-C3: dotted identifiers never flagged); no
clear list → the audit no-ops; a background mention is not a requirement;
the never-created case stays ``missing_named_deliverable``'s.  Rollout
(SM-5 first step): log-only by default — the open items are recorded on
the success evidence, never blocking — the hard block ships after the
dev-set false-alarm check (``CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1``).

Named tests per the ticket: 2 of 3 items done is not a success; 3 of 3 is;
prose without a list is unaffected; a background mention does not block.
"""

from __future__ import annotations

import pytest

from src.core.orchestration.graph.completion_contract import evaluate_completion_contract
from src.core.orchestration.graph.requirement_audit import (
    BLOCK_ENV,
    NUMBERED_REQUIREMENT_ERROR_CODE,
    audit_numbered_requirements,
    extract_list_items,
)

THREE_ITEM_TASK = (
    "Fix the failing import and finish the report:\n"
    "1. repair the loader in loader.py\n"
    "2. update the parser in parser.py\n"
    "3. write the summary into report.md\n"
)


def _existing_files(workdir, *names):
    for name in names:
        (workdir / name).write_text("old content", encoding="utf-8")


@pytest.fixture
def block_mode(monkeypatch):
    monkeypatch.setenv(BLOCK_ENV, "1")


@pytest.fixture
def log_only_mode(monkeypatch):
    monkeypatch.delenv(BLOCK_ENV, raising=False)


# --- the acceptance family: partial completion is not success -------------


def test_two_of_three_items_done_is_not_a_success(tmp_path, block_mode):
    _existing_files(tmp_path, "loader.py", "parser.py", "report.md")
    verdict = evaluate_completion_contract(
        task=THREE_ITEM_TASK,
        content_text="done",
        tool_calls_count=3,
        modified_files={"loader.py", "parser.py"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is False
    assert verdict.error_code == NUMBERED_REQUIREMENT_ERROR_CODE
    # The failure names the open item and its file (TG-34).
    assert "report.md" in verdict.failure_reason
    assert "item 3" in verdict.failure_reason
    # Evidence-gated: the open requirement is recorded with its file surface.
    open_reqs = verdict.evidence["open_requirements"]
    assert open_reqs == [{"item": "item 3", "text": "write the summary into report.md", "files": ["report.md"]}]


def test_three_of_three_items_done_is_a_success(tmp_path, block_mode):
    _existing_files(tmp_path, "loader.py", "parser.py", "report.md")
    verdict = evaluate_completion_contract(
        task=THREE_ITEM_TASK,
        content_text="done",
        tool_calls_count=3,
        modified_files={"loader.py", "parser.py", "report.md"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is True


def test_prose_without_a_list_is_unaffected(tmp_path, block_mode):
    _existing_files(tmp_path, "loader.py", "parser.py", "report.md")
    verdict = evaluate_completion_contract(
        task="Repair the loader and update the parser, then write the summary. All files exist.",
        content_text="done",
        tool_calls_count=2,
        modified_files={"loader.py"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is True


def test_a_background_mention_does_not_block(tmp_path, block_mode):
    _existing_files(tmp_path, "loader.py", "parser.py", "report.md", "notes.md")
    task = (
        "<task_background>loader.py was discussed in the design review and "
        "the old report.md backup exists.</task_background>\n"
        "1. repair the loader in loader.py\n"
        "2. update the parser in parser.py\n"
    )
    verdict = evaluate_completion_contract(
        task=task,
        content_text="done",
        tool_calls_count=2,
        modified_files={"loader.py", "parser.py"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is True
    # The background files are not requirements: the audit saw only the list.
    audit = audit_numbered_requirements(task, {"loader.py", "parser.py"}, str(tmp_path))
    assert audit.items_checked == 2


# --- the rollout: log-only by default ---------------------------------------


def test_log_only_mode_records_without_blocking(tmp_path, log_only_mode):
    _existing_files(tmp_path, "loader.py", "parser.py", "report.md")
    verdict = evaluate_completion_contract(
        task=THREE_ITEM_TASK,
        content_text="done",
        tool_calls_count=3,
        modified_files={"loader.py", "parser.py"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is True
    assert verdict.evidence["open_numbered_requirements"] == [
        {"item": "item 3", "text": "write the summary into report.md", "files": ["report.md"]}
    ]


# --- the never-created case stays missing_named_deliverable's ---------------


def test_never_created_files_still_fail_as_missing_deliverables(tmp_path, block_mode):
    _existing_files(tmp_path, "loader.py", "parser.py")  # report.md never created
    verdict = evaluate_completion_contract(
        task=THREE_ITEM_TASK,
        content_text="done",
        tool_calls_count=3,
        modified_files={"loader.py", "parser.py"},
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is False
    assert verdict.error_code == "missing_named_deliverable"


def test_the_audit_is_silent_about_never_created_files(tmp_path):
    _existing_files(tmp_path, "loader.py", "parser.py")  # report.md never created
    audit = audit_numbered_requirements(
        THREE_ITEM_TASK, {"loader.py", "parser.py"}, str(tmp_path)
    )
    assert audit.open_items == []
    assert audit.items_checked == 3


# --- O-C3: dotted identifiers are never flagged ------------------------------


def test_dotted_identifiers_are_never_flagged(tmp_path):
    audit = audit_numbered_requirements(
        "1. clear the self.cache field\n2. read os.environ for the key\n",
        modified_files=set(),
        working_dir=str(tmp_path),
    )
    assert audit.items_checked == 2
    assert audit.open_items == []
    # Symbol-only surfaces are a recorded v2 follow-up, never a block.
    assert len(audit.symbol_only) == 2


# --- extraction is structural and deterministic ------------------------------


def test_extraction_splits_numbered_items_deterministically():
    items = extract_list_items("Do these:\n1. first thing\n2. second thing\n")
    assert items == [("item 1", "first thing"), ("item 2", "second thing")]


def test_a_single_item_is_not_a_list():
    assert extract_list_items("1. only one item\n") == []


def test_enumerated_bullets_also_trigger():
    items = extract_list_items("Do these:\n- first thing\n- second thing\n")
    assert len(items) == 2


# --- the error code is recoverable and plain-worded ---------------------------


def test_the_error_code_is_transient_and_plain_worded():
    from src.core.orchestration.graph import goes_on
    from src.core.orchestration.graph.nodes.frontier_completion import (
        _TRANSIENT_CONTRACT_ERRORS,
    )

    assert NUMBERED_REQUIREMENT_ERROR_CODE in _TRANSIENT_CONTRACT_ERRORS
    assert NUMBERED_REQUIREMENT_ERROR_CODE in goes_on.WORDS
