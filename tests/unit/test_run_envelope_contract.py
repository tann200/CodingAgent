"""C-1/H-1: every orchestrator result must be an explicit, fail-closed envelope."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.cli.headless_stream import classify_headless_status, exit_code_for_status
from src.core.orchestration.inference_loop_responses import (
    _apply_run_status,
    _build_graph_failure_response,
    _build_success_response,
    _derive_run_status,
)


def _fake_orch() -> MagicMock:
    orch = MagicMock()
    orch.msg_mgr.messages = []
    orch.msg_mgr._lock = MagicMock()
    orch._session_modified_files = []
    orch._dry_run_log = []
    orch._current_task_id = "task-envelope"
    return orch


@pytest.mark.parametrize(
    ("final_state", "expected_status"),
    [
        ({"run": {"status": "completed", "outcome": "complete"}}, "completed"),
        ({"run": {"status": "failed", "outcome": "failed"}}, "failed"),
        ({"run": {"status": "cancelled"}}, "cancelled"),
        ({"run": {"status": "verifying"}}, "failed"),
        ({"run": {"status": "running"}}, "failed"),
        ({"verification_passed": False}, "failed"),
        ({"errors": ["rollback_failed"]}, "failed"),
        ({}, "failed"),
    ],
)
def test_derive_run_status_fails_closed(final_state, expected_status: str) -> None:
    status, error, errors, cancelled = _derive_run_status(final_state)
    assert status == expected_status
    if expected_status == "completed":
        assert error is None
        assert not cancelled
    else:
        assert error or cancelled
    if final_state.get("errors"):
        assert errors


def test_apply_run_status_never_reports_non_terminal_state_as_success() -> None:
    envelope = _apply_run_status(
        {"assistant_message": "Graph finished."},
        {"run": {"status": "verifying"}, "errors": []},
    )
    assert envelope["ok"] is False
    assert envelope["status"] == "failed"
    assert "non-terminal" in envelope["error"]
    assert classify_headless_status(envelope) == "failed"
    assert exit_code_for_status(classify_headless_status(envelope)) == 1


def test_build_success_response_uses_status_authority() -> None:
    result = _build_success_response(
        _fake_orch(),
        {"history": [], "run": {"status": "running"}, "verification_passed": True},
    )
    assert result["ok"] is False
    assert result["status"] == "failed"
    assert "status" in (result["error"] or "")


def test_graph_failure_envelope_stays_failed_when_fallback_text_exists() -> None:
    orch = _fake_orch()
    fallback = {
        "choices": [{"message": {"content": "best-effort explanation"}}],
    }
    with patch(
        "src.core.orchestration.inference_loop_responses._call_model_fallback_sync",
        return_value=fallback,
    ):
        result = _build_graph_failure_response(
            orch=orch,
            error=RuntimeError("graph exploded"),
            prompt="do work",
            full_system_prompt="system",
            streaming_enabled=False,
        )

    assert result["ok"] is False
    assert result["status"] == "failed"
    assert result["assistant_message"] == "best-effort explanation"
    assert result["error"] == "graph_failed"
    assert "graph exploded" in result["exception"]


def test_redaction_failure_does_not_emit_raw_error() -> None:
    import src.core.security.redaction as redaction

    with patch.object(redaction, "redact_secrets", side_effect=RuntimeError("down")):
        result = _apply_run_status({}, {"errors": ["api_key=super-secret"]})
    assert result["error"] == "[redaction unavailable]"
    assert "super-secret" not in str(result)
