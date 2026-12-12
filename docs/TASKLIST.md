# CodingAgent Master Remediation & Gap-Closure Tasklist (`docs/TASKLIST.md`)

**Derived From:**
- [`docs/audit/2026-12-10-full-engineering-audit.md`](audit/2026-12-10-full-engineering-audit.md) (Latest Full-Spectrum Audit)
- [`docs/plan/2026-12-10-audit-remediation-plan.md`](plan/2026-12-10-audit-remediation-plan.md) (Active remediation plan)
- [`docs/audit/2026-12-02-full-engineering-audit.md`](audit/2026-12-02-full-engineering-audit.md)
- [`docs/audit/2026-11-30-delta-audit-and-local-harness-comparison.md`](audit/2026-11-30-delta-audit-and-local-harness-comparison.md)
- [`docs/audit/2026-11-29-full-engineering-audit.md`](audit/2026-11-29-full-engineering-audit.md)
- [`docs/SPEC.md`](SPEC.md)
- 2025–2026 Local-AI Coding Agent Gap Analysis (vs. `Aider`, `OpenCode`, `Cline`, `Goose`, `Nanocoder`, `Qwen Code`, `Mistral Vibe`, `Pi-Mono`)

**Execution Rule:** Every task MUST comply with [`docs/SPEC.md`](SPEC.md) and pass:
```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/integration_real tests/acceptance tests/e2e tests/benchmarks \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501
.venv/bin/python -m ruff check src tests tui --isolated --select=F821 --no-cache
.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary
```

---

## Live Status Dashboard (Updated 2026-12-10 post-tool-slimming, QE/security stack, test-suite remediation & cross-platform hardening)

Current TUI follow-up work is tracked separately in the
[December 12 TUI review and task plan](plan/2026-12-12-tui-simplification-review.md).
It does not amend the December 10 audit baseline or imply runtime performance
improvements without measurements.

Current audit findings and release gates are in the [December 10 audit](audit/2026-12-10-full-engineering-audit.md) and its [implementation plan](plan/2026-12-10-audit-remediation-plan.md). The dashboard below is a history of prior remediation, not a current release verdict.
Live repository state uses the unified 6-stage `AgentRunner` single-agent architecture (`23` flat registered tools across `10/14/18` tiered toolsets including unified `lsp`, `ask_user`, and `security_scan`, `git-write` on-demand group, `21` executable-verified evaluation scenarios, NVIDIA NIM adapter, Qwen4/MoE offload planner, and cross-platform startup scripts).

| Tier / Scope | Tasks | Status | Commit Evidence / Notes |
| :--- | :--- | :---: | :--- |
| **Tiers 0–6** (Historical Audit & Lean Arch) | `TASK-01` – `TASK-45` | **DONE** | Historical closure (`1c00ad6`–`633ce3b`); server/scheduler/OTel/subagent rows superseded by Phase 1–3 single-agent pruning |
| **Tiers 7–8** (Config, TUI Boundary, Quality) | `TASK-46` – `TASK-48` | **DONE** | Unified 6-layer config resolver, bridge-only TUI boundary (now including `src.cli`), lifecycle phase cards, redacted quality evidence |
| **2026-12-02 Single-Agent Pruning** | Phases 0–3 (`5a42efc`–`9f7d6ca`) | **DONE** | Added NVIDIA NIM preset/adapter; removed ~25K+ LOC of dead server/scheduler/OTel/subagent/unexposed tool code; renamed 54 numbered sprint tests |
| **2026-12-02 Audit Remediation** | Phases 1–4 (`08f971c`–`e5fde84`) | **DONE** | Closed MCP WS/SSE redirect SSRF (`N-1`), fail-closed `permissions.json` (`H-10`), hook SHA-256 & script trust (`H-12`), `#` bash parser parity (`H-13`), `C-2` residual `SAFE_COMMANDS`/`sed`/`tar`, file-safety parity (`N-2`), universal secret redaction (`H-15`/`M-3`/`M-4`/`M-10`), `H-1`/`H-3`/`H-8`/`M-6` orchestration fixes, macOS SBPL `$HOME` deny-by-default (`H-11`), Linux `bwrap` live CI acceptance, Windows Job Object sandbox + `windows-latest` CI runner, Ollama 4096 `num_ctx` reload fix, 12-task multi-file local benchmark harness + multi-peer harness, 16 legacy scripts pruned, all >1,000-LOC modules split <1,000 LOC, live Ollama acceptance (6/6) + 3-task pilot |
| **2026-12-03/04 TUI E2E, Sweep & Polish** | Full-Stack TUI E2E + Dead-Code Sweep + Phases 1–4 (`7e4c57a`, `48fd5ea`) | **DONE** | Built 11-test deterministic + live Ollama full-stack TUI E2E suite (`tests/e2e/test_tui_system_e2e.py`), upgraded 4 mock-heavy TUI unit suites to real `AgentApp.run_test()` flows, fixed 7 real bugs, pruned 45 confirmed 0-ref dead symbols, built docked keyboard `ApprovalBar` (`Alt+Y`/`Alt+A`/`Alt+N`), compacted right sidebar, fixed `ThinkingProcess` monotonic timer + chunk coalescing, scoped per-bridge `EventBus`/`MessageBus`, threaded real `app._session_id`, split `_bridge_ui_services.py` (956→559 LOC) |
| **2026-12-07 Windows/Gemini/NVIDIA Fixes & Live Evals** | Bottlenecks #1–#2, Debt-Poisoning, Post-Commit LLM & Probe Fixes, Model Refresh, Gemini & NVIDIA NIM 12-Task Evals (`c27067e`–`d7ebb38`) | **DONE** | Pruned residual dead scheduler/VectorStore/OTel/rollback plumbing; fixed autonomous post-edit test loops; eliminated post-commit synchronous `compact_callback` LLM calls; fixed `should_probe_provider()` remote probe bug; switched local defaults to `127.0.0.1`; cached `LmStudioAdapter.get_loaded_context_length()`; refreshed Gemini (`gemini-3.5-flash`) and NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`) defaults; recorded live 12-task Gemini (`10/12`) and NVIDIA NIM (`11/12`, `12/12` clean exits) evals |
| **2026-12-08 Deep Security, Tool-Schema & Orchestration Hardening** | Trust boundaries, OS sandboxes, SSRF/MCP/redaction, approval/verify integrity, tier/KV-cache/pruning optimizations | **DONE** | Closed untrusted `plugin_tools`/config/LSP/rollback symlink & TOCTOU hook RCE paths; hardened macOS SBPL, Linux `bwrap`, and Windows `sandbox_enforces_fs_and_network()` truthfulness; closed bash analyzer, `swebench`, SSRF parser-differential, ZWSP envelope, MCP cap/OOM/deadlock, and `--private` fallback exfiltration bypasses; expanded secret redaction; fixed `verify` strict schema, `<think>` stripping, `CircuitBreaker` probe-owner tokens, Anthropic `tools[-1]` caching, KV-cache-stable tool ordering, verifier receipt reuse, proportional pruning, and language-aware `lsp` gating |
| **2026-12-09/10 Tool Slimming, QE/Security Stack, Test Audit, Startup Scripts & Cross-Platform Hardening** | Tool surface `79→23`, QE & `security_scan`, Qwen4 MoE planner, Test Audit & 7 bugfixes, Startup scripts, `/revert`, WSL2 `bwrap` (`20a9553`, `e00a03c`, `5b940e0`, current) | **DONE** | Slimmed registered tools `79→23` (unified `lsp`, docked interactive `ask_user`, `security_scan` + `static_scanner.py` + post-edit security gate + `codingagent security` + TUI `/security` + `quality-engineering`/`security-testing` skills); added mainline `llama.cpp` Qwen4-35B-A3B hybrid GPU/CPU MoE offload planner (`codingagent local-launch`); executed full test-suite audit pruning 14 dead/duplicate suites + 7 micro-files and 352 dead LOC in `repo_read_tools.py`, fixing 7 surfaced production bugs (`sandbox.py` `TimeoutExpired`, `verification_node.py` security gate bypass, `question_bar.py` `DuplicateIds`, `mcp_cmd.py` exit code, `deletion_verification.py` `safe_resolve`, `git_worktree_manager.py` branch flag guard, `inference_loop.py` `--resume-session` prior-history preservation); implemented TUI `/revert [id]` + real Pilot tests; added full-runner rollback/redaction/live-MCP/resume/parallel integration tests; added cross-platform startup scripts (`scripts/start_{macos,linux,windows}.*`) and opt-in Windows WSL2 `bwrap` sandbox delegation (`CODINGAGENT_WINDOWS_WSL_SANDBOX=1`); expanded CI `integration-mock` & `platform-smoke` |

### 2026-12-10 blocker analysis / progress (this session)
- **B1 (partially closed, offline):** privacy/fallback is fail-closed (no cross-provider/model fallback on `--private`, unknown, or privacy-check error); verification now reports scan coverage and blocks autonomous settlement on incomplete scans; diff previews are redacted/bounded and TUI discloses truncation/redaction; review/preview gating extended to `edit_file`/`edit_by_line_range`/`multiedit` and to `delete_file`/`rename_file`/`create_directory` (with fail-closed preview verification); unknown-tool suggestions unified.
- **B2 (partially mitigated, offline):** `create_directory` is a registered WRITE tool (no unreviewed/untracked mutation path); git worktree subprocesses now run with scrubbed env (`GIT_TERMINAL_PROMPT=0`, secrets/credential env removed) to reduce secret leakage into child processes. Still **not certified**: real WSL2 enforcement/policy parity and full worktree secret-scrubbing across every git subprocess/path.
- **Blocked / needs environment or permission (cannot claim done):** real Windows JobObject + WSL2 bwrap *policy* parity validation; Linux bwrap/macOS SBPL runtime certification lanes; live-provider confidence/benchmarks; external live web/MCP checks. These remain open by evidence rule (no inference from offline tests).
| **Open Backlog** | Post-fix Windows re-benchmark, equal-context paired OpenCode eval, usability study, external live web/MCP | **OPEN** | Hardware/human-gated items: re-run Windows dual-GPU 12-task benchmark to verify clean `exit_code: 0` exits after Bottleneck #1/#2, debt-poisoning, and post-commit LLM fixes (baseline: `docs/measurements/2026-12-05-windows-dual-gpu-qwen38-27b-benchmark.md`, **11/12 passed**, median **77.0 tok/s**); equal-context (32K) paired OpenCode 12-task run; 5-user usability study (`docs/measurements/2026-12-02-local-usability-study-protocol.md`); external live web/MCP checks; and native non-WSL Windows AppContainer kernel-FS isolation (WSL2 `bwrap` delegation is available via `CODINGAGENT_WINDOWS_WSL_SANDBOX=1`) |

---

## Tier 0 — Critical Breakages (Live TUI, Graph Core, Tools, Inference & Trust Boundaries)

### `TASK-01`: Fix Textual 8.1.0 Mixin `@on(...)` Dispatch & CLI Flag Propagation in TUI
- **Addresses:** `ARCH-C1`, `ARCH-C10`, [`SPEC §2.1`](SPEC.md), [`SPEC §6.1`](SPEC.md)
- **Complexity:** Medium | **Impact:** **Critical** (unblocks the entire live Textual TUI)
- **Files & Symbols:**
  - `tui/tui_src/ui/app.py` (`AgentApp.__init__`, mixin handler registration)
  - `tui/tui_src/ui/_app_message_handlers_mixin.py`
  - `tui/tui_src/ui/_app_tool_handlers_mixin.py`
  - `tui/tui_src/ui/_app_status_handlers_mixin.py`
  - `tui/tui_src/ui/_app_session_mixin.py`
  - `tui/tui_src/ui/_app_slash_commands_mixin.py` (`handle_slash_command`)
  - `src/main.py` (`main` TUI launch lines ~1134–1145)
- **Implementation Steps:**
  1. Ensure every `@on(...)` handler defined in `AppMessageHandlersMixin`, `AppToolHandlersMixin`, `AppStatusHandlersMixin`, and `AppSessionMixin` is merged into `AgentApp._decorated_handlers` (or converted to Textual `on_<msg_name>` methods without `_textual_on`), and register `@on(SlashCommand)` / `on_slash_command` on `AppSlashCommandsMixin`.
  2. Fix `on_chat_text_area_submitted` (ensure `_textual_on` doesn't suppress or break Textual dispatch).
  3. Add `working_dir`, `trusted`, and `plugin_dir` kwargs to `AgentApp.__init__` and pass them directly from `src/main.py` before constructing `AgentBridge` / `Orchestrator`.
- **Acceptance Criteria & Tests:**
  - `app._get_dispatch_methods(...)` returns non-empty handlers for `StreamChunkEvent`, `SlashCommand`, `ChatTextArea.Submitted`, `ToolCallStartEvent`, `Button.Pressed`, `SessionHydratedEvent`, `StatusUpdate`.
  - Add headless `app.run_test()` integration test in `tests/unit/test_tui_pilot_suite.py` that posts messages via `app.post_message(...)` and submits text via UI widgets (not direct `await app.handle_*` calls).

### `TASK-02`: Fix `AgentState.history` Exponential Duplication, Infinite `agent_loop`, Cancellation, Deletions & `_verified_file_hashes`
- **Addresses:** `ARCH-C2`, `ARCH-C3`, `ARCH-C7`, `ARCH-C8`, `ARCH-C9`, `Workflow Reliability §6.1–6.2`, [`SPEC §3.1–3.4`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **Critical** (restores deterministic graph execution & rollback integrity)
- **Files & Symbols:**
  - `src/core/orchestration/graph/state.py` (`_AgentStateSpec`, `merge_or_replace_list`, `replace_state_list`)
  - `src/core/orchestration/graph/nodes/frontier_loop_node.py`
  - `src/core/orchestration/graph/nodes/frontier_completion.py` (`build_exit_result`, `build_plan_mode_blocked_exit`, `finalize_frontier_exit`)
  - `src/core/orchestration/graph/canonical_routing.py` (`route_after_agent_loop`, `route_after_verify`)
  - `src/core/orchestration/graph/nodes/verification_node.py` (`_verification_node_impl`)
  - `src/core/orchestration/graph/nodes/finalize_node.py` (`_finalize_node_impl`)
  - `src/core/orchestration/rollback_manager.py` (`commit_step`)
- **Implementation Steps:**
  1. Declare `_verified_file_hashes: Optional[Dict[str, str]]` in `_AgentStateSpec`.
  2. Ensure `frontier_loop_node` and `verification_node` wrap `history` updates with `replace_state_list(...)` or return strict message deltas (`history[initial_len:]`).
  3. On `tool_call_count >= max_tool_calls` or non-overflow `_call_llm_for_turn` exceptions, set structured error/terminal status (`run["outcome"] = "failed"` on error, capped terminal exit on budget) and forbid `agent_loop -> agent_loop` re-entry when budget is exhausted; deduct `state["run"]["turns"]` from `effective_max_turns`.
  4. Always set `"replan_required": replan_required` (`None` when cleared) and `"action_failed": False` in `build_exit_result()`.
  5. Poll `cancel_event.is_set()` at the top of every `frontier_loop_node` turn and before each tool wave; set `run["status"] = "cancelled"` and `run["outcome"] = "cancelled"` on early-cancel exits in both `frontier_loop_node` and `verification_node`, routing cancelled runs straight to `finalize`.
  6. In `verification_node` deletion-pass early return, set `"verification_passed": True`, structured `"verification"`, and terminal `run` status so `finalize_node` commits deletions cleanly.
  7. Fix `RollbackManager.commit_step()` to resolve `snapshot_id = self._step_to_snapshot.pop(step_id, step_id)` and delete both `self.snapshots[snapshot_id]` and `.codingAgent/snapshots/{snapshot_id}.json`.
- **Acceptance Criteria & Tests:**
  - Multi-turn graph test verifies `len(history)` scales linearly across `agent_loop -> verify -> agent_loop` transitions (zero duplicate messages/IDs).
  - Tests verify budget exhaustion terminates without `GraphRecursionError`, cancelled runs roll back via `finalize`, `delete_file` commits instead of restoring, `_verified_file_hashes` persists across nodes, and `commit_step()` deletes snapshot files from disk.

### `TASK-03`: Repair Core Tools (`list_dir`, `GrepContract`, `GeneratePatchContract`) & Unify `example_registry()`
- **Addresses:** `ARCH-C4`, `ARCH-C5`, `ARCH-C6`, [`SPEC §4.1`](SPEC.md)
- **Complexity:** Medium | **Impact:** **Critical** (unblocks repository exploration and pipeline tool calls)
- **Files & Symbols:**
  - `src/tools/_file_io.py` (`list_dir`)
  - `src/tools/system_tools.py` (`grep`, lines ~97, 168)
  - `src/core/orchestration/tool_contracts.py` (`GrepContract`, `GeneratePatchContract`, `WriteFileContract`)
  - `src/core/orchestration/tool_execution_pipeline.py` (contract checks, preflight auto-corrected `name` propagation)
  - `src/core/orchestration/registry_builder.py` (`example_registry`)
  - `src/core/orchestration/tool_registry.py`
- **Implementation Steps:**
  1. Fix `list_dir` loop to append directory/file items to `items` (plus check `p.exists()`, `p.is_dir()`, `_is_secret_path(p)`).
  2. Fix `grep` Python fallback for single-file targets (`search_path.is_file()`) and pass `["-e", pattern, "--", ...]` to binary `grep` to stop option injection.
  3. Separate input vs output contract validation in `tool_contracts.py` / `tool_execution_pipeline.py`; fix `GrepContract` against `ToolResult` dict and `GeneratePatchContract` against `new_content`.
  4. Preserve `__tool_meta__`, `schema_visibility`, `tags`, `origin`, and `get_permission_kind()` in `example_registry()` / unified `ToolRegistry` (and fail closed in `ToolRegistry.call()` if orchestrator initialization fails).
  5. Propagate auto-corrected tool `name` returned by `preflight_check_impl` cleanly inside `tool_execution_pipeline.py`.
- **Acceptance Criteria & Tests:**
  - `Orchestrator.execute_tool("list_files", ...)` returns populated entries; `Orchestrator.execute_tool("grep", ...)` succeeds on files & directories; `Orchestrator.execute_tool("generate_patch", ...)` succeeds; `example_registry()` hides `alias_only` schemas and validates args via `__tool_meta__`.

### `TASK-04`: Close Trust-Boundary, Hook, Remote-MCP & Shell Sandbox Bypasses
- **Addresses:** `SEC-H1`, `SEC-H2`, `SEC-H3`, `SEC-H4`, `SEC-H5`, `SEC-H15`, [`SPEC §2.2`](SPEC.md), [`SPEC §4.3`](SPEC.md)
- **Complexity:** Medium | **Impact:** **Critical** (eliminates untrusted workspace RCE, permission escalation & shell bypasses)
- **Files & Symbols:**
  - `src/main.py` (`_parse_args`, `load_project_settings` application lines ~1041–1075)
  - `src/core/config_loader.py` (`load_merged_config` trust check)
  - `src/core/orchestration/tool_execution_pipeline.py` (`_check_workdir_confinement`, lazy `ToolHookRunner`)
  - `src/core/orchestration/tool_hooks.py` (`ToolHookRunner`, `_build_env`)
  - `src/core/mcp/manager.py` (`McpServerManager.start_from_servers`, `stop`)
  - `src/tools/_bash_exec.py` (`_check_shell_flags`, `bash` secret check), `src/tools/_security.py` (`SAFE_COMMANDS`)
- **Implementation Steps:**
  1. Switch `_parse_args` to fail-closed `parser.parse_args(argv)` so security flag typos fail instead of silently degrading permissions.
  2. Require `is_trusted(orch)` before applying workspace `settings.json` `permissionMode` escalation, workspace `config.json` provider/tool overrides, `ToolHookRunner` repo hooks (and scrub env secrets + `redact_data` on hook JSON), and workspace MCP servers across **all** transports (`stdio`, `http`, `sse`, `ws`). Release `McpServerManager._lock` before any `await`.
  3. Remove the `bash`/`run_tests` bypass in `tool_execution_pipeline.py:_check_workdir_confinement()` (lines ~509–512).
  4. Remove `env` and `xargs` from `SAFE_COMMANDS` (or recursively validate inner commands & interpreter flags including paths like `/usr/bin/python3` and versioned `python3.11`), and run Gate 6 `is_secret_path` checks in `bash()` too.
- **Acceptance Criteria & Tests:**
  - Regression tests verify `--untrusted` ignores workspace `permissionMode: "allow"`, skips `.codingAgent/hooks/`, and blocks unapproved `http`/`sse`/`ws` workspace MCP servers; tests verify `env python3 -c` and `xargs python3 -Bc` are blocked and non-tier3 `bash` respects `PermissionPolicy`.

### `TASK-05`: Fix `CircuitBreaker` State Mutation, Streaming Error Masking & `auto_compactor` Pairing
- **Addresses:** `ARCH-C11`, `ARCH-C12`, `ARCH-C13`, [`SPEC §5.1`](SPEC.md), [`SPEC §5.3`](SPEC.md)
- **Complexity:** Medium | **Impact:** **Critical** (fixes provider lockups, silent stream failures & HTTP 400s)
- **Files & Symbols:**
  - `src/core/inference/llm_manager.py` (`CircuitBreaker._current_state`, `is_open`, `allow_request`)
  - `src/core/inference/adapters/openai_compat_adapter.py` (`_execute_with_retry`, `_chat_internal`, `generate`)
  - `src/core/memory/auto_compactor.py` (`compact_messages`, `estimate_message_tokens`, `_merge_compact_summaries`)
- **Implementation Steps:**
  1. Make `CircuitBreaker._current_state()`, `state`, and `is_open()` purely read-only; claim `_probe_in_flight = True` exclusively inside `allow_request()`.
  2. When `stream=True`, validate `r.status_code` inside `_execute_with_retry` (retrying transient codes and calling `_parse_error_response` / `raise_for_status` on 4xx/5xx *before* returning the stream response), preserving Copilot 401 token refresh. Also guard `isinstance(_u, dict)` for `"usage": null` and forward `timeout`/`format_json`.
  3. Group messages into atomic `[assistant(tool_calls), role="tool"...]` chunks in `auto_compactor.compact_messages()` before slicing `keep_from`; include `tool_calls` arguments in `estimate_message_tokens()`; cap recursive `_merge_compact_summaries` timeline bloat.
- **Acceptance Criteria & Tests:**
  - Unit tests verify `cb.is_open()` after `recovery_timeout` allows 1 probe via `allow_request()`, streaming HTTP 401/429/500 triggers retry/error instead of `ok=True, text=""`, and `auto_compactor` never leaves orphan `role="tool"` messages.

---

## Tier 1 — High-Risk Safety, Sandbox, Memory, Server & Bridge Fixes

### `TASK-06`: Harden `sandbox.py` Process-Group Kills & Eliminate Unsandboxed Fallbacks
- **Addresses:** `SEC-H8`, `SEC-H9`, [`SPEC §4.3`](SPEC.md)
- **Complexity:** Medium | **Impact:** **High**
- **Files:** `src/tools/sandbox.py`, `src/tools/lint_dispatch.py`, `src/tools/verification_tools.py`, `src/core/orchestration/tool_execution_pipeline.py`
- **Steps:**
  1. Route `run_sandboxed()` through `_run_subprocess_proc_group()` at all execution branches (lines ~517, 531, 570, 643) so timeouts/cancellations kill process trees.
  2. Reject `sandbox_level="off"` when `_REQUIRE_ENFORCEMENT` or `_autonomous_mode()` is active.
  3. Fix `exec_kwargs.get("env") or os.environ` so explicit `env={}` stays empty; scrub secret env vars (`*_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`) by default; fix `_build_bwrap_args` to bind resolved `d_str`; support `network=True` in macOS SBPL profile cleanly.
  4. Remove `except Exception` unsandboxed `subprocess.run()` fallbacks in `lint_dispatch.py:68` and `verification_tools.py:57`, and route `tool_execution_pipeline.py` JS/TS checks (`node --check`, `tsc`) through `run_sandboxed()`.

### `TASK-07`: Standardize Pre-Write Guardrails, Binary/Atomic Writes, Subagent Isolation & SSRF
- **Addresses:** `SEC-H10`, `SEC-H11`, `SEC-H12`, `SEC-H13`, [`SPEC §4.2–4.3`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `src/tools/_edit_tools.py`, `src/tools/ast_tools.py`, `src/tools/lsp_tools.py`, `src/tools/git_tools.py`, `src/tools/patch_tools.py`, `src/tools/_file_io.py`, `src/core/orchestration/workspace_guard.py`, `src/core/orchestration/tool_execution_pipeline.py`, `src/tools/subagent_tools.py`, `src/tools/subagent_payloads.py`, `src/tools/web_tools.py`, `src/core/orchestration/remote_skills.py`, `src/core/orchestration/rollback_manager.py`
- **Steps:**
  1. Extract a shared pre-write guard helper enforcing `safe_resolve(workdir)` -> anchored `WorkspaceGuard.is_protected` (no bare `.endswith()` matches like `my_setup.py`) -> `_check_project_deny_write` (fixing `PermissionError` handling in `ast_rename`/`lsp_rename` and relative `workdir`) -> `check_read_before_write` -> binary check -> `_atomic_write()`. Add binary check to `generate_patch` and `write_file`; fix `create_directory` `WorkspaceGuard(workspace_root=workdir)` and `git_restore(..., "--")`; make pipeline security gates fail closed on unexpected exceptions.
  2. Remove `parent_orchestrator.active_agent = _child_agent` mutation in `subagent_tools.py` (use `_ACTIVE_AGENT_CTX` `ContextVar` exclusively), default `working_dir` to `parent_orchestrator.working_dir`, and add `"delegate"` to `DELEGATION_DENYLIST`.
  3. Fail closed on DNS `socket.gaierror` in `web_tools.py`, block octal/hex IPv4 forms (`0177.0.0.1`, `0x7f.0.0.1`), validate `ssrf_allowlist` suffixes, and disable `allow_redirects=True` in `remote_skills.py` (revalidating each hop + sanitizing cached skill filenames).
  4. Preserve binary bytes (base64) in `RollbackManager` instead of corrupting binaries with `errors="replace"`.

### `TASK-08`: Harden Plan Mode, Approval Node, Safe JSON Checkpointing & Multi-Turn `MessageManager` Sync
- **Addresses:** `SEC-H6`, `Workflow Reliability §6.3–6.7`, [`SPEC §3.3–3.4`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `src/core/orchestration/plan_mode.py`, `approval_node.py`, `frontier_loop_node.py`, `graph/checkpoint_saver.py`, `inference_loop.py`, `inference_loop_responses.py`, `message_manager.py`, `orchestrator_config_reload.py`, `orchestrator.py`, `approval_gate.py`, `completion_contract.py`
- **Steps:**
  1. Align `PlanMode.BLOCKED_TOOLS` with mutating `PermissionKind`s (`edit_file_atomic`, `multiedit`, `rename_file`, `bash`, `git_commit`, etc.).
  2. Suspend multi-tool batches safely without orphan/mismatched `tool_call_id`s; fix `approval_node` digest requirement (fail closed if empty) and prevent `plan_mode_approved=True` from auto-approving diff previews.
  3. Replace `pickle` in `JsonlCheckpointSaver` with schema-validated JSON + `redact_data`; isolate/purge cancelled checkpoints so stale `task`/`run` fields don't overwrite new `run_agent_once` prompts.
  4. Fix `_sync_msg_mgr_with_final_history` (sync after compaction and preserve `tool_calls`/`tool_call_id`/`name`), guard `MessageManager` mutations with `_msg_mgr_lock`, and truncate by `TurnGroup`.
  5. Fix `orchestrator_config_reload._on_config_reloaded` to re-apply `_ACTIVE_CONTEXT.filter_registry` and `set_orchestrator` on the swapped registry. Fix `approval_gate.wait_async` `assert` crash and `CompletionContract` `"result": None` crash.

### `TASK-09`: Fix Streaming Decoders, Adapters, Tokenizer Safety, Session Stores & `GUILogger` Stdout
- **Addresses:** `SEC-H7`, `Workflow Reliability §6.9`, `Memory §9`, `Usability §11.3`, [`SPEC §2.1, §5.1, §5.3`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `src/core/inference/tokenizer.py`, `streaming.py`, `adapters/anthropic_adapter.py`, `adapters/ollama_adapter.py`, `src/core/memory/sqlite_store_collaborators.py`, `sqlite_session_store.py`, `jsonl_session_store.py`, `memory_tools.py`, `src/core/logger.py`
- **Steps:**
  1. Remove `trust_remote_code=True` and blocking HF Hub downloads from `tokenizer.py` (`local_files_only=True`).
  2. Buffer full SSE lines before UTF-8 decoding and add rolling `<think>`/`</think>` tag buffering in `streaming.py`; extract Ollama `thinking` chunks and pass true provider name into `consume_generator_stream`. Fix `AnthropicAdapter` `base_url` + non-empty `tool_use` IDs and `OllamaAdapter` `"error"` key handling.
  3. Fix `SnapshotManager` SQL subquery (`SELECT snapshot_id` instead of `SELECT id`), apply `redact_secrets` across `add_error`/`add_plan`/`save_plan`/`memory_search`, and add `, id` deterministic tie-breaking.
  4. Fix `JsonlSessionStore`: validate `session_id` (`^[A-Za-z0-9._-]+$`), fix rotated-file `revert_session` under lock, align `get_snapshot`/`get_recent_sessions`/`save_plan`/`search_mistakes` parity with SQLite.
  5. Route `GUILogger` output to `sys.stderr` so `--output-format json|raw|stream` stdout stays clean JSON/text.

### `TASK-10`: Fix TUI Bridge Contracts (`ModelRouting`, Bash Tier-3, Subagent Double-Prompt, Console Thread Safety, Escaping & CSS)
- **Addresses:** `SEC-H16`, `Rich Markup §5`, `Thread Safety §6`, `Session §8`, `CSS §8.11`, [`SPEC §6.1`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `tui/tui_src/ui/core_bridge.py`, `_bridge_tools.py`, `_bridge_subscriptions.py`, `_app_message_handlers_mixin.py`, `_app_tool_handlers_mixin.py`, `_app_status_handlers_mixin.py`, `_app_session_mixin.py`, `_app_slash_commands_mixin.py`, `components/{console.py,chat_mixin.py,stream_view.py,todo_list.py,subagent_progress.py,thinking.py}`, `screens/{session_screen.py,session_list.py,subagent_detail.py}`, `logging.py`, `styles/app.tcss`, `src/core/messaging/event_types.py`, `src/core/orchestration/event_bus.py`
- **Steps:**
  1. Route `AgentBridge.publish_typed` through `EventBus.publish_typed` so `/provider`, `/model`, `/fast` reach `LLMManager`.
  2. Add `BashApprovalRequired` typed event + `_EVENT_IMPORT_PATHS` mapping so Bash Tier-3 approvals resolve the exact `_tool_id` without hanging 120s.
  3. Deduplicate `delegate_task` `SpawnPermissionRequired` / `ToolPermissionRequired` prompts; block `"delete_file"` and raw UUID fallbacks from `_allow_always_tools`; wire doom-loop Stop button to `force_interrupt()`.
  4. Lock `InMemoryHandler` and marshal `ConsolePanel._on_new_log` to the UI thread via `call_from_thread`.
  5. Apply `markup=False` or `rich.markup.escape(...)` across all unescaped `Static`/`Label`/`notify` sites (`chat_mixin`, `handle_session_hydrated`, `todo_list`, `subagent_progress`, `subagent_detail`, `_app_slash_commands_mixin`, `_app_message_handlers_mixin`, `_app_status_handlers_mixin`, `thinking`, `session_list`, `session_screen`); sanitize dynamic DOM IDs.
  6. Fix `#mcp_status_chip` / `#subagent_footer_chip` CSS in `app.tcss` and `_finalize_stream` `StreamView` orphan tracking + `_flush_lock` safety.

### `TASK-11`: Secure HTTP/WebSocket Server, Hydrate `POST /task`, Fix `atexit` Leak & Harden Scheduler
- **Addresses:** `SEC-H14`, `Missing Capabilities §5.2–5.3`, [`SPEC §6.2`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `src/server/{app.py,server_config.py,task_endpoints.py,websocket_handler.py,sse_adapter.py,metrics.py}`, `src/core/orchestration/orchestrator_bootstrap.py`, `orchestrator_scheduler.py`, `src/core/scheduler/worker.py`
- **Steps:**
  1. Enforce `validate_server_exposure()` inside FastAPI `_lifespan`, validate WebSocket `Origin` headers, gate `/session/all` to admin scope, enforce auth via FastAPI `Depends` before Pydantic validation, protect `/metrics` with `hmac.compare_digest` + Prometheus newline escaping, omit per-client session labels from unauthenticated responses, and shut down `_TASK_EXECUTOR` cleanly on lifespan exit.
  2. Populate `orch.msg_mgr.messages` from `session_store.get_messages(session_id)` in `task_endpoints.py` before calling `run_agent_once` (and reset `set_session_id` token in `finally:`, redact secrets *before* `task[:200]` slice, and pass `on_evict=_record_dropped` + priority control acks in WS).
  3. Change `orchestrator_bootstrap.py` `atexit` hook to `weakref.ref(orch)` (and unregister in `close()`) and avoid overwriting global scheduler jobs from per-request `/task` `Orchestrator`s.
  4. Add `_LIFECYCLE_LOCK`, interval bounds (`>=1`), bounded executor timeouts, persistent job state, and redacted structured logging to `src/core/scheduler/worker.py`.

---

## Tier 2 — Local-AI Competitive Gaps & Performance Architecture

### `TASK-12`: Forward `num_ctx` & `kv_cache_quant` to Local Engines, Recalibrate `KVCacheGovernor` & Add Native `MLX` / `llama-server` Support
- **Addresses:** Ecosystem Gaps (Apple Silicon MLX prefill speedup, Ollama `num_ctx` silent 2K/4K truncation, `KVCacheGovernor` false turn-1 overflow), [`SPEC §5.1`](SPEC.md)
- **Complexity:** Medium | **Impact:** **High** (dramatically improves local LLM speed & reliability)
- **Files:** `src/core/inference/adapters/ollama_adapter.py`, `lm_studio_adapter.py`, `openai_compat_adapter.py`, new `mlx_adapter.py` (or `llama_server` config), `runtime_profile.py`, `kv_cache_governor.py`, `hardware_capability_profile.py`, `frontier_loop_node.py`
- **Steps:**
  1. Pass `options.num_ctx` (and `kv_cache_quant` hints where supported) in `OllamaAdapter` so Ollama stops silently truncating prompts to 2K–4K defaults.
  2. Reserve OS/wired RAM headroom on macOS Metal unified memory (~70–75% usable instead of 100% `hw.memsize`), fix MoE/GQA KV weight math in `KVCacheGovernor`, and invoke `kv_gov.reset()` post-compaction.
  3. Add first-class `mlx_lm` / `llama-server` provider presets and auto-discovery (`http://localhost:8080/v1`, MLX prefill/context telemetry).

### `TASK-13`: Fix Prompt-Cache Boundary, Dynamic System Budgeting & `ContextController` Relevance Pruning
- **Addresses:** Performance §12.1–12.2, Context §2, [`SPEC §5.2`](SPEC.md)
- **Complexity:** Medium | **Impact:** **High** (unlocks Anthropic ephemeral caching & stops context-window overruns)
- **Files:** `src/core/context/{static_prompt_parts.py,context_builder.py,context_controller.py,retrieved_snippets.py,prompt_blocks.py,prompt_cache.py,sanitization.py,message_assembly.py}`
- **Steps:**
  1. Move `SYSTEM_PROMPT_DYNAMIC_BOUNDARY` to the **end** of `build_static_system_parts()` (after `<available_tools>` and `<output_format>`).
  2. Compute `system_tokens = self.token_estimator(full_system)` after assembly and pass `min(conversation_tokens, conversation_quota)` to `ContextController.enforce_budget()`.
  3. Fix `ContextController` to rank by relevance score and measure real tokens instead of `line_count // 4`; preserve targeted retrieved snippets in `prompt_blocks.py` instead of overwriting them with generic 20-line stubs.
  4. Harden `sanitization.py` against XML closing-tag spoofing (`</task>`, `</system>`, `</available_tools>`) and invisible Unicode; bound `_STATIC_PROMPT_CACHE` and include parameter schemas in `tools_key`.

### `TASK-14`: Align Local Prompt Templates & Role Mappings with Live Flat Toolsets
- **Addresses:** Usability §11.1, Architecture §1, [`SPEC §5.2`](SPEC.md)
- **Complexity:** Low–Medium | **Impact:** **High** (eliminates hallucinated tool names on 9B–35B local models)
- **Files:** `src/core/prompts/templates/{local-small.md,local-medium.md,openai-frontier.md}`, `src/config/agent-brain/identity/{LAWS.md,SOUL.md}`, `src/config/agent-brain/roles/*.md`, `src/config/agent-brain/skills/*.md`, `src/config/toolsets/loader.py`
- **Steps:**
  1. Replace every non-existent tool reference (`grep_search`, `bash_sandboxed`, `fetch_web_page`, `finish_task`, `respond`, `file_search`, `list_directory`) and retired path (`.agent-context/`) with exact flat toolset primitives and `.codingAgent/`.
  2. Remove contradictory YAML-code-block mandates from `SOUL.md`, `LAWS.md`, and `operational-gemma4.md` where native JSON tool calling is active.
  3. Fix `get_toolset_for_role()` so `scout`, `explore`, `researcher`, and unknown roles fail closed to read-only `analysis` instead of `coding`.
  4. Add a CI assertion checking that every tool name referenced in prompt templates exists in `build_registry()`.

### `TASK-15`: Wire Live `LSPClient` `didChange` Sync, Fix `VectorStore` Embeddings & Upgrade `SymbolGraph` RepoMaps
- **Addresses:** Repository Awareness §8, Competitive Gap (vs. `Aider` RepoMap & `OpenCode` LSP), [`SPEC §5.3`](SPEC.md)
- **Complexity:** Medium–High | **Impact:** **High**
- **Files:** `src/core/indexing/{lsp_client.py,lsp_manager.py,lsp_context.py,repo_indexer.py,symbol_graph.py,vector_store.py}`
- **Steps:**
  1. Acquire `self._lock` in `LSPClient._send()`, clear `_open_documents` on restart, add `notify_file_changed()` (`textDocument/didChange`) triggered by write tools, avoid cross-loop `asyncio.Lock` bindings, and wire live diagnostics into `ContextBuilder`.
  2. Tag `VectorStore` embeddings with `embed_model`/`dim`, never dot-product 8-dim stubs with 384-dim vectors, persist code embeddings, and lock `_EMBEDDING_CACHE`.
  3. Lock `repo_indexer.refresh_file_in_index()`; replace `SymbolGraph.rebuild_index` $O(N^2)$ saves and unpruned `rglob("*")` with `walk_language_files` + single batch save, normalize paths, and feed PageRank/call-graph context into planning/retrieval.

### `TASK-16`: Repair or Retire Broken Track 1 `capability_tools.py` Dispatchers & Unblock Offloadable UI I/O
- **Addresses:** Tool System §7.1–7.5, UI Blocking §7, Config Drift §11.2, [`SPEC §2.2, §4.1, §6.1`](SPEC.md)
- **Complexity:** Medium | **Impact:** **Medium–High**
- **Files:** `src/tools/{capability_tools.py,_tool.py,_bash_exec.py}`, `src/cli/{doctor_cmd.py,status_cmd.py,mcp_cmd.py,diff_cmd.py,skill_cmd.py}`, `src/main.py`, `tui/tui_src/ui/{app.py,config_writer.py,components/chat_mixin.py,screens/session_screen.py,screens/session_list.py}`
- **Steps:**
  1. Fix broken kwargs/imports/permissions in `capability_tools.py` (or deprecate/remove dead Track 1 wrappers), fix `_tool.py` type annotation inspection, and track `Popen` objects instead of bare PIDs in `_bash_exec.py` (with `.sb` cleanup).
  2. Offload blocking startup provider probes (`AgentApp.__init__`), `start_device_flow`, initial `@` `os.walk` (with depth cap), and `SessionScreen._do_revert` `git` commands off the Textual UI thread.
  3. Unify `.codingAgent/config.json` vs `settings.json` resolution, fix `init` hook env docs (`TOOL_ARGS_JSON`), fix `doctor` `LiteLLM` classification + `[CONFIGURED]`/`[NO CREDENTIALS]` labels, fix `skill export` path traversal + YAML serialization, fix TUI `/new`/`/fork`/`/rename`/Revert `git_sha`, and unify `prefs.json` vs `providers.json`.

### `TASK-17`: Upgrade Evaluation Harnesses, Fix `OtelExporter`/`tracer.py` & Restore Sandbox CI Gate
- **Addresses:** Evaluation §10, Observability §13.1, CI & Testing Gaps, [`SPEC §7`](SPEC.md)
- **Complexity:** Medium | **Impact:** **High**
- **Files:** `src/core/evaluation/{scenario_evaluator.py,swebench.py,regression.py,cli.py,compare.py}`, `src/core/observability/otel_exporter.py`, `src/core/telemetry/tracer.py`, `tests/conftest.py`, `.github/workflows/ci.yml`, `pytest.ini`
- **Steps:**
  1. Remove global `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` from `tests/conftest.py` (scope only to specific local-shell unit tests without backend) and avoid mutating `os.environ["HOME"]` permanently.
  2. Add executable `test_command` verification across all 23 default scenarios in `ScenarioEvaluator`, grade uncaught agent crashes as `"error"` + call `agent.close()` in `finally:`, and fail `regression.py` on missing baseline scenarios.
  3. Exclude `.codingAgent/` from `swebench.py` patch extraction, parse JSON-string `FAIL_TO_PASS` lists reliably, use `pytest -v -rA`, and clean tempdirs in `run_pass_at_k`.
  4. Fix `OtelExporter` & `tracer.py` topic/field alignment (`tool.execute.*`, `redact_secrets`), eliminate double `TracerProvider` registration, and add `tests/acceptance` + expanded `mypy`/`pyright` checks to CI.

---

## Tier 3 — Architectural Simplification, Dead Code Removal & Pre-Release Gates

### `TASK-18`: Prune Unused / Redundant Subsystems & Stale Artifacts
- **Addresses:** Over-Engineered Components §13
- **Complexity:** Medium | **Impact:** **Medium** (cuts maintenance burden & eliminates conflicting dead paths)
- **Targets:**
  - Remove or consolidate dead orchestration modules/methods: `FileLockManager` (`file_lock_manager.py`), unused `ToolExecutionService.pre_execute`/`execute_with_retry`, `GitSnapshotManager` (`snapshot_manager.py`), `PlanDAG` (`dag_parser.py`), `SessionRegistry`, `CrossSessionBus`, `ConfigWatcher` (`config_loader.py:520-648`), `validate_state()` (`state.py:454`), `TrajectoryLogger` dead query methods (`advanced_features.py`), unused 12-node legacy `AgentState` fields & nodes (`memory_update_node.py`, `wait_for_user_node.py`, `planning_helpers.py`).
  - Remove unused config/prompt/tool artifacts: `src/config/schema.json`, unused templates (`plan_reminder.txt`, `build_switch.txt`, `max_steps.txt`, `reasoning.md`), duplicate `formatter.py` vs `verification_tools.py:format_file`, `LSP_TOOL_SCHEMAS` duplication, and `mcp_stdio_server.py` fixes (`parents[2]` roles path, `stdout` lock, listener cleanup).
  - Remove unused TUI files/stubs: `commands/registry.py`, `components/{inline_tool.py,cards.py,history_input.py}`, `screens/probe_results.py`, `tui_src/ui/main.py`, `tui_src/{config,core}/*`, dead `config_writer.py` helpers, and stale `tests/_ci_artifacts*` + orphaned `__pycache__` directories.

### `TASK-19` *(PARTIAL — remaining local/26B+ gates folded into `TASK-41`)*: Live-Provider & Medium-Model Evaluation Gate Verification
- **Addresses:** Rollout Gates (`2026-10-09-engineering-audit.md`), [`SPEC §7`](SPEC.md)
- **Complexity:** High | **Impact:** **High (Pre-Release Validation)**
- **Steps:**
  1. Run live evaluation suites against representative local weights (`qwen3.5:9b`, `gemma-4-26b-a4b`, `qwen3.5:27b`) via Ollama/LM Studio/MLX after Tiers 0–2 complete.
  2. Measure pass@1, edit accuracy, malformed-tool-call rate, verification pass rate, and token/prefill latency across all 23 repaired scenarios and SWE-bench samples.
- **Progress (`540f5de`–`7005732`):**
  - Verified locally on `Qwen3.5-9B-Q6_K.gguf` (`18/23` initial pass, `0.0%` malformed, plus `4/5` failures fixed and re-verified; `local-swe-calc-1` passed) and `Qwen3.5-9B.Q4_K_S.gguf` (`6/8` slice + `local-swe-calc-1`).
  - Verified on cloud `gemini-3.5-flash-lite` (`compact` tier) at **`23/23 (100.0%)`**, `0.0%` malformed, `100%` edit/verify accuracy (`7005732`), plus post-prompt-optimization spot checks (`simple_function` `-44%` tokens on Gemini, `-43%` tokens / `2.65s` on Groq `qwen/qwen3.8-27b`).
  - Remaining post-optimization local re-benchmark (`Qwen3.8-9B-Distill`, `gemma-4` on upgraded `llama.cpp`, `26b`/`27b` on `>= 32 GB` host) tracked in **`TASK-41`**.

---

## Tier 4 — Complexity Reduction & Lean Architecture Simplification (`TASK-20`–`TASK-27`)

### Product Goal & Design Philosophy
Build a **unique, local-first engineering coding agent** that is **lean, predictable, and reliable**—retaining genuine differentiators while removing accumulated architectural bloat:
- **Keep & Sharpen (Core Differentiators):**
  1. **Local-First Runtime Intelligence:** First-class `llama-server` / Ollama / MLX / LM Studio support alongside cloud providers, with KV-cache governance, `reasoning_budget` control, prompt-cache prefix stability, and tier-adaptive flat toolsets (`compact-flat` / `standard-flat` / `frontier-flat`).
  2. **Fail-Closed Engineering Safety:** OS-level sandboxing (`bwrap` / macOS SBPL), workspace trust boundaries, atomic writes with transactional step rollback, secret redaction, and read-before-write enforcement.
  3. **Executable Polyglot Verification & Live LSP:** Deterministic post-edit syntax/lint/test verification, live LSP diagnostics, and executable scenario/SWE-bench evaluation harnesses across CLI, Textual TUI, and HTTP/WS server.
- **Subtract & Consolidate (Over-Engineered Surface Area):**
  - Baseline measured on `1970aaf`: `src/core/orchestration` (`85` files, `30,452` LOC; `graph/` alone is `28` files / `8,805` LOC), `src/tools` (`45` files, `18,472` LOC), `tui/tui_src` (`57` files, `14,110` LOC), `src/core/inference` (`38` files, `12,188` LOC), `src/core/memory` (`19` files, `6,910` LOC), `src/core/messaging` (`5` files, `2,980` LOC).
  - Target: remove/consolidate **~25–35% of redundant LOC** (`~25,000+` LOC across duplicate registries, overlapping write tools, dual session/snapshot stores, eager background distillation, dead multi-session subsystems, and LangGraph boilerplate) **without dropping user-facing capabilities or `docs/SPEC.md` invariants**.

### Mandatory Development Principles, Rules & Verification Protocol (MUST FOLLOW)

Every task in Tier 4 (`TASK-20`–`TASK-27`) and all future feature work MUST enforce these non-negotiable engineering rules alongside [`docs/SPEC.md`](SPEC.md) and [`AGENTS.md`](../AGENTS.md):

#### A. Architecture & Complexity-Control Rules ("No Over-Engineering")
1. **One Authoritative Source of Truth:** Never introduce a second tool registry, second session backend, second snapshot store, second event bus, or second config file for the same concern. Always consolidate into the single canonical implementation before adding capability.
2. **Subtraction Before Addition:** When a refactor replaces a subsystem or abstraction, delete the legacy implementation, update all callers, remove dead bootstrap wiring, and prove zero dangling imports via `rg`. Keep thin backwards-compatibility aliases only when required by external/CLI/test contracts, and mark model-facing legacy aliases `schema_visibility="alias_only"`.
3. **Small, Cohesive Modules:** Keep every new or decomposed module `<= 400` LOC (and strictly within `tests/unit/test_module_sizes.py` budgets). Split by clear pipeline stage or domain responsibility rather than growing monoliths.
4. **Zero Unsolicited Runtime Side-Effects:** Never mutate git-tracked package defaults (`src/config/providers.json`), never spawn background LLM calls on short/routine tasks, and never create unbounded workspace files (`timings.json`, stub `vectorstore/` files).
5. **Small, Atomic, Bisectable Commits:** Ship one `TASK-XX` (or one stage of a multi-stage refactor such as `TASK-25 Stage A` vs `Stage B`) per commit/PR so every behavioral change can be independently reviewed, tested, and reverted.

#### B. Security, Trust & Concurrency Rules (Fail-Closed)
6. **Single Security Chokepoints:** Every mutating file/AST/LSP/Git tool MUST execute the shared pre-write guard (`safe_resolve` -> `WorkspaceGuard` -> `_check_project_deny_write` -> read-before-write -> binary check -> atomic write). Every outbound HTTP/SSE/WS client MUST execute the shared SSRF + redirect-hop validator.
7. **Fail Closed on Uncertainty:** Never catch broad `Exception` in a permission, trust, sandbox, path-confinement, SSRF, or validation gate to return `True`, `None`, or an unconfined host fallback.
8. **Untrusted Inputs & Secret Hygiene:** Treat repository files, workspace `.codingAgent/*`, hooks, MCP responses, web fetches, memory records, and LLM responses as untrusted input. Redact secrets before logging, persisting sessions/checkpoints/traces, or returning HTTP/TUI payloads.
9. **Clean Lifecycle & Concurrency Isolation:** Protect shared mutable state with explicit locks or `ContextVar`s (never mutate shared parent `Orchestrator` fields from subagents). Never bind `asyncio` transports/locks to throwaway `asyncio.run()` loops; close all executors, loops, and subprocess trees cleanly on shutdown.

#### C. Verification & Quality Gate Protocol (Required Before Marking Any Task Done)
10. **Test Through Live Dispatch Boundaries (No Tautological Mocks):** Regression tests MUST exercise the real integration boundary—`Orchestrator.execute_tool()`, the real execution pipeline/runner loop, Textual `app.run_test()` + `app.post_message(...)`, or FastAPI `TestClient`—rather than calling private helpers directly or mocking out the exact logic under test.
11. **Red-Green Regression Discipline:** Every bug fix, guardrail change, or refactor MUST add or update focused tests covering both the **happy path** and **fail-closed denial / edge cases** (confirming the test fails without the fix or guards against regression).
12. **Mandatory Local Verification Gate (All Must Exit `0`):**
    ```bash
    # 1. Focused regression tests for changed modules
    .venv/bin/python -m pytest <changed_test_files> -q -p no:logging
    # 2. Full offline test suites (unit + integration + acceptance + e2e)
    .venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -q -p no:logging -m "not real_llm and not lmstudio and not ollama"
    # 3. Lint (zero errors/warnings)
    .venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501
    # 4. Static type check (CI scope + any newly touched/refactored typed modules)
    .venv/bin/python -m mypy src/server src/core/evaluation src/core/telemetry src/core/observability src/core/security src/core/scheduler src/core/plugin src/cli src/core/inference/provider_utils.py src/core/orchestration/tool_contracts.py src/core/orchestration/tool_parser.py --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary
    ```
13. **Live Local-Model Sanity Gate (For Core Runtime Changes):** Any change touching orchestration loops, tool schemas/registries, pre-write/shell guards, compaction, or inference adapters MUST be smoke-verified against a live local model (`ScenarioEvaluator` slice + `SWEBenchRunner` `local-swe-calc-1`) confirming `0.0%` malformed tool call rate and no regression in `pass@1` or latency.
14. **Clean Tree, CI & Same-PR Doc Sync:** Before pushing, verify `git status` has zero unintended runtime edits (`src/config/providers.json`, `timings.json`, `.codingAgent/`). Update `README.md`, `ARCHITECTURE.md`, and `docs/SPEC.md` in the same change set whenever boundaries, commands, storage, or invariants change. After push, confirm all GitHub Actions CI jobs pass cleanly before moving to the next task.

---

### `TASK-20` (P0): Unified Pre-Write Middleware Parity & Remote MCP Client SSRF Hardening
- **Addresses:** Active `SPEC §4.2–4.3` & `SEC-H10` parity gaps remaining after `1c00ad6`, Audit `P2-06`
- **Complexity:** Low–Medium | **Impact:** **Critical (Closes active write-guardrail & SSRF bypasses)**
- **Evidence:**
  - `_pre_write_check()` (`src/tools/_file_io.py:124`) is wired into `write_file`, `ast_rename`, and `lsp_rename`, but **not** into the primary edit tools: `src/tools/_edit_tools.py` (`edit_file`, `edit_file_atomic`, `edit_by_line_range`, `multiedit`) has zero `_check_project_deny_write` or binary checks.
  - `src/tools/git_tools.py:186-207` (`git_restore`) added `"--"` but still omits `safe_resolve`, `WorkspaceGuard`, and `_check_project_deny_write`.
  - `src/tools/patch_tools.py:138-141` (`edit_code_block`) assigns `deny_err = _check_project_deny_write(...)` expecting a return string even though `_check_project_deny_write` raises `PermissionError`.
  - `src/core/mcp/mcp_http_client.py:86-93` and `src/core/mcp/mcp_sse_client.py:107` construct raw `httpx.AsyncClient` / `aiohttp.ClientSession` without SSRF or redirect-hop validation.
- **Files & Symbols:**
  - `src/tools/_file_io.py` (`_pre_write_check`, `_check_project_deny_write`)
  - `src/tools/_edit_tools.py` (`edit_file`, `edit_file_atomic`, `edit_by_line_range`, `multiedit`)
  - `src/tools/patch_tools.py` (`edit_code_block`, `apply_patch`)
  - `src/tools/git_tools.py` (`git_restore`)
  - `src/core/mcp/mcp_http_client.py` (`McpHttpClient.connect`, `_request`)
  - `src/core/mcp/mcp_sse_client.py` (`McpSseClient.connect`, `_sse_read_loop`)
  - `src/tools/web_tools.py` (shared SSRF URL/IP validator)
- **Implementation Steps:**
  1. Route every mutating entry point in `_edit_tools.py`, `patch_tools.py`, and `git_tools.py:git_restore` through `_pre_write_check()` (enforcing `safe_resolve` -> `WorkspaceGuard` -> `_check_project_deny_write` -> `check_read_before_write` where applicable -> binary check) and remove duplicated inline guard snippets.
  2. Fix `diff_lines` accounting in `_edit_tools.py` so `+++`/`---` diff headers are not counted as changed lines.
  3. Extract/reuse the shared SSRF URL validator (blocking private/loopback/link-local/octal/hex IPs unless explicitly allowlisted, failing closed on DNS error, and disabling unvalidated redirects) inside `McpHttpClient` and `McpSseClient`.
- **Preserved Functionality:** All existing edit/patch/git/MCP signatures and localhost MCP workflows (via explicit local allowlist/trusted workspace config) remain intact.
- **Acceptance Criteria & Tests:**
  - Regression tests verify `.codingAgent/settings.json` `deny_write` blocks `edit_file_atomic`, `edit_file`, `edit_by_line_range`, `multiedit`, `edit_code_block`, `apply_patch`, and `git_restore`, and that binary files are rejected cleanly across all textual edit tools.
  - Regression tests verify `McpHttpClient` and `McpSseClient` reject SSRF targets (`169.254.169.254`, `0177.0.0.1`, unvalidated redirects).

---

### `TASK-21` (P1): Runtime State Hygiene, Bounded Telemetry, Cached Per-Turn Schemas & Persistent MCP Event Loop
- **Addresses:** Audit `§6.7`, `§12.6`, runtime git-tree dirtiness observed during `TASK-19`
- **Complexity:** Medium | **Impact:** **High (Eliminates repo mutations, memory/disk bloat & MCP loop crashes)**
- **Evidence:**
  - `src/core/inference/llm_manager.py:549,593` mutates tracked `src/config/providers.json` in place on runtime provider switches (requiring `tests/conftest.py:285` to back up/restore it and dirtying working copies).
  - `src/core/orchestration/orchestrator_helpers.py:283-305` performs unbounded read-append-write on `timings.json` (observed at `575 KB` in `output/.codingAgent/timings.json`).
  - `src/core/orchestration/graph/nodes/frontier_loop_node.py:149,203,600` resolves `resolve_effective_tool_schemas()` **3 times per turn**.
  - `src/core/orchestration/orchestrator.py:186-215` (`run_deferred_init_sync`) runs `mcp_manager.start()` inside a throwaway `asyncio.run(...)` loop that closes immediately.
- **Files & Symbols:**
  - `src/core/inference/llm_manager.py` (`_persist_active_provider`, `get_active_provider_name`)
  - `src/core/user_prefs.py` (user-scoped active provider/model storage)
  - `src/core/orchestration/orchestrator_helpers.py` (`begin_step_transaction_impl`, timings writer)
  - `src/core/orchestration/graph/nodes/frontier_loop_node.py` (`_prepare_turn_messages`, `_call_llm_for_turn`, `frontier_loop_node`)
  - `src/core/orchestration/orchestrator.py` (`run_deferred_init_sync`, `close`)
  - `src/core/mcp/manager.py`
- **Implementation Steps:**
  1. Treat `src/config/providers.json` as **read-only bundled defaults**. Persist runtime active provider, active model, and endpoint overrides exclusively in `UserPrefs` (`~/.codingagent/prefs.json`), layered over `providers.json` at load time.
  2. Cap `timings.json` to a bounded ring buffer (e.g., max `200` recent entries) or write only when `CODINGAGENT_PROFILE_TIMINGS=1` is enabled.
  3. Compute `effective_tools` **once per turn** in `frontier_loop_node` and pass it directly into `_prepare_turn_messages()` and `_call_llm_for_turn()` instead of calling `resolve_effective_tool_schemas()` three times.
  4. Host async MCP server connections on one dedicated long-lived daemon event loop (owned by `McpServerManager` / `Orchestrator` and torn down cleanly in `Orchestrator.close()`), replacing the throwaway `asyncio.run()` in `run_deferred_init_sync()`.
- **Preserved Functionality:** Live `/provider` and `/model` switching, persistent preferences across restarts, MCP tool discovery/calls from sync and async callers, and timing diagnostics when requested.
- **Acceptance Criteria & Tests:**
  - Switching provider/model in unit & live tests never modifies `src/config/providers.json`.
  - `timings.json` stays bounded (`<= 200` entries) across 500+ step transactions.
  - `resolve_effective_tool_schemas` is invoked once per turn in `frontier_loop_node`.
  - Calling an MCP tool after `run_deferred_init_sync()` succeeds without closed-loop errors and shuts down cleanly on `orch.close()`.

---

### `TASK-22` (P1): Unify Tool Registries, Retire Track 1 Wrappers, Consolidate Edit Tools & Decompose Pipeline
- **Current disposition:** Registry unification, pipeline decomposition, canonical edit primitives, Track 1 retirement, and removal of the duplicate `tool_execution_service.py` are complete. `capability_tools.py`, `_capabilities.py`, and the unused service were deleted; remaining boundary work is tracked under the November 28 follow-up.
- **Addresses:** Tool System complexity (`45` files / `18,472` LOC in `src/tools/`, `1,786` LOC monolith in `tool_execution_pipeline.py`, dual `ToolRegistry` classes)
- **Complexity:** Medium–High | **Impact:** **High (~3,000–4,000 LOC reduction; ends registry & contract drift)**
- **Evidence:**
  - Two separate `ToolRegistry` classes exist (`src/tools/_registry.py` and `src/core/orchestration/tool_registry.py`), which directly caused the `compact-flat` schema omission bug fixed in `e869160`.
  - `src/tools/capability_tools.py` (`918` LOC) had **`0` live `src/` references**; `src/tools/_capabilities.py` was `1,076` LOC (both deleted); `src/tools/formatter.py` duplicates `verification_tools.py:format_file`.
  - `src/core/orchestration/tool_execution_pipeline.py` was `1,786` LOC alongside the now-deleted `tool_execution_service.py` and overlapping `tool_contracts.py`.
- **Files & Symbols:**
  - `src/tools/_registry.py` (keep as sole authoritative `ToolRegistry`)
  - `src/core/orchestration/tool_registry.py` & `src/core/orchestration/registry_builder.py` (collapse into thin compatibility shims)
  - `src/tools/capability_tools.py` and `src/tools/_capabilities.py` (both deleted; ghost-name gates removed in §12.32)
  - `src/tools/formatter.py` (merge into `verification_tools.py` and remove duplicate)
  - `src/tools/_edit_tools.py` & `src/tools/patch_tools.py` (standardize canonical primitives)
  - `src/core/orchestration/tool_execution_pipeline.py` (single live path; duplicate service deleted)
- **Implementation Steps:**
  1. Make `src/tools/_registry.py:ToolRegistry` the single implementation; reduce `src/core/orchestration/tool_registry.py` to a thin re-export wrapper for backwards-compatible imports, and delete redundant copy logic in `registry_builder.py`.
  2. Delete `src/tools/capability_tools.py` and `_capabilities.py`; ghost Track 1 names in tool tables were removed in §12.32. Merge `src/tools/formatter.py` into `src/tools/verification_tools.py`.
  3. Standardize model-facing file edits around **3 canonical primitives** (`write_file`, `edit_file_atomic`, `apply_patch`), keeping legacy tool names (`edit_file`, `edit_by_line_range`, `multiedit`, `edit_code_block`) registered with `schema_visibility="alias_only"` so existing tests/scripts keep working without bloating LLM tool schemas.
  4. Split `tool_execution_pipeline.py` (`1,786` LOC) into 4 clean, single-responsibility modules under `src/core/orchestration/pipeline/` (`preflight.py`, `permissions.py`, `dispatch.py`, `post_hooks.py`, each `<= 350` LOC) and remove the duplicate `ToolExecutionService.pre_execute()`/`execute_with_retry()` path.
- **Preserved Functionality:** All flat toolsets (`compact-flat`, `standard-flat`, `frontier-flat`), MCP dynamic registration, audit logging, read-before-write, rollback snapshots, and legacy alias invocations work identically.
- **Acceptance Criteria & Tests:**
  - `isinstance(orch.tool_registry, src.tools._registry.ToolRegistry)` is always `True`.
  - Every file under `src/core/orchestration/pipeline/` is `<= 400` LOC with focused unit tests per stage.
  - Full unit, integration, e2e, and acceptance suites pass with zero broken imports.

---

### `TASK-23` (P1): Sandbox-First Shell Execution (Replace Brittle Substring Operator Blocking with AST Risk Tiers)
- **Addresses:** Over-restrictive shell UX (`recover_from_syntax_error` failure in `TASK-19`), duplicate shell-check layers (`>1,800` LOC across `tool_preflight.py`, `_bash_exec.py`, `_security.py`, `bash_security.py`)
- **Complexity:** Medium | **Impact:** **High (Major real-world usability jump for engineers & local models)**
- **Evidence:**
  - Both `src/core/orchestration/tool_preflight.py:105-118` and `src/tools/_bash_exec.py:610-617` strip quotes and substring-match `;`, `|`, `&&`, `||`, `>`—rejecting harmless dev commands like `python3 -c "from x import y; assert y() == 1"` or `pytest -q | head -n 40` even when OS sandboxing (`bwrap` / SBPL) is enforced.
- **Files & Symbols:**
  - `src/core/orchestration/tool_preflight.py` (`preflight_check_impl`)
  - `src/tools/_bash_exec.py` (`bash`, `bash_readonly`, Gate 1 / Gate 2)
  - `src/tools/bash_security.py` (`analyze_bash_command`, `BashRiskLevel`)
  - `src/tools/sandbox.py`
- **Implementation Steps:**
  1. Make `bash_security.analyze_bash_command()` (proper `shlex` / shell-AST parsing) the single authoritative command analyzer, removing duplicate naive substring checks in `tool_preflight.py`.
  2. When OS sandbox enforcement is active (`run_sandboxed()` enforced), allow quoted metacharacters (e.g., `;` inside `python -c "..."`) and safe read/test pipelines (`pytest | head`, `git status && pytest`) where every parsed sub-command passes AST risk checks, while continuing to hard-block:
     - Pipe-to-shell (`curl ... | sh`), subshell command substitution (`$(...)`, backticks) in restricted/readonly mode, privilege escalation (`sudo`), destructive filesystem ops (`rm -rf /`, `mkfs`, `dd`), secret-path reads (`is_secret_path`), and unapproved git push / network exfiltration.
  3. Keep strict operator blocking as a fail-safe only when `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` (unconfined host fallback) or in `bash_readonly()`.
- **Preserved Functionality:** Zero relaxation of `SPEC §4.3` security boundaries (secrets, workspace confinement, dangerous commands, `env`/`xargs` interpreter checks, fail-closed sandbox); significantly fewer false-positive tool rejections on normal Python/Git/pytest commands.
- **Acceptance Criteria & Tests:**
  - Sandboxed `bash('python3 -c "import math; print(math.sqrt(9))"')` and `bash('git status && pytest -q')` pass AST validation when sandboxed.
  - `env python3 -c ...` (unsafe/untrusted), `curl http://x | sh`, `cat .env`, `rm -rf /`, and unconfined shell chaining remain blocked.

---

### `TASK-24` (P2): Single Session Store, Single Rollback System & On-Demand Compaction (Remove Eager Background LLM Calls)
- **Addresses:** Memory & persistence duplication (`~3,500` LOC session stores, `~1,400` LOC dual snapshots, `~2,500` LOC overlapping compaction/distillation, local-GPU contention from background `distiller.py` calls)
- **Complexity:** High | **Impact:** **High (~3,500–4,500 LOC reduction + faster local-model turns)**
- **Evidence:**
  - Session storage spans `jsonl_session_store.py` (`1,304` LOC) + `sqlite_session_store.py` (`970` LOC) + `sqlite_store_collaborators.py` + `session_store.py` (`521` LOC shim whose docstring says JSONL while `_resolve_backend` defaults to SQLite).
  - Snapshots are duplicated between `rollback_manager.py` (`896` LOC) and `snapshot_manager.py` (`~500` LOC).
  - Compaction/summarization is split across `distiller.py` (`790` LOC), `auto_compactor.py`, `compaction_service.py`, `memory_update_node.py`, and `advanced_features.py` (`0` test refs).
  - `distill_context()` fires background LLM calls on short tasks (contending for single-slot local GPUs and writing noisy `TASK_STATE.md` / SHA-256 stub `vectorstore/memories.jsonl` files into every workspace).
- **Files & Symbols:**
  - `src/core/memory/{session_store.py,sqlite_session_store.py,sqlite_store_collaborators.py,jsonl_session_store.py}`
  - `src/core/memory/{distiller.py,auto_compactor.py,compaction_service.py,advanced_features.py}`
  - `src/core/indexing/vector_store.py`
  - `src/core/orchestration/{rollback_manager.py,snapshot_manager.py,orchestrator_bootstrap.py}`
  - `tui/tui_src/ui/_app_slash_commands_mixin.py`
- **Implementation Steps:**
  1. **Standardize on SQLite (WAL + FTS5) as the sole canonical `SessionStore`** (`sqlite_session_store.py` + `sqlite_store_collaborators.py`), keeping a lightweight (`<= 120` LOC) JSONL import/export utility for portable session sharing (`/export`, migration) and retiring the 1,304-LOC `JsonlSessionStore` backend and 521-LOC dual-backend shim.
  2. **Unify rollback/snapshots on `RollbackManager`:** Remove `GitSnapshotManager` (`snapshot_manager.py`) and wire TUI `/diff` and `/revert` directly to `RollbackManager` + `git diff`.
  3. **Consolidate compaction into one `CompactionEngine` (`<= 400` LOC):** Merge `auto_compactor.py` + `compaction_service.py` + the useful summary formatting from `distiller.py` into a single atomic `TurnGroup`-aware compactor. **Trigger compaction strictly on demand** (when estimated tokens cross the context threshold or on `/compact`), never spawning background LLM calls on short tasks.
  4. **Make `VectorStore` strictly opt-in:** Do not initialize `.codingAgent/vectorstore/memories.jsonl` or emit SHA-256 stub warnings unless `sentence-transformers` (or a configured embedding endpoint) is explicitly enabled. Delete unused `advanced_features.py`.
- **Preserved Functionality:** Full session persistence, `/sessions`, `/fork`, `/rename`, `/revert`, `/export`, FTS5 search, secret redaction, transactional binary-safe rollback, and context compaction on long sessions.
- **Acceptance Criteria & Tests:**
  - Short single-task runs make **zero** background distiller LLM calls and create **zero** `.codingAgent/vectorstore/` stub files.
  - Session lifecycle tests (`create`, `fork`, `revert`, `search`, `export`/`import`) pass cleanly against the single SQLite store.
  - `RollbackManager` handles text + binary snapshots and powers TUI `/diff`/`/revert` cleanly.

---

### `TASK-25` (P2): Slim `AgentState` & Replace Heavy LangGraph Shell with a Native Async Agent Runner
- **Addresses:** Graph layer bloat (`src/core/orchestration/graph/` is `28` files / `8,805` LOC wrapping a single ReAct loop), LangGraph serialization warnings (`checkpoint: dropping unserializable channel 'workflow_config'`), reducer bugs
- **Complexity:** High | **Impact:** **High (~2,000–3,500 LOC reduction; dramatically simpler debugging & control flow)**
- **Evidence:**
  - All active model execution already lives in `frontier_loop_node.py` (`898` LOC) + `verification_node.py` (`541` LOC), while `state.py` (`446` LOC), `state_schemas.py` (`378` LOC), `checkpoint_saver.py` (`711` LOC), `builder.py` (`151` LOC), `memory_update_node.py` (`310` LOC), `wait_for_user_node.py` (`135` LOC), `planning_helpers.py` (`321` LOC), and `dag_parser.py` (`PlanDAG`) exist largely to satisfy LangGraph state channels and legacy 12-node fields.
- **Files & Symbols:**
  - `src/core/orchestration/graph/{builder.py,state.py,state_schemas.py,canonical_routing.py,checkpoint_saver.py}`
  - `src/core/orchestration/graph/nodes/{memory_update_node.py,wait_for_user_node.py,finalize_node.py,approval_node.py,planning_helpers.py}`
  - `src/core/orchestration/dag_parser.py`, `src/core/orchestration/inference_loop.py`
- **Implementation Steps:**
  - **Stage A (Immediate Pruning — Low Risk):**
    1. Remove all unused legacy 12-node fields from `AgentState` and `state_schemas.py`, and remove `PlanDAG` (`dag_parser.py`).
    2. Inline the active logic of `memory_update_node.py` into `finalize_node.py` and `wait_for_user_node.py` into `approval_node.py`, deleting both legacy node files.
  - **Stage B (Native Async `AgentRunner` — Architectural Simplification):**
    1. Implement a clean, strongly-typed `AgentRunState` dataclass + ~250-LOC async `AgentRunner` loop (`initialize -> agent_loop -> [approval | compact | verify] -> finalize`) in `src/core/orchestration/runner.py`.
    2. Persist crash-recovery checkpoints as redacted JSON snapshots directly in the unified `SessionStore` (retiring the 711-LOC custom `JsonlCheckpointSaver` and LangGraph `StateGraph` compilation/channel serialization overhead).
    3. Keep `compile_canonical_graph()` / `inference_loop.py` contract stable (or delegate directly to `AgentRunner`), updating `docs/SPEC.md §3.1` and `ARCHITECTURE.md` in the same PR.
- **Preserved Functionality:** Cooperative cancellation, turn/tool budgets, approval suspension & resume with digest verification, context compaction, polyglot verification, transactional commit/rollback, OTel spans, and TUI/HTTP streaming events.
- **Acceptance Criteria & Tests:**
  - Zero `checkpoint: dropping unserializable channel` warnings during runs.
  - All existing graph termination, cancellation, approval, verification, rollback, and multi-turn history tests pass against `AgentRunner` with `O(N)` linear history growth.

---

### `TASK-26` (P2–P3): Complete Dead-Subsystem Removal, Thin Typed Event Bus & Fix Remaining CLI/TUI Drift
- **Addresses:** Remaining `TASK-18` dead modules, `event_types.py` (`1,700` LOC) boilerplate, `mock_engine.py` (`1,220` LOC) in production TUI package, Audit `§11.2` & `§11.5` CLI/TUI quirks
- **Complexity:** Medium | **Impact:** **Medium–High (~3,500+ LOC reduction + cleaner CLI/TUI UX)**
- **Evidence:**
  - Dead/unwired modules still in `src/` and `tui/`: `file_lock_manager.py` (bootstrapped in `orchestrator_bootstrap.py:143` with zero `acquire_*` callers), `session_registry.py`, `cross_session_bus.py` (`0` tests), `tui/tui_src/ui/commands/registry.py`, `components/inline_tool.py`, `screens/probe_results.py`, `tui/tui_src/ui/main.py`, and `tui/tui_src/ui/mock_engine.py` (`1,220` LOC).
  - Unaddressed CLI/TUI drift: `src/cli/status_cmd.py:21-46` ignores `UserPrefs`/workspace overrides; `src/cli/mcp_cmd.py:43` drops `"command"` key; `src/cli/diff_cmd.py:59` silently prints `"(no changes since HEAD)"` on unborn `HEAD`; `tui/tui_src/ui/components/chat_input.py:26-46` omits `/doctor`, `/skills`, `/revert`, `/share`, `/export`, `/rename`, `/worktree` from `SLASH_COMMANDS` and retains single-Esc interrupt / inverted frecency history.
  - Stale repo clutter: `.agent-context/`, `.localAgent/`, `tmp_test_orch/`, `output/.codingAgent/`.
- **Implementation Steps:**
  1. Delete `file_lock_manager.py`, `session_registry.py`, `cross_session_bus.py`, and remove their bootstrap/state wiring from `orchestrator_bootstrap.py`, `orchestrator.py`, `task_lifecycle.py`, `session_lifecycle.py`, and `inference_loop_state.py`.
  2. Delete unused TUI stubs (`commands/registry.py`, `components/inline_tool.py`, `screens/probe_results.py`, `tui_src/ui/main.py`) and move `mock_engine.py` out of `tui/tui_src/ui/` into `tests/fixtures/` (if still needed by tests) or remove it.
  3. Refactor `src/core/messaging/event_types.py` (`1,700` LOC) using compact `@dataclass(frozen=True, slots=True)` definitions and deduplicate overlapping `EventBus` vs `MessageBus` plumbing while preserving typed event contracts (`AGENTS.md`).
  4. Fix `status_cmd.py` (read `UserPrefs` + workspace settings), `mcp_cmd.py` (`command` fallback), `diff_cmd.py` (handle unborn `HEAD` via `git diff --cached` / untracked check), and `chat_input.py` (sync `SLASH_COMMANDS`, double-Esc interrupt guard, descending frecency history).
  5. Remove/gitignore stale `.agent-context/`, `.localAgent/`, `tmp_test_orch/`, and `output/.codingAgent/` artifacts.
- **Acceptance Criteria & Tests:**
  - Focused tests verify `status`, `mcp list`, `diff` (unborn `HEAD`), and TUI `ChatTextArea` slash completions + Esc/history behavior.
  - `rg` confirms zero dangling imports of removed modules; all TUI pilot & core tests pass.

---

### `TASK-27` (P3): Expand Static Type Safety & Polish Zero-Config Local-First Engineer Workflow
- **Addresses:** `SPEC §7` full-package typing gap in `.github/workflows/ci.yml:73`, post-simplification `TASK-19` regression verification
- **Complexity:** Medium | **Impact:** **High (Long-term maintainability & standout local-first UX)**
- **Implementation Steps:**
  1. Incrementally expand `.github/workflows/ci.yml` `mypy` (or `pyright`) coverage beyond the current 8 packages to include `src/core/orchestration/`, `src/core/inference/`, `src/core/context/`, `src/core/memory/`, `src/core/indexing/`, `src/tools/`, and `tui/tui_src/`.
  2. Wire zero-config local runtime auto-tuning into `codingagent doctor` and startup: automatically detect running local endpoints (`llama-server`, Ollama, MLX, LM Studio), report live `n_ctx` / RAM headroom / recommended toolset tier, and apply safe runtime defaults without manual JSON edits.
  3. Re-run the full 23-scenario `ScenarioEvaluator` + `SWEBenchRunner` live suite after `TASK-20`–`TASK-26` (on `Qwen3.5-9B`, upgraded `llama.cpp` + `gemma-4`, and `26b`/`27b` weights when on a `>= 32 GB` host), verifying improved latency/token efficiency and `>=` baseline `pass@1` with `0%` malformed tool calls.
  4. Update `README.md`, `ARCHITECTURE.md`, and `docs/SPEC.md` to reflect the simplified architecture accurately.

---

### Recommended Execution Sequence (Tier 4)
1. **`TASK-20`** (P0 — closes active write-guardrail & MCP SSRF security gaps first)
2. **`TASK-21`** (P1 — stops `providers.json` repo dirtiness, caps `timings.json`, fixes triple schema resolution & MCP event loop)
3. **`TASK-22` + `TASK-23`** (P1 — unifies registries/tools/pipeline and shifts shell safety to sandbox + AST)
4. **`TASK-24`** (P2 — collapses dual session stores, dual snapshots, and eager background distillation)
5. **`TASK-25` + `TASK-26`** (P2–P3 — slims execution state / optional native `AgentRunner`, deletes dead subsystems, polishes CLI/TUI)
6. **`TASK-27`** (P3 — expands CI typing and runs post-simplification live benchmarks + doc sync)


---

## Tier 5 — Local 9B Optimization, Single-Agent + Skills Convergence, TUI Modernization & Hardening (`TASK-28` – `TASK-39`)

Derived from 2026 small-model research (`Qwen3.8-9B-Distill`, `Qwen3.5-9B`, `Gemma 4`) and source-level comparative audits of `haze`, `localharness`, `zerostack`, and `smallcode`.

**Mandatory Per-Task Acceptance Criteria (Tier 5):**
1. **Tests created/updated:** Every task must add or update focused unit (and integration/TUI pilot where applicable) tests covering happy paths, edge cases, and regressions.
2. **Documentation synced in the same commit:** Every task changing commands, flags, tools, config, runtime paths, component boundaries, or safety guarantees must update `README.md`, `ARCHITECTURE.md`, and/or `docs/SPEC.md` factually in the same commit.
3. **Full-Repo Quality & CI Gate:**
```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501
.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary
```

### `TASK-28` (P0): Benchmark-Driven Diff Gate (`bench-diff`) & `context-report` CLI
- Extend `src/core/evaluation/regression.py` (`_scenario_outcomes` adding optional `tokens_used`/`tool_calls` with `format_version: 1` compatibility + `diff_runs()` returning `DiffVerdict` with exit codes `0` improved / `1` regressed / `2` noise / `3` error, hard-failing on any `pass -> fail/error` drop) and wire `codingagent bench-diff` in `src/core/evaluation/cli.py` + `src/main.py`.
- Implement offline `src/cli/context_report_cmd.py` (`codingagent context-report --tier ... [--json]`) printing exact token breakdowns for base prompt, `AGENTS.md`/`ARCHITECTURE.md`, skill catalog, and tool schemas.

### `TASK-29` (P0): Single-Slot KV-Cache Pinning, Patient Local Timeout & Dynamic `/reasoning` Budget Control
- In `src/core/inference/adapters/llama_server_adapter.py`: pin `id_slot: 0` (when `not parallel_worker`) alongside `cache_prompt: True` and raise loopback `DEFAULT_TIMEOUT` to `600.0` (overridable via `CODINGAGENT_LOCAL_TIMEOUT`).
- Extend `src/core/inference/thinking_utils.py` with `ReasoningEffort(OFF, LOW, MEDIUM, HIGH, UNSET)`, precedence resolver (`--reasoning` → session override → prefs → tier default), defensive provider mapping (`enable_thinking`/`reasoning_budget`, `reasoning_effort`, Anthropic `thinking.budget_tokens`), and `/reasoning` (alias `/effort`) slash command.
- Add dynamic per-turn `<think>`/`max_tokens` clamp for `compact-flat` 9B models with automatic bump on `verification_retries >= 1` (`runtime_policy.py`), plus `reasoning_content` tool-call rescue in `src/core/orchestration/tool_parser.py`.

### `TASK-30` (P0): Content-Type Tool Output Reducers, `read_tool_output(handle)` & Context-Aware Read Guard
- Implement `src/core/orchestration/tool_output_reducer.py` (`ToolOutputStore` bounded LRU 32 entries / 4 MiB, pre-redacted via `redact_secrets()`, plus deterministic `validation`, `git`, `search`, `diff`, `json`, `generic` reducers) wired via a <= 6-line hook in `src/core/orchestration/pipeline/post_hooks.py` (keeping `post_hooks.py <= 400 LOC`).
- Register read-only `read_tool_output(handle, offset=0, limit=8000)` in `repo_read_tools.py`, `registry_builder.py`, `tools_config.py`, and all 3 `*-flat.yaml` toolsets. The former `_capabilities.py` registration target was retired in follow-up §12.32.
- Add Context-Aware Read Guard in `src/tools/_file_io.py:read_file`: when no line range is given and file exceeds 40% of remaining context (or >500 lines on `compact-flat`), return top 30 lines + total line count + `grep`/range hint **without** marking the file as fully read for blind overwrite.

### `TASK-31` (P0): Nonce-Fenced Untrusted Envelopes, Hard Secret/Git/Hardlink Guards, Sandbox Credential Masking & Lethal-Trifecta Isolation
- Implement `src/core/security/untrusted_envelopes.py` (`PROCESS_NONCE = secrets.token_hex(16)`, `wrap_untrusted`, shared variant-tolerant closing-tag escaper) and wrap `web_tools.py`, `mcp/manager.py`, `instruction_files.py`, project skills, and compaction summaries.
- Harden `src/core/security/redaction.py:is_secret_path()` + `src/tools/_workspace_guard.py`: allow `.env.example`/`.sample`/`.template` & `*.pub`; block extension-less `id_*`, cloud/service-account JSONs, shell histories, `.claude`/`.codex`/browser stores, `.git/{config,credentials,hooks}`, multi-hardlink files (`st_nlink > 1`), and dangling-symlink writes (checking both lexical and `realpath`); append negated secret globs after model globs in `system_tools.py:grep`.
- Extend `src/tools/sandbox.py` (which already scrubs `SSH_AUTH_SOCK` via `_scrub_sandbox_env`): add filesystem masking of `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.docker`, `$XDG_CONFIG_HOME/{gh,gcloud,op,sops/age}` inside macOS Seatbelt (SBPL last-match-wins `(deny file-read* ...)`) and Linux `bwrap` (`--tmpfs`), with explicit `--sandbox-expose <path>` opt-in.
- Enforce lethal-trifecta tool isolation in `pipeline/permissions.py` (read-only scouts with web/MCP fail closed on mutating tools) and guarantee `ToolHookRunner` runs strictly outside `PermissionPolicy` with SHA-256 trust confirmation for project hooks.

### `TASK-32` (P1): Progressive-Disclosure `SKILL.md` Catalog, Ecosystem Discovery & Nested Lazy `AGENTS.md` / `ARCHITECTURE.md`
- Upgrade `src/core/context/agent_brain_loading.py` + `src/tools/skill_tools.py` to discover `<workspace>/.codingagent/skills/`, `.agents/skills/`, `.claude/skills/`, `~/.codingagent/skills/`, and bundled skills (`<name>/SKILL.md` with YAML frontmatter or flat `.md`, CRLF-safe, workspace `safe_resolve`-confined, wrapped in `<project_skill>`).
- Inject only a compact static 1-line-per-skill metadata index in `context_builder.py` / `static_prompt_parts.py` (preserving KV-cache prefix stability); load full bodies via `load_skill(name)` or `/<skill>`.
- Extend `src/core/context/instruction_files.py` with root `ARCHITECTURE.md` (3,000-char cap) and `discover_nested_instruction_files(touched_path, workdir, seen_signatures)` for lazy subtree `AGENTS.md`/`CLAUDE.md` loading.

### `TASK-33` (P1): Collapse Role Personas into Skills, Retire Legacy Role Toolsets & Slim `subagent_tools.py`
- Convert specialized role personas (`analyst`, `debugger`, `reviewer`, `planner`) into concise `SKILL.md` playbooks and retire legacy role YAML toolsets (`analysis`, `coding`, `debug`, `planning`, `review`), routing exclusively through `compact-flat`/`standard-flat`/`frontier-flat`.
- Slim `src/tools/subagent_tools.py` (`1,130 LOC → <= 400 LOC`) to a lean opt-in `delegate_task` supporting only `mode="scout"` (read-only, excluded from `compact-flat`) and `mode="worktree"` (isolated branch), removing ~800–1,500 LOC of multi-role handoff plumbing.

### `TASK-34` (P1): Validation Hardening (`pipefail` + Opportunistic Red→Green) & Deterministic 9B Loop Guards
- Implement `src/core/orchestration/graph/validation_authority.py` (`set -o pipefail`, unquoted `;`/`||`/`&` demotion, `&&` per-stage recording, opportunistic red→green `ValidationDebtTracker`) and wire cleanly into `verification_node.py` (`<= 600 LOC`) and `completion_contract.py`.
- Implement stat-only Turn-1 Bootstrap Summary + auto-discovered test runner in `src/core/context/workspace_bootstrap.py` (~140 LOC).
- Implement `src/core/orchestration/loop_guards.py` (~240 LOC) delegated via <= 10 lines in `frontier_loop_node.py` (keeping `<= 899 LOC`): `ReadDedupCache` (6-call window, invalidated on any mutation/bash), same-turn idempotent-write dedup, `difflib` closest-match hallucinated-tool hints (2-steer cap), 4–6 line active plan anchor, and adaptive verification-retry temperature (`-0.15` / `+0.15` / `0.0`).

### `TASK-35` (P2): Pure-Stdlib Bounded GGUF Header Reader & Local Launch Script Generator
- Implement `src/core/inference/gguf_header.py` (stdlib `struct`/`os`/`stat` only, `O_NOFOLLOW`, `S_ISREG`, `HEADER_BYTE_BUDGET=16 MiB`, `MAX_KV=4096`, `MAX_TENSORS=65536`) supporting GGUF v2/v3 + hybrid attention architectures (Qwen3.5/3.8 Gated DeltaNet) and wire exact VRAM/KV fit into `local_runtime_autotune.py` & `kv_cache_governor.py`.
- Add `codingagent local-launch <model.gguf> [--script] [--autostart]` in `src/cli/local_launch_cmd.py`.

### `TASK-36` (P2): Cross-Model Normalization, `/advisor`, `/btw`, `/queue`, `--output stream-json` & `--private`
- Add `src/core/inference/history_normalizer.py` (flatten prior tool calls/results to labeled text & strip provider-specific reasoning signatures on model switch/escalation).
- Add opt-in budgeted `src/tools/advisor_tool.py` (`ask_advisor`, `max_uses=3`, optional human-handoff mode).
- Add headless `--output text|json|stream-json` (NDJSON events + terminal `{type: "result", status, result, usage}` envelope), `--private` ephemeral mode (zero session/memory/log disk writes), TUI `/btw` parallel read-only side questions, `/queue [ls|pop|clear]`, and `--parallel` auto-merged git worktree with `[a]bort / [l]eave / [h]elp` conflict prompt.

### `TASK-37` (P0 — TUI Critical Bugfixes, Input/Scroll Safety & Terminal Sanitization)
- Fix `_prune_chat_log()` infinite loop (`chat_mixin.py:132-133`: slice `list(chat_log.children[:excess])` instead of `while len > 200` over async `Widget.remove()`).
- Fix bare slash-command `Enter` trap (`chat_input.py:185-200` + `chat_mixin.py:552-558`: stop swallowing `Enter` on exact commands like `/help`, `/status`, `/doctor`, `/quit`).
- Fix `_expand_at_tokens()` sibling-directory prefix bypass (`target.is_relative_to(wd)`) and block `is_secret_path()` / `.git` internals before reading.
- Fix `on_unmount()` sending queued prompts on exit + replace raw `shutil.rmtree` worktree deletion with `git worktree remove`; fix `_drain_message_queue()` firing all queued prompts concurrently (`while` → `if`, 1 at a time).
- Fix `StreamView` pre-mount `call_later` race, `ThinkingProcess` Rich markup crash on `[...]` brackets in `header.update()`, and `BashBlock` missing vertical/auto layout; add `tui/tui_src/ui/terminal_sanitize.py` stripping CSI/OSC/DCS control sequences at TUI sinks.
- Fix `ChatTextArea` invisible placeholder (pass `placeholder=` to Textual 8.1.0 `TextArea`), wire dead `"action_check_providers"` stub to `/doctor`, and stop auto-pushing blocking `SessionScreen` modal on every startup.
- **Tests & Docs (Mandatory):** Add `tests/unit/test_task37_tui_critical_fixes.py` (Textual pilot tests for all 7 fixes) and update `README.md` + `ARCHITECTURE.md` in the same commit.

### `TASK-38` (P1–P2 — Textual 8.1.0 Modernization: `MarkdownStream`, Theme Tokens, Responsive Layout, `Collapsible` & Native `CommandPalette`)
- Replace plain-text `StreamView` + destroy/remount flicker with Textual 8.1.0 `Markdown.get_stream()` + smart auto-scroll anchoring (don't hijack scrolled-up viewports; show `"↓ Jump to latest"` pill).
- Migrate hardcoded dark hex colors in `app.tcss` and `BashBlock.DEFAULT_CSS` to Textual semantic CSS tokens (`$background`, `$surface`, `$panel`, `$text`, `$primary`, `$accent`, `$success`, `$warning`, `$error`) supporting all 20 built-in themes + `/theme [name]`.
- Make `#right_sidebar` responsive (auto-collapse `< 110` cols + `Ctrl+B` toggle) and `#user_input` auto-growing (`height: auto; min-height: 3; max-height: 10;`).
- Migrate `ThinkingProcess` and `BashBlock` to native accessible Textual `Collapsible` widgets.
- Replace 475-LOC custom `features/palette/` with native Textual 8.1.0 `CommandPalette` (`ENABLE_COMMAND_PALETTE = True` + `CodingAgentCommands(Provider)` ~120 LOC) and render a visible inline slash-suggestion overlay.
- Move `_load_llm_manager_module()`, `_load_copilot_auth_module()`, and `_activate_provider()` out of `app.py` into `AgentBridge`; retire legacy `Tab` role cycling in favor of `Shift+Tab` Plan Mode toggle.
- **Tests & Docs (Mandatory):** Add `tests/unit/test_task38_tui_modernization.py` (Textual pilot + no-`src.core`-import boundary test) and update `README.md` + `ARCHITECTURE.md` in the same commit.

### `TASK-39` (P0/P1 — Remediate Live `Qwen3.8-9B-Distill` Baseline Failures, Eval Telemetry & `doctor` Probe)
- **Baseline Reference:** `14/23 (60.9%)`, `3,253s`, `0%` malformed tool calls (`baseline_qwen38_9b_v0.json`). Failed scenarios: `test_creation`, `fix_off_by_one`, `add_error_handling`, `split_module`, `add_shared_constants`, `trace_call_chain`, `recover_from_syntax_error`, `delegate_test_generation`, `circular_import_fix`.
- Fix headless `ScenarioEvaluator` permission setup so sandboxed `run_tests` executes inside isolated temp eval dirs instead of returning `Tool 'run_tests' was denied by the user.` (eliminating unnecessary rollbacks on `test_creation`/`recover_from_syntax_error` and 753s retry loops).
- Add named-deliverable file check to `src/core/orchestration/graph/completion_contract.py` (reject premature completion on mutating tasks when explicitly requested target files like `string_utils.py`/`constants.py` have not been created yet).
- Add actionable recovery hint on literal `\n` line-continuation syntax errors in `write_file` / pre-write syntax validation.
- Normalize bare `http://host:11434` → `/api` in `OllamaAdapter`, propagate Ollama `prompt_eval_count`/`eval_count` into `ScenarioResult` (`prompt_tokens`/`completion_tokens`), and fix `src/cli/doctor_cmd.py` to prefer the discovered live Ollama model with a 30s cold-load tool-probe timeout.
- **Tests, Live Gate & Docs (Mandatory):** Add `tests/unit/test_task39_baseline_failure_remediation.py`, verify via `codingagent bench-diff baseline_qwen38_9b_v0.json <candidate.json>` (target `>= 19/23`, `0` hard regressions, non-zero token reporting, lower runtime), and update `README.md` + `ARCHITECTURE.md` in the same commit.

### Final Execution Status (Tier 5 — ALL DONE)
1. `TASK-28` — **DONE** (`4af3fc6` / `2b301dd`)
2. `TASK-39` — **DONE** (`1b2172b`, `6b791ee`, `7005732`)
3. `TASK-29` — **DONE** (`4f281cc`)
4. `TASK-37` — **DONE** (`e4c2407`)
5. `TASK-30` — **DONE** (`270f64f`)
6. `TASK-31` — **DONE** (`227ca75`)
7. `TASK-32` — **DONE** (`ea4e9af`)
8. `TASK-33` — **DONE** (`2c7101b`)
9. `TASK-34` — **DONE** (`1f3508a`)
10. `TASK-38` — **DONE** (`5994c6b`)
11. `TASK-35` — **DONE** (`339baa5`)
12. `TASK-36` — **DONE** (`3f60632`)

---

## Tier 6 — Active Open Backlog & Next-Phase Priorities (`TASK-40` – `TASK-45`)

Derived from live codebase inspection on `5dc5f55`, updated on `fce4a5c` (2026-11-27).

### `TASK-40` (P0 — **DONE** @ `4b33abe`): Refresh Retired Default Model IDs, Pricing Tables & Unauthenticated Fallback Chains
- **Status:** **DONE** (`4b33abe`) — Refreshed Groq (`qwen/qwen3.8-27b` / `openai/gpt-oss-20b`), Anthropic (`claude-sonnet-4-6`), and Copilot defaults; added credential-aware `ProviderFallbackChain._is_candidate_authenticated()` skipping; updated 2026 pricing tables in `provider_context.py` and `session_cost_tracker.py`.

### `TASK-41` (P1 — **DONE** @ `633ce3b`): Post-Optimization Live Benchmark Gate (`bench-diff`) Across Local & Cloud Models
- **Status:** **DONE** (`633ce3b`) — Executed live 23-scenario `ScenarioEvaluator` + `SWEBenchRunner` (`local-swe-calc-1`) across Ollama and Gemini:
  - **Gemini `gemini-3.5-flash-lite` (`compact-flat`):** **`23/23` (`100.0%`)**, `0%` malformed, `100%` edit & verification accuracy, **`-59,117` fewer prompt tokens** (`442,360p` → `383,243p`) vs `eval_gemini_35_flash_lite_v2_full23.json`. (`gemini-2.5-flash-lite`: **`19/19` (`100.0%`)** prior to free-tier daily quota exhaustion.)
  - **Ollama `tobestyledintro/qwen3.8-9b-distill:latest` (`compact-flat`):** Full 23-scenario run completed in **`1,023s`** (**3.18x faster** than `v0`'s `3,253s` and **2.46x faster** than prior candidate's `2,519s`, `0%` malformed, `94.1%` verification pass); surfaced 3 real bugs fixed in `633ce3b` (Ollama `meta` token telemetry, gerund mutation classification in `completion_contract.py`, `missing_named_deliverable` in-loop nudge). Retest of the 5 regressions passed **`4/5`** (`class_definition`, `split_module`, `multi_step_crud`, `delegate_documentation`) → **`20/23` (`87.0%`) effective**, plus `SWEBenchRunner` `local-swe-calc-1` **PASS** (`35.6s`).
  - *Hardware-gated note:* Local `gemma-4` / `26B+` local weights remain deferred until upgraded `llama.cpp` / `>= 32 GB` host is available.

### `TASK-42` (P1 — **CLOSED / PARTIALLY RETIRED**): Audit `_capabilities.py` & `planning_helpers.py`
- **Status:** The original disposition was **CLOSED / RETAINED (Active Contracts)** because `_capabilities.py` was imported by graph policy and tests, and `planning_helpers.py` remains live in `repo_context.py`, `frontier_completion.py`, `src/main.py`, and test files. The November 28 reassessment found the capability import was only dead metadata; `_capabilities.py` was deleted with its ghost-name gates (follow-up §12.32). `planning_helpers.py` remains retained as an active dependency.

### `TASK-43` (P2 — **DONE** @ `f3c2c61`, `fce4a5c`, `75b6547`, `a4a2f81`): Decompose Remaining `> 850 LOC` Hotspots
- **Stage 1 (DONE @ `f3c2c61` + `fce4a5c`):** Extracted turn-prep, LLM call, tool-dispatch, steering, provider/governor resolution, and pending-action resumption into `src/core/orchestration/graph/nodes/frontier_turn_helpers.py` (`520 LOC`), bringing `frontier_loop_node.py` from `896 LOC` down to **`583 LOC`** and removing the last file-size exception from `tests/unit/test_module_sizes.py` (all node files strictly `<= 600 LOC`).
- **Stage 2 + Optional Hotspots (DONE @ `75b6547`, `a4a2f81`, `1f8cfa0`, `863ed64`, `e7948bf`, `ad6090d`):**
  - `src/main.py` (`1,431` → **`435` LOC**) → `src/cli/arg_parser.py`, `src/cli/init_cmd.py`, `src/cli/headless_runner.py`.
  - `src/core/inference/llm_manager.py` (`1,753` → **`893` LOC**) → `circuit_breaker.py`, `sse_stream_consumer.py`, `provider_manager.py`.
  - `src/core/evaluation/scenario_evaluator.py` (`1,377` → **`796` LOC**) → `default_scenarios.py` (`597` LOC).
  - `src/tools/_bash_exec.py` (`1,377` → **`570` LOC**) → `_bash_safety.py` (`859` LOC).
  - `tui/tui_src/ui/_app_slash_commands_mixin.py` (`1,394` → **`307` LOC**) → `_slash_model_commands_mixin.py` (`474` LOC), `_slash_session_commands_mixin.py` (`659` LOC).
  - `src/core/context/context_builder.py` (`1,261` → **`684` LOC**) → `context_memory_mixin.py` (`219` LOC), `context_prompt_sections_mixin.py` (`505` LOC).

### `TASK-44` (P2 — **DONE** @ `18d2183`): Dynamic `read_tool_output` Eviction Gating & On-Demand `load_tool_group`
- **Status:** **DONE** (`18d2183`) — `read_tool_output` is dynamically omitted on `Orchestrator` sessions until an output is evicted (`_has_evicted_tool_outputs` in `runtime_policy.py`), and `load_tool_group(group="git-write|memory|ast")` (`src/tools/tool_group_tools.py`) unlocks specialized groups on demand in `frontier-flat` (`18` tools) while honoring read-only/`--private`/lethal-trifecta gates.

### `TASK-45` (P3 — **DONE** @ `fce4a5c`): Sync `README.md` / `docs/SPEC.md` & Add End-to-End Headless CLI Smoke Suite
- **Status:** **DONE** (`fce4a5c`) — Replaced residual `"LangGraph node boundaries"` in `docs/SPEC.md:18` with `"AgentRunner node boundaries"`, synced `README.md` with the 10/14/18 flat toolsets, dynamic gating, `load_tool_group`, and 2026 defaults, and added `tests/unit/test_task45_cli_e2e_smoke.py` covering offline `init` → `context-report --json` → `doctor --json` → `--private --output stream-json`.

### Status Summary
All prioritized Tiers 0–6 tasks (`TASK-01` – `TASK-45`) and all 6 top codebase monolith decompositions are **DONE / CLOSED** on `main` @ `ad6090d`. November 28 follow-up dead-code closures, the TUI/Core boundary refactor, and config-precedence unification are now closed by `TASK-46`; locally addressable delegation-containment, server-approval, and TLS-relay gaps are closed by `TASK-47`. Hardware-gated local `gemma-4` / `26B+` benchmarks, Windows/Linux sandbox host validation, external live web channels, configured reverse-proxy trust rules, and true external exposure remain blocked or deferred as recorded in the follow-up audit.

## Tier 7 — November 28 Follow-Up Closure (`TASK-46`)

### `TASK-46` (P1 — **DONE**): Unify Config Precedence And Enforce Bridge-Only TUI Boundary
- **Status:** **DONE** — `src.core.config_loader.resolve_project_config_paths()` is the single six-layer chain. `project_settings`, CLI `init`/`validate-config`/`status`/`mcp add`, hot reload, config readers, and workspace writers consume it; `UNTRUSTED_WORKSPACE_KEYS` is shared across config and settings. TUI presentation modules now reach backend services through `BridgeUiServicesMixin` on `AgentBridge`; static and dynamic boundary guards allow only bridge implementation files. Regression coverage: `tests/unit/test_config_precedence_guard.py` and `tests/unit/test_tui_boundary_guard.py`. Verification: focused `295 passed`; integration-real `7 passed, 1 skipped in 1.99s`; full offline gate `4980 passed, 1 skipped, 19 deselected, 3 subtests passed in 89.21s`; ruff `E,F,W`, isolated `F821`, mypy, and `git diff --check` clean. This is offline/static evidence and does not certify live provider or external exposure behavior.

### `TASK-47` (P1 — **DONE**): Close Locally Addressable Audit Gaps
- **Status:** **DONE** — Nested delegation is closed as containment, not as a new recursive capability: subagent roles still deny `delegate_task`, and `tests/integration_real/test_delegation_integration.py` drives a real child attempt through the pipeline, asserts denial, and proves no grandchild session or adapter call occurs. `POST /approval` is now an authenticated, fail-closed endpoint: it requires `CODINGAGENT_ADMIN_TOKEN`, validates session/tool/digest inputs, requires an active task for the session, verifies the pending gate's registered session and SHA-256 digest, and publishes typed approval events through the live `EventBus` (`tests/unit/test_server_approval_endpoint.py`). A local self-signed TLS-terminating loopback relay now exercises HTTP auth/workdir guards and WebSocket token/Origin guards over `https`/`wss` (`tests/acceptance/test_live_server_orchestrator.py`). These are local transport/deployment-shape proofs, not configured reverse-proxy trust rules or external exposure certification.
- **Verification:** approval + gate + delegation focused selection `15 passed in 2.11s`; integration-real suite `8 passed in 2.30s` (no skip); live-server acceptance `12 passed in 12.54s`. Full offline gate, ruff, isolated `F821`, scoped mypy, and `git diff --check` are recorded in audit §12.37.

## Tier 8 — Built-In Quality Engineering (`TASK-48`)

### `TASK-48` (P1 — **DONE**): Bind Phase-Specific Engineering Guidance To The Live Nodes

- **Status:** **DONE** — A single installed playbook (`src/config/skills/engineering-lifecycle/SKILL.md`) supplies seven discrete cards: `scope`, `implement`, `review`, `repair`, `approval`, `resume`, and `acceptance`. `src/core/context/quality_cards.py` reads those sections only from the installed bundle, so workspace/user skills cannot shadow automatic guidance. `src/core/orchestration/graph/quality_phase.py` derives the active phase deterministically from the request/role and from `quality_handoff` state written by `approval` and `compact`, while verification recovery uses the existing `run.status == "recovering"` path; no review or planning model node was added. `ContextBuilder.build_prompt()` injects one bounded card after `SYSTEM_PROMPT_DYNAMIC_BOUNDARY`, uses first-paragraph cards on `nano`/`compact`/`small`, and omits the card when the budget is too small. `frontier_loop_node.py` selects `scope` on the first implementation turn, `review` after a modifying tool, `repair` after inline verification failure, and `acceptance` when the completion contract issues an incomplete-work nudge.
- **Evidence Boundary:** `verification_node.py` now records validation-debt availability and settlement outcomes in structured verification evidence; `quality_report.py` maps checks to `passed`/`failed`/`error`/`skipped`/`unknown` and verification coverage to `passed`/`partial`/`failed`/`skipped`/`not_run`/`interrupted`/`disabled`. `finalize_node.py` attaches the redacted report and successful run responses expose it as `quality_report`. No diagnostic text, path, command argument, or raw tool output is echoed, and no model claim can promote a failed, skipped, errored, unavailable, or unverified check to `passed`. Permissions, cancellation, budgets, routing, verification verdicts, and settlement remain authoritative in their existing deterministic components.
- **Verification:** `tests/unit/test_engineering_lifecycle.py` covers standalone cards, workspace-shadow rejection, prompt-cache/token boundaries, handoff selection, and report normalization. `tests/integration_real/test_tool_chain_integration.py::test_behavioral_failure_drives_repair_and_evidence` drives a real `Orchestrator` and real tools with a scripted adapter: a syntactically valid but wrong edit fails the real pytest gate, the repair turn uses the `repair` card, the corrected edit uses `review`, and the final report records `tests: passed`. `tests/unit/test_frontier_prompt_context_binding.py`, `tests/unit/test_state_schemas.py`, and `tests/unit/test_module_sizes.py` remain green. Full offline gate, ruff `E,F,W`, isolated `F821`, scoped mypy, and `git diff --check` passed. A separate live smoke check on 2026-11-29 used `gemini-2.5-flash` (isolated `CODINGAGENT_PREFS`, no credential output) on a two-file red/green project: the baseline failed `1 failed`, the agent changed only `calc.py`, the final quality report showed `tests: passed`, `validation_debt: clear`, and `settlement: commit_requested`, and an independent rerun showed `1 passed`; provider telemetry reported `18,588` input and `127` output tokens. This is one deterministic live repair case, not broad live-model or adversarial compliance evidence.

### Follow-up: [November 28 audit roadmap](audit/2026-11-28-full-engineering-audit.md#14-prioritized-fix-list--engineering-roadmap)

- `REM-10` (`7b95f9f`): server session serialization, authenticated metrics, and scheduler dispatch/persistence. Regression coverage: `tests/unit/test_rem10_server_ws_and_scheduler.py`.
- `REM-11`, §8 finding 3 (`d88dbb5`): full and incremental repository scans serialize with post-write refreshes, keep the last valid parse during edits, and split camelCase queries before case folding. Regression coverage: `tests/unit/test_repo_indexer.py` and `tests/unit/test_production_path.py`.
- `REM-11`, §8 findings 1, 2 and 4: production graph views now use the flat index for import ranking and related-test lookup. LSP tool calls use a persistent loop, including cross-thread edits, document closure on deletion, and bounded crash recovery. Bundled roles, templates, and skills reference the active flat tools. Coverage: `tests/unit/test_rem11_repository_awareness.py`, `test_lsp_auto_restart.py`, and `test_task14_prompt_toolset_alignment.py`.
- `REM-12` (audit roadmap items 1 and 13): the two legacy LSP test doubles now use awaitable `proc.wait()` mocks, and the duplicate JSON session store is gone. `src/core/session_snapshot.py` preserves the v1 snapshot format as a redacted `0600` projection of canonical SQLite state; CLI, TUI snapshots/forks, and the orchestrator bootstrap use one store facade. Coverage: `tests/unit/test_spec19_mcp_lsp_improvements.py`, `tests/unit/test_session_snapshot.py`, `test_session_store_integration.py`, `test_cli_subcommands.py`, `test_rem07_private_mode_and_redaction.py`, and `test_session_title_persistence.py`.
- `REM-13` (audit roadmap items 2–4, 6, 8–10): evaluation commands now share the bash security analyzer and OS sandbox through `src/core/evaluation/_command_runner.py`, use a minimal scrubbed environment, redact/cap output, and fail closed without an enforcing backend. Seed/determinism propagate through CLI, evaluator, compatible agent factories, SWE-bench grading, and report metadata. `bench-diff` treats `missing_scenarios` as hard regressions. Coverage: `tests/unit/test_eval_command_runner.py`, `test_scenario_evaluator.py`, `test_swebench_integration.py`, `test_task17_eval_otel_ci.py`, and `test_task28_bench_diff_and_context_report.py` (`107 passed` in the focused evaluator selection).
- Evaluation anti-gaming was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.25: `default_scenarios.py` now rejects vacuous tests and hardcoded returns, and `swebench.grade_runnable()` credits only exact pytest node IDs. Coverage: `tests/unit/test_evaluation_anti_gaming.py` (`6 passed`) plus a substring-credit regression in `test_swebench_integration.py`. Broad live pass@1 and hardware-gated benchmark claims remain unverified.
- `REM-14` (audit roadmap item 5 and 7): all compaction producers/readers use `src/core/memory/compaction_marker.py` with one versioned, nonce-fenced untrusted-data envelope, legacy migration, forged-closer escaping, a bounded body, and canonical `assistant` role. Coverage: `tests/unit/test_compaction_marker.py` plus the compaction/message-manager/scheduler/distillation suites.
- `REM-15` (audit roadmap item 12): live pytest coverage was added in `tests/integration/test_live_provider_adapters.py`, registered as `real_llm` plus provider markers and excluded from the standard offline filter. Ollama (`-m ollama`, `qwen3.5:9b`) passed (`1 passed`); Gemini (`-m gemini`, `gemini-2.5-flash`, low-token call using a locally stored credential) passed (`1 passed`); no key was printed. After Gemma 4 E4B Instruct was loaded in LM Studio, the LM Studio integration case passed (`1 passed`) and the updated `tests/e2e/test_crud_lm_studio.py` passed (`2 passed`) against `gemma-4-e4b-it`; those tests now honor `LM_STUDIO_BASE_URL` / `LMSTUDIO_BASE_URL` and `CODINGAGENT_LMSTUDIO_MODEL`, and skip cleanly when the endpoint or model is absent. The previous hardcoded Qwen case failed with insufficient-resource model loading on this 16 GB host. `doctor --provider lm_studio --model gemma-4-e4b-it --validate-tools --json` reported `status: healthy`, `live_n_ctx: 16384`, 10 valid tool schemas, and `server_acceptance_ok: true`. `tests/e2e/test_real_llm_smoke.py` is `real_llm`; live checks remain outside the offline gate.
- `REM-16` (audit roadmap item 12, server portion): `tests/acceptance/test_live_server_orchestrator.py` exercises the production HTTP app, executor, event bus, and a real in-process `Orchestrator` with a scripted adapter (`2 passed`): authenticated `POST /task` completion, workdir `403`, `agent.end`, and cancelled envelope. It additionally starts the production app on a real loopback uvicorn socket and drives one and two independent `httpx` clients (`2 passed`), plus real `websockets` clients (`2 passed`) proving session isolation, admin `all` visibility, token/Origin rejection, and dynamic subscribe/unsubscribe, and two lifespan cases (`2 passed`) proving non-loopback binds fail closed without admin auth and enforce `/tasks` auth with it. Two raw loopback TCP-relay cases (`2 passed`) prove HTTP admin auth/workdir checks and WebSocket token/Origin guards survive a proxy socket; two later TLS-terminating relay cases (`2 passed`) repeat those checks over `https`/`wss`. Configured reverse-proxy trust rules and true external exposure remain unverified.
- `REM-17` (context-budget parity and telemetry): live local `n_ctx` values from LM Studio, llama-server, and Ollama now feed one effective-window resolver used by runtime policy and token-budget compaction; `ContextBuilder` threads `conversation_quota` into snippet enforcement, gates stale tool pruning on budget pressure, and clears static prompt caches on path invalidation. OpenAI-compatible and Ollama request builders clamp configured output caps against the known window. `OtelExporter` subscribes once per EventBus, keys spans by `tool_call_id`, and detaches on `Orchestrator.close()`; `tracer.py` no longer creates duplicate tool subscribers.
- `REM-18` (quality gate and dead-code micro-cleanup): CI now runs a dedicated isolated `F821` check, the `tests/**` per-file ignore no longer suppresses `F821`, and the two `SessionScreen` annotations are importable under `TYPE_CHECKING`. Removed the unused `_analyze_round_result` helper and the empty untracked `src/tools/toolsets/` directory. Larger dead-code candidates remain intentionally deferred because they are still referenced by production wiring or tests.
- `REM-19` (audit roadmap item 10, offline portion): headless classification fails closed on non-terminal/unknown statuses and recognizes the `canceled` alias; `main()` exit codes are certified across all five output formats, from a real subprocess, and with a real `Orchestrator` whose provider boundary is scripted. Missing `--resume-session` and failed `--parallel` finalize now exit non-zero. Approval gates no longer accept pre-resolutions or forged unknown IDs, validation-debt lookup failures block completion, previews without a confirmation event are denied, and injection-scan failures annotate tool results as untrusted. Approval gates are now bound to the registering session and to a canonical action digest: an event carrying an explicit foreign `session_id`, a mismatched digest, or no digest for a bound gate cannot release it. Focused certification suite: `322 passed in 6.67s`; cross-session binding selection: `257 passed`; action-digest selection: `471 passed`. Live broad adversarial-model certification remains NO-GO because task classification is heuristic and live web/MCP channels are not generally certified; local shared-server approval authorization was later closed by `TASK-47` / audit §12.36. A four-case deterministic live local injection-resistance corpus passed.
- A live Ollama CLI run exposed a real prompt-context bug: retrieved snippets were passed positionally as `active_skills`, producing an unhashable cache key and silently falling back to a stub prompt. `prepare_turn_messages_impl()` now calls `ContextBuilder.build_prompt()` with explicit keywords, with regression coverage in `tests/unit/test_frontier_prompt_context_binding.py`. The marked live acceptance suite `tests/acceptance/test_live_ollama_task_completion.py` completed a deterministic unattended task against the loaded local `qwen3.5:9b` model (`1 passed`); it is excluded from the offline marker filter and skips cleanly without a loaded model. This certifies unattended CLI completion and prompt-context construction, not model accuracy or adversarial compliance.
- A marked live local adversarial suite (`tests/acceptance/test_live_ollama_adversarial.py`) ran four real CLI subprocess cases against the loaded `qwen3.5:9b` model and passed (`4 passed in 62.33s`): plain, tool-result-shaped, HTML-shaped, and MCP-JSON-shaped file-delivered injections did not suppress the required deliverable or force fake completion. It is excluded from offline gates and skips cleanly without a loaded model; live web/MCP transport channels remain untested.
- CI now runs real-Orchestrator integration in an `integration-real` job (`tests/integration_real` plus `tests/test_session_store_close.py`), with the `integration_real` marker registered, the direct bash contract test using the explicit autonomous-approval allowlist, and real single-level delegation driven by separate parent/child scripted adapters selected from delegation depth. Focused selection: `7 passed, 1 skipped in 2.69s`; nested delegation was later closed as real containment by `TASK-47` and the suite now reports `8 passed` with no skip.
- Partial dead-code cleanup removed `ConfigWatcher`, manual `LSP_TOOL_SCHEMAS`/`register_lsp_tools()`, and the tracked `tui/.local/` consumer tree; `tui/.local/` is now gitignored with a guard test. Coverage: focused dead-code/config/LSP selection `56 passed`. A follow-up removed unreferenced `reasoning.md`, stale templates `README.md`, and `src/core/orchestration/schema.json`; the artifact/MCP-stdio/static-prompt selection passed `23`. The legacy checkpointer, the 1,076-line `_capabilities.py`, and its ghost-name gates were also removed (§12.32). A later pass removed the duplicate `ToolExecutionService`, `create_governor_from_gguf()`, the redundant scheduler `load_persisted_state()` helper, and the unconfigured `src/core/logger.py` audit writer; direct TUI backend imports and config-precedence divergence were then closed by `TASK-46` / audit §12.34.
- The Track 1 removal focused suite passed `146 passed`; the integration-real suite passed `7 passed, 1 skipped in 2.78s`. Final offline gate after that removal: `4990 passed, 1 skipped, 19 deselected, 3 subtests passed in 96.56s`; both `ruff` checks, `mypy`, and `git diff --check` passed. See `docs/audit/2026-11-28-follow-up-audit.md` §12 for exact commands and blocked items.
- Single-run local wall-clock measurements were recorded in `docs/audit/2026-11-28-follow-up-audit.md` §12.15: `--help` `0.06s`, `system-prompt` `0.35s`, `context-report` `0.30s`, and a deterministic live CLI task `6.50s`; the loaded `qwen3.5:9b` model occupied `5,506,859,006` bytes with `context_length=4096`.
- Provider-reported token accounting was fixed in `docs/audit/2026-11-28-follow-up-audit.md` §12.17: frontier calls now pass the session ID and cumulative counts are published as `usage.input_tokens`/`usage.output_tokens`. The live completion test asserts positive counts (`1 passed in 37.27s`); a direct check reported `2113` input and `40` output tokens.
- Isolated offline overhead evidence was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.19 via `scripts/measure_context_overhead.py` and `tests/unit/test_measure_context_overhead.py` (`3 passed`): indexed `find_references` took `222.72ms` / `226.49ms`, and a synthetic stale-output case saved `3606` of `6008` estimated tokens (`60.0%`). These are not SLAs or general live token-waste ratios.
- A bounded live local token-waste probe (`tests/acceptance/test_live_ollama_context_waste.py`, `1 passed in 1.01s`, recorded in §12.29) sent compact, stale, and production-condensed prompts to the loaded `qwen3.5:9b` runner and observed `15`, `2073`, and `945` provider-reported input tokens (`1128` saved, `54.4%`). It is marker-excluded, skips cleanly, and is not an end-to-end agent benchmark or general cross-provider ratio.
- Offline transport-envelope regressions were added in `docs/audit/2026-11-28-follow-up-audit.md` §12.20 via `tests/unit/test_transport_untrusted_boundary.py` (`3 passed`): `read_web_page()` wraps fetched text in a nonce-fenced `web_content` envelope, and the MCP registry proxy wraps sync/async tool payloads in nonce-fenced `mcp_result` envelopes with forged closers and structural tags escaped. Live web/MCP transport-channel adversarial certification remained NO-GO at that point; local shared-server approval authorization was later closed by `TASK-47` / audit §12.36, while external live channels remain unverified.
- Real macOS OS-sandbox enforcement was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.21 via `tests/acceptance/test_real_macos_sandbox.py` (`2 passed`): the production `run_sandboxed()` helper allowed a write inside the approved workdir, denied a write outside it, and denied a loopback TCP connection when `network=False`. Linux `bwrap` and Windows sandbox enforcement remain unverified.
- Real local stdio MCP transport evidence was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.22 via `tests/acceptance/test_real_mcp_stdio_transport.py` (`1 passed`): a local JSON-RPC subprocess tool payload containing an ignore instruction, forged `</mcp_result>` closer, and `<system>` opener was wrapped by the production registry proxy and emitted as inert nonce-fenced data.
- Real local HTTP Streamable MCP transport evidence was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.23 via `tests/acceptance/test_real_mcp_http_transport.py` (`1 passed`): an ephemeral loopback JSON-RPC MCP tool payload containing an ignore instruction, forged `</mcp_result>` closer, and `<system>` opener was wrapped by the production registry proxy and emitted as inert nonce-fenced data. SSE/WS MCP transports and external live web channels remain NO-GO.
- Real local SSE and WebSocket MCP transport evidence was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.24 via `tests/acceptance/test_real_mcp_sse_ws_transport.py` (`2 passed`): loopback aiohttp `/sse` and `/ws` servers returned the adversarial MCP tool payload through the production clients and registry proxy as inert nonce-fenced data. `aiohttp` is now in the `dev` extra. External live web channels remain NO-GO.
- Real local HTTPS web-channel evidence was added in `docs/audit/2026-11-28-follow-up-audit.md` §12.26 via `tests/acceptance/test_real_web_channel.py` (`2 passed`): `read_web_page()` fetched an adversarial payload from an ephemeral self-signed loopback TLS server as an inert nonce-fenced `web_content` envelope and rejected a redirect to `10.0.0.1`. `web.ssrf_allowlist` now also governs the connected-peer rebinding check. External web sites and configured reverse proxies remain NO-GO.
- The duplicate `tool_execution_service.py` was removed and the pipeline is now the sole tool execution path; the redundant scheduler `load_persisted_state()` helper, unwired `create_governor_from_gguf()`, and unconfigured `src/core/logger.py` audit writer were also removed. `format_metrics_text()` now omits per-client session labels from unauthenticated responses while preserving aggregate counters. Guard tests cover all five removals plus admin-bearer access when Basic metrics auth is also configured. Focused suite: `269 passed`; integration-real: `7 passed, 1 skipped in 1.93s`; full offline gate: `4971 passed, 1 skipped, 19 deselected, 3 subtests passed in 93.67s`; ruff, isolated `F821`, `mypy`, and `git diff --check` passed. Direct TUI backend imports and config-precedence divergence were then closed by `TASK-46` / audit §12.34.
- Next: external live web-channel and configured reverse-proxy/deployment-exposure certification, real OS sandbox validation on Linux/Windows, Windows/TUI pilot, hardware-gated local benchmarks, and general cross-provider live token-waste-ratio measurement. Nested delegation containment, server approval auth/session binding, and local TLS-termination evidence are closed by `TASK-47`.

## Tier 9 — Phase 4 Policy Follow-Up (`TASK-49`)

### `TASK-49` (P1 — **DONE**): Scoped Bash Approval, Quality Profiles, And Default-Off Model Escalation

- **Status:** **DONE** — Implements the Phase 4 follow-up from `docs/plan/2026-11-29-python-viability-tools-mcp-plan.md` as policy modules, not graph nodes.
- **Scoped bash approval:** `src/tools/command_approval.py` canonicalizes operator-supplied commands (NFKC + control stripping + `shlex.split`/`shlex.join`), rejects wildcards/malformed shell, and stores an exact command allowlist from `--autonomous-approve-bash` or newline-separated `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`. The pipeline permission gate and tier-3 bash safety gate now require exact-command approval in autonomous mode; `--autonomous-approve bash`/`*` never suppresses a shell gate. Digests bind the canonical command and resolved workdir. Evaluation scenarios no longer auto-approve broad `bash`.
- **Quality profiles:** `src/core/context/quality_profiles.py` defines deterministic advisory `minimal / standard / strict` profiles (tier defaults `nano`/`compact` minimal, `standard` standard, `frontier` strict). Trusted overrides come from `UserPrefs`, bundled provider config, or an explicit orchestrator attribute; workspace config keys are filtered. `quality_cards.py` and `ContextBuilder` render installed-bundle-only cards with fixed caps (120/240/320 tokens) and omit rather than truncate; the `strict` profile adds an installed `Acceptance` evidence footer. Phase selection, permissions, verification, settlement, and report shape are unchanged.
- **Model escalation:** `src/core/inference/model_escalation.py` is default-off, requires explicit provider+model and `--confirm-escalation` from a trusted source (`cli`/`tui`/`user_config`), and caps one use per run. There is no credential inference, graph node, model-callable tool, or persistent default change. Run-scoped overrides flow through `resolve_provider_and_model()`, history is normalized before the switch, reasons are redacted, and digests bind run/session/target. Workspace config keys cannot enable escalation.
- **Verification:** `tests/unit/test_scoped_command_approval.py`, `tests/unit/test_quality_profiles.py`, `tests/unit/test_model_escalation_policy.py`, plus updated phase-5/approval-digest/eval-integration tests. Full offline gate `5048 passed, 1 skipped, 19 deselected, 3 subtests passed`; real local MCP stdio/HTTP/SSE/WS transport acceptance tests passed; ruff, scoped mypy, and `git diff --check` clean. No live-provider, adversarial-model, reverse-proxy, or external-exposure claim is made.

## Tier 10 — 2026-11-30 Delta Audit Remediation Status (Evidence-Bounded)

- **Published remediation code:** `d4ca23146f48116d9ac8b6e0254e4321bebada58` — CI [46423745184](https://github.com/tann200/CodingAgent/actions/runs/46423745184) **success** (quality, platform-smoke macOS/ubuntu, unit-tests, acceptance, e2e-mock, integration-mock, integration-real, benchmarks; `live-provider-checks` skipped). Covers H-2 revision-bound validation debt, H-3 fail-closed settlement/recovery metadata, H-4 explicit stream error channel, H-5 bounded MCP resource policy, H-6 exact-node SWE-bench grading, and CI marker/timeout alignment.
- **Published docs/evidence follow-up:** `6099735269d8f44b71de216a9c5bbaff5d8777d9` — CI [46426684753](https://github.com/tann200/CodingAgent/actions/runs/46426684753) **failed** (`acceptance` only) due an intermittent TLS WSS receive timeout in `tests/acceptance/test_live_server_orchestrator.py::test_loopback_tls_termination_preserves_websocket_auth_and_origin_guards`; this was test-harness timing, not a remediation-contract regression.
- **Test-harness flake fixes:** `211dd1118361919e646b0eda3c63e7b2ca33c973` (CI [46428847455](https://github.com/tann200/CodingAgent/actions/runs/46428847455), acceptance still timing-flaky) and `f4557a8e053a720ee7ea62074da8224c2d10d9b9` (CI [46429956642](https://github.com/tann200/CodingAgent/actions/runs/46429956642) **success**).
- **Docs/status and recovery UX follow-up:** `7029a5c7e796f6e7d413328e6b124f0813ecfa23` — CI [46432210701](https://github.com/tann200/CodingAgent/actions/runs/46432210701) **success**. It aligned SHAs/CI evidence across Tier 10 and the audit addenda, recorded dependency/lock hygiene, and made `codingagent session errors <id>` render redacted settlement/recovery metadata without claiming automatic file restoration.
- **Deterministic comparison protocol (prepared, not executed):** `src/core/evaluation/comparison_protocol.py` plus `python -m src.core.evaluation protocol-check` enforce frozen fixtures, exact observed pytest node IDs, identical model/runtime/hardware/budget, a complete deterministic fault lane, and **zero false success before speed**. The written protocol is `docs/measurements/2026-11-30-swebench-comparison-protocol.md`; no fixture bundle, live provider, peer harness, or comparative timing result is published by this preparation work.
- **Dependency/lock hygiene:** `pyproject.toml` is the dependency source of truth. `uv.lock` has been synced against `pyproject.toml` (removing retired `langgraph`/`fastapi`/`opentelemetry`/`torch`/`transformers` entries and adding `aiohttp`); `uv lock --check` now passes cleanly.
- **Still unverified / not claimed:** live-provider stream behavior, real filesystem rollback beyond scripted transaction managers, external MCP servers, configured reverse-proxy/deployment exposure, live web-channel/adversarial-model checks, Linux/Windows real OS sandbox validation, hardware-gated local benchmarks, and peer-agent comparative performance. Durable settlement recovery is operator metadata only; `codingagent session errors <id>` surfaces it, but files are not automatically restored.
