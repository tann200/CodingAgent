"""FA26-7: the envelope `ok` and the result `status` — consistent? No.

A failed tool returns `ok: true` around `status: error`: the pipeline
wraps every result that is not "rejected" as {"ok": True, "result": res}
(post_hooks._run_post_execution), even when res says {"status": "error"}.

The ticket's rule: first list who reads `ok` today; if more than ten
places depend on it, write that down and leave it.

The list (2026-12-29, this repo): 69 bare reads of an `ok` key —
``.get("ok")`` or ``["ok"]``, no default — across 41 files in src/ and
tui/; 55 of those lines sit in the orchestration graph and the TUI, the
heaviest consumers of tool results.  More than ten places depend on it,
so the shape is LEFT AS IT IS and pinned here.  Readers that need the
truth check `status` beside `ok` (loop_guards and degenerate_governor
check both); changing `ok` to False on status error would move those 55
lines at once — that is a ticket of its own.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from src.core.orchestration.graph.runtime_policy import NANO_RUNTIME_POLICY
from src.core.orchestration.tool_execution_pipeline import execute_tool_impl
from src.tools._registry import build_registry


def _orch(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        tool_registry=build_registry(working_dir=str(tmp_path)),
        _dry_run=False,
        _runtime_policy=NANO_RUNTIME_POLICY,
        _normalize_tool_result=lambda r: r,
        _get_tool_timeout=lambda name: 10.0,
        event_bus=MagicMock(),
        session_store=None,
        active_role="operational",
        working_dir=tmp_path,
        _session_read_files=set(),
        _session_modified_files=set(),
        _usage_buffer={},
        cost_tracker=MagicMock(),
        _append_execution_trace=lambda e: None,
        _normalize_args=lambda a: a,
        _sync_session_state=lambda: None,
    )


def test_a_failed_tool_is_wrapped_ok_true_and_pinned(tmp_path: Path) -> None:
    """FA26-7 left as it is by the ticket's rule (>10 readers of `ok`)."""
    orch = _orch(tmp_path)
    orch.tool_registry.register(
        "fails_on_purpose",
        lambda **_kw: {"status": "error", "error": "boom"},
        side_effects=[],
    )
    res = execute_tool_impl(orch, {"name": "fails_on_purpose", "arguments": {}})
    # The lie, pinned: the envelope says ok, the result says error.
    assert res["ok"] is True
    assert res["result"]["status"] == "error"
    assert res["result"]["error"] == "boom"


def test_a_successful_tool_is_wrapped_ok_true(tmp_path: Path) -> None:
    orch = _orch(tmp_path)
    orch.tool_registry.register(
        "succeeds_on_purpose", lambda **_kw: {"status": "ok"}, side_effects=[]
    )
    res = execute_tool_impl(orch, {"name": "succeeds_on_purpose", "arguments": {}})
    assert res["ok"] is True
    assert res["result"]["status"] == "ok"


def test_a_rejected_tool_is_wrapped_ok_false(tmp_path: Path) -> None:
    """The one failure the envelope tells the truth about."""
    orch = _orch(tmp_path)
    orch.tool_registry.register(
        "rejects_on_purpose",
        lambda **_kw: {"status": "rejected", "error": "no"},
        side_effects=[],
    )
    res = execute_tool_impl(orch, {"name": "rejects_on_purpose", "arguments": {}})
    assert res["ok"] is False
    assert res["error"] == "no"
