"""DP-13a inventory of advertised TUI interactions and their evidence.

This module holds data plus small parsers only; assertions live in
``test_tui_action_inventory.py``. Every advertised key, palette item, slash
command and settings/setup/session control must have a row here. A new
advertised interaction without a row fails the inventory test instead of
silently shipping untested.

Each row names one success test. Cancel/error coverage is either a second
test, an explicit ``error_na`` explanation, or a named DP card that still
owns the behaviour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from tui.tui_src.ui._app_slash_commands_mixin import SLASH_HELP
from tui.tui_src.ui.components.chat_input import SLASH_COMMANDS
from tui.tui_src.ui.palette_provider import STATIC_PALETTE_COMMANDS
from tui.tui_src.ui.slash_command_registry import _SIMPLE_COMMANDS

_SELF = "tests/e2e/test_tui_action_inventory.py"
_SYSTEM = "tests/e2e/test_tui_system_e2e.py"
_SLASH = "tests/e2e/test_tui_slash_commands_e2e.py"
_JOURNEYS = "tests/e2e/test_tui_user_journeys.py"
_APPROVAL = "tests/e2e/test_tui_approval_dispatch_e2e.py"
_SHUTDOWN = "tests/e2e/test_tui_shutdown_e2e.py"
_PILOT = "tests/unit/test_p1_tui_pilot_flows.py"
_CONTRACTS = "tests/unit/test_tui_contracts.py"
_DISPLAY = "tests/unit/test_chat_display_mixin.py"
_PALETTE = "tests/unit/test_palette_slash_dispatch.py"
_USABILITY = "tests/unit/test_usability_performance.py"
_FORK_ISOLATION = "tests/unit/test_session_screen_fork_isolation.py"
_REVERT = "tests/unit/test_session_screen_revert_confirm.py"
_DEADLOCKS = "tests/unit/test_tui_deadlocks_and_controls.py"
_DP4 = "tests/unit/test_dp4_init_failure.py"


@dataclass(frozen=True)
class Coverage:
    """Named evidence for one advertised interaction."""

    test: str | None = None
    error: str | None = None
    error_na: str = ""
    deferred: str = ""

    def validation_error(self) -> str | None:
        if not self.test:
            return "no named success test"
        if not self.error and not self.error_na.strip() and not self.deferred:
            return "no cancel/error test, N/A reason or deferred card"
        return None


# Advertised app key bindings, keyed by the bound action name.
BINDING_COVERAGE: dict[str, Coverage] = {
    "toggle_plan_mode": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_SYSTEM}::test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue",
    ),
    "approve_active_permission": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_APPROVAL}::test_bash_approval_preserves_identity_and_digest",
    ),
    "approve_active_permission_always": Coverage(
        test=f"{_PILOT}::test_tui_pilot_approval_bar_alt_a_always_allows",
        error=f"{_CONTRACTS}::test_allow_always_blocks_delete_file_and_uuid_fallback_and_doom_force_interrupt",
    ),
    "deny_active_permission": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_SYSTEM}::test_tui_e2e_interactive_bash_approval_deny_and_allow_buttons",
    ),
    "toggle_sidebar": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
    ),
    "toggle_console": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error_na="Pure local visibility toggle; no persisted or external state.",
    ),
    "show_commands": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_PALETTE}::test_handle_palette_command_slash_dispatch",
    ),
    "open_settings": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    "open_model_picker": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        deferred="DP-13b",
    ),
    "quit_app": Coverage(
        test=f"{_SHUTDOWN}::test_single_responsive_shutdown",
        error=f"{_SHUTDOWN}::test_expired_ui_deadline_does_not_restart_cleanup",
    ),
    "open_sessions": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        deferred="DP-13g",
    ),
}


# Advertised gestures handled inside widgets or by the native palette.
INPUT_GESTURE_COVERAGE: dict[str, Coverage] = {
    "ctrl+p": Coverage(
        test=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
        error_na="Native Textual palette binding; an empty search is a valid state.",
    ),
    "escape twice": Coverage(
        test=f"{_SELF}::test_double_escape_interrupts_once",
        error=f"{_PILOT}::test_tui_pilot_ask_user_question_bar_roundtrip_and_escape",
    ),
    "enter": Coverage(
        test=f"{_JOURNEYS}::test_typed_prompt_response_receipt_and_history",
        error=f"{_SYSTEM}::test_tui_e2e_mid_run_cancel_recovers_cleanly",
    ),
    "shift+enter": Coverage(
        test=f"{_JOURNEYS}::test_typed_prompt_response_receipt_and_history",
        error_na="Inserts one newline into the draft; no external effect.",
    ),
    "up": Coverage(
        test=f"{_JOURNEYS}::test_typed_prompt_response_receipt_and_history",
        error_na="At the oldest history entry the cursor simply stops.",
    ),
    "down": Coverage(
        test=f"{_JOURNEYS}::test_typed_prompt_response_receipt_and_history",
        error_na="Past the newest entry the draft clears; no external effect.",
    ),
    "tab": Coverage(
        test=f"{_SELF}::test_slash_tab_completes_once",
        error_na="Unknown prefixes insert nothing and leave the draft intact.",
    ),
    "@": Coverage(
        test=f"{_SELF}::test_file_completion_keeps_chat_focus",
        error_na="No matching workspace file leaves the draft unchanged.",
    ),
}


# Palette actions that are not simple slash dispatch or a key binding.
PALETTE_ACTION_COVERAGE: dict[str, Coverage] = {
    "action_open_setup": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        deferred="DP-13b",
    ),
    "action_open_editor": Coverage(
        test=f"{_PALETTE}::test_handle_palette_command_action_dispatch",
        error_na="Notifies the configured $EDITOR/$VISUAL; never spawns or persists.",
    ),
}


# Every dispatchable slash command, including documented aliases.
SLASH_COVERAGE: dict[str, Coverage] = {
    "help": Coverage(
        test=f"{_SLASH}::test_tui_help_slash_command_renders",
        error_na="Read-only help output; no persistent state to cancel.",
    ),
    "clear": Coverage(
        test=f"{_SELF}::test_explicit_slash_command_dispatches_once",
        error=f"{_DISPLAY}::TestClearChatPanel::test_clears_tool_widgets",
    ),
    "new": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        deferred="DP-13g",
    ),
    "reset": Coverage(
        test=f"{_SELF}::test_explicit_slash_command_dispatches_once",
        error_na="Documented alias of /new; shares its path and persistence limits.",
    ),
    "compact": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue",
        error=f"{_SELF}::test_explicit_slash_command_dispatches_once",
    ),
    "undo": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue",
        error=f"{_SELF}::test_explicit_slash_command_dispatches_once",
    ),
    "revert": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_revert_by_snapshot_id_and_unknown_id",
        error=f"{_PILOT}::test_tui_pilot_slash_revert_by_snapshot_id_and_unknown_id",
    ),
    "continue": Coverage(
        test=f"{_SELF}::test_explicit_slash_command_dispatches_once",
        deferred="DP-13d",
    ),
    "interrupt": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_interrupt_reasoning_mcp_and_skill_commands",
        error=f"{_SYSTEM}::test_tui_e2e_mid_run_cancel_recovers_cleanly",
    ),
    "status": Coverage(
        test=f"{_SLASH}::test_tui_status_slash_command_renders_runtime_info",
        error_na="Read-only projection of bridge status; no failure branch is promised.",
    ),
    "doctor": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        error_na="Diagnostic output reports its own bounded failure text.",
    ),
    "security": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_security_renders_redacted_report",
        deferred="DP-10",
    ),
    "skills": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_interrupt_reasoning_mcp_and_skill_commands",
        error_na="Listing skills is read-only; a missing skill is reported, not destructive.",
    ),
    "skill": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        error_na="Documented alias of /skills; same handler and read-only listing.",
    ),
    "reasoning": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_interrupt_reasoning_mcp_and_skill_commands",
        error_na="Invalid values are ignored by the handler; no workspace effect.",
    ),
    "effort": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        error_na="Documented alias of /reasoning; same handler.",
    ),
    "thinking": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        error_na="Documented alias of /reasoning; same handler.",
    ),
    "theme": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error=f"{_JOURNEYS}::test_settings_save_cancel_restart",
    ),
    "queue": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue",
        error=f"{_DEADLOCKS}::TestSlashCommandsBridgeAndAppControls::test_slash_queue_preserves_deque_and_theme_saves",
    ),
    "fast": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        deferred="DP-13b",
    ),
    "provider": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        deferred="DP-13b",
    ),
    "model": Coverage(
        test=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
        error=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
    ),
    "settings": Coverage(
        test=f"{_SELF}::test_explicit_slash_command_dispatches_once",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    "setup": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
    ),
    "sessions": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        deferred="DP-13g",
    ),
    "timeline": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        error_na="Read-only modal; Escape close is asserted in the same test.",
    ),
    "diff": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        deferred="DP-13d",
    ),
    "fork": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        error=f"{_FORK_ISOLATION}::test_fork_session_assigns_new_unique_session_id",
    ),
    "share": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        deferred="DP-13g",
    ),
    "export": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        deferred="DP-13g",
    ),
    "rename": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        deferred="DP-13g",
    ),
    "worktree": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        deferred="DP-7",
    ),
    "mcp": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_interrupt_reasoning_mcp_and_skill_commands",
        error=f"{_USABILITY}::test_tui_slash_mcp_add_requires_trust_confirmation",
    ),
    "quit": Coverage(
        test=f"{_SELF}::test_explicit_slash_command_dispatches_once",
        error=f"{_SHUTDOWN}::test_quit_during_turn",
    ),
}


# Screen controls advertised by settings, setup, sessions and provider config.
# Each entry is (screen, widget id) and must be reachable when mounted.
SCREEN_CONTROLS: tuple[tuple[str, str], ...] = (
    ("settings", "active_route_summary"),
    ("settings", "field_theme"),
    ("settings", "field_diff_style"),
    ("settings", "field_scroll_speed"),
    ("settings", "field_conceal_sensitive"),
    ("settings", "field_lead_architect_provider"),
    ("settings", "field_lead_architect_model"),
    ("settings", "field_full_stack_engineer_provider"),
    ("settings", "field_full_stack_engineer_model"),
    ("settings", "field_qa_lead_provider"),
    ("settings", "field_qa_lead_model"),
    ("settings", "field_context_window"),
    ("settings", "save_btn"),
    ("settings", "cancel_btn"),
    ("settings", "baseurl_ollama"),
    ("settings", "apikey_openai"),
    ("settings", "test_openai"),
    ("settings", "copilot_login_btn"),
    ("settings", "copilot_logout_btn"),
    ("provider_config", "base_url_input"),
    ("provider_config", "api_key_input"),
    ("provider_config", "validation_msg"),
    ("provider_config", "save_btn"),
    ("provider_config", "cancel_btn"),
    ("setup", "setup_current_route"),
    ("setup", "setup_endpoint_input"),
    ("setup", "setup_discover_btn"),
    ("setup", "setup_runtime_select"),
    ("setup", "setup_model_select"),
    ("setup", "setup_verify_btn"),
    ("setup", "setup_status"),
    ("setup", "setup_save_btn"),
    ("setup", "setup_sample_btn"),
    ("setup", "setup_skip_btn"),
    ("sessions", "sessions_search"),
    ("sessions", "sessions_list"),
    ("sessions", "btn_session_resume"),
    ("sessions", "btn_session_fork"),
    ("sessions", "btn_session_revert"),
    ("sessions", "btn_session_delete"),
    ("sessions", "btn_session_new"),
)


SCREEN_COVERAGE: dict[tuple[str, str], Coverage] = {
    **{
        ("settings", control): Coverage(
            test=f"{_SELF}::test_settings_fields_are_reachable", deferred="DP-13b"
        )
        for control in (
            "baseurl_ollama", "apikey_openai", "test_openai",
            "copilot_login_btn", "copilot_logout_btn",
        )
    },
    ("settings", "active_route_summary"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error_na="Read-only route projection; formatting failures degrade to a notice.",
    ),
    ("settings", "field_theme"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    ("settings", "field_diff_style"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_scroll_speed"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    ("settings", "field_conceal_sensitive"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_lead_architect_provider"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_lead_architect_model"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_full_stack_engineer_provider"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_full_stack_engineer_model"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_qa_lead_provider"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_qa_lead_model"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "field_context_window"): Coverage(
        test=f"{_SELF}::test_settings_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("settings", "save_btn"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    ("settings", "cancel_btn"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error_na="Cancel discards the draft; the restart assertion proves nothing persisted.",
    ),
    ("provider_config", "base_url_input"): Coverage(
        test=f"{_SELF}::test_provider_config_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("provider_config", "api_key_input"): Coverage(
        test=f"{_SELF}::test_provider_config_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("provider_config", "validation_msg"): Coverage(
        test=f"{_SELF}::test_provider_config_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("provider_config", "save_btn"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        deferred="DP-13b",
    ),
    ("provider_config", "cancel_btn"): Coverage(
        test=f"{_SELF}::test_provider_config_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_current_route"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_endpoint_input"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        deferred="DP-13b",
    ),
    ("setup", "setup_discover_btn"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_runtime_select"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_model_select"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_verify_btn"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_status"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_save_btn"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_sample_btn"): Coverage(
        test=f"{_SELF}::test_setup_fields_are_reachable",
        deferred="DP-13b",
    ),
    ("setup", "setup_skip_btn"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error_na="Skip/Close only dismisses the modal; no partial save is attempted.",
    ),
    ("sessions", "sessions_search"): Coverage(
        test=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
        error=f"{_DEADLOCKS}::TestSessionScreenFocusAndSort::test_session_screen_sorts_by_timestamp_and_forks_while_search_focused",
    ),
    ("sessions", "sessions_list"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        deferred="DP-13g",
    ),
    ("sessions", "btn_session_resume"): Coverage(
        test=f"{_SELF}::test_session_fields_are_reachable",
        deferred="DP-13g",
    ),
    ("sessions", "btn_session_fork"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        error=f"{_FORK_ISOLATION}::test_fork_session_assigns_new_unique_session_id",
    ),
    ("sessions", "btn_session_revert"): Coverage(
        test=f"{_REVERT}::TestRealSessionScreenRevertFlow::test_cancel_keeps_v2_and_confirm_reverts_real_git_repo_to_v1",
        error=f"{_REVERT}::TestActionRevertSessionGuards::test_no_git_sha_notifies_warning",
    ),
    ("sessions", "btn_session_delete"): Coverage(
        test=f"{_SELF}::test_session_fields_are_reachable",
        deferred="DP-13g",
    ),
    ("sessions", "btn_session_new"): Coverage(
        test=f"{_SELF}::test_session_fields_are_reachable",
        deferred="DP-13g",
    ),
}


# Key labels used in the README table, normalised to our inventory keys.
_README_KEY_ALIASES = {"esc": "escape", "esc twice": "escape twice"}
_README = Path(__file__).resolve().parents[2] / "README.md"


def normalise_key(raw: str) -> str:
    key = " ".join(raw.replace("`", "").lower().split())
    return _README_KEY_ALIASES.get(key, key)


def documented_readme_keys() -> dict[str, str]:
    """Return ``{normalised key: README row action}`` from the key table.

    Only the table introduced by the ``| Key | Action |`` header is parsed, so
    unrelated tables that also use backticks (security tiers, env vars) are not
    mistaken for advertised keyboard controls.
    """

    text = _README.read_text(encoding="utf-8")
    rows: dict[str, str] = {}
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "| Key | Action |":
            in_table = True
            continue
        if not in_table:
            continue
        if not stripped:
            break
        if not stripped.startswith("|"):
            break
        if set(stripped) <= {"|", "-", " "}:
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        action = cells[1].strip("`").strip()
        for part in cells[0].split("/"):
            label = part.strip().strip("`").strip()
            if label:
                key = normalise_key(label)
                if key in rows:
                    raise ValueError(f"duplicate README shortcut: {key}")
                rows[key] = action
    return rows


def readme_slash_commands() -> set[str]:
    return set(re.findall(r"`/([\w-]+)(?=`|\s)", _README.read_text(encoding="utf-8")))


def documented_slash_commands() -> set[str]:
    """Include aliases in descriptions but exclude /<skill-name> placeholders."""
    return set(re.findall(r"(?<!\S)/([\w-]+)", SLASH_HELP))


def registry_slash_commands() -> set[str]:
    return set(_SIMPLE_COMMANDS)


EXPLICIT_SLASH_COMMANDS: frozenset[str] = frozenset(
    {
        "help",
        "clear",
        "new",
        "reset",
        "compact",
        "continue",
        "undo",
        "revert",
        "interrupt",
        "status",
        "settings",
        "setup",
        "sessions",
        "timeline",
        "quit",
    }
)

DOCUMENTED_SLASH_ALIASES: dict[str, str] = {
    "export": "share",
    "skill": "skills",
    "effort": "reasoning",
    "thinking": "reasoning",
}


def autocomplete_commands() -> set[str]:
    return {command.lstrip("/") for command in SLASH_COMMANDS}


def palette_actions() -> list[str]:
    return [action for _label, action, _help in STATIC_PALETTE_COMMANDS]


def palette_slash_targets() -> set[str]:
    targets: set[str] = set()
    for _label, action, _help in STATIC_PALETTE_COMMANDS:
        if action.startswith("slash:"):
            targets.add(action[len("slash:") :].split(maxsplit=1)[0])
    return targets
