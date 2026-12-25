"""Regressions for audit findings H-2, H-3, and H-4.

All tests are offline contract tests. No live provider, adversarial model, or
external HTTP exposure is implied.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Iterator
from unittest.mock import patch

import pytest

from src.core.inference.runtime_call import call_adapter_with_fallbacks
from src.core.inference.sse_stream_consumer import consume_sse_stream
from src.core.inference.streaming import StreamedTurnText
from src.core.orchestration.graph.nodes.finalize_node import _finalize_node_impl
from src.core.orchestration.graph.validation_authority import ValidationDebtTracker


# ---------------------------------------------------------------------------
# H-2: targeted red -> green debt proof
# ---------------------------------------------------------------------------


def test_unrelated_passing_suite_does_not_pay_targeted_debt() -> None:
    tracker = ValidationDebtTracker()
    tracker.record_command("pytest tests/test_auth.py", passed=False, exit_code=1)
    tracker.record_mutation()

    paid = tracker.mark_debt_paid_by_verifier(
        {"tests": {"status": "ok", "returncode": 0, "sandbox_enforced": True, "command": "pytest tests/test_unrelated.py"}},
    )

    assert paid == []
    assert tracker.unpaid_debt() == ["pytest tests/test_auth.py"]


def test_broad_suite_does_not_pay_targeted_debt_without_observed_target() -> None:
    tracker = ValidationDebtTracker()
    tracker.record_command("pytest tests/test_auth.py", passed=False, exit_code=1)
    tracker.record_mutation()

    paid = tracker.mark_debt_paid_by_verifier(
        {"tests": {"status": "ok", "returncode": 0, "sandbox_enforced": True, "command": "pytest"}},
    )

    assert paid == []
    assert tracker.unpaid_debt() == ["pytest tests/test_auth.py"]


def test_matching_targeted_pass_pays_debt_only_with_enforcing_sandbox() -> None:
    tracker = ValidationDebtTracker()
    tracker.record_command("pytest tests/test_auth.py", passed=False, exit_code=1)
    tracker.record_mutation()

    results = {
        "tests": {
            "status": "ok",
            "returncode": 0,
            "command": "env CI=1 .venv/bin/pytest tests/test_auth.py 2>&1",
        }
    }
    assert tracker.mark_debt_paid_by_verifier(results) == []
    assert tracker.unpaid_debt() == ["pytest tests/test_auth.py"]

    results["tests"]["sandbox_enforced"] = True
    paid = tracker.mark_debt_paid_by_verifier(results)
    assert paid == ["pytest tests/test_auth.py"]
    assert tracker.unpaid_debt() == []


def test_permissive_custom_command_without_command_pays_nothing() -> None:
    tracker = ValidationDebtTracker()
    tracker.record_command("pytest tests/test_auth.py", passed=False, exit_code=1)
    tracker.record_mutation()

    paid = tracker.mark_debt_paid_by_verifier(
        {"custom_cmd_1": {"status": "ok", "returncode": 0, "sandbox_enforced": True}},
    )

    assert paid == []
    assert tracker.unpaid_debt() == ["pytest tests/test_auth.py"]


def test_unconfirmed_shell_operator_does_not_pay_debt() -> None:
    tracker = ValidationDebtTracker()
    tracker.record_command("pytest tests/test_auth.py", passed=False, exit_code=1)
    tracker.record_mutation()

    paid = tracker.mark_debt_paid_by_verifier(
        {"tests": {"status": "ok", "returncode": 0, "sandbox_enforced": True, "command": "pytest tests/test_auth.py || true"}},
    )

    assert paid == []
    assert tracker.unpaid_debt() == ["pytest tests/test_auth.py"]


def test_directory_debt_requires_same_suite_after_each_edit():
    t = ValidationDebtTracker()
    t.record_command("pytest tests/unit", passed=False, exit_code=1)
    t.record_mutation()
    def observe(suite, enforced):
        return t.mark_debt_paid_by_verifier({"tests": {
            "status": "ok", "returncode": 0, "command": f"pytest tests/{suite}",
            "sandbox_enforced": enforced,
        }})
    assert not observe("integration", True)
    assert not observe("unit", False)
    assert observe("unit", True) == ["pytest tests/unit"]
    t.record_mutation()
    assert t.unpaid_debt() == ["pytest tests/unit"]
    assert observe("unit", True) == ["pytest tests/unit"]


# ---------------------------------------------------------------------------
# H-3: fail-closed rollback settlement
# ---------------------------------------------------------------------------


class _SettlementOrchestrator:
    def __init__(self, tmp_path: Any, rollback_result: dict | None = None, raises: bool = False):
        self.working_dir = str(tmp_path)
        self._step_snapshot_id = "snap-h3"
        self.cancel_event = None
        self.rollback_result = rollback_result or {}
        self.raises = raises
        self.rollback_manager = SimpleNamespace(
            snapshots={"snap-h3": [SimpleNamespace(path="service.py")]}
        )

    def list_step_transaction_files(self) -> list[str]:
        return ["service.py"]

    def rollback_step_transaction(self) -> dict:
        if self.raises:
            raise RuntimeError("rollback backend offline api_key=do-not-leak")
        return self.rollback_result

    def commit_step_transaction(self) -> bool:
        self._step_snapshot_id = None
        return True


def _settlement_state() -> dict:
    return {
        "task": "H3 settlement",
        "working_dir": ".",
        "history": [],
        "verification_passed": False,
        "run": {"status": "failed", "outcome": "failed"},
        "errors": [],
    }


@pytest.mark.asyncio
async def test_rollback_false_reports_residual_manifest_and_keeps_transaction_open(tmp_path):
    orch = _SettlementOrchestrator(
        tmp_path,
        rollback_result={
            "ok": False,
            "restored_files": [],
            "failed_files": [{"path": "service.py", "error": "denied"}],
        },
    )
    with patch(
        "src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator",
        return_value=orch,
    ):
        res = await _finalize_node_impl(_settlement_state(), config={})

    assert orch._step_snapshot_id == "snap-h3"
    assert res["run"]["status"] == "failed"
    quality = res["quality_report"]
    assert quality["settlement"] == "rollback_failed"
    assert quality["residual_files"]["paths"] == ["service.py"]
    assert quality["residual_files"]["count"] == 1
    assert any("residual_files: service.py" in str(e) for e in res["errors"])
    assert all("do-not-leak" not in str(e) for e in res["errors"])


@pytest.mark.asyncio
async def test_rollback_exception_is_hard_error_without_raw_exception_text(tmp_path):
    orch = _SettlementOrchestrator(tmp_path, raises=True)
    with patch(
        "src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator",
        return_value=orch,
    ):
        res = await _finalize_node_impl(_settlement_state(), config={})

    assert orch._step_snapshot_id == "snap-h3"
    assert res["run"]["status"] == "failed"
    assert res["quality_report"]["settlement"] == "rollback_failed"
    assert res["quality_report"]["residual_files"]["paths"] == ["service.py"]
    assert any(str(e).startswith("settlement_rollback_failed") for e in res["errors"])
    assert all("api_key" not in str(e) for e in res["errors"])
    assert all("do-not-leak" not in str(e) for e in res["errors"])


@pytest.mark.asyncio
async def test_successful_rollback_reports_rolled_back_without_manifest(tmp_path):
    orch = _SettlementOrchestrator(
        tmp_path,
        rollback_result={
            "ok": True,
            "restored_files": ["service.py"],
            "restored_count": 1,
            "failed_files": [],
        },
    )
    with patch(
        "src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator",
        return_value=orch,
    ):
        res = await _finalize_node_impl(_settlement_state(), config={})

    assert orch._step_snapshot_id is None
    assert res["quality_report"]["settlement"] == "rolled_back"
    assert "residual_files" not in res["quality_report"]


@pytest.mark.asyncio
async def test_rollback_failure_outranks_cancellation_in_run_and_envelope(tmp_path):
    from src.core.orchestration.inference_loop_responses import _derive_run_status

    orch = _SettlementOrchestrator(tmp_path, raises=True)
    state = {**_settlement_state(), "run": {"status": "cancelled", "outcome": "cancelled"}}
    with patch("src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator", return_value=orch):
        result = await _finalize_node_impl(state, config={})
    assert result["run"]["status"] == "failed"
    assert _derive_run_status(result)[:2] == ("failed", "settlement_rollback_failed")


@pytest.mark.asyncio
async def test_rollback_failure_survives_reset_and_restart(tmp_path):
    from src.core.memory.session_store import get_session_store
    from src.core.orchestration.task_lifecycle import start_new_task_impl

    session_id = "sess-recovery"
    residual = tmp_path / "service.py"
    residual.write_text("unrecovered edit", encoding="utf-8")
    store = get_session_store(workdir=str(tmp_path))
    orch = _SettlementOrchestrator(
        tmp_path,
        rollback_result={
            "ok": False,
            "failed_files": [{"path": "service.py", "error": "denied"}],
        },
    )
    orch.session_id = session_id
    orch.session_store = store
    orch.msg_mgr = SimpleNamespace(messages=[])
    orch._session_read_files = set()
    orch._session_modified_files = set()
    orch._publish_git_status = lambda: None
    state = {
        **_settlement_state(),
        "session_id": session_id,
        "working_dir": str(tmp_path),
    }

    with patch("src.core.orchestration.graph.nodes.finalize_node._resolve_orchestrator", return_value=orch):
        result = await _finalize_node_impl(state, config={})

    assert result["quality_report"]["snapshot_id"] == "snap-h3"
    assert result["quality_report"]["residual_files"]["paths"] == ["service.py"]
    assert residual.read_text(encoding="utf-8") == "unrecovered edit"

    record = next(
        row for row in store.get_errors(session_id)
        if row["error_type"] == "settlement_rollback_failed"
    )
    assert record["context"]["snapshot_id"] == "snap-h3"
    assert record["context"]["residual_files"] == ["service.py"]

    start_new_task_impl(orch)
    assert orch._step_snapshot_id is None
    assert residual.exists()
    store.close()

    restarted = get_session_store(workdir=str(tmp_path))
    try:
        record = next(
            row for row in restarted.get_errors(session_id)
            if row["error_type"] == "settlement_rollback_failed"
        )
        assert record["context"]["snapshot_id"] == "snap-h3"
        assert record["context"]["residual_files"] == ["service.py"]
    finally:
        restarted.close()


def test_targeted_ruff_result_has_debt_receipt(tmp_path):
    from src.core.orchestration.graph.nodes.verification_helpers import run_targeted_ruff
    from src.core.orchestration.graph.validation_authority import ValidationDebtTracker

    workdir = tmp_path / "proj"
    workdir.mkdir()
    f = workdir / "a.py"
    f.write_text("x=1\n", encoding="utf-8")
    proc = SimpleNamespace(returncode=0, stdout="", stderr="")
    setattr(proc, "sandbox_enforced", True)
    with patch("src.tools.verification_tools._run_subprocess", return_value=proc), patch("shutil.which", return_value="ruff"):
        result = run_targeted_ruff([str(f)], workdir)
    assert result["command"].startswith("ruff check")
    assert result["sandbox_enforced"] is True
    tracker = ValidationDebtTracker(red_debt={result["command"]}, revision=1)
    tracker.mark_debt_paid_by_verifier({"linter": result}, started_at=1)
    assert tracker.unpaid_debt() == []


# ---------------------------------------------------------------------------
# H-4: streaming errors are explicit and never become empty successes
# ---------------------------------------------------------------------------


def _sse_line(payload: str) -> str:
    return f"data: {payload}\n\n"


_VALID_CHUNK = _sse_line(
    '{"choices":[{"delta":{"content":"partial"}}]}'
)


class _IterLinesResponse:
    def __init__(self, lines: Iterator[str]):
        self._lines = lines

    def iter_lines(self):
        return self._lines


def test_mid_stream_exception_is_explicit_error_and_redacted():
    def _lines():
        yield _VALID_CHUNK
        raise RuntimeError("token=SECRET_VALUE_123")

    result = consume_sse_stream(_IterLinesResponse(_lines()), model="test-model")

    assert str(result) == "partial"
    assert result.error is not None
    assert "SECRET_VALUE_123" not in result.error
    assert result.finish_reason == "error"


def test_malformed_json_data_line_is_an_error():
    result = consume_sse_stream(
        _IterLinesResponse(iter([_sse_line("{not json")])), model="test-model"
    )

    assert result.error is not None
    assert "malformed" in result.error.lower()
    assert result.finish_reason == "error"
    assert str(result) == ""


def test_truncated_stream_without_terminal_marker_is_an_error():
    result = consume_sse_stream(
        _IterLinesResponse(iter([_VALID_CHUNK])), model="test-model"
    )

    assert str(result) == "partial"
    assert result.error is not None
    assert "terminal marker" in result.error.lower()
    assert result.finish_reason == "error"


def test_finish_reason_does_not_replace_required_sse_terminal_marker():
    chunk = _sse_line('{"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}')
    result = consume_sse_stream(_IterLinesResponse(iter([chunk])), model="test-model")
    assert str(result) == "ok"
    assert "terminal marker" in result.error
    assert result.finish_reason == "error"


def test_clean_stream_has_no_error():
    result = consume_sse_stream(
        _IterLinesResponse(iter([_VALID_CHUNK, _sse_line("[DONE]")])),
        model="test-model",
    )

    assert str(result) == "partial"
    assert result.error is None
    assert result.finish_reason != "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["sse", "generator"])
async def test_interruption_at_runtime_preserves_only_display_text(protocol):
    if protocol == "sse":
        raw = _IterLinesResponse(iter([_VALID_CHUNK, _sse_line('{"error":{"message":"fixture"}}'), _sse_line("[DONE]")]))
    else:
        # Generic interruption trigger: an error chunk.  The provider-specific
        # done:true terminal died with the native-ollama branch; a cleanly
        # exhausted generator is a success (pinned by
        # test_generator_stream_without_done_flag_still_succeeds), so the
        # interruption must be signalled, not inferred from exhaustion.
        raw = iter([{"message": {"content": "partial", "tool_calls": [{}]}}, {"error": "fixture"}])
    async def run(_loop, _executor, fn):
        return fn()
    result = await call_adapter_with_fallbacks(
        adapter=SimpleNamespace(name=protocol, chat=lambda *a, **kw: raw),
        messages=[], model="fixture", stream=True, format_json=False, call_extra_args={},
        run_with_correlation=run, consume_sse_stream=consume_sse_stream,
    )
    assert result["ok"] is False and result["error"]
    assert result["text"] == "partial" and result["finish_reason"] == "error"
    assert result["choices"] == []


def test_generator_stream_exception_is_failure_with_redacted_error():
    from src.core.inference.streaming import consume_generator_stream

    def _chunks():
        yield {"response": "partial"}
        raise RuntimeError("token=SECRET_VALUE_123")

    result = consume_generator_stream(_chunks(), model="test-model", provider="llama_server")

    assert result["ok"] is False
    assert result["streamed"] is True
    assert "SECRET_VALUE_123" not in result["error"]


@pytest.mark.asyncio
async def test_runtime_call_maps_stream_error_to_failure_result():
    class _Adapter:
        def chat(self, messages, model=None, stream=False, format_json=False, **kwargs):
            return _IterLinesResponse(iter([_VALID_CHUNK]))

    async def _run(_loop, _executor, fn):
        return fn()

    def _consume(_response, _model):
        return StreamedTurnText("partial", error="stream failed", finish_reason="error")

    result = await call_adapter_with_fallbacks(
        adapter=_Adapter(),
        messages=[{"role": "user", "content": "hello"}],
        model=None,
        stream=True,
        format_json=False,
        call_extra_args={},
        run_with_correlation=_run,
        consume_sse_stream=_consume,
    )

    assert result["ok"] is False
    assert result["error"] == "stream failed"
    assert result["text"] == "partial"
    assert result["streamed"] is True


def test_stream_error_preserves_target_metadata():
    from src.core.inference.runtime_call import _stream_turn_result

    result = _stream_turn_result(
        {"ok": True, "provider": "openai", "model": "gpt-test", "latency": 1.2, "usage": {"prompt_tokens": 1}},
        StreamedTurnText("partial", error="boom", finish_reason="error", usage={"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}),
        always_populate_choices=False,
    )
    assert result["ok"] is False
    assert result["provider"] == "openai"
    assert result["model"] == "gpt-test"
    assert result["latency"] == 1.2
    assert result["prompt_tokens"] == 2
    assert result["total_tokens"] == 5


def test_generator_stream_without_done_flag_still_succeeds():
    from src.core.inference.streaming import consume_generator_stream

    res = consume_generator_stream(iter([{"response": "ok"}]), model="m", provider="custom")
    assert res["ok"] is True
    assert res["text"] == "ok"
