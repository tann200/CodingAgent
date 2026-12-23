"""Regression tests for Phase 3 orchestration, verification reuse, quota, and tool bounds."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


class TestOrchestrationGuardsAndCancellation:
    def test_approval_and_compact_nodes_honor_cancel_event_at_entry(self) -> None:
        from src.core.orchestration.graph.nodes.approval_node import _approval_node_impl
        from src.core.orchestration.graph.nodes.compact_node import _compact_node_impl

        cancel = threading.Event()
        cancel.set()

        app_res = asyncio.run(
            _approval_node_impl({"run": {}, "cancel_event": cancel, "pending_action": {"name": "write_file", "arguments": {}, "digest": "x"}}, {})
        )
        assert app_res["run"]["status"] == "cancelled"
        assert app_res["run"]["outcome"] == "cancelled"

        cmp_res = asyncio.run(
            _compact_node_impl({"run": {}, "cancel_event": cancel, "history": []}, {})
        )
        assert cmp_res["run"]["status"] == "cancelled"
        assert cmp_res["run"]["outcome"] == "cancelled"
        assert cmp_res["_should_distill"] is False

    def test_polite_readonly_prefix_and_ab_oscillation_repeat_block(self) -> None:
        from src.core.orchestration.graph.completion_contract import TaskType, classify_task
        from src.core.orchestration.graph.nodes.frontier_repeat_guard import (
            check_repeat_block,
            update_failed_signature,
        )

        assert classify_task("Please explain how update_cache writes to disk") in (
            TaskType.READ_ONLY,
            TaskType.INFORMATIONAL,
        )
        assert classify_task("Fix the bug in parser.py and explain why it failed") == TaskType.MUTATING

        ring: list[str] = []
        update_failed_signature(ring, False, True, "bash:sigA", {"ok": False, "error": "err A"})
        update_failed_signature(ring, False, True, "bash:sigB", {"ok": False, "error": "err B"})
        # Oscillating back to sigA must be caught even though sigB ran in between
        blocked = check_repeat_block(ring, "bash:sigA", "bash")
        assert blocked is not None and blocked["ok"] is False
        assert "Blocked identical repeat" in blocked["error"]

    def test_repeat_replan_trigger_parses_signature_entries(self) -> None:
        # Regression: frontier_loop_node used to call int() on raw
        # "sig<US>err<US>count" entries of last_failed_sig, crashing the graph
        # with ValueError as soon as repeated failing calls accumulated.
        from src.core.orchestration.graph.nodes.frontier_repeat_guard import (
            check_repeat_block,
            max_repeat_count,
            update_failed_signature,
        )

        ring: list[str] = []
        update_failed_signature(
            ring, False, True, "write_file:abc", {"ok": False, "error": "must read first"}
        )
        # Fresh entries carry count 0; nothing is "most repeated" yet.
        assert max_repeat_count(ring) == (0, "", "")
        for _ in range(3):
            blocked = check_repeat_block(ring, "write_file:abc", "write_file")
            assert blocked is not None
            update_failed_signature(
                ring, True, True, "write_file:abc", {"ok": False, "error": "must read first"}
            )
        cnt, sig, err = max_repeat_count(ring)
        assert cnt >= 3
        assert sig == "write_file:abc"
        assert err == "must read first"
        # The old code path (int(entry)) would raise on every one of these:
        for entry in list(ring) + ["no-separator", "a\x1fb\x1fnotdigit"]:
            with pytest.raises(ValueError):
                int(entry)
        # Malformed input must not raise inside the helper.
        assert max_repeat_count(None) == (0, "", "")
        assert max_repeat_count(["no-separator"]) == (0, "", "")
        assert max_repeat_count(["a\x1fb\x1fnotdigit"]) == (0, "", "")
        # The call-site helper used by frontier_loop_node must build the
        # replan message without raising, and stay silent below threshold.
        from src.core.orchestration.graph.nodes.frontier_repeat_guard import (
            repeat_replan_trigger,
        )

        assert repeat_replan_trigger(None, "write_file") is None
        assert repeat_replan_trigger([], "write_file") is None
        fresh: list[str] = []
        update_failed_signature(
            fresh, False, True, "read_file:x", {"ok": False, "error": "e"}
        )
        assert repeat_replan_trigger(fresh, "read_file") is None
        msg = repeat_replan_trigger(ring, "write_file")
        assert msg is not None
        assert "Blocked identical repeat" in msg
        assert "write_file:abc" in msg
        assert "must read first" in msg


class TestVerificationReuseAndStartupOverhead:
    def test_validation_debt_tracks_and_invalidates_confirmed_pytest_pass(self, tmp_path: Path) -> None:
        from src.core.orchestration.graph.validation_authority import ValidationDebtTracker

        # The validation-key pipeline normalizes commands with POSIX shlex,
        # which eats backslashes in unquoted Windows absolute paths. Forward
        # slashes are identical to str(tmp_path) on POSIX and survive shlex
        # on Windows, so the receipt keys match on both platforms.
        wd = tmp_path.as_posix()

        tracker = ValidationDebtTracker()
        tracker.record_mutation()
        assert tracker.has_confirmed_pytest_pass(workdir=wd) is False

        # Unconfined run must NOT qualify
        tracker.record_command(
            f"pytest -v {wd}",
            passed=True,
            exit_code=0,
            sandbox_enforced=False,
            started_at=tracker.revision,
        )
        assert tracker.has_confirmed_pytest_pass(workdir=wd) is False

        # Sandbox-enforced confirmed pass at current revision qualifies
        tracker.record_command(
            f"pytest -v {wd}",
            passed=True,
            exit_code=0,
            sandbox_enforced=True,
            started_at=tracker.revision,
        )
        assert tracker.has_confirmed_pytest_pass(workdir=wd) is True

        # Any subsequent edit immediately invalidates receipt reuse
        tracker.record_mutation()
        assert tracker.has_confirmed_pytest_pass(workdir=wd) is False

    def test_prepare_system_prompt_skips_dead_build_runtime_context(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.core.orchestration import instruction_loader
        from src.core.orchestration.inference_loop_state import prepare_system_prompt

        called = {"flag": False}

        def _boom(*_a, **_kw):
            called["flag"] = True
            return "ctx"

        monkeypatch.setattr(instruction_loader, "build_runtime_context", _boom)
        orch = SimpleNamespace(working_dir=str(tmp_path), msg_mgr=MagicMock())
        out = prepare_system_prompt(
            orch=orch,
            system_prompt_name="operational",
            load_system_prompt=lambda _n: "Base prompt",
        )
        assert out == "Base prompt"
        assert called["flag"] is False


class TestContextQuotaBoundsReadFileAndLspGating:
    def test_reduce_tool_result_bounds_oversized_lists(self) -> None:
        from src.core.orchestration.tool_output_reducer import reduce_tool_result

        big_list = [f"src/mod_{i}.py" for i in range(250)]
        reduced = reduce_tool_result({"status": "ok", "files": big_list}, tool_name="glob")
        assert len(reduced["files"]) == 101
        assert "150 more items omitted" in reduced["files"][-1]

    def test_read_file_caps_large_slice_and_filters_secret_dir_entries(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.tools import _file_io

        (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
        (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
        dir_res = _file_io.read_file(".", workdir=tmp_path)
        assert dir_res["status"] == "ok" and ".env" not in dir_res["content"]
        assert "ok.py" in dir_res["content"]

        big = tmp_path / "big.txt"
        big.write_text("a" * 500 + "\n" + "b" * 500 + "\n", encoding="utf-8")
        monkeypatch.setattr(_file_io, "_READ_FILE_MAX_CHARS", 200)
        slice_res = _file_io.read_file("big.txt", start_line=1, end_line=10, workdir=tmp_path)
        assert slice_res["status"] == "ok"
        assert slice_res.get("truncated") is True
        assert "slice truncated" in slice_res["content"]

    def test_find_symbol_works_via_ast_fallback_without_repo_index(self, tmp_path: Path) -> None:
        from src.tools.repo_read_tools import find_symbol

        (tmp_path / "calc.py").write_text("def compute_tax(x):\n    return x * 0.2\n", encoding="utf-8")
        res = find_symbol("compute_tax", str(tmp_path))
        assert res["status"] == "ok"
        assert res.get("source") == "ast_fallback"
        assert any(r["symbol_name"] == "compute_tax" and r["file_path"] == "calc.py" for r in res["results"])

    def test_lsp_availability_is_language_aware(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.core.indexing import lsp_manager

        monkeypatch.setattr(
            lsp_manager,
            "_load_server_config",
            lambda: {"rust": {"cmd": ["rust-analyzer"]}},
        )
        monkeypatch.setattr(lsp_manager, "_find_cmd", lambda entry: entry.get("cmd"))

        # Python-only repo with only rust-analyzer installed -> False
        (tmp_path / "app.py").write_text("print(1)\n", encoding="utf-8")
        assert lsp_manager.has_available_server_for_workspace(tmp_path) is False

        # Adding a Rust file enables LSP
        (tmp_path / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
        assert lsp_manager.has_available_server_for_workspace(tmp_path) is True
