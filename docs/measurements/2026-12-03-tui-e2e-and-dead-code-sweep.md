# Full-Stack TUI + System E2E Suite, Real-Behavior Upgrades & 4-Way Dead-Code Sweep

**Date:** 2026-12-03  
**Base Commit:** `e5fde84` (`main`)  
**Environment:** macOS (Apple Silicon), Python 3.11.15, local Ollama (`qwen3.5:9b`)

---

## 1. Full-Stack TUI + System E2E Suite (`tests/e2e/test_tui_system_e2e.py`)

Built a real end-to-end Textual + Orchestrator + Tools + ApprovalGate + RollbackManager + SqliteSessionStore + Git integration suite driving the live `AgentApp` UI through Textual's headless `run_test()` pilot with zero mocked bridge or orchestrator internals:

| Test | Real Functionality Verified | Mode |
|---|---|---|
| `test_tui_e2e_real_read_edit_verify_commit_and_sqlite_persistence` | Real `AgentApp` → `AgentBridge` → `EventBus`/`MessageBus` → `Orchestrator` → `read_file` → `edit_file` → `pytest` verify → git repo change + `SqliteSessionStore` persistence + TUI sidebar/chat state | Deterministic CI |
| `test_tui_e2e_interactive_bash_approval_deny_and_allow_buttons` | Real `bash` permission gate → `ToolPermissionRequired` typed event → Turn 1 **Deny** blocks side effects on disk; Turn 2 **Allow** executes real sandboxed `bash`, writes file to disk, and mounts `BashBlock` | Deterministic CI |
| `test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new` | Real slash commands (`/diff`, `/status`, `/doctor`, `/share` with secret redaction, `/new`) via `#user_input` + `BridgeUiServicesMixin` | Deterministic CI |
| `test_tui_e2e_mid_run_cancel_recovers_cleanly` | Mid-turn `force_interrupt()` cancels active run cleanly, resets `agent_running`, and preserves workspace files | Deterministic CI |
| `test_tui_e2e_real_session_screen_timeline_fork_and_git_revert` | Real turn snapshot → `/timeline` (`TimelineScreen`) → `/fork` (canonical SQLite + snapshot) → `/sessions` (`SessionScreen`) → `#btn_session_revert` → `RevertConfirmScreen` `#btn_confirm` → real `git checkout` restores `v1` on disk | Deterministic CI |
| `test_tui_e2e_real_settings_and_setup_screens_and_theme_persist` | Real `ctrl+s` (`SettingsScreen` save), `/setup` (`SetupScreen` skip/close), and `/theme dracula` persistence to isolated prefs | Deterministic CI |
| `test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue` | Real `Shift+Tab` Plan Mode toggle, role cycling, live typing `@calc` into `ChatTextArea` triggering `FilePickerOverlay` on real workspace files, `/queue`, `/compact`, and `/undo` confirmation modal (`#btn_yes`) | Deterministic CI |
| `test_tui_e2e_real_eventbus_streaming_todo_and_bash_widgets` | Real backend typed events (`ResponseStreamChunk`, `ToolExecuteStart`, `ToolExecuteFinish`) over `EventBus` → `MessageBus` → `AgentBridge` → `AgentApp` mounting `StreamView`, `TodoListWidget`, and `BashBlock` | Deterministic CI |
| `test_tui_e2e_live_ollama_full_stack_edit` | Live Ollama (`qwen3.5:9b`) driving `AgentApp` end-to-end to edit a workspace file and pass `pytest` | `@pytest.mark.ollama` / `@pytest.mark.real_llm` |

### Mock-Heavy / Source-Scraping TUI Unit Tests Upgraded to Real Functionality
- `tests/unit/test_slash_diff_fork.py`: Replaced `read_text()` source scraping with real headless `AgentApp.run_test()` execution of `/diff` (real git hunk rendered in `#chat_log`) and `/fork` (real forked SQLite session + snapshot file).
- `tests/unit/test_tui_session_resumption.py`: Replaced `DummyBridge` + `MockMessageManager` + `MagicMock` with real `AgentApp.run_test()` + `AgentBridge.resume_session()` + `Orchestrator.msg_mgr` + `EventBus`/`MessageBus` → `#chat_log` widget hydration.
- `tests/unit/test_session_screen_revert_confirm.py`: Added `TestRealSessionScreenRevertFlow` exercising real `SessionScreen` + `RevertConfirmScreen` Cancel & Confirm against a real temporary `git` repo (zero `subprocess.run` mock).
- `tests/unit/test_tui_pilot_suite.py`: Upgraded bracketed-markup tool tests to flow real `ToolExecuteStart` / `ToolExecuteFinish` typed events over `orch.event_bus` → `MessageBus` → `AgentBridge` → `AgentApp` (mounting real `BashBlock`) instead of direct handler invocation.

---

## 2. Six Real Production Bugs Surfaced & Fixed

1. **macOS `sandbox-exec` broke `git` commands (`src/tools/sandbox.py`):**  
   Seatbelt (`H-11`) denied `~/.gitconfig` reads, breaking `git_diff`, `git_status`, and TUI `/diff`. Fixed by defaulting `GIT_CONFIG_GLOBAL=os.devnull`, `GIT_CONFIG_NOSYSTEM="1"`, and `GIT_TERMINAL_PROMPT="0"` in the macOS `sandbox-exec` environment.

2. **`EventBus._build_typed_event` dropped `session.hydrated` & `handle_session_hydrated` lacked workspace/unmount guards (`src/core/orchestration/event_bus.py`, `src/core/orchestration/orchestrator_event_subscriptions.py`, `tui/tui_src/ui/_app_session_mixin.py`):**  
   CamelCase payloads (`sessionId`, `task`, `workspace`) raised `TypeError` and dropped `SessionHydrated`; once delivered, stale unclosed orchestrators replied across workspaces and empty/teardown hydration cleared `#chat_log` or raised `NoMatches`. Fixed field mapping/filtering, added `weakref` + workspace scoping in `_register_session_hydration_subscription`, and guarded `handle_session_hydrated` against foreign workspaces, empty messages, and closing apps.

3. **Explicit typed `EventBus` clobbered by stale `ProviderManager._event_bus` (`src/core/orchestration/orchestrator.py`, `src/core/orchestration/orchestrator_provider_init.py`, `src/core/orchestration/approval_gate.py`, `tui/tui_src/ui/_bridge_subscriptions.py`):**  
   An earlier `Orchestrator(event_bus=None)` left an untyped `EventBus(typed_bus=None)` on the singleton `ProviderManager`, overwriting `AgentBridge`'s explicitly passed typed `EventBus` and silently dropping `ToolPermissionRequired` (deadlocking interactive approval for 120s). Fixed by preserving `_explicit_event_bus` in `_wire_provider_manager()`, plus fail-closed `cancel_all_pending_gates()` + `_cancel_event.set()` in `AgentBridge.cleanup()`. Added regression test in `tests/unit/test_orchestrator_telemetry.py`.

4. **`get_event_bus()` held a shut-down `MessageBus` after `reset_typed_bus()` (`src/core/orchestration/event_bus.py`):**  
   `get_event_bus()` now automatically re-attaches `get_typed_bus()` whenever `_default_bus._typed` is `None` or shut down.

5. **`/fork` failed on active TUI sessions (`tui/tui_src/ui/_bridge_ui_services.py`, `tui/tui_src/ui/_app_session_mixin.py`):**  
   Empty startup `SessionHydrated` overwrote `app._session_id` with `"default"`, and `BridgeUiServicesMixin.fork_session()` raised `ValueError: source session 'default' does not exist` when live history had not yet been written under `current_id`. Fixed by preserving non-default session IDs on empty hydration and seeding active bridge history into `SqliteSessionStore` before forking when absent.

6. **`Shift+Tab` Plan Mode binding was swallowed by Textual's `Screen` (`tui/tui_src/ui/app.py`):**  
   `("shift+tab", "toggle_plan_mode", "plan")` lacked `priority=True`, so Textual's built-in `focus_previous` binding consumed `Shift+Tab` before `AgentApp` ever saw it. Changed to `Binding("shift+tab", "toggle_plan_mode", "plan", priority=True)`.

---

## 3. 4-Way Dead-Code & Reachability Sweep

### Leg 1 — AST Entrypoint Import-Graph Reachability
- Scanned **339** production modules under `src/` and `tui/tui_src/`.
- **315** directly reachable from static runtime entrypoints; remaining modules were re-exported UI components, `src/core/evaluation/__main__.py`, `src/tools/_result.py`, `src/core/indexing/lsp_runtime.py`, and test-covered tool modules (`interaction_tools.py`, `lsp_tools.py`, `system_tools.py`). Zero orphaned zombie subsystems.

### Leg 2 — `vulture` Static Dead-Code Scan
- **Before pruning:** 14 findings at `>=80%` confidence; 738 at `>=60%` confidence (~104K LOC).
- **After pruning:** **12** findings at `>=80%` confidence (all intentional: `__exit__` protocol params, backward-compat kwargs, `file_tools.py` lazy-compat re-exports, and `SeverityLevel` cast annotation); **703** at `>=60%` confidence.

### Leg 3 — Production vs. Test-Only Symbol Classification & Pruning
- **45 confirmed 0-reference dead symbols pruned** (~520 lines removed across 31 files, plus 4 newly-unused imports cleaned via `ruff` and `old_role` → `_old_role` in `watch_active_role`).
- Retained documented public API helpers (`pending_gate_binding`, `analyze_command`) and 45 test-only reset/support helpers.

### Leg 4 — Full-Stack Runtime Coverage (`tests/e2e` + `tests/integration_real` + `tests/acceptance`)
- **Before TUI real-functionality expansion:** `19,391 / 46,382` statements (**41.8%**), 23 modules (`>=20` stmts) at 0%.
- **After TUI real-functionality expansion:** **`21,406 / 47,247` statements (45.3%, +2,015 live statements)**, dropping 0%-full-stack modules from **23 → 14**!
  - Newly covered live end-to-end (9 TUI modules): `settings/screen.py`, `setup/screen.py`, `session_list.py`, `session_screen.py`, `timeline.py`, `bash_block.py`, `stream_view.py`, `todo_list.py`, `config_writer.py`.
  - Remaining 14 modules at 0% full-stack coverage (all legitimate): 9 standalone CLI subcommands (`_doctor_render.py`, `diff_cmd.py`, `local_launch_cmd.py`, `mcp_cmd.py`, `mcp_presets.py`, `session_cmd.py`, `setup_cmd.py`, `skill_cmd.py`, `status_cmd.py`), Windows-only `_sandbox_windows.py` (tested on `windows-latest` CI), `oauth/screen.py`, `_bridge_provider_actions.py`, `thinking.py`, and dev fallback `mock_eventbus.py`.
