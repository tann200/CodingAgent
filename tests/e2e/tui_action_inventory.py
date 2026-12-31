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
_SESSIONS = "tests/e2e/test_tui_session_journeys.py"
_LIFECYCLE = f"{_SESSIONS}::test_restart_search_fork_resume_and_delete"
_PRIVATE = f"{_SESSIONS}::test_private_turn_and_restart"
_JOURNEYS = "tests/e2e/test_tui_user_journeys.py"
_STREAM = "tests/e2e/test_tui_stream_journeys.py"
_SIDEBAR = "tests/e2e/test_tui_sidebar_journeys.py"
_SETTLEMENT = "tests/e2e/test_tui_settlement_journeys.py"
_MENUS = "tests/e2e/test_tui_menu_focus.py"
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
_MCP = "tests/e2e/test_tui_mcp.py"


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
        test=f"{_JOURNEYS}::test_edit_updates_sidebar_and_expandable_evidence",
        error=f"{_SYSTEM}::test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue",
    ),
    "approve_active_permission": Coverage(
        test=f"{_SETTLEMENT}::test_pending_gate_interrupt_and_other_session",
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
    "toggle_turbo": Coverage(
        test="tests/e2e/test_tui_trust_and_calm.py::test_turbo_asks_nothing_shows_itself_and_ends",
        error="tests/unit/test_session_approvals.py::test_turbo_leaves_out_the_question_but_not_the_checks",
    ),
    "toggle_sidebar": Coverage(
        test=f"{_SIDEBAR}::test_sidebar_breakpoint_override_and_queue",
        error=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
    ),
    "toggle_console": Coverage(
        test=f"{_MENUS}::test_palette_keyboard_selection_and_drawers",
        error_na="Pure local visibility toggle; no persisted or external state.",
    ),
    "show_commands": Coverage(
        test=f"{_MENUS}::test_palette_select_setup_by_mouse_then_cancel",
        error=f"{_MENUS}::test_modal_escape_restores_draft_and_cursor",
    ),
    "open_settings": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    "copy_answer": Coverage(
        test="tests/unit/test_tui_answers_and_choices.py::test_copy_commands",
        error_na="Without an answer it only shows a notice (same test).",
    ),
    "open_model_picker": Coverage(
        test=f"{_SELF}::test_binding_key_dispatches_once",
        error=f"{_JOURNEYS}::test_model_menu_empty_and_missing_provider",
    ),
    "quit_app": Coverage(
        test=f"{_SHUTDOWN}::test_single_responsive_shutdown",
        error=f"{_SHUTDOWN}::test_expired_ui_deadline_does_not_restart_cleanup",
    ),
    "open_sessions": Coverage(
        test=f"{_MENUS}::test_session_arrows_move_one_row_and_search_resets",
        error=f"{_MENUS}::test_modal_escape_restores_draft_and_cursor",
    ),
    "open_profile_settings": Coverage(
        test="tests/e2e/test_tui_projects.py::test_f6_opens_the_settings_at_the_security_section",
        error_na="The except branch only notifies; the settings screen itself is covered by the ctrl+s row.",
    ),
}


# Advertised gestures handled inside widgets or by the native palette.
INPUT_GESTURE_COVERAGE: dict[str, Coverage] = {
    "ctrl+p": Coverage(
        test=f"{_JOURNEYS}::test_menu_navigation_and_responsive_sidebar",
        error=f"{_MENUS}::test_modal_escape_restores_draft_and_cursor",
    ),
    "escape twice": Coverage(
        test=f"{_STREAM}::test_stream_and_recovery",
        error=f"{_PILOT}::test_tui_pilot_ask_user_question_bar_roundtrip_and_escape",
    ),
    "enter": Coverage(
        test=f"{_JOURNEYS}::test_typed_prompt_response_receipt_and_history",
        error=f"{_STREAM}::test_stream_and_recovery",
    ),
    "ctrl+j": Coverage(
        test="tests/e2e/test_tui_projects.py::test_a_new_line_in_every_terminal",
        error_na="Inserts a line break; nothing to cancel.",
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
        error=f"{_MENUS}::test_unknown_tab_preserves_input_and_empty_timeline_dismisses",
    ),
    "@": Coverage(
        test=f"{_SELF}::test_file_completion_keeps_chat_focus",
        error_na="No matching workspace file leaves the draft unchanged.",
    ),
}


# Palette actions that are not simple slash dispatch or a key binding.
PALETTE_ACTION_COVERAGE: dict[str, Coverage] = {
    "action_open_setup": Coverage(
        test=f"{_MENUS}::test_palette_select_setup_by_mouse_then_cancel",
        error=f"{_JOURNEYS}::test_setup_route_failure_preserves_previous_and_save_reopens",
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
        error=_LIFECYCLE,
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
    "redo": Coverage(
        test="tests/e2e/test_tui_undo.py::test_undo_and_redo_with_files",
        error=f"{_SELF}::test_explicit_slash_command_dispatches_once",
    ),
    "revert": Coverage(
        test=f"{_PILOT}::test_tui_pilot_slash_revert_by_snapshot_id_and_unknown_id",
        error=f"{_PILOT}::test_tui_pilot_slash_revert_by_snapshot_id_and_unknown_id",
    ),
    "continue": Coverage(
        test=f"{_STREAM}::test_stream_and_recovery",
        error=f"{_STREAM}::test_stream_and_recovery",
    ),
    "project": Coverage(
        # S8 item 4: a bare /project shows where the points come from;
        # /project <folder> opens another project (test_another_project_is_opened).
        test="tests/e2e/test_tui_projects.py::test_project_shows_where_each_point_comes_from",
        error="tests/e2e/test_tui_projects.py::test_a_wrong_folder_is_explained",
    ),
    "unfinished": Coverage(
        test="tests/e2e/test_tui_unfinished.py::test_list_and_go_on",
        error="tests/e2e/test_tui_unfinished.py::test_unknown_number_shows_the_list",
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
    "security-review": Coverage(
        test="tests/unit/test_security_profiles.py::test_the_tui_security_review_command_shows_the_report",
        error="tests/unit/test_security_profiles.py::test_the_tui_security_review_command_says_when_a_folder_is_missing",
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
        test=f"{_MENUS}::test_help_aliases_and_unknown_submission",
        error_na="Documented alias of /reasoning; same handler.",
    ),
    "thinking": Coverage(
        test=f"{_MENUS}::test_help_aliases_and_unknown_submission",
        error_na="Documented alias of /reasoning; same handler.",
    ),
    "thoughts": Coverage(
        test="tests/e2e/test_tui_shows_the_work.py::test_thinking_tools_files_and_tasks_are_shown",
        error_na="Only shows or hides lines; another word is refused with a note.",
    ),
    "turbo": Coverage(
        test="tests/e2e/test_tui_trust_and_calm.py::test_turbo_asks_nothing_shows_itself_and_ends",
        error="tests/unit/test_session_approvals.py::test_turbo_leaves_out_the_question_but_not_the_checks",
    ),
    "tasks": Coverage(
        test="tests/e2e/test_tui_shows_the_work.py::test_thinking_tools_files_and_tasks_are_shown",
        error_na="Read-only list.",
    ),
    "models": Coverage(
        test="tests/e2e/test_tui_shows_the_work.py::test_new_command_names",
        error_na="Documented alias of /model; same handler.",
    ),
    "exit": Coverage(
        test="tests/e2e/test_tui_shows_the_work.py::test_new_command_names",
        error_na="Same action as /quit.",
    ),
    "theme": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error=f"{_JOURNEYS}::test_settings_save_cancel_restart",
    ),
    "queue": Coverage(
        test=f"{_SIDEBAR}::test_sidebar_provider_usage_and_new_session",
        error=f"{_DEADLOCKS}::TestSlashCommandsBridgeAndAppControls::test_slash_queue_preserves_deque_and_theme_saves",
    ),
    "fast": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        error=f"{_JOURNEYS}::test_model_menu_empty_and_missing_provider",
    ),
    "provider": Coverage(
        test="tests/e2e/test_tui_providers.py::test_the_list_can_be_searched_and_says_what_is_missing",
        error=f"{_JOURNEYS}::test_model_menu_empty_and_missing_provider",
    ),
    "model": Coverage(
        test="tests/e2e/test_tui_providers.py::test_the_list_can_be_searched_and_says_what_is_missing",
        error=f"{_JOURNEYS}::test_model_menu_empty_and_missing_provider",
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
        error=_LIFECYCLE,
    ),
    "timeline": Coverage(
        test=f"{_MENUS}::test_help_aliases_and_unknown_submission",
        error=f"{_MENUS}::test_unknown_tab_preserves_input_and_empty_timeline_dismisses",
    ),
    "diff": Coverage(
        test=f"{_SETTLEMENT}::test_failed_edit_receipt_matches_disk",
        error=f"{_STREAM}::test_diff_outside_repository",
    ),
    "notes": Coverage(
        test="tests/unit/test_test_notes.py::test_the_tui_notes_command_shows_the_last_note",
        error="tests/unit/test_test_notes.py::test_the_tui_notes_command_says_when_there_are_none",
    ),
    "fork": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_session_screen_timeline_fork_and_git_revert",
        error=f"{_FORK_ISOLATION}::test_fork_session_assigns_new_unique_session_id",
    ),
    "copy": Coverage(
        test="tests/unit/test_tui_answers_and_choices.py::test_copy_commands",
        error="tests/unit/test_tui_answers_and_choices.py::test_missing_clipboard_program_is_no_error",
    ),
    "share": Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new",
        error=f"{_SESSIONS}::test_redacted_export_failure_and_retry",
    ),
    "export": Coverage(
        test=f"{_SESSIONS}::test_redacted_export_failure_and_retry",
        error=_PRIVATE,
    ),
    "rename": Coverage(
        test=_LIFECYCLE,
        error=_PRIVATE,
    ),
    "worktree": Coverage(
        test=f"{_SLASH}::test_registered_command_dispatches_once_without_prompt_fallback",
        deferred="DP-7",
    ),
    "mcp": Coverage(
        test=f"{_MCP}::test_mcp_opens_a_screen",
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
    ("settings", "field_autonomous"),
    ("settings", "field_autonomous_permissive"),
    ("settings", "field_operational_provider"),
    ("settings", "field_operational_model"),
    ("settings", "field_strategic_provider"),
    ("settings", "field_strategic_model"),
    ("settings", "field_context_limit"),
    ("settings", "field_security_profile"),
    ("settings", "field_security_off"),
    ("settings", "field_security_required"),
    ("settings", "settings_models"),
    ("settings", "save_btn"),
    ("settings", "cancel_btn"),
    ("settings", "baseurl_strata"),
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
    ("delete_session", "cancel_delete"),
    ("delete_session", "confirm_delete"),
    ("mcp", "mcp_search"),
    ("mcp", "mcp_list"),
    ("mcp_add", "mcp_add_name"),
    ("mcp_add", "mcp_add_command"),
    ("mcp_add", "mcp_add_scope"),
    ("mcp_add", "mcp_add_suggest"),
    ("mcp_add", "mcp_add_test"),
    ("mcp_add", "mcp_add_save"),
    ("mcp_add", "mcp_add_cancel"),
    ("mcp_preset", "mcp_preset_search"),
    ("mcp_preset", "mcp_preset_list"),
    ("mcp_trust", "mcp_trust_yes"),
    ("mcp_trust", "mcp_trust_no"),
)


SCREEN_COVERAGE: dict[tuple[str, str], Coverage] = {
    **{
        ("settings", control): Coverage(
            test=f"{_JOURNEYS}::test_copilot_cancel_and_disconnect_retry",
            error=f"{_JOURNEYS}::test_copilot_cancel_and_disconnect_retry",
        )
        for control in (
            "copilot_login_btn", "copilot_logout_btn",
        )
    },
    ("settings", "baseurl_strata"): Coverage(
        test=f"{_JOURNEYS}::test_settings_provider_route_persists_restarts_and_redacts",
        error=f"{_JOURNEYS}::test_invalid_endpoint_and_failed_route_save_keep_active_adapter",
    ),
    **{
        ("settings", control): Coverage(
            test=f"{_JOURNEYS}::test_settings_rejects_invalid_input_and_recovers_provider_write_failure",
            error=f"{_JOURNEYS}::test_settings_rejects_invalid_input_and_recovers_provider_write_failure",
        )
        for control in ("apikey_openai", "test_openai")
    },
    ("settings", "active_route_summary"): Coverage(
        test=f"{_JOURNEYS}::test_settings_provider_route_persists_restarts_and_redacts",
        error_na="Read-only route projection; formatting failures degrade to a notice.",
    ),
    ("settings", "field_theme"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    **{
        ("settings", control): Coverage(
            test=f"{_JOURNEYS}::test_settings_display_fields_persist_and_reopen",
            error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
        )
        for control in (
            "field_diff_style",
            "field_autonomous",
            "field_autonomous_permissive",
        )
    },
    **{
        ("settings", control): Coverage(
            test=f"tests/e2e/test_tui_every_option.py::{name}",
            error_na="A failed write keeps the form open, as for the other fields.",
        )
        for control, name in (
            ("field_context_limit", "test_the_context_limit_reaches_the_agent_and_the_window"),
            ("settings_models", "test_the_settings_lead_to_the_list_of_models"),
        )
    },
    **{
        ("settings", control): Coverage(
            test="tests/unit/test_security_profiles.py::test_the_settings_security_section_saves_the_profile_and_the_switch",
            error_na="A failed write keeps the form open, as for the other fields.",
        )
        for control in ("field_security_profile", "field_security_off", "field_security_required")
    },
    ("settings", "field_scroll_speed"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    **{
        ("settings", f"field_{role}_{field}"): Coverage(
            test=f"{_JOURNEYS}::{journey}",
            error=f"{_JOURNEYS}::test_invalid_endpoint_and_failed_route_save_keep_active_adapter",
        )
        for role, journey in (
            ("operational", "test_settings_route_used_by_next_request"),
            ("strategic", "test_settings_provider_route_persists_restarts_and_redacts"),
        )
        for field in ("provider", "model")
    },
    ("settings", "save_btn"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error=f"{_JOURNEYS}::test_settings_write_failure_cancel_and_retry",
    ),
    ("settings", "cancel_btn"): Coverage(
        test=f"{_JOURNEYS}::test_settings_save_cancel_restart",
        error_na="Cancel discards the draft; the restart assertion proves nothing persisted.",
    ),
    ("provider_config", "base_url_input"): Coverage(
        test=f"{_JOURNEYS}::test_provider_config_local_endpoint_validation",
        error=f"{_JOURNEYS}::test_provider_config_local_endpoint_validation",
    ),
    **{
        ("provider_config", control): Coverage(
            test=f"{_JOURNEYS}::test_provider_config_cloud_key_validation_save_and_cancel",
            error=f"{_JOURNEYS}::test_provider_config_cloud_key_validation_save_and_cancel",
        )
        for control in ("api_key_input", "validation_msg", "save_btn", "cancel_btn")
    },
    **{
        ("setup", control): Coverage(
            test=f"{_JOURNEYS}::test_setup_route_failure_preserves_previous_and_save_reopens",
            error=f"{_JOURNEYS}::test_setup_route_failure_preserves_previous_and_save_reopens",
        )
        for control in (
            "setup_current_route", "setup_endpoint_input", "setup_discover_btn",
            "setup_runtime_select", "setup_model_select", "setup_verify_btn",
            "setup_status", "setup_save_btn",
        )
    },
    ("setup", "setup_sample_btn"): Coverage(
        test="tests/unit/test_local_setup.py::test_tui_setup_screen_keyboard_retry_and_start_sample",
        error="tests/unit/test_local_setup.py::test_tui_setup_screen_keyboard_retry_and_start_sample",
    ),
    ("setup", "setup_skip_btn"): Coverage(
        test=f"{_SYSTEM}::test_tui_e2e_real_settings_and_setup_screens_and_theme_persist",
        error_na="Skip/Close only dismisses the modal; no partial save is attempted.",
    ),
    ("sessions", "sessions_search"): Coverage(
        test=f"{_MENUS}::test_session_arrows_move_one_row_and_search_resets",
        error=f"{_MENUS}::test_modal_escape_restores_draft_and_cursor",
    ),
    ("sessions", "sessions_list"): Coverage(
        test=f"{_MENUS}::test_session_selection_stays_visible_beyond_first_page",
        error=f"{_MENUS}::test_modal_escape_restores_draft_and_cursor",
    ),
    ("sessions", "btn_session_resume"): Coverage(
        test=_LIFECYCLE,
        error=_LIFECYCLE,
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
        test=_LIFECYCLE,
        error=_LIFECYCLE,
    ),
    ("sessions", "btn_session_new"): Coverage(
        test=f"{_MENUS}::test_empty_session_new_dispatches_once",
        error=_PRIVATE,
    ),
    ("delete_session", "cancel_delete"): Coverage(test=_LIFECYCLE, error=_LIFECYCLE),
    ("delete_session", "confirm_delete"): Coverage(test=_LIFECYCLE, error=_LIFECYCLE),
    ("mcp", "mcp_search"): Coverage(
        test=f"{_MCP}::test_the_list_shows_state_in_words_and_the_tool_count",
        error=f"{_MCP}::test_a_search_with_no_result_says_so",
    ),
    ("mcp", "mcp_list"): Coverage(
        test=f"{_MCP}::test_mcp_opens_a_screen",
        error=f"{_MCP}::test_a_broken_entry_says_so_and_does_not_crash",
    ),
    ("mcp_add", "mcp_add_name"): Coverage(
        test=f"{_MCP}::test_a_server_is_added_with_a_test_before_saving",
        error=f"{_MCP}::test_an_empty_name_or_command_says_what_to_do",
    ),
    ("mcp_add", "mcp_add_command"): Coverage(
        test=f"{_MCP}::test_a_server_is_added_with_a_test_before_saving",
        error=f"{_MCP}::test_a_missing_program_is_named_with_where_to_get_it",
    ),
    ("mcp_add", "mcp_add_scope"): Coverage(
        test=f"{_MCP}::test_the_scope_says_all_projects_or_this_project",
        error_na="The choice only picks where the entry is saved; a failed write is reported by the save row.",
    ),
    ("mcp_add", "mcp_add_suggest"): Coverage(
        test=f"{_MCP}::test_the_suggestions_fill_the_form_and_save_nothing",
        error=f"{_MCP}::test_mcp_fields_are_reachable",
    ),
    ("mcp_add", "mcp_add_test"): Coverage(
        test=f"{_MCP}::test_a_server_is_added_with_a_test_before_saving",
        error=f"{_MCP}::test_a_missing_program_is_named_with_where_to_get_it",
    ),
    ("mcp_add", "mcp_add_save"): Coverage(
        test=f"{_MCP}::test_a_server_is_added_with_a_test_before_saving",
        error=f"{_MCP}::test_the_trust_question_shows_the_whole_command",
    ),
    ("mcp_add", "mcp_add_cancel"): Coverage(
        test=f"{_MCP}::test_an_empty_name_or_command_says_what_to_do",
        error_na="Cancel is the way out; the same test asserts nothing was saved.",
    ),
    ("mcp_preset", "mcp_preset_search"): Coverage(
        test=f"{_MCP}::test_the_suggestions_fill_the_form_and_save_nothing",
        error=f"{_MCP}::test_a_suggestion_search_with_no_result_says_so",
    ),
    ("mcp_preset", "mcp_preset_list"): Coverage(
        test=f"{_MCP}::test_the_suggestions_fill_the_form_and_save_nothing",
        error=f"{_MCP}::test_mcp_fields_are_reachable",
    ),
    ("mcp_trust", "mcp_trust_yes"): Coverage(
        test=f"{_MCP}::test_a_server_is_added_with_a_test_before_saving",
        error_na="A failed write after yes is reported by the save row; the button only confirms.",
    ),
    ("mcp_trust", "mcp_trust_no"): Coverage(
        test=f"{_MCP}::test_the_trust_question_shows_the_whole_command",
        error_na="Cancel is the error branch itself; the same test asserts nothing was saved.",
    ),
}


# Key labels used in the README table, normalised to our inventory keys.
_README_KEY_ALIASES = {"esc": "escape", "esc twice": "escape twice"}
_README = Path(__file__).resolve().parents[2] / "docs/GUIDE.md"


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
        "redo",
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
    "models": "model",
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
