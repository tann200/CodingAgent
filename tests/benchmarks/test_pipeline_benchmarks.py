"""
P4-3: Pipeline benchmark tests.

All benchmarks use mocked LLM backends so they can run in CI without a
live provider. The goal is to catch regressions in orchestration overhead
(context building, state transitions, tool dispatch) rather than LLM speed.

Timing thresholds are deliberately generous to avoid flakiness in slow CI
environments (GitHub Actions). They serve as regression guards, not SLAs.
"""

# ruff: noqa: E501
from __future__ import annotations

import asyncio
import json
import time
import tempfile
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_workdir(tmp_path: Path) -> Path:
    (tmp_path / ".codingAgent").mkdir(exist_ok=True)
    (tmp_path / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    return tmp_path


def _make_orchestrator(workdir: Path) -> Any:
    from src.core.orchestration.orchestrator import Orchestrator
    return Orchestrator(working_dir=str(workdir), allow_external_working_dir=True)


# ---------------------------------------------------------------------------
# Benchmark 1: Orchestrator tool dispatch overhead
# ---------------------------------------------------------------------------


class TestToolDispatchBenchmark:
    """Measure per-call overhead of execute_tool (no LLM involved)."""

    def test_read_file_dispatch_latency(self, tmp_path: Path):
        """read_file dispatch must complete under 200 ms for an existing file."""
        workdir = _make_workdir(tmp_path)
        orch = _make_orchestrator(workdir)
        try:
            start = time.perf_counter()
            for _ in range(10):
                orch.execute_tool({"name": "read_file", "arguments": {"path": "main.py"}})
            elapsed_ms = (time.perf_counter() - start) * 1000 / 10
        finally:
            orch.close()

        assert elapsed_ms < 200, f"read_file dispatch too slow: {elapsed_ms:.1f} ms/call"

    def test_unknown_tool_dispatch_latency(self, tmp_path: Path):
        """Unknown-tool error path must return under 50 ms."""
        workdir = _make_workdir(tmp_path)
        orch = _make_orchestrator(workdir)
        try:
            start = time.perf_counter()
            for _ in range(20):
                orch.execute_tool({"name": "nonexistent_tool", "arguments": {}})
            elapsed_ms = (time.perf_counter() - start) * 1000 / 20
        finally:
            orch.close()

        assert elapsed_ms < 50, f"Unknown-tool dispatch too slow: {elapsed_ms:.1f} ms/call"

    def test_read_before_write_check_latency(self, tmp_path: Path):
        """Read-before-write enforcement must add less than 50 ms overhead per call."""
        workdir = _make_workdir(tmp_path)
        orch = _make_orchestrator(workdir)
        try:
            start = time.perf_counter()
            for _ in range(50):
                orch.execute_tool(
                    {
                        "name": "edit_file_atomic",
                        "arguments": {"path": "main.py", "old_text": "pass", "new_text": "return 1"},
                    }
                )
            elapsed_ms = (time.perf_counter() - start) * 1000 / 50
        finally:
            orch.close()

        assert elapsed_ms < 50, f"Read-before-write check too slow: {elapsed_ms:.1f} ms/call"


# ---------------------------------------------------------------------------
# Benchmark 3: Token efficiency & parallel wave dispatch latency
# ---------------------------------------------------------------------------


class TestTokenEfficiencyAndParallelWavesBenchmark:
    """Benchmark token footprint reduction and parallel wave dispatch speed."""

    def test_compact_vs_frontier_toolset_token_efficiency(self, tmp_path: Path):
        """compact-flat (10 tools) must reduce tool schema size by >= 40% vs frontier-flat (17 tools)."""
        workdir = _make_workdir(tmp_path)
        (workdir / ".git").mkdir()
        orch = _make_orchestrator(workdir)

        from src.core.orchestration.graph.runtime_policy import (
            COMPACT_RUNTIME_POLICY,
            FRONTIER_RUNTIME_POLICY,
            resolve_effective_tool_schemas,
        )

        compact_schemas = resolve_effective_tool_schemas(orch, COMPACT_RUNTIME_POLICY)
        frontier_schemas = resolve_effective_tool_schemas(orch, FRONTIER_RUNTIME_POLICY)

        assert len(compact_schemas) <= COMPACT_RUNTIME_POLICY.tool_limit, (
            f"Expected <= {COMPACT_RUNTIME_POLICY.tool_limit} tools for compact-flat, got {len(compact_schemas)}"
        )
        assert 14 <= len(frontier_schemas) <= FRONTIER_RUNTIME_POLICY.tool_limit, (
            f"Expected 14..{FRONTIER_RUNTIME_POLICY.tool_limit} tools for frontier-flat, got {len(frontier_schemas)}"
        )

        compact_bytes = len(json.dumps(compact_schemas))
        frontier_bytes = len(json.dumps(frontier_schemas))
        reduction_ratio = 1.0 - (compact_bytes / frontier_bytes)

        # Must save at least 40% tool schema footprint on compact vs frontier models
        assert reduction_ratio >= 0.40, f"Expected >= 40% reduction, achieved {reduction_ratio * 100:.1f}%"

    @pytest.mark.asyncio
    async def test_parallel_read_wave_dispatch_latency(self, tmp_path: Path):
        """Parallel wave partition and concurrent execution must complete in under 100 ms for 3 reads."""
        workdir = _make_workdir(tmp_path)
        orch = _make_orchestrator(workdir)
        try:
            for i in range(3):
                (workdir / f"bench_{i}.py").write_text(f"def foo_{i}(): return {i}\n")

            from src.core.orchestration.graph.nodes.frontier_dispatch import (
                execute_raw_tool,
                normalize_tool_calls_with_ids,
                partition_tool_call_waves,
            )

            raw_calls = [
                {"function": {"name": "read_file", "arguments": json.dumps({"path": f"bench_{i}.py"})}}
                for i in range(3)
            ]
            norm = normalize_tool_calls_with_ids(raw_calls, turn_index=1)
            waves = partition_tool_call_waves(norm, orch, max_parallel_reads=3)

            assert len(waves) == 1
            is_parallel, wave_items = waves[0]
            assert is_parallel is True
            assert len(wave_items) == 3

            start = time.perf_counter()
            results = await asyncio.gather(*[
                execute_raw_tool(orch, {"name": t_name, "arguments": t_args}, model_tier="medium", run_async=True)
                for (_cid, t_name, t_args, _otc) in wave_items
            ])
            elapsed_ms = (time.perf_counter() - start) * 1000
        finally:
            orch.close()

        assert len(results) == 3
        for res in results:
            assert res.get("ok") is True or res.get("status") == "ok"
        assert elapsed_ms < 100, f"Parallel read wave too slow: {elapsed_ms:.1f} ms"

    def test_evaluation_cli_list_scenarios_smoke(self, capsys):
        """CLI runner 'list' must output available evaluation scenarios without error."""
        from src.core.evaluation.cli import main

        ret = main(["list"])
        assert ret == 0
        captured = capsys.readouterr()
        assert "scenarios" in captured.out

