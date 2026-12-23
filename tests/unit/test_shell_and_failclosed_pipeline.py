"""Regression tests for REM-03: shell newline differential, GTFOBins, bg sandbox, fail-closed pipeline."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.core.orchestration.pipeline.permissions import _run_permission_gate
from src.core.orchestration.pipeline.preflight import _run_preflight_and_lookup
from src.tools import _bash_exec
from src.tools._bash_safety import _check_git_command_safety, _check_shell_flags
from src.tools._security import SAFE_COMMANDS
from src.tools.bash_security import split_shell_segments
from src.tools.permission_context import ToolPermissionContext


class TestShellParserAndGTFOBins:
    def test_unquoted_newline_splits_as_operator_and_is_blocked_in_bash(self, tmp_path: Path) -> None:
        segs, ops = split_shell_segments("echo ok | cat\nwhoami")
        assert "\n" in ops
        assert segs == [["echo", "ok"], ["cat"], ["whoami"]]

        res = _bash_exec.bash("echo ok | cat\nwhoami", workdir=tmp_path)
        assert res["status"] == "error"
        assert "dangerous pattern" in res["error"].lower()

    def test_quoted_newline_stays_inside_token(self) -> None:
        segs, ops = split_shell_segments('echo "hello\nworld"')
        assert ops == []
        assert segs == [["echo", "hello\nworld"]]

    def test_gtfobins_hardening_in_safe_commands_and_flags(self, tmp_path: Path) -> None:
        assert "awk" not in SAFE_COMMANDS
        assert "zip" not in SAFE_COMMANDS

        # find -okdir / -delete / -exec rm / -exec python3.11 -Bc blocked
        assert _check_shell_flags(["find", ".", "-delete"], "find") is not None
        assert _check_shell_flags(["find", ".", "-okdir", "sh", "-c", "id", ";"], "find") is not None
        assert _check_shell_flags(["find", ".", "-exec", "rm", "{}", "+"], "find") is not None
        assert _check_shell_flags(["find", ".", "-exec", "python3.11", "-Bc", "import os", ";"], "find") is not None

        # bash_readonly blocks find -exec / -delete
        ro_res = _bash_exec.bash_readonly("find . -exec cat {} +", workdir=tmp_path)
        assert ro_res["status"] == "error"

        # tar old-style xf/cf & --checkpoint-action blocked
        assert _check_shell_flags(["tar", "xf", "a.tar"], "tar") is not None
        assert _check_shell_flags(["tar", "cf", "a.tar", "."], "tar") is not None
        assert _check_shell_flags(["tar", "-tf", "a.tar", "--checkpoint-action=exec=sh"], "tar") is not None
        assert _check_shell_flags(["tar", "-tf", "a.tar"], "tar") is None

        # GNU sed e / w commands blocked while benign sed -n passes
        assert _check_shell_flags(["sed", "s/a/b/e", "f.txt"], "sed") is not None
        assert _check_shell_flags(["sed", "w /tmp/out", "f.txt"], "sed") is not None
        assert _check_shell_flags(["sed", "-n", "1,5p", "f.txt"], "sed") is None

        # git attached -c and --output / --ext-diff blocked
        ok1, _ = _check_git_command_safety(["git", "-ccore.pager=evil", "status"])
        assert ok1 is False
        ok2, _ = _check_git_command_safety(["git", "diff", "--output=pwn.txt"])
        assert ok2 is False
        ok3, _ = _check_git_command_safety(["git", "diff", "--ext-diff"])
        assert ok3 is False

    def test_background_bash_does_not_double_append_cmd_parts_and_scrubs_env(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value-1234567890")
        captured: dict = {}

        class _FakeProc:
            pid = 424242

            def poll(self):
                return None

        def _fake_popen(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(kwargs.get("env") or {})
            captured["start_new_session"] = kwargs.get("start_new_session")
            return _FakeProc()

        with (
            patch.object(
                _bash_exec,
                "_build_background_sandbox",
                return_value=["/usr/bin/sandbox-exec", "-f", "/tmp/test.sb", "echo", "hi"],
            ),
            patch("subprocess.Popen", side_effect=_fake_popen),
        ):
            res = _bash_exec.bash("echo hi", workdir=tmp_path, run_in_background=True)

        assert res["status"] == "ok"
        assert captured["cmd"] == ["/usr/bin/sandbox-exec", "-f", "/tmp/test.sb", "echo", "hi"]
        assert captured["start_new_session"] is True
        assert "OPENAI_API_KEY" not in captured["env"]
        assert _bash_exec._SPAWNED_BG_PROCS[424242][1] == "/tmp/test.sb"
        _bash_exec._SPAWNED_BG_PIDS.discard(424242)
        _bash_exec._SPAWNED_BG_PROCS.pop(424242, None)


class TestFailClosedPipelineGates:
    def test_preflight_exception_fails_closed(self) -> None:
        orch = MagicMock()
        orch.preflight_check.side_effect = RuntimeError("boom")
        err, tool = _run_preflight_and_lookup(orch, "bash", {}, {"name": "bash"}, "tid1")
        assert tool is None
        assert err is not None and err["ok"] is False

    def test_missing_gate_event_fails_closed(self) -> None:
        orch = MagicMock()
        with (
            patch("src.core.orchestration.pipeline.permissions.register_tool_gate", return_value=None),
            patch("src.core.orchestration.tool_execution_pipeline.register_tool_gate", return_value=None),
        ):
            err = _run_permission_gate(orch, "bash", {"command": "ls"}, "tid2", needs_gate=True)
        assert err is not None
        assert err["ok"] is False

    def test_permission_context_filter_registry_fails_closed_on_error(self) -> None:
        ctx = ToolPermissionContext(deny_names=frozenset({"bash"}))

        class _BrokenRegistry:
            def list(self):
                raise RuntimeError("corrupt registry")

        with pytest.raises(RuntimeError, match="failed closed"):
            ctx.filter_registry(_BrokenRegistry())


class TestSec03RegistryFilterCallerFailsClosed:
    """SEC-03 (Nov28 audit): the *callers* of ``filter_registry()`` must not swallow
    its fail-closed RuntimeError and keep serving the full unfiltered registry.

    ``filter_registry()`` itself is pinned above. These tests pin the two consumer
    sites — ``Orchestrator.__init__`` (startup) and the config-reload hook — that
    previously caught the exception and continued with the unfiltered registry.
    """

    def test_startup_filter_exception_fails_closed_to_empty_registry(self) -> None:
        from src.core.orchestration.orchestrator import Orchestrator
        from src.core.orchestration.tool_registry import ToolRegistry

        reg = ToolRegistry()
        reg.register("read_file", lambda **kw: {})
        reg.register("bash", lambda **kw: {})

        ctx = ToolPermissionContext.from_iterables(deny_names=["bash"])
        # filter_registry raises its fail-closed RuntimeError; the constructor must
        # NOT swallow it and keep `reg` — it must degrade to an empty registry.
        with (
            patch("src.tools.permission_context._ACTIVE_CONTEXT", ctx),
            patch.object(
                ToolPermissionContext,
                "filter_registry",
                side_effect=RuntimeError("filter boom"),
            ),
        ):
            orch = Orchestrator(None, tool_registry=reg)

        assert orch.tool_registry.list() == []

    def test_startup_filter_non_registry_result_fails_closed_to_empty(self) -> None:
        from src.core.orchestration.orchestrator import Orchestrator
        from src.core.orchestration.tool_registry import ToolRegistry

        reg = ToolRegistry()
        reg.register("read_file", lambda **kw: {})

        ctx = ToolPermissionContext.from_iterables(deny_names=["bash"])
        # A filter that returns a non-ToolRegistry must also fail closed.
        with (
            patch("src.tools.permission_context._ACTIVE_CONTEXT", ctx),
            patch.object(ToolPermissionContext, "filter_registry", return_value=None),
        ):
            orch = Orchestrator(None, tool_registry=reg)

        assert orch.tool_registry.list() == []

    def test_startup_no_active_context_keeps_registry(self) -> None:
        # Control: with no active permission context the passed registry is kept.
        from src.core.orchestration.orchestrator import Orchestrator
        from src.core.orchestration.tool_registry import ToolRegistry

        reg = ToolRegistry()
        reg.register("read_file", lambda **kw: {})
        reg.register("bash", lambda **kw: {})

        with patch("src.tools.permission_context._ACTIVE_CONTEXT", None):
            orch = Orchestrator(None, tool_registry=reg)

        assert "read_file" in orch.tool_registry
        assert "bash" in orch.tool_registry

    def test_reload_filter_exception_keeps_current_registry(self) -> None:
        from src.core.orchestration.tool_registry import ToolRegistry
        from src.core.orchestration.orchestrator_config_reload import (
            _on_config_reloaded,
        )

        # The registry the orchestrator is currently running with.
        current = ToolRegistry()
        current.register("read_file", lambda **kw: {})
        current.register("bash", lambda **kw: {})

        # A fresh staging registry that example_registry() would return on reload.
        staging = ToolRegistry()
        staging.register("read_file", lambda **kw: {})
        staging.register("bash", lambda **kw: {})

        orch = MagicMock()
        orch.working_dir = ""
        orch.mcp_manager = None
        orch._mcp_manager = None
        orch.tool_registry = current  # pre-set the live registry

        ctx = ToolPermissionContext.from_iterables(deny_names=["bash"])
        # filter_registry raises; the reload hook must skip ONLY the swap and keep
        # `current` — never publish the unfiltered `staging` registry.
        with (
            patch(
                "src.core.orchestration.registry_builder.example_registry",
                return_value=staging,
            ),
            patch("src.tools.permission_context._ACTIVE_CONTEXT", ctx),
            patch.object(
                ToolPermissionContext,
                "filter_registry",
                side_effect=RuntimeError("filter boom"),
            ),
        ):
            _on_config_reloaded(orch, set())

        assert orch.tool_registry is current
        # current was untouched (still had both tools) — proving no swap occurred.
        assert "read_file" in orch.tool_registry
        assert "bash" in orch.tool_registry

    def test_reload_filter_non_registry_result_keeps_current_registry(self) -> None:
        from src.core.orchestration.tool_registry import ToolRegistry
        from src.core.orchestration.orchestrator_config_reload import (
            _on_config_reloaded,
        )

        current = ToolRegistry()
        current.register("read_file", lambda **kw: {})

        staging = ToolRegistry()
        staging.register("read_file", lambda **kw: {})
        staging.register("bash", lambda **kw: {})

        orch = MagicMock()
        orch.working_dir = ""
        orch.mcp_manager = None
        orch._mcp_manager = None
        orch.tool_registry = current

        ctx = ToolPermissionContext.from_iterables(deny_names=["bash"])
        with (
            patch(
                "src.core.orchestration.registry_builder.example_registry",
                return_value=staging,
            ),
            patch("src.tools.permission_context._ACTIVE_CONTEXT", ctx),
            patch.object(ToolPermissionContext, "filter_registry", return_value=None),
        ):
            _on_config_reloaded(orch, set())

        assert orch.tool_registry is current
