"""Phase 4: exact shell-command approval for autonomous bash execution."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.cli.arg_parser import parse_args
from src.tools import command_approval


@pytest.fixture(autouse=True)
def _reset_command_approval():
    command_approval.reset_to_defaults()
    yield
    command_approval.reset_to_defaults()


def test_scoped_command_approval_fails_closed_by_default():
    assert command_approval.get_autonomous_approve_commands() == frozenset()
    assert command_approval.autonomous_command_allowed("git status") is False


def test_scoped_command_approval_allows_only_exact_canonical_command(tmp_path: Path):
    command_approval.set_autonomous_approve_commands({"git   status"})
    canonical = "git status"
    assert command_approval.get_autonomous_approve_commands() == frozenset({canonical})
    assert command_approval.autonomous_command_allowed("git status", tmp_path) is True
    assert command_approval.autonomous_command_allowed("  git\tstatus ", tmp_path) is True
    assert command_approval.autonomous_command_allowed("git status --short", tmp_path) is False
    assert command_approval.autonomous_command_allowed("git status && curl x", tmp_path) is False
    assert command_approval.autonomous_command_allowed("git stat", tmp_path) is False


def test_scoped_command_approval_rejects_wildcards_and_malformed_shell():
    with pytest.raises(ValueError):
        command_approval.set_autonomous_approve_commands({"*"})
    with pytest.raises(ValueError):
        command_approval.canonicalize_shell_command('git "status')
    assert command_approval.get_autonomous_approve_commands() == frozenset()
    assert command_approval.autonomous_command_allowed("git status") is False


def test_canonicalization_uses_executor_parser_and_rejects_operator_folds():
    with pytest.raises(ValueError):
        command_approval.canonicalize_shell_command("git\nstatus")
    with pytest.raises(ValueError):
        command_approval.canonicalize_shell_command("git\rstatus")
    with pytest.raises(ValueError):
        command_approval.canonicalize_shell_command("git；status")  # NFKC -> ;
    with pytest.raises(ValueError):
        command_approval.canonicalize_shell_command("git status && curl x")
    assert command_approval.canonicalize_shell_command('git "status"') == "git status"


def test_exact_approval_cannot_authorize_execution_capable_probe_forms(tmp_path: Path):
    from src.tools._bash_exec import bash

    probes = (
        "tar --use-compress-program='echo TAR_EXEC_TEST' -cf out.tar .",
        "sed '1e id' file.txt",
        r"find . -exec sed '1e id' \;",
    )
    command_approval.set_autonomous_approve_commands(probes)
    for probe in probes:
        result = bash(probe, workdir=tmp_path)
        assert result["status"] == "error"
        assert result.get("requires_approval") is not True or "blocked" in result["error"].lower()


def test_scoped_command_approval_env_override_is_newline_separated(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "CODINGAGENT_AUTONOMOUS_APPROVE_BASH", "git status\npytest -q\n*"
    )
    assert command_approval.autonomous_command_allowed("git status", tmp_path) is True
    assert command_approval.autonomous_command_allowed("pytest -q", tmp_path) is True
    assert command_approval.autonomous_command_allowed("pytest", tmp_path) is False

    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS_APPROVE_BASH", 'git "status')
    assert command_approval.autonomous_command_allowed("git status", tmp_path) is False


def test_bash_action_digest_binds_command_and_resolved_workdir(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    digest = command_approval.compute_bash_action_digest("git status", first)
    assert digest == command_approval.compute_bash_action_digest("git status", first)
    assert digest != command_approval.compute_bash_action_digest("git status", second)
    assert digest != command_approval.compute_bash_action_digest("git status --short", first)


def test_scoped_approval_does_not_bypass_bash_security_hard_block(tmp_path: Path):
    from src.tools._bash_exec import bash

    command_approval.set_autonomous_approve_commands({"mkfs.ext4 /dev/null"})
    result = bash("mkfs.ext4 /dev/null", workdir=tmp_path)
    assert result["status"] == "error"
    assert "blocked" in result["error"].lower() or "approval" in result["error"].lower()


def test_cli_parses_exact_bash_approvals():
    args = parse_args(
        [
            "--autonomous",
            "--autonomous-approve-bash",
            "git status",
            "pytest -q",
            "--autonomous-approve-bash",
            "ls -la",
        ]
    )
    assert args.autonomous is True
    assert args.autonomous_approve_bash == [
        ["git status", "pytest -q"],
        ["ls -la"],
    ]


def test_cli_rejects_wildcard_bash_approval():
    with pytest.raises(SystemExit):
        parse_args(["--autonomous", "--autonomous-approve-bash", "*"])


def test_workspace_write_allows_exact_autonomous_bash_and_blocks_others(tmp_path):
    """Exact --autonomous-approve-bash passes workspace_write guard; unapproved or read_only stay blocked."""
    from types import SimpleNamespace
    from src.core.orchestration.pipeline.permissions import _check_permission_mode_guard
    from src.tools import tools_config

    orch = SimpleNamespace(working_dir=tmp_path)
    prev_mode = tools_config.get_active_permission_mode()
    prev_auto = tools_config.is_autonomous()
    try:
        tools_config.set_autonomous(True)
        command_approval.set_autonomous_approve_commands({"pytest -q test_invoice.py"})

        # 1. workspace_write + exact approved command -> allowed through mode guard
        tools_config.set_active_permission_mode(tools_config.PermissionLevel.WORKSPACE_WRITE)
        assert _check_permission_mode_guard(orch, "bash", {"command": "pytest -q test_invoice.py"}) is None

        # 2. workspace_write + unapproved bash command -> blocked
        denied = _check_permission_mode_guard(orch, "bash", {"command": "pytest -q"})
        assert denied is not None and denied["ok"] is False

        # 3. read_only + even exact approved command -> still blocked
        tools_config.set_active_permission_mode(tools_config.PermissionLevel.READ_ONLY)
        denied_ro = _check_permission_mode_guard(orch, "bash", {"command": "pytest -q test_invoice.py"})
        assert denied_ro is not None and denied_ro["ok"] is False

        # 4. non-autonomous workspace_write -> still blocked
        tools_config.set_active_permission_mode(tools_config.PermissionLevel.WORKSPACE_WRITE)
        tools_config.set_autonomous(False)
        denied_nonauto = _check_permission_mode_guard(orch, "bash", {"command": "pytest -q test_invoice.py"})
        assert denied_nonauto is not None and denied_nonauto["ok"] is False
    finally:
        tools_config.set_autonomous(prev_auto)
        command_approval.reset_to_defaults()
        tools_config.set_active_permission_mode(prev_mode)


def test_autonomous_bash_denial_suggests_run_tests_for_test_commands(tmp_path: Path):
    """Unapproved test-like bash calls in autonomous mode fail closed with a run_tests hint."""
    from src.core.orchestration.orchestrator import Orchestrator
    from src.tools import tools_config

    orch = Orchestrator(working_dir=str(tmp_path))
    prev_auto = tools_config.is_autonomous()
    prev_approve = set(tools_config.get_autonomous_approve())
    prev_mode = tools_config.get_active_permission_mode()
    try:
        tools_config.set_autonomous(True)
        tools_config.set_active_permission_mode(tools_config.PermissionLevel.DANGER)
        tools_config.set_autonomous_approve(set())
        command_approval.set_autonomous_approve_commands({"pytest -q"})

        # Test-like unapproved bash command gets actionable approved-command hint.
        # run_tests is suggested only when that canonical tool is actually registered.
        res_pytest = orch.execute_tool(
            {"name": "bash", "arguments": {"command": "pytest tests/test_billing.py"}}
        )
        assert res_pytest["ok"] is False
        assert "--autonomous-approve-bash" in res_pytest["error"]
        assert "pytest -q" in res_pytest["error"]
        from src.tools._registry import build_registry
        run_tests_registered = build_registry().get("run_tests") is not None
        if run_tests_registered:
            assert "run_tests" in res_pytest["error"]
        else:
            assert "run_tests" not in res_pytest["error"]
            assert "verification flow" in res_pytest["error"] or "--autonomous-approve-bash" in res_pytest["error"]

        # Non-test command without run_tests allowlisted stays concise (no run_tests hint)
        res_other = orch.execute_tool(
            {"name": "bash", "arguments": {"command": "git status --short"}}
        )
        assert res_other["ok"] is False
        assert "--autonomous-approve-bash" in res_other["error"]
        assert "run_tests" not in res_other["error"]

        # When run_tests is allowlisted, denied bash includes the run_tests hint.
        # The repo's command-approval path suggests run_tests only when that canonical
        # tool is registered; otherwise it gives an exact bash-approval/verification hint.
        tools_config.set_autonomous_approve({"run_tests"})
        res_with_allow = orch.execute_tool(
            {"name": "bash", "arguments": {"command": "pytest -q tests/test_billing.py"}}
        )
        assert res_with_allow["ok"] is False
        from src.tools._registry import build_registry

        run_tests_registered = build_registry().get("run_tests") is not None
        if run_tests_registered:
            assert "run_tests" in res_with_allow["error"]
        else:
            assert "run_tests" not in res_with_allow["error"]
            assert "--autonomous-approve-bash" in res_with_allow["error"] or "verification flow" in res_with_allow["error"]
    finally:
        tools_config.set_autonomous(prev_auto)
        tools_config.set_autonomous_approve(prev_approve)
        tools_config.set_active_permission_mode(prev_mode)
        command_approval.reset_to_defaults()
        orch.close()
