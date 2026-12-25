"""Regression tests for bugs surfaced during TASK-41 live provider evals."""

from __future__ import annotations

from src.core.orchestration.graph.completion_contract import (
    TaskType,
    classify_task,
    extract_requested_new_files,
)


def test_completion_contract_classifies_gerund_delegated_writes_as_mutating():
    """Gerund prompts like 'Delegate ... writing a README.md' must classify as MUTATING."""
    t1 = "Delegate to a subagent the task of writing a README.md for this project."
    t2 = "We have a module math_ops.py. Delegate to a subagent the task of writing comprehensive unit tests in test_math_ops.py."
    assert classify_task(t1) == TaskType.MUTATING
    assert classify_task(t2) == TaskType.MUTATING
    assert "README.md" in extract_requested_new_files(t1)
    assert "test_math_ops.py" in extract_requested_new_files(t2)


def test_extract_requested_new_files_does_not_false_positive_on_fix_in_file():
    """'Fix the bug in foo.py' must not treat existing target foo.py as a new-file creation."""
    assert extract_requested_new_files("Fix the off-by-one bug in list_utils.py") == []


def test_frontier_loop_nudges_on_missing_named_deliverable():
    """build_incomplete_turn_nudge emits a corrective nudge for missing_named_deliverable."""
    from src.core.orchestration.loop_guards import build_incomplete_turn_nudge

    nudge = build_incomplete_turn_nudge(
        "missing_named_deliverable",
        "Expected test_math_ops.py to be written before completing.",
    )
    assert nudge
    assert "test_math_ops.py" in nudge or "incomplete" in nudge.lower() or "tool" in nudge.lower()


def test_completion_contract_names_missing_deliverable_when_no_files_modified(tmp_path):
    """When a mutating task exits with zero writes, the failure reason names missing target files."""
    from src.core.orchestration.graph.completion_contract import evaluate_completion_contract

    task = (
        "We have a module math_ops.py. Delegate to a subagent the task of writing "
        "comprehensive unit tests in test_math_ops.py."
    )
    verdict = evaluate_completion_contract(
        task=task,
        content_text="Here are the tests you can add...",
        tool_calls_count=1,
        modified_files=[],
        working_dir=str(tmp_path),
    )
    assert verdict.is_complete is False
    assert verdict.error_code == "unverified_mutation_missing"
    assert "test_math_ops.py" in (verdict.failure_reason or "")
    assert "write_file" in (verdict.failure_reason or "")


def test_github_copilot_default_model_is_live_not_nonexistent_gpt6():
    """GitHub Copilot default fallback model must be a live supported model, not 'gpt-6'."""
    from src.core.inference.adapters.github_copilot_adapter import (
        GithubCopilotAdapter,
        _DEFAULT_MODELS,
    )

    assert "gpt-6" not in _DEFAULT_MODELS
    assert _DEFAULT_MODELS[0] == "gpt-4o"
    adapter = GithubCopilotAdapter()
    assert adapter.models[0] == "gpt-4o"
