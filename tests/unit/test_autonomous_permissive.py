"""TG-8 regression pins: permissive unattended approval policy.

The permissive policy (``--autonomous-permissive`` /
``CODINGAGENT_AUTONOMOUS_PERMISSIVE`` / ``configure(autonomous_permissive=...)``
/ the TUI autonomy switches) is the explicit operator opt-in for long
unattended runs: inside autonomous mode it suppresses the approval gate for
every gated tool and every shell command (a superset of
``--autonomous-approve`` and ``--autonomous-approve-bash``).  Command-safety
layers (Gate 1/2 analysis, denylist, git-flag safety, sandbox, workspace
confinement) and audit/trace recording are unaffected — only the
human-approval wait is removed.  Default OFF: autonomous mode stays
fail-closed (HS-1 behavior unchanged).
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.core.orchestration import tool_execution_pipeline as pipe
from src.tools import command_approval as ca
from src.tools.tools_config import (
    autonomous_approval_allowed,
    autonomous_command_allowed,
    autonomous_permissive_enabled,
    configure,
    reset_to_defaults,
    set_autonomous_approve_commands,
    set_autonomous_permissive,
)


@pytest.fixture(autouse=True)
def _isolate_policy(monkeypatch):
    """Fail-closed isolation: no env overrides, no leftover runtime state."""
    for var in (
        "CODINGAGENT_AUTONOMOUS",
        "CODINGAGENT_AUTONOMOUS_APPROVE",
        "CODINGAGENT_AUTONOMOUS_APPROVE_BASH",
        "CODINGAGENT_AUTONOMOUS_PERMISSIVE",
    ):
        monkeypatch.delenv(var, raising=False)
    reset_to_defaults()
    yield
    reset_to_defaults()


def _make_orch(**overrides):
    """Mirror of the HS-1 pipeline harness (test_security_hardening_autonomous)."""
    orch = MagicMock()
    orch.working_dir = "/tmp/proj"
    orch._session_read_files = set()
    orch._session_modified_files = set()
    orch._dry_run = False
    orch.event_bus = MagicMock()
    orch.plan_mode = None
    orch._plan_mode_approved = None
    orch.rollback_manager = MagicMock()
    orch.current_role = None
    orch.explore_mode = False
    orch.cost_tracker = MagicMock()
    orch.session_store = MagicMock()
    for k, v in overrides.items():
        setattr(orch, k, v)
    return orch


# ---------------------------------------------------------------------------
# Policy state: default, env override, runtime toggle, configure, reset
# ---------------------------------------------------------------------------


def test_permissive_policy_defaults_off():
    assert autonomous_permissive_enabled() is False
    assert ca.autonomous_permissive_enabled() is False


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1", True),
        ("true", True),
        ("TRUE", True),
        ("yes", True),
        ("0", False),
        ("no", False),
        ("", False),
        ("maybe", False),
    ],
)
def test_env_var_operator_override(monkeypatch, value, expected):
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS_PERMISSIVE", value)
    assert autonomous_permissive_enabled() is expected


def test_runtime_toggle_roundtrip():
    set_autonomous_permissive(True)
    assert autonomous_permissive_enabled() is True
    set_autonomous_permissive(False)
    assert autonomous_permissive_enabled() is False


def test_configure_param_sets_policy_and_none_leaves_unchanged():
    configure(autonomous_permissive=True)
    assert autonomous_permissive_enabled() is True
    configure(autonomous_permissive=None)  # None = leave current policy alone
    assert autonomous_permissive_enabled() is True
    configure(autonomous_permissive=False)
    assert autonomous_permissive_enabled() is False


def test_reset_to_defaults_clears_policy():
    set_autonomous_permissive(True)
    reset_to_defaults()
    assert autonomous_permissive_enabled() is False


# ---------------------------------------------------------------------------
# Predicate semantics: supersedes allowlists; workdir stays fail-closed
# ---------------------------------------------------------------------------


def test_permissive_supersedes_tool_allowlist():
    set_autonomous_permissive(True)
    for tool in ("bash", "delete_file", "write", "run_tests", "git_commit"):
        assert autonomous_approval_allowed(tool) is True


def test_permissive_allows_arbitrary_shell_commands():
    set_autonomous_permissive(True)
    assert autonomous_command_allowed("git status") is True
    assert autonomous_command_allowed("rm -rf ./build", workdir=None) is True
    # Canonicalization is an approval-path concern; the execution path's
    # Gate 1/2 analysis and denylist still validate every command.
    assert autonomous_command_allowed("echo * && rm -rf /") is True


def test_workdir_resolution_stays_fail_closed_under_permissive():
    class _BadWorkdir:
        def __str__(self):
            raise ValueError("unresolvable")

    set_autonomous_permissive(True)
    assert autonomous_command_allowed("ls", workdir=_BadWorkdir()) is False


def test_exact_allowlist_semantics_unchanged_without_permissive():
    # HS-1 behavior must not regress: no policy, no grant.
    assert autonomous_command_allowed("git status") is False
    set_autonomous_approve_commands({"git status"})
    assert autonomous_command_allowed("git status") is True
    assert autonomous_command_allowed("rm -rf /") is False
    assert autonomous_approval_allowed("delete_file") is False


# ---------------------------------------------------------------------------
# Gate integration: pipeline permission gate + bash tier-3 approval
# ---------------------------------------------------------------------------


def test_pipeline_auto_approves_bash_under_permissive_policy():
    set_autonomous_permissive(True)
    with patch("src.tools.tools_config.is_autonomous", return_value=True):
        result = pipe._run_permission_gate(
            _make_orch(),
            "bash",
            {"command": "python -m pytest -q"},
            "id-1",
            needs_gate=True,
        )
    assert result is None


def test_pipeline_auto_approves_gated_tool_under_permissive_policy():
    set_autonomous_permissive(True)
    with patch("src.tools.tools_config.is_autonomous", return_value=True):
        result = pipe._run_permission_gate(
            _make_orch(), "delete_file", {"path": "x.py"}, "id-2", needs_gate=True
        )
    assert result is None


def test_pipeline_still_denies_gated_tool_without_permissive_policy():
    # HS-1 pin: default autonomous behavior is unchanged (fail-closed).
    with patch("src.tools.tools_config.is_autonomous", return_value=True):
        result = pipe._run_permission_gate(
            _make_orch(), "delete_file", {"path": "x.py"}, "id-3", needs_gate=True
        )
    assert result is not None
    assert result["ok"] is False


def test_bash_tier3_gate_suppressed_under_permissive_policy():
    import src.tools._bash_exec as bx

    set_autonomous_permissive(True)
    with (
        patch.object(bx, "_is_autonomous", return_value=True),
        patch.object(
            bx,
            "register_bash_gate",
            side_effect=AssertionError("tier-3 gate must be suppressed"),
        ),
    ):
        bx._check_tier3_approval("rm -rf /tmp/x")  # must not raise


# ---------------------------------------------------------------------------
# CLI surface: arg parser pins + ticket-loop forwarding
# ---------------------------------------------------------------------------


def test_arg_parser_permissive_flag_default_and_set():
    from src.cli.arg_parser import parse_args

    assert parse_args([]).autonomous_permissive is False
    assert parse_args(["--autonomous-permissive"]).autonomous_permissive is True
    assert (
        parse_args(["ticket-loop", "--autonomous-permissive"]).autonomous_permissive
        is True
    )


def test_ticket_loop_forwards_permissive_flag(tmp_path):
    from src.cli.ticket_loop import _build_run_cmd

    base = dict(approve=None, approve_bash=None, provider=None, model=None)
    cmd = _build_run_cmd(
        "prompt", str(tmp_path), [], SimpleNamespace(autonomous_permissive=True, **base)
    )
    assert "--autonomous-permissive" in cmd

    cmd_off = _build_run_cmd(
        "prompt", str(tmp_path), [], SimpleNamespace(autonomous_permissive=False, **base)
    )
    assert "--autonomous-permissive" not in cmd_off

    # Backward compatibility: namespaces without the attribute stay quiet.
    cmd_missing = _build_run_cmd(
        "prompt", str(tmp_path), [], SimpleNamespace(**base)
    )
    assert "--autonomous-permissive" not in cmd_missing


# ---------------------------------------------------------------------------
# Config surface: trust filter, validate-config, TUI persistence + bridge
# ---------------------------------------------------------------------------


def test_permissive_key_is_privileged_in_untrusted_workspaces():
    from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS

    assert "autonomous" in UNTRUSTED_WORKSPACE_KEYS
    assert "autonomous_permissive" in UNTRUSTED_WORKSPACE_KEYS


def test_validate_config_knows_permissive_key():
    from src.cli.init_cmd import _KNOWN_KEYS

    assert "autonomous_permissive" in _KNOWN_KEYS


def test_settings_store_defaults_mirror_autonomy_keys():
    from tui.tui_src.ui.settings import DEFAULTS

    assert DEFAULTS["autonomous"] is False
    assert DEFAULTS["autonomous_permissive"] is False


def test_save_user_config_updates_merges_atomically(tmp_path, monkeypatch):
    from tui.tui_src.ui import config_writer

    cfg = tmp_path / "config.json"
    cfg.write_text('{"existing": 1}', encoding="utf-8")
    monkeypatch.setattr(config_writer, "_user_config_path", lambda: cfg)

    assert config_writer.save_user_config_updates(
        {"autonomous": True, "autonomous_permissive": True}
    )
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data == {"existing": 1, "autonomous": True, "autonomous_permissive": True}


def test_save_user_config_updates_failure_returns_false(tmp_path, monkeypatch):
    from tui.tui_src.ui import config_writer

    blocker = tmp_path / "config.json"
    blocker.mkdir()  # a directory where the config file must be -> write fails
    monkeypatch.setattr(config_writer, "_user_config_path", lambda: blocker)

    assert config_writer.save_user_config_updates({"autonomous": True}) is False


def test_bridge_applies_autonomy_from_config_chain_with_role_precedence():
    from tui.tui_src.ui._bridge_agent import _apply_autonomy_settings

    _apply_autonomy_settings({"autonomous": True, "autonomous_permissive": True}, {})
    assert autonomous_permissive_enabled() is True

    reset_to_defaults()
    # Role-level keys win over the merged (user/workspace) layers.
    _apply_autonomy_settings(
        {"autonomous_permissive": False}, {"autonomous_permissive": True}
    )
    assert autonomous_permissive_enabled() is True

    reset_to_defaults()
    _apply_autonomy_settings({"autonomous_permissive": False}, {})
    assert autonomous_permissive_enabled() is False


def test_bridge_ui_services_expose_autonomy_boundary():
    """TG-8: the sanctioned TUI boundary reads/applies autonomy state.

    Presentation modules must reach core policy only through
    BridgeUiServicesMixin (TUI boundary guard) — pin both helpers.
    """
    from src.tools.tools_config import set_autonomous
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    set_autonomous(True)
    set_autonomous_permissive(True)
    assert BridgeUiServicesMixin.get_autonomy_state() == (True, True)

    BridgeUiServicesMixin.apply_autonomy_settings(False, False)
    assert BridgeUiServicesMixin.get_autonomy_state() == (False, False)
