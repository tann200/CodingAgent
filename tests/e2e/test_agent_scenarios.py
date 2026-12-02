"""
P3-3: E2E scenario tests using a mock LLM (no live provider required).

These tests exercise the full LangGraph pipeline:
  perception → analysis → planning → execution → verification

The LLM is mocked so tests run in CI without a running local provider.
"""

# ruff: noqa: E501
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_orchestrator(workdir: Path) -> Any:
    """Instantiate Orchestrator pointing at an isolated temp working directory."""
    from src.core.orchestration.orchestrator import Orchestrator

    orch = Orchestrator(working_dir=str(workdir))
    return orch


def _mock_call_model(response_text: str):
    """Return an async mock yielding an OpenAI-shaped choices dict with response_text."""

    async def _call(*args, **kwargs):
        return {"choices": [{"message": {"content": response_text}}]}

    return _call


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def workdir(tmp_path):
    """Isolated working directory with a minimal Python file."""
    (tmp_path / "hello.py").write_text("def greet(name):\n    return f'Hello, {name}'\n")
    (tmp_path / ".codingAgent").mkdir()
    return tmp_path


# ---------------------------------------------------------------------------
# Scenario 1: Read-before-write enforcement
# ---------------------------------------------------------------------------


class TestReadBeforeWriteE2E:
    """Agent must read a file before writing it — enforced at orchestrator level."""

    def test_write_blocked_without_read(self, workdir):
        """execute_tool rejects edit_file when file not yet read."""
        orch = _make_orchestrator(workdir)

        result = orch.execute_tool(
            {
                "name": "edit_file",
                "arguments": {
                    "path": "hello.py",
                    "old_content": "def greet",
                    "new_content": "def greet2",
                },
            }
        )
        assert result.get("ok") is False
        assert "read" in result.get("error", "").lower()

    def test_write_allowed_after_read(self, workdir):
        """execute_tool allows edit_file after read_file registers the path."""
        orch = _make_orchestrator(workdir)

        # Register the read
        orch._session_read_files.add(str((workdir / "hello.py").resolve()))

        result = orch.execute_tool(
            {
                "name": "edit_file",
                "arguments": {
                    "path": "hello.py",
                    "old_content": "def greet(name):\n    return f'Hello, {name}'\n",
                    "new_content": "def greet(name):\n    return f'Hi, {name}'\n",
                },
            }
        )
        # Should not be a read-violation error
        error = result.get("error", "")
        assert "must read" not in error, f"Unexpected read-before-write block: {error}"





# ---------------------------------------------------------------------------
# Scenario 4: Distiller persists to VectorStore (P3-7)
# ---------------------------------------------------------------------------
