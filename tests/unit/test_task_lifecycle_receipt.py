"""Tests for Deliverable 4: monotonic lifecycle clocks, terminal receipts, cancellation, and fast exit."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from textual.widgets import Collapsible, Static

from src.cli.headless_runner import run_headless
from src.cli.headless_stream import classify_headless_status
from src.core.orchestration.graph.nodes import frontier_loop_node as fl_mod
from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker
from src.core.orchestration.task_receipt import (
    TaskLifecycleClock,
    build_task_receipt,
    classify_terminal_outcome,
    format_lifecycle_status_line,
)


def test_stale_tests_missing_checks_and_rollback_failure_never_show_success() -> None:
    # 1. Stale tests (verified_revision < edit_revision) -> blocked
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "passed", "checks": {"tests": "passed"}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
            final_state={"edit_revision": 2, "verified_revision": 1},
        )
        == "blocked"
    )

    # 2. Unpaid red->green validation debt -> blocked
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "passed", "checks": {"tests": "passed"}, "modified_file_count": 1, "validation_debt": "outstanding", "settlement": "commit_requested"},
        )
        == "blocked"
    )

    # 3. Missing checks on modified files -> blocked
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "not_run", "checks": {}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
        )
        == "blocked"
    )

    # 4. Rollback failure -> recovery-required (even if status says completed or cancelled!)
    for env in (
        {"ok": True, "status": "completed"},
        {"ok": False, "status": "cancelled", "cancelled": True},
    ):
        outcome = classify_terminal_outcome(
            env,
            quality_report={
                "verification": "failed",
                "checks": {"tests": "failed"},
                "modified_file_count": 1,
                "validation_debt": "outstanding",
                "settlement": "rollback_failed",
                "residual_files": {"count": 1, "paths": ["app.py"]},
            },
        )
        assert outcome == "recovery-required"

    # 5. Clean verified & settled edit -> success
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "passed", "checks": {"tests": "passed"}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
            final_state={"edit_revision": 1, "verified_revision": 1},
        )
        == "success"
    )

    # 6. Partial verification where tests passed and optional checks were skipped -> success
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "partial", "checks": {"tests": "passed", "syntax": "skipped"}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
            final_state={"edit_revision": 1, "verified_revision": 1},
        )
        == "success"
    )

    # 7. Partial verification with no passing check or unknown check -> blocked
    assert (
        classify_terminal_outcome(
            {"ok": True, "status": "completed"},
            quality_report={"verification": "partial", "checks": {"tests": "unknown", "syntax": "skipped"}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
        )
        == "blocked"
    )


@pytest.mark.asyncio
async def test_cli_and_textual_agree_on_all_four_terminal_outcomes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.core.inference.provider_manager import ProviderManager as _PM
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.bus import TaskReceiptEvent

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(_PM, "probe_providers", lambda self, providers=None: None)

    cases = [
        (
            "success",
            0,
            "complete",
            {
                "ok": True,
                "status": "completed",
                "assistant_message": "Fixed.",
                "quality_report": {
                    "verification": "passed",
                    "checks": {"tests": "passed"},
                    "modified_file_count": 1,
                    "validation_debt": "clear",
                    "settlement": "commit_requested",
                },
            },
        ),
        (
            "blocked",
            1,
            "failed",
            {
                "ok": False,
                "status": "failed",
                "error": "tests failed",
                "assistant_message": "",
                "quality_report": {
                    "verification": "failed",
                    "checks": {"tests": "failed"},
                    "modified_file_count": 1,
                    "validation_debt": "outstanding",
                    "settlement": "rolled_back",
                },
            },
        ),
        (
            "cancelled",
            130,
            "aborted",
            {
                "ok": False,
                "status": "cancelled",
                "cancelled": True,
                "assistant_message": "",
                "quality_report": {
                    "verification": "interrupted",
                    "checks": {},
                    "modified_file_count": 0,
                    "validation_debt": "not_checked",
                    "settlement": "rolled_back",
                },
            },
        ),
        (
            "recovery-required",
            1,
            "failed",
            {
                "ok": False,
                "status": "failed",
                "error": "settlement_rollback_failed",
                "assistant_message": "",
                "quality_report": {
                    "verification": "failed",
                    "checks": {"tests": "failed"},
                    "modified_file_count": 1,
                    "validation_debt": "outstanding",
                    "settlement": "rollback_failed",
                    "residual_files": {"count": 1, "paths": ["broken.py"]},
                },
            },
        ),
    ]

    # 1. Verify CLI headless outputs across all 4 terminal outcomes
    cli_outcomes: list[str] = []
    for seq, (expected_outcome, expected_rc, expected_headless, fake_result) in enumerate(cases, start=1):
        class FakeOrch:
            def __init__(self, **_kwargs):
                self.event_bus = SimpleNamespace(publish_typed=lambda *a, **k: None, subscribe=lambda *a, **k: None)
                self._current_task_id = f"task-{seq}"
                self._lifecycle_clock = TaskLifecycleClock(task_id=f"task-{seq}", run_seq=seq)

            def run_agent_once(self, **_kwargs):
                return dict(fake_result)

            def close(self):
                pass

        with patch("src.core.orchestration.orchestrator.Orchestrator", FakeOrch):
            rc = run_headless(task="run", output_format="json", workdir=str(tmp_path))
        cli_payload = json.loads(capsys.readouterr().out)
        assert rc == expected_rc
        assert classify_headless_status(fake_result) == expected_headless
        assert cli_payload["outcome"] == expected_outcome
        assert cli_payload["receipt"]["outcome"] == expected_outcome
        assert cli_payload["receipt"]["timings"]["shutdown_ms"] is not None
        cli_outcomes.append(cli_payload["receipt"]["outcome"])

    # 2. Verify Textual AgentApp receipt matches CLI on all 4 terminal outcomes
    tui_outcomes: list[str] = []
    app = AgentApp(working_dir=tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        for seq, (expected_outcome, _rc, _hl, fake_result) in enumerate(cases, start=1):
            receipt = build_task_receipt(result=fake_result, task_id=f"task-{seq}", run_seq=seq)
            app.post_message(TaskReceiptEvent(receipt=receipt, run_seq=seq))
            await pilot.pause()
            assert app._latest_receipt["outcome"] == expected_outcome
            tui_outcomes.append(app._latest_receipt["outcome"])

    assert cli_outcomes == tui_outcomes == ["success", "blocked", "cancelled", "recovery-required"]


@pytest.mark.asyncio
async def test_fake_stalled_provider_is_cancellable_promptly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancel_event = threading.Event()
    clock = TaskLifecycleClock(task_id="stall-1", run_seq=1)
    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        cancel_event=cancel_event,
        _lifecycle_clock=clock,
        event_bus=None,
        _session_modified_files=set(),
        get_provider_capabilities=lambda: {"provider_name": "llama_server", "model": "qwen3.5:9b", "supports_native_tools": True},
        tool_registry=SimpleNamespace(get_openai_functions=lambda **kw: []),
    )

    model_entered = asyncio.Event()

    async def stalled_call_model(**_kwargs):
        model_entered.set()
        await asyncio.sleep(60.0)
        return {"choices": [{"message": {"content": "too late"}}]}

    monkeypatch.setattr(fl_mod, "call_model", stalled_call_model)

    async def _cancel_soon() -> None:
        # Synchronize on the model call actually being in flight instead of a
        # fixed delay: turn preparation can exceed any fixed sleep on slower
        # platforms (Windows first-call overhead ~0.2s), and a fixed-delay
        # cancel would trip the loop's pre-call cancellation check and never
        # reach the provider — leaving model_call_count at 0.
        await model_entered.wait()
        cancel_event.set()

    t0 = time.perf_counter()
    canceller = asyncio.create_task(_cancel_soon())
    try:
        out = await fl_mod.frontier_loop_node(
            {
                "task": "Fix stalled task",
                "working_dir": str(tmp_path),
                "history": [],
                "cancel_event": cancel_event,
                "model_tier": "compact",
            },
            {"configurable": {"orchestrator": orch}},
        )
    finally:
        await canceller
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0
    assert out["run"]["status"] == "cancelled"
    assert out["run"]["outcome"] == "cancelled"
    timings = clock.to_timings_dict()
    assert timings["model_call_count"] == 1


@pytest.mark.asyncio
async def test_satisfied_verified_contract_skips_summary_only_model_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "calculator.py"
    target.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

    clock = TaskLifecycleClock(task_id="fast-1", run_seq=1)
    orch = SimpleNamespace(
        working_dir=str(tmp_path),
        cancel_event=threading.Event(),
        _lifecycle_clock=clock,
        event_bus=None,
        _session_modified_files=set(),
        get_provider_capabilities=lambda: {
            "provider_name": "llama_server",
            "model": "qwen3.5:9b",
            "supports_native_tools": True,
        },
        tool_registry=SimpleNamespace(get_openai_functions=lambda **kw: [
            {"type": "function", "function": {"name": "edit_file_atomic", "parameters": {"type": "object", "properties": {}}}},
            {"type": "function", "function": {"name": "run_tests", "parameters": {"type": "object", "properties": {}}}},
        ]),
    )
    debt = get_or_create_debt_tracker(orch)

    llm_calls = 0

    async def scripted_call_model(**_kwargs):
        nonlocal llm_calls
        llm_calls += 1
        if llm_calls == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc1",
                                    "type": "function",
                                    "function": {
                                        "name": "edit_file_atomic",
                                        "arguments": json.dumps({"path": "calculator.py"}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        if llm_calls == 2:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tc2",
                                    "type": "function",
                                    "function": {
                                        "name": "run_tests",
                                        "arguments": json.dumps({}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        raise AssertionError("Unexpected summary-only 3rd model turn after verified pass!")

    async def scripted_dispatch(tool_calls, history, state, orchestrator, *args, **kwargs):
        tc = tool_calls[0]
        name = tc["function"]["name"]
        tool_call_count = kwargs.get("tool_call_count", 0) + 1
        if name == "edit_file_atomic":
            target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            orchestrator._session_modified_files.add("calculator.py")
            debt.record_mutation()
            out_args = kwargs.get("last_tool_args_out")
            if isinstance(out_args, dict):
                out_args["path"] = "calculator.py"
            return history, tool_call_count, {"ok": True, "result": {"status": "ok", "path": "calculator.py"}}, "edit_file_atomic", []
        debt.record_command("pytest", passed=True, exit_code=0, sandbox_enforced=True)
        return history, tool_call_count, {"ok": True, "result": {"status": "ok", "returncode": 0}}, "run_tests", []

    monkeypatch.setattr(fl_mod, "call_model", scripted_call_model)
    monkeypatch.setattr(fl_mod, "_dispatch_tool_calls", scripted_dispatch)

    t0 = time.perf_counter()
    out = await fl_mod.frontier_loop_node(
        {
            "task": "Fix add in calculator.py so pytest passes",
            "working_dir": str(tmp_path),
            "history": [],
            "model_tier": "compact",
        },
        {"configurable": {"orchestrator": orch}},
    )
    elapsed = time.perf_counter() - t0

    assert llm_calls == 2  # No summary-only 3rd model turn!
    assert out["last_result"]["fast_verified_exit"] is True
    assert out["run"]["outcome"] == "verify"
    assert elapsed < 2.0
    timings = clock.to_timings_dict()
    assert timings["model_call_count"] == 2
    assert timings["last_edit_offset_ms"] is not None
    # Monotonic clock itself never writes timings or execution traces to disk
    assert not (tmp_path / ".codingAgent" / "timings.json").exists()
    assert not (tmp_path / ".codingAgent" / "execution_trace.json").exists()


@pytest.mark.asyncio
async def test_late_event_from_previous_task_cannot_overwrite_tui_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.inference.provider_manager import ProviderManager as _PM
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.bus import TaskLifecycleEvent, TaskReceiptEvent
    from tui.tui_src.ui.components.task_receipt import TaskReceiptCard

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(_PM, "probe_providers", lambda self, providers=None: None)

    receipt_new = build_task_receipt(
        result={
            "ok": True,
            "status": "completed",
            "quality_report": {
                "verification": "passed",
                "checks": {"tests": "passed", "syntax": "passed"},
                "modified_file_count": 1,
                "validation_debt": "clear",
                "settlement": "commit_requested",
            },
        },
        final_state={"modified_files": ["calculator.py"]},
        task_id="task-2",
        run_seq=2,
    )
    receipt_stale = build_task_receipt(
        result={
            "ok": False,
            "status": "failed",
            "error": "stale failure from task 1",
            "quality_report": {
                "verification": "failed",
                "checks": {"tests": "failed"},
                "modified_file_count": 1,
                "validation_debt": "outstanding",
                "settlement": "rolled_back",
            },
        },
        task_id="task-1",
        run_seq=1,
    )

    app = AgentApp(working_dir=tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        # Newer task 2 finishes cleanly
        app.post_message(
            TaskLifecycleEvent(
                phase="success",
                elapsed_ms=420.0,
                last_progress=receipt_new["summary_line"],
                action="Ready",
                run_seq=2,
            )
        )
        app.post_message(TaskReceiptEvent(receipt=receipt_new, run_seq=2))
        await pilot.pause()

        # Late stale events arrive from previous task 1 -> MUST be ignored
        app.post_message(
            TaskLifecycleEvent(
                phase="blocked",
                elapsed_ms=9999.0,
                last_progress="stale task 1",
                action="Review receipt and retry",
                run_seq=1,
            )
        )
        app.post_message(TaskReceiptEvent(receipt=receipt_stale, run_seq=1))
        await pilot.pause()

        assert app._latest_receipt["run_seq"] == 2
        assert app._latest_receipt["outcome"] == "success"
        cards = list(app.query(TaskReceiptCard))
        assert len(cards) == 1
        assert cards[0].receipt["run_seq"] == 2
        # Expandable evidence collapsible exists and renders check details
        collapsibles = list(cards[0].query(Collapsible))
        assert len(collapsibles) == 1
        status_text = str(app.query_one("#sb_task_status", Static).render())
        assert "Phase: success" in status_text
        assert "stale task 1" not in status_text


def test_format_lifecycle_status_line_plain_text() -> None:
    line = format_lifecycle_status_line(
        phase="verifying",
        elapsed_ms=1400.0,
        last_progress="edited calculator.py",
    )
    assert line == "Phase: verifying | 1.4s | Last: edited calculator.py | Action: Esc to cancel"
