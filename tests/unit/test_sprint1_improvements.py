"""Tests for improvements implemented in Sprint 1 & 2.

Covers:
- P1-4: ToolDefinition.validate_args() — argument schema validation
- P1-4: tool_preflight.py wiring of validate_args
- P2-5: repo_read_tools / repo_write_tools consolidation
- P2-7: graceful tool discovery with _OPTIONAL_MODULES
- P0-4: debug log goes to tempdir, not repo root
"""

from __future__ import annotations

from typing import Literal

import sys
import os
import importlib
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# P1-4: ToolDefinition.validate_args()
# ---------------------------------------------------------------------------


class TestToolDefinitionValidateArgs:
    """Unit tests for ToolDefinition.validate_args()."""

    def _make_defn(self, fn):
        from src.tools._tool import ToolDefinition

        return ToolDefinition(name=fn.__name__, fn=fn, description="")

    def test_no_errors_for_valid_args(self):
        def my_tool(path: str, count: int): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"path": "foo.py", "count": 3})
        assert errors == []

    def test_missing_required_field(self):
        def my_tool(path: str): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({})
        assert any("path" in e and "missing" in e for e in errors), errors

    def test_wrong_type_for_string_field(self):
        def my_tool(path: str): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"path": 123})
        assert any("path" in e and "string" in e for e in errors), errors

    def test_wrong_type_for_int_field(self):
        def my_tool(count: int): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"count": "three"})
        assert any("count" in e and "integer" in e for e in errors), errors

    def test_bool_rejected_as_integer(self):
        """Python bools are ints — validate_args should still reject them."""

        def my_tool(count: int): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"count": True})
        assert any("count" in e and "boolean" in e for e in errors), errors

    def test_optional_field_absent_is_ok(self):
        def my_tool(path: str, limit: int = 10): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"path": "foo.py"})
        assert errors == []

    def test_none_for_optional_field_is_ok(self):
        def my_tool(path: str, limit: int = 10): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"path": "foo.py", "limit": None})
        assert errors == []

    def test_does_not_raise_on_complex_signature(self):
        """validate_args must never raise, even for unusual signatures."""

        def my_tool(*args, **kwargs): ...

        defn = self._make_defn(my_tool)
        # Should return an empty list without raising
        result = defn.validate_args({"anything": 1})
        assert isinstance(result, list)

    def test_list_type_accepted(self):
        from typing import List

        def my_tool(items: List[str]): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"items": ["a", "b"]})
        assert errors == []

    def test_dict_type_accepted(self):
        from typing import Dict

        def my_tool(meta: Dict[str, str]): ...

        defn = self._make_defn(my_tool)
        errors = defn.validate_args({"meta": {"k": "v"}})
        assert errors == []


# ---------------------------------------------------------------------------
# P1-4: tool_preflight wiring
# ---------------------------------------------------------------------------


class TestPreflightValidateArgsWiring:
    """Verify that preflight_check_impl rejects calls with bad arguments."""

    def _make_orch(self, tool_name: str, fn, working_dir: str = "/tmp"):
        """Build a minimal mock orchestrator with a real ToolDefinition registered."""
        from src.tools._tool import ToolDefinition, TOOL_ATTR
        from src.tools._registry import ToolRegistry

        reg = ToolRegistry()
        defn = ToolDefinition(name=tool_name, fn=fn, description="")
        setattr(fn, TOOL_ATTR, defn)
        reg.register_definition(defn)

        orch = MagicMock()
        orch.tool_registry = reg
        orch.working_dir = working_dir
        orch._BASH_DANGEROUS_PATTERNS = []
        return orch

    def test_preflight_passes_valid_args(self):
        from src.core.orchestration.tool_preflight import preflight_check_impl

        def my_tool(path: str): ...

        orch = self._make_orch("my_tool", my_tool)
        result = preflight_check_impl(orch, {"name": "my_tool", "arguments": {"path": "foo.py"}})
        assert result.get("ok") is True, result

    def test_preflight_rejects_missing_required(self):
        from src.core.orchestration.tool_preflight import preflight_check_impl

        def my_tool(path: str): ...

        orch = self._make_orch("my_tool", my_tool)
        result = preflight_check_impl(orch, {"name": "my_tool", "arguments": {}})
        assert result.get("ok") is False
        assert result.get("error") == "argument_validation_failed"
        assert "path" in result.get("message", "")

    def test_preflight_rejects_wrong_type(self):
        from src.core.orchestration.tool_preflight import preflight_check_impl

        def my_tool(count: int): ...

        orch = self._make_orch("my_tool", my_tool)
        result = preflight_check_impl(
            orch, {"name": "my_tool", "arguments": {"count": "five"}}
        )
        assert result.get("ok") is False
        assert "count" in result.get("message", "")

    def test_preflight_unknown_tool_not_validated(self):
        from src.core.orchestration.tool_preflight import preflight_check_impl
        from src.tools._registry import ToolRegistry

        orch = MagicMock()
        orch.tool_registry = ToolRegistry()
        orch.working_dir = "/tmp"
        orch._BASH_DANGEROUS_PATTERNS = []

        result = preflight_check_impl(
            orch, {"name": "no_such_tool", "arguments": {}}
        )
        assert result.get("ok") is False
        assert result.get("error") == "tool_not_found"


# ---------------------------------------------------------------------------
# P2-5: repo_read_tools / repo_write_tools consolidation
# ---------------------------------------------------------------------------


class TestRepoToolsConsolidation:
    """Verify consolidated modules export the correct symbols."""

    def test_repo_read_tools_exports_repo_overview(self):
        import src.tools.repo_read_tools as rrt
        assert callable(getattr(rrt, "repo_overview", None))

    def test_repo_read_tools_exports_find_files(self):
        import src.tools.repo_read_tools as rrt
        assert callable(getattr(rrt, "find_files", None))

    def test_repo_read_tools_exports_analyze_repository(self):
        import src.tools.repo_read_tools as rrt
        assert callable(getattr(rrt, "analyze_repository", None))

    def test_consolidated_modules_importable(self):
        """Consolidated repo read tools must remain importable."""
        import src.tools.repo_read_tools  # noqa: F401

    def test_registry_has_canonical_repo_tools(self):
        """build_registry exposes canonical repo tools (find_symbol, read_tool_output) and omits dead stubs."""
        from src.tools._registry import build_registry

        reg = build_registry()
        assert reg.get("find_symbol") is not None
        assert reg.get("read_tool_output") is not None
        assert reg.get("search_code") is None
        assert "repo_overview" not in reg.list()
        assert "analyze_repository" not in reg.list()


# ---------------------------------------------------------------------------
# P2-7: _OPTIONAL_MODULES graceful discovery
# ---------------------------------------------------------------------------


class TestOptionalModuleGracefulDiscovery:
    """Verify that ImportError for optional modules is logged at DEBUG, not WARNING."""

    def test_optional_module_import_error_is_debug(self, monkeypatch):
        import logging
        import src.tools._registry as reg_mod
        from src.tools._registry import ToolRegistry

        optional_name = "src.tools.optional_test_module"
        monkeypatch.setattr(reg_mod, "_OPTIONAL_MODULES", frozenset({optional_name}))

        reg = ToolRegistry()

        records = []

        class _Handler(logging.Handler):
            def emit(self, record):
                record.message = record.getMessage()
                records.append(record)

        logger = logging.getLogger("src.tools._registry")
        handler = _Handler()
        handler.setLevel(logging.DEBUG)
        old_level = logger.level
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        try:
            with patch("importlib.import_module", side_effect=ImportError("missing dep")):
                count = reg.discover_module_name(optional_name)
                assert count == 0
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)

        debug_msgs = [r for r in records if r.levelno == logging.DEBUG and optional_name in r.getMessage()]
        warn_msgs = [r for r in records if r.levelno == logging.WARNING and optional_name in r.getMessage()]
        assert len(debug_msgs) >= 1, "Expected DEBUG log for optional module import failure"
        assert len(warn_msgs) == 0, f"Unexpected WARNING log: {warn_msgs}"

    def test_non_optional_module_import_error_fails_closed(self):
        from src.tools._registry import ToolRegistry

        reg = ToolRegistry()
        fake_module = "src.tools.definitely_does_not_exist_xyz"

        with pytest.raises(RuntimeError, match="failed to load"):
            reg.discover_module_name(fake_module)


# ---------------------------------------------------------------------------
# P0-4: debug log path
# ---------------------------------------------------------------------------


class TestDebugLogPath:
    """Verify _dbg() in src/main.py writes redacted logs to private data dir, not repo root."""

    def test_dbg_writes_to_private_data_dir_redacted(self, tmp_path, monkeypatch):
        import src.main as main_mod

        monkeypatch.setenv("CODING_AGENT_DEBUG", "1")
        monkeypatch.setattr("src.core.paths.get_data_dir", lambda: tmp_path)

        main_mod._dbg("test message with secret sk-1234567890abcdefghijklmnop")

        log_path = tmp_path / "debug_main.log"
        assert log_path.exists(), f"Debug log not written to {log_path}"
        content = log_path.read_text(encoding="utf-8")
        assert "test message with secret" in content
        assert "sk-1234567890abcdefghijklmnop" not in content

    def test_dbg_does_not_write_to_repo_root(self, tmp_path, monkeypatch):
        """The repo root must NOT get a log file."""
        import src.main as main_mod

        monkeypatch.setenv("CODING_AGENT_DEBUG", "1")
        monkeypatch.setattr("src.core.paths.get_data_dir", lambda: tmp_path)

        main_mod._dbg("another message")

        # The old repo-root path must not exist
        repo_root = Path(__file__).parents[2]  # tests/unit/../../ = project root
        old_log = repo_root / "tmp_debug_main.log"
        assert not old_log.exists(), f"Debug log incorrectly written to repo root: {old_log}"


# ---------------------------------------------------------------------------
# DP-10g pinning tests (Nov-28 audit §7 residual: validate_args bool hole on
# "number" fields + missing enum-membership check)
# ---------------------------------------------------------------------------


def test_validate_args_rejects_bool_for_number_field():
    """A bool passed to a float/number param must not slip through isinstance."""
    from src.tools._tool import ToolDefinition

    def my_tool(ratio: float): ...

    defn = ToolDefinition(name="my_tool", fn=my_tool, description="")
    errors = defn.validate_args({"ratio": True})
    assert any("ratio" in e and "boolean" in e for e in errors), errors
    # Real numbers still pass.
    assert defn.validate_args({"ratio": 1.5}) == []
    assert defn.validate_args({"ratio": 2}) == []


def test_validate_args_rejects_value_outside_enum():
    """Literal-typed params must reject values outside the declared enum."""
    from src.tools._tool import ToolDefinition

    def my_tool(mode: Literal["read", "write"]): ...

    defn = ToolDefinition(name="my_tool", fn=my_tool, description="")
    errors = defn.validate_args({"mode": "delete"})
    assert any("mode" in e and "allowed" in e for e in errors), errors
    assert defn.validate_args({"mode": "read"}) == []
    assert defn.validate_args({"mode": "write"}) == []
