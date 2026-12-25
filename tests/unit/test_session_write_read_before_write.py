"""Regression: read-before-write must recognize files the session itself wrote.

Faceoff evidence 2026-12-26 (click-3362 CA cell, qwen4 full suite): the agent
created ``repro_check_env.py`` with write_file, then a subsequent write to the
same file was blocked — "You must read ... before writing to it" — even though
the session had produced the current bytes itself moments earlier.  The fix:
the pipeline guard (``pipeline.read_before_write._check_read_before_write``)
and the tool-level guardrail (``tools.guardrails.check_read_before_write``)
treat ``orch._session_modified_files`` as known content.  Fail-closed behavior
for files the session neither read nor wrote is preserved by the control
tests below.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any


def _orch_stub(tmp_path: Path, *, read: Any = (), written: Any = ()) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(tmp_path),
        _session_read_files=set(read),
        _session_modified_files=set(written),
    )


class TestPreflightSessionWriteAwareness:
    def test_session_written_file_does_not_require_read(self, tmp_path: Path) -> None:
        from src.core.orchestration.orchestrator import WRITE_TOOLS_REQUIRING_READ
        from src.core.orchestration.pipeline.read_before_write import (
            _check_read_before_write,
        )

        target = tmp_path / "scratch.py"
        target.write_text("x = 1\n", encoding="utf-8")
        orch = _orch_stub(tmp_path, written={str(target.resolve())})
        result = _check_read_before_write(
            orch, "write_file", {"path": "scratch.py"}, WRITE_TOOLS_REQUIRING_READ
        )
        assert result is None

    def test_file_neither_read_nor_written_still_blocked(self, tmp_path: Path) -> None:
        from src.core.orchestration.orchestrator import WRITE_TOOLS_REQUIRING_READ
        from src.core.orchestration.pipeline.read_before_write import (
            _check_read_before_write,
        )

        target = tmp_path / "scratch.py"
        target.write_text("x = 1\n", encoding="utf-8")
        orch = _orch_stub(tmp_path)
        result = _check_read_before_write(
            orch, "write_file", {"path": "scratch.py"}, WRITE_TOOLS_REQUIRING_READ
        )
        assert result is not None
        assert result.get("ok") is False
        assert "must read" in str(result.get("error"))

    def test_read_file_still_satisfies_the_guard(self, tmp_path: Path) -> None:
        from src.core.orchestration.orchestrator import WRITE_TOOLS_REQUIRING_READ
        from src.core.orchestration.pipeline.read_before_write import (
            _check_read_before_write,
        )

        target = tmp_path / "scratch.py"
        target.write_text("x = 1\n", encoding="utf-8")
        orch = _orch_stub(tmp_path, read={str(target.resolve())})
        result = _check_read_before_write(
            orch, "write_file", {"path": "scratch.py"}, WRITE_TOOLS_REQUIRING_READ
        )
        assert result is None


class TestGuardrailsSessionWriteAwareness:
    def test_session_written_file_is_known_content(self, tmp_path: Path) -> None:
        from src.tools import guardrails

        target = tmp_path / "scratch.py"
        target.write_text("x = 1\n", encoding="utf-8")
        orch = _orch_stub(tmp_path, written={str(target.resolve())})
        token = guardrails._ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            assert guardrails.check_read_before_write(str(target)) == {}
        finally:
            guardrails._ACTIVE_ORCHESTRATOR_VAR.reset(token)

    def test_unseen_existing_file_still_blocked(self, tmp_path: Path) -> None:
        from src.tools import guardrails

        target = tmp_path / "scratch.py"
        target.write_text("x = 1\n", encoding="utf-8")
        orch = _orch_stub(tmp_path)
        token = guardrails._ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            result = guardrails.check_read_before_write(str(target))
        finally:
            guardrails._ACTIVE_ORCHESTRATOR_VAR.reset(token)
        assert result.get("requires_read_first") is True


def _patch_infra(monkeypatch: Any) -> None:
    """Minimal offline Orchestrator setup (pattern from test_phase3_findings)."""
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator._ensure_provider_manager_initialized_sync",
        lambda: None,
    )
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator._background_model_check",
        lambda self: None,
    )
    try:
        monkeypatch.setattr(
            "src.core.memory.distiller.generate_session_title",
            lambda msg: "Test Session",
        )
    except AttributeError:
        pass
    try:
        import src.core.orchestration.graph.builder as _builder

        monkeypatch.setattr(_builder, "_COMPILED_GRAPH", None)
    except AttributeError:
        pass


class TestExecuteToolCreateThenEdit:
    """End-to-end replay of the click-3362 faceoff cell: create a scratch file
    with write_file, then edit it without any read_file in between."""

    def _make_orch(self, tmp_path: Path, monkeypatch: Any):
        from src.core.inference.adapters.mock_adapter import MockAdapter
        from src.core.orchestration.orchestrator import Orchestrator

        _patch_infra(monkeypatch)
        return Orchestrator(
            adapter=MockAdapter(responses=[], strict=False),
            working_dir=str(tmp_path),
            allow_external_working_dir=True,
        )

    def test_create_then_edit_without_read_is_allowed(
        self, tmp_path: Path, monkeypatch: Any
    ) -> None:
        orch = self._make_orch(tmp_path, monkeypatch)
        try:
            created = orch.execute_tool(
                {
                    "name": "write_file",
                    "arguments": {"path": "repro_check.py", "content": "x = 1\n"},
                }
            )
            assert (tmp_path / "repro_check.py").exists(), f"create failed: {created}"
            edited = orch.execute_tool(
                {
                    "name": "edit_file",
                    "arguments": {
                        "path": "repro_check.py",
                        "old_string": "x = 1",
                        "new_string": "x = 2",
                    },
                }
            )
            blob = json.dumps(edited, default=str)
            assert "must read" not in blob and "has not been read" not in blob, blob
            assert "x = 2" in (tmp_path / "repro_check.py").read_text(encoding="utf-8")
        finally:
            orch.close()

    def test_existing_unseen_file_still_blocked(
        self, tmp_path: Path, monkeypatch: Any
    ) -> None:
        (tmp_path / "existing.py").write_text("x = 1\n", encoding="utf-8")
        orch = self._make_orch(tmp_path, monkeypatch)
        try:
            result = orch.execute_tool(
                {
                    "name": "write_file",
                    "arguments": {"path": "existing.py", "content": "x = 2\n"},
                }
            )
            assert (tmp_path / "existing.py").read_text(encoding="utf-8") == "x = 1\n"
            blob = json.dumps(result, default=str)
            assert (
                "must read" in blob
                or "has not been read" in blob
                or result.get("requires_read_first") is True
            ), blob
        finally:
            orch.close()
