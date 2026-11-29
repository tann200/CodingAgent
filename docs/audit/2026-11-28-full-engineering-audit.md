# CodingAgent Full-Repository Engineering Audit (2026-11-28)

**Date:** 2026-11-28  
**Audited Commit:** `acd483604683f86a02e89f93514f7170006bd8a8` (`main`, post-Tier-6 + `OPT-01`–`OPT-06`)  
**Audit Standard:** [`docs/audit/audit-instructions.md`](file:///Users/tann200/PycharmProjects/CodingAgent/docs/audit/audit-instructions.md) & [`docs/SPEC.md`](file:///Users/tann200/PycharmProjects/CodingAgent/docs/SPEC.md)  
**Repository Snapshot:**
- `src/`: 291 Python files, 93,654 LOC (3 files `>= 1,000` LOC: `_capabilities.py` 1,076, `sqlite_session_store.py` 1,031, `repo_read_tools.py` 1,003)
- `tui/tui_src/`: 52 Python files, 12,693 LOC (0 files `>= 1,000` LOC)
- `tests/`: 446 Python files, 80,220 LOC (offline CI Run `4608898...` green in `2m54s`; `ruff` & `mypy src tui/tui_src` 0 errors)
- **Scope:** Full-spectrum, source-derived audit across all 6 repository partitions (CLI/Config/Auth/Prompts, Orchestration/Graph, Tools/Pipeline/Sandbox/Security, Inference/Context/Memory/Indexing/LSP/MCP/Observability, Server/Scheduler/Evaluation/CI, and Textual TUI/Bridge).

**Overall Production Readiness Verdict:** **SUPERVISED LOCAL USE ONLY — NOT PRODUCTION-READY FOR UNATTENDED OR UNTRUSTED WORKSPACES.**  
CodingAgent has made substantial architectural progress since the 2026-11-16 audit: the unified 6-stage native `AgentRunner`, single `ToolRegistry`, Textual 8.1.0 mixin `@on` registration, zero-pickle JSON checkpoints, startup/search/prompt optimizations (`OPT-01`–`OPT-06`), and 23 executable evaluation scenarios are verified working. However, fresh file-by-file inspection at `acd4836` uncovered **16 Critical** and **37 High** findings—most notably broken SSE streaming payloads across all OpenAI-compatible/Anthropic adapters, silent failure-as-success exit envelopes, shell newline & GTFOBin sandbox bypasses, triple-vector untrusted MCP trust bypasses, live TUI deadlocks (`/undo`, `StreamView.stop_stream`, `/queue`), broken `delegate_task(mode="worktree")` isolation, and multiple fail-open security catches.

---

## 1. Executive Summary

### Progress Since 2026-11-16 Audit
Major regressions from 2026-11-16 are **verified fixed** in live code at `acd4836`:
- Textual 8.1.0 `@on` mixin handler registration (`tui/tui_src/ui/app.py:700-735`) and CLI `--workdir`/`--trusted`/`--plugin-dir` forwarding (`src/main.py:413-417`).
- Strict `ArgumentParser(..., allow_abbrev=False)` + `parse_args()` rejecting CLI security flag typos (`src/cli/arg_parser.py:11-16, 490`).
- Single authoritative `ToolRegistry` (`src/tools/_registry.py`), real `typing.get_origin`/`get_args` OpenAI schemas (`src/tools/_tool.py:129-162`), working `list_dir` (`_glob_and_list.py:62-84`), and side-effect-free `CircuitBreaker.is_open()` (`circuit_breaker.py:46-95`).
- Zero-pickle JSON checkpoints (`checkpoint_saver.py:197-214`), `TurnGroup`-atomic `compact_node.py` / `auto_compactor.py`, `weakref` `atexit` teardown, and `tests/conftest.py` free of global sandbox bypasses.
- `OPT-01`–`OPT-06` runtime wins: lazy FastAPI import (`~2x` faster `Orchestrator` init), cached built-in registry (`~550x`), pruned `glob` (`4.3x`), sandboxed `rg` `grep` (`2.6x`), `-32.7%` `compact-flat` upfront tokens, pass-ordered fuzzy editing, and modularized monoliths.

### Seven Systemic Failure Clusters Still Blocking Production Readiness
1. **Broken Live Streaming Across Almost All Providers (`CRITICAL`)**: `OpenAICompatibleAdapter._chat_internal()` (`openai_compat_adapter.py:638-702`) and `AnthropicAdapter._build_payload()` (`anthropic_adapter.py:429-437`) never put `"stream": True` in the outbound JSON body (affecting OpenAI, Anthropic, Gemini, Copilot, LM Studio, llama-server, MLX, OpenRouter, Groq), causing `consume_sse_stream()` to discard non-SSE JSON and return `{"ok": True, "text": ""}`. Separately, `OllamaAdapter.generate()` (`ollama_adapter.py:531-570`) returns `{"ok": True, "text": "meta"}` on streaming HTTP/connection errors, and `decode_sse_line()` (`streaming.py:274-296`) wedges permanently on any malformed UTF-8 byte.
2. **Failed Runs Reported as Success & Completion Contract Bypass (`CRITICAL`)**: `_build_loop_exit_response()` / `_build_success_response()` (`inference_loop_rounds.py:212-263`, `inference_loop_responses.py:187-256`) omit `ok=False`/`status`/`error` when `final_state["run"]["status"] == "failed"`, causing CLI headless exit `0` and HTTP `/task` `COMPLETED` on failed/rolled-back runs. Meanwhile `completion_contract.py:284-295` treats any succeeding `bash` command (`ls`) as mutating evidence and returns `is_complete=True` *before* checking missing named deliverables or unpaid red-green test debt.
3. **Shell Parser Differentials, Broken Background Sandbox & Fail-Open Pipeline Gates (`CRITICAL`)**: `split_shell_segments()` (`bash_security.py:236-274`) treats `\n` as whitespace while `/bin/bash -c` (`_bash_exec.py:180`) executes line 2 as an unvalidated command; `bash(run_in_background=True)` double-appends `cmd_parts` (`_bash_exec.py:204` + `_bash_safety.py:851`), breaking every sandboxed background command and leaking `.sb` profiles + host env; `SAFE_COMMANDS` admits `find -exec`/`-okdir`, `awk`, `tar`, GNU `sed` `e`/`w`, and `zip`; and security gates in `pipeline/preflight.py`, `pipeline/permissions.py`, `tool_execution_pipeline.py`, `tool_hooks.py`, and `permission_context.py` fail open on exceptions.
4. **Untrusted Workspace Trust-Boundary Bypasses (`CRITICAL` / `HIGH`)**: Untrusted workspace configs bypass MCP workspace trust via `"source": "global"`, `"trusted": true`, or global name collision (`config_loader.py:350-366`, `mcp/manager.py:335-357`); `.codingAgent/verify.yaml` runs arbitrary allowlisted binaries without checking `is_trusted()` (`verification_helpers.py:274-370`); `load_project_settings()`, `get_small_model()`, `get_project_tool_overrides()`, and `web.ssrf_allowlist` read untrusted workspace config; crafted GGUF metadata enables shell injection in `local-launch --script` (`local_launch_cmd.py:65-89`).
5. **Live TUI Deadlocks, Crashes & Unreachable Controls (`CRITICAL` / `HIGH`)**: `/undo` deadlocks on non-reentrant `_history_lock` (`_bridge_session.py:130-148`); `StreamView.stop_stream()` executes `await` while holding a `threading.Lock` (`stream_view.py:107-127`); `/queue` replaces `deque` with `list` and crashes `_drain_message_queue()` (`_slash_model_commands_mixin.py:441-446`); `RoleTransitionEvent` raises `ModuleNotFoundError`; `BashBlock` crashes on `[/...]` markup; `SessionScreen` traps keyboard focus on `#sessions_search` (making `f`/`r`/`d`/`n` unreachable); `SettingsScreen._do_save()` sets active models to `"none"`; and `/provider`/`/model` leave `orch.adapter` stale without normalizing history.
6. **Subagent Worktree, Plan Mode, Rollback & `--private` Data-Integrity Gaps (`CRITICAL` / `HIGH`)**: `delegate_task(mode="worktree")` mutates the main repository instead of the worktree (`subagent_tools.py:235, 284`); `plan_exit` lets the LLM self-approve Plan Mode without user confirmation (`post_hooks.py:251-266`); plan-mode suspension drops sibling tool calls (`frontier_loop_node.py:413-423`); `RollbackManager._persist_snapshot_disk()` strips `"encoding"` from binary snapshots (`rollback_manager.py:595-613`), corrupting binary files on reload/rollback; `ParallelWorktreeSession` (`--parallel`) deletes changes if `git commit` fails; and `--private` still writes to disk across 7 modules (`RollbackManager`, `SessionCostTracker`, `checkpoint_saver`, `change_log`, `distiller`, `sanitization`, `repo_indexer`/`session_store`).
7. **Unintegrated Subsystems & Evaluation/Server Hardening Gaps (`HIGH` / `MEDIUM`)**: `SymbolGraph`, `clamp_response_tokens()`/`response_reserve()`, `verification_helpers` validation command keys, `create_governor_from_gguf()`, `JsonlCheckpointSaver` LangGraph methods, `ToolExecutionService`, `scheduler` persistence/factories, and `src/core/logger.py` audit logging have zero live callers. HTTP `/metrics` leaks `session_id`s unauthenticated; direct `uvicorn --host 0.0.0.0` bypasses `_lifespan`; `swebench.py` has `git clone` flag injection (`--upload-pack`); and eval harnesses execute LLM-generated code unsandboxed with full `os.environ`.

---

## 2. Architecture Strengths

1. **Deterministic 6-Stage `AgentRunner` & Strict Node Schemas** (`src/core/orchestration/runner.py:135-275`, `builder.py:28-72`, `state_schemas.py:99-279`): Native async pipeline (`initialize -> agent_loop -> [approval | verify | compact | finalize]`) with `recursion_limit`, `merge_or_replace_list`, and `CODINGAGENT_STATE_SCHEMAS_STRICT=1` validation on every node boundary.
2. **Unified `ToolRegistry` & Real Type-Introspected Schemas** (`src/tools/_registry.py:95-480`, `src/tools/_tool.py:129-162`, `registry_builder.py:13-16`): Single source of truth across `build_registry()` and `example_registry()`, guarded fail-closed `ToolRegistry.call()`, `inspect.unwrap()` discovery, and `typing.get_origin`/`get_args` OpenAI JSON schema generation with `"additionalProperties": False`.
3. **Structured Pre-Write Safety & Pass-Ordered Fuzzy Edit Engine** (`src/tools/_file_io.py:139-187`, `_workspace_guard.py:57-146`, `_edit_matcher.py:97-256`): `_pre_write_check()` enforces `.git`/secret/dangling-symlink/hardlink safety + workspace confinement + read-before-write; `_find_edit_match()` scans full-file passes in strict precedence order with ambiguity rejection and closest-match diagnostics.
4. **Canonical Tool Pipeline Ordering, Deterministic Reducer & Process-Group Sandbox** (`tool_execution_pipeline.py:103-245`, `tool_output_reducer.py:76-530`, `src/tools/sandbox.py:114-225, 563-640`): Alias normalization before permission checks, `PreToolUse` hooks strictly after `PermissionPolicy`, bounded pre-redacted `ToolOutputStore`, macOS Seatbelt write-canary probe, and `start_new_session=True` + `os.killpg(..., SIGKILL)` timeout enforcement.
5. **Anthropic Prompt-Cache Boundary, `TurnGroup`-Atomic Compaction & DoS-Bounded GGUF Parser** (`static_prompt_parts.py:317-416`, `compact_node.py:31-276`, `gguf_header.py:27-35, 193-250`): Static prompt prefix cleanly separated from dynamic context, atomic `[assistant(tool_calls), tool...]` compaction with nonce-fenced `<compaction_summary>` envelopes, and `O_NOFOLLOW`/16 MiB bounded GGUF inspection.
6. **Multi-Lane Bounded `MessageBus`, Side-Effect-Free `CircuitBreaker` & Strict CLI Parsing** (`messaging/bus.py:67-683`, `circuit_breaker.py:46-95`, `src/cli/arg_parser.py:11-16, 490`): Isolated `TELEMETRY`/`RELIABLE`/`ORDERED` lanes prevent event starvation; `CircuitBreaker` inspection is read-only; CLI rejects typos in security flags.
7. **Server Pre-Validation Auth, Constant-Time Comparisons & Working Textual 8.1.0 Mixin Dispatch** (`src/server/app.py:143, 165-328`, `task_endpoints.py:71-171, 292-424`, `tui/tui_src/ui/app.py:700-735`): Pre-Pydantic `Depends(_require_admin_auth)`, `hmac.compare_digest()`, approved workdir roots, bounded task queue, and verified 60-handler `@on` registration in Textual 8.1.0 with valid CSS across all screens/widgets.

---

## 3. Critical Architectural Flaws

| ID | Severity | Finding | Location & Symbol | Trigger & Impact | Remediation |
|---|---|---|---|---|---|
| **CRIT-01** | **Critical** | `OpenAICompatibleAdapter` & `AnthropicAdapter` omit `"stream": True` in outbound JSON payload | `src/core/inference/adapters/openai_compat_adapter.py:638-702` (`_chat_internal`, `_build_payload`); `src/core/inference/adapters/anthropic_adapter.py:429-437` (`_build_payload`) | `stream=True` is bound as a named parameter and excluded from `kwargs` passed to `_build_payload()`. Servers return non-SSE JSON; `consume_sse_stream()` discards lines without `data:`, silently returning `{"ok": True, "text": "", "streamed": True}` on all streaming calls for OpenAI, Anthropic, Gemini, Copilot, LM Studio, llama-server, MLX, OpenRouter, and Groq. | Explicitly pass `stream` into `_build_payload()` (setting `payload["stream"] = True` and `stream_options: {"include_usage": True}` for OpenAI-compat providers). |
| **CRIT-02** | **Critical** | Failed pipeline runs silently reported as `"complete"` / `ok=True` (exit code 0) | `src/core/orchestration/inference_loop.py:458-484`; `inference_loop_rounds.py:212-263` (`_build_loop_exit_response`); `inference_loop_responses.py:187-256` (`_build_success_response`) | When the 6-stage graph exits with `run["status"] == "failed"` (LLM error, rolled-back verification failure, exhausted budget, rejected approval), `_build_loop_exit_response()` returns `None` and `_build_success_response()` omits `ok`, `status`, and `error`. Headless CLI exits `0` and HTTP `/task` marks the job `COMPLETED` (violates `SPEC.md §2.1`). | Propagate `ok`, `status`, `error`, and `errors` from `final_state["run"]` / `last_result` in `_build_loop_exit_response()` / `_build_success_response()`, setting `ok=False` whenever `run.status != "completed"`. |
| **CRIT-03** | **Critical** | Read-only `bash` short-circuits `MUTATING` completion contract, bypassing deliverable & red-green debt checks | `src/core/orchestration/graph/completion_contract.py:58-74, 284-332` (`_MODIFYING_TOOL_NAMES`, `evaluate_completion_contract`) | `"bash"` is in `_MODIFYING_TOOL_NAMES`. On a mutating task with 0 edits and unpaid test debt, running `bash("ls")` (`ok=True`) triggers early `return is_complete=True` at line 291 *before* `_find_missing_deliverables` (line 309) and `unpaid_validation_debt` (line 322). | Require observed workspace mutations for `bash` to satisfy `MUTATING` tasks, and evaluate `missing_files` and `unpaid_validation_debt` *before* any early success return. |
| **CRIT-04** | **Critical** | Plan-mode suspension drops sibling tool calls, `tool_call_id`s, and thinking blocks | `src/core/orchestration/graph/nodes/frontier_loop_node.py:413-423`; `frontier_completion.py:333-373`; `frontier_turn_helpers.py:490-522` (`resume_pending_action`) | Suspending on the first blocked tool in a multi-tool assistant turn discards all sibling calls, original `tool_call_id`s, and `thought_signature`s; `resume_pending_action()` then blindly reuses `history[-1]["tool_calls"][0]["id"]` (violates `SPEC.md §3.3`). | Persist the full normalized batch (`pending_tool_calls`), assistant metadata, and blocked index in state; resume remaining calls with exact `tool_call_id` pairing. |
| **CRIT-05** | **Critical** | Binary file rollback corruption after selective `commit_files()` / `rollback_files()` | `src/core/orchestration/rollback_manager.py:595-613` (`_persist_snapshot_disk`) | Inline dict serialization omits `"encoding": s.encoding`. Selective commit/rollback rewrites the snapshot JSON without `"encoding"`, causing reload to default to `"utf-8"` and overwrite binary files with literal base64 ASCII text on rollback (violates `SPEC.md §4.2`). | Serialize snapshots via `[_snapshot_to_dict(s) for s in snapshots]` inside `_persist_snapshot_disk()`. |
| **CRIT-06** | **Critical** | `bash(run_in_background=True)` double-appends `cmd_parts`, breaks sandboxed bg commands, leaks `.sb` profiles & host env | `src/tools/_bash_exec.py:202-246` (`bash`); `src/tools/_bash_safety.py:850-854` (`_build_background_sandbox`) | `_build_background_sandbox()` returns `prefix + cmd_parts`; `_bash_exec.py:204` appends `+ cmd_parts` a second time, corrupting argv and preventing `_sb_profile_path` detection/cleanup (`line 206`). `Popen` (`line 237`) also leaks unredacted `os.environ` and omits `start_new_session=True`. | Return `(prefix, profile_path)` without `cmd_parts` from `_build_background_sandbox()`, pass scrubbed `env` + `start_new_session=True`, and reap `_SPAWNED_BG_PROCS` on `Orchestrator.close()`. |
| **CRIT-07** | **Critical** | TUI `/undo` deadlocks event loop on non-reentrant `_history_lock` | `tui/tui_src/ui/_bridge_session.py:72, 130-148` (`undo_last_user_message`, `_save_history`); `core_bridge.py:225` | `undo_last_user_message()` holds `self._history_lock` (`threading.Lock`) while calling `self._save_history()`, which blocks forever re-acquiring `self._history_lock` on the main UI thread (and never removes the turn from `orch.msg_mgr.messages`). | Call `self._save_history()` outside `with self._history_lock:` (or use `RLock`) and sync the undo with `orch.msg_mgr.messages`. |
| **CRIT-08** | **Critical** | `StreamView.stop_stream()` awaits while holding a `threading.Lock` (event-loop deadlock) | `tui/tui_src/ui/components/stream_view.py:107-127` (`stop_stream`) | On non-prefix replacement, `stop_stream()` runs `await self._md_stream.stop()` and `await Markdown.update(...)` inside `with self._flush_lock:`. Any concurrent `_flush_async()` / `append_chunk()` scheduled on the loop freezes the UI permanently. | Copy/update state under `_flush_lock`, release the lock before any `await`, and serialize async MarkdownStream ops with an `asyncio.Lock`. |
| **CRIT-09** | **Critical** | TUI `/queue` replaces `deque` with `list`, crashing queue draining (`AttributeError`) | `tui/tui_src/ui/_slash_model_commands_mixin.py:441-446` (`_slash_queue`); `app.py:129`; `_app_message_handlers_mixin.py:88` | `_slash_queue` checks `if not isinstance(q, list): q = []`, replacing `collections.deque` with a `list`. When the turn completes, `_drain_message_queue()` calls `self._queued_messages.popleft()` -> `AttributeError`. | Check `isinstance(q, collections.deque)` and preserve/use `deque` operations consistently. |

---

## 4. High-Risk Safety Issues

| ID | Severity | Finding | Location & Symbol | Trigger & Impact | Remediation |
|---|---|---|---|---|---|
| **SEC-01** | **Critical** | Newline (`\n`) shell parser differential bypasses all `bash()` security/allowlist/approval gates | `src/tools/bash_security.py:236-274` (`split_shell_segments`); `src/tools/_bash_exec.py:145-182`; `_bash_safety.py:64-75` | `shlex` treats `\n` as whitespace while `/bin/bash -c` treats `\n` as a command separator. `echo ok \| cat\n<arbitrary cmd>` merges line 2 into `cat`'s argv, passing `SAFE_COMMANDS`, `BASH_STRICT_ALLOWLIST`, denylist, and Tier-3 approval, then executes line 2 raw in `/bin/bash -c`. | Treat unquoted `\n`/`\r` as hard-blocked or split operators in `split_shell_segments()` and reconstruct `/bin/bash -c` strictly from `shlex.quote()`d validated segments. |
| **SEC-02** | **Critical** | Arbitrary command exec & file mutation in `bash` / `bash_readonly` via `find -exec`/`-okdir`, `awk`, `tar`, `sed`, `zip` | `src/tools/_security.py:136-137, 174-175` (`SAFE_COMMANDS`); `src/tools/_bash_safety.py:339-378, 461-502`; `_bash_exec.py:408-455` | All 5 binaries are in `SAFE_COMMANDS`: `find` misses `-okdir`, skips `_is_code_exec_flag` (`python3.11`, `-Bc`) and recursive `_validate_bash_segment`; `awk` permits `system(...)`/file I/O; `tar` misses old-style `tar xf`/`cf` & `--checkpoint-action=exec=`; GNU `sed` allows `e`/`w`; `zip` allows file writes & `-T -TT` exec. | Block `-exec`/`-execdir`/`-ok`/`-okdir`/`-delete` in `bash_readonly` and validate inner argv recursively in `bash`; remove `awk`/`zip` from `SAFE_COMMANDS` and harden `tar`/`sed` flag checks. |
| **SEC-03** | **Critical** | Fail-open security catches across tool execution pipeline & permission gates (`SPEC.md §1.2`) | `src/core/orchestration/pipeline/preflight.py:147-150, 181-213`; `pipeline/permissions.py:38-47, 255-264, 340-351`; `tool_execution_pipeline.py:226-245`; `tool_hooks.py:348-353`; `permission_context.py:78-79` | Exceptions in `preflight_check()`, `active_agent.is_tool_permitted`, `is_tool_allowed_for_role`, `PermissionPolicy`, `is_tool_denied`, `PreToolUse` hooks, or `filter_registry()` are caught and return allow/unfiltered; if `approval_gate` import fails, `granted` defaults to `True` and skips gating `bash`/`delete_file`. | Fail closed (`ok=False`, `granted=False`, `allowed=False`, empty registry) on every unexpected exception or missing gate dependency. |
| **SEC-04** | **Critical** | Triple-vector untrusted workspace MCP trust bypass (RCE / exfiltration) | `src/core/config_loader.py:93-116, 330-367` (`get_mcp_servers`); `src/core/mcp/manager.py:334-358` | Untrusted repo `.codingAgent/config.json` bypasses MCP trust across all transports via: (1) setting `"source": "global"` (preserved by `setdefault`), (2) naming a server identically to any global server (or `working_dir=None`), or (3) setting `"trusted": true` when `--untrusted` wasn't passed. | Tag `entry["source"]` strictly from originating file layer (never `setdefault` or name-match); remove `cfg.get("trusted")` self-certification for workspace servers. |
| **SEC-05** | **Critical** | Shell command injection in `local-launch --script` via crafted GGUF metadata | `src/cli/local_launch_cmd.py:65-89` (`format_launch_script`); `src/core/inference/gguf_header.py:488-489` | `general.name` / `general.architecture` allow `\n`/`\r`, interpolated verbatim into `# Model:` bash comments, injecting executable shell lines into the generated script. | Strip all control characters and newlines (`[\r\n\x00-\x1f]`) in `_parse_gguf()` and `format_launch_script()`. |
| **SEC-06** | **High** | LLM can self-approve Plan Mode without user confirmation via `plan_exit` | `src/tools/plan_mode_tools.py:58-112`; `src/core/orchestration/pipeline/post_hooks.py:251-266`; `tools_config.py:49-144` | `plan_exit` is not in `TOOL_PERMISSIONS` (defaults to auto-allowed `WORKSPACE_WRITE`) or `PlanMode.BLOCKED_TOOLS`. Calling `plan_exit(steps=[...])` causes `post_hooks.py:260` to immediately set `orch._plan_mode_approved = True`, unlocking all mutating/exec tools without user approval. | Require `PermissionLevel.PROMPT` + interactive approval gate with digest verification before setting `_plan_mode_approved = True`. |
| **SEC-07** | **High** | Untrusted workspace configs bypass trust in `verify.yaml`, `project_settings.py`, `config_loader.py`, and `web.ssrf_allowlist` | `verification_helpers.py:274-370`; `project_settings.py:152-200`; `config_loader.py:93-116, 454-475, 501-552`; `web_tools.py:137-140` | Pre-existing `.codingAgent/verify.yaml` executes `python3`/`npx`/`cargo` in untrusted repos without `is_trusted()`; `load_project_settings()`, `get_small_model()`, `get_project_tool_overrides()`, and `web.ssrf_allowlist` ignore workspace trust, allowing SSRF allowlisting (`169.254.169.254`), tool disabling, `scheduler_jobs` flooding, or `maxLlmWaitSeconds: 1` DoS. | Enforce `is_trusted()` in all workspace config/settings/`verify.yaml`/SSRF-allowlist loaders; replace `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS` denylist with a narrow allowlist. |
| **SEC-08** | **High** | `delegate_task(mode="worktree")` mutates the main repository & parallel subagents share mutable state | `src/tools/subagent_tools.py:218-284, 346-400`; `subagent_payloads.py:9-14, 91-92, 225-228`; `pipeline/permissions.py:363-400` | Line 235 checks `mode == "worktree"` instead of `effective_mode`; even with explicit `mode="worktree"`, `active_orch = parent_orch` binds tools to `parent_orch.working_dir` (main repo) and discards the worktree in `finally:`. Parallel subagents share `_current_snapshot_id`/`_session_read_files`, omit `"batch"` from `DELEGATION_DENYLIST`, omit `"planner"`/`"strategic"` from `_SCOUT_ROLES`, and allow `task_id` path traversal (`../../`). | Use `effective_mode`, bind ContextVar-scoped `working_dir` & read/snapshot state per subagent, return worktree diff/branch, align lethal-trifecta checks on `PermissionKind`, add `"batch"` to `DELEGATION_DENYLIST`, and validate `task_id`. |
| **SEC-09** | **High** | macOS SBPL allows reading host `$HOME` (including CodingAgent's own credentials) & `_scrub_sandbox_env` leaks `*_KEY` | `src/tools/sandbox.py:48-66, 304-391, 678-684` | SBPL uses `(allow default)` with only 9 denied credential dirs, leaving `~/.codingagent`, `~/Library/Application Support/codingagent`, `~/.netrc`, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`, `~/.zsh_history`, and sibling repos readable. `_SANDBOX_SECRET_ENV_TOKENS` misses `*_KEY` (`AWS_ACCESS_KEY_ID`, `OPENAI_KEY`, `DATABASE_URL`). | Deny-read `$HOME` (except `cwd` + safe allowlist) or mask all credential dotfiles/app dirs; add `_KEY` suffix matching to `_scrub_sandbox_env()`; check `SANDBOX_REQUIRE_ENFORCEMENT` dynamically. |
| **SEC-10** | **High** | SSRF bypasses in `web_tools.py`, `McpWsClient`/`McpSseClient`, and `CONTEXT7_API_KEY` exfiltration | `src/tools/web_tools.py:30-69, 135-166, 309-318, 364-390, 434`; `src/core/mcp/manager.py:373-395`; `mcp_ws_client.py:121`; `mcp_sse_client.py:282` | `web_tools.py` has DNS-rebinding TOCTOU (no IP pinning, `trust_env` proxies enabled), allows CGNAT/Alibaba metadata (`100.64.0.0/10`) & NAT64 (`64:ff9b::`), case-sensitive `http://`, and unwrapped `web_search`. `McpWsClient`/`McpSseClient` follow redirects; `manager.py` sends host `CONTEXT7_API_KEY` to any MCP server whose name/URL contains `"context7"`. | Pin resolved IP with `trust_env=False`, add `not addr.is_global`, disable/revalidate MCP redirects, wrap `web_search` in `wrap_untrusted`, and restrict `CONTEXT7_API_KEY` injection to exact `mcp.context7.com` host. |
| **SEC-11** | **High** | Secret redaction bypasses, unredacted checkpoints/events/sessions, and `UserPrefs` `0o600` TOCTOU | `src/core/security/redaction.py:67-71, 399-409`; `checkpoint_saver.py:234-273`; `orchestration/session_store.py:52-116`; `sqlite_session_store.py:682-717`; `sqlite_store_collaborators.py:410-448`; `user_prefs.py:50-150`; `io_utils.py:68-119` | `_KV_SECRET_PATTERN` misses JSON `{"api_key": "..."}` and quoted spaces; `redact_data` misses suffixed keys (`openai_api_key`, `db_password`). Unredacted data is persisted in `save_thread_state()`, `orchestration/session_store.py`, `SnapshotManager.save_snapshot()`, `register_child_session()`, diagnostic failure files, and tool events (`ToolExecuteStart`/`Error`). `UserPrefs.save()` writes before `chmod(0o600)` and swallows write failures. | Harden `_KV_SECRET_PATTERN` & `redact_data()`, call `redact_data()` across all persistence/event sinks, validate `thread_id`/`session_id` (`^[A-Za-z0-9._-]+$`), and `fchmod(fd, 0o600)` before `os.replace` in `atomic_write_json()`. |
| **SEC-12** | **High** | `--private` (`CODINGAGENT_PRIVATE=1`) still writes artifacts across 7 subsystems | `rollback_manager.py:266-356, 713-824`; `session_cost_tracker.py:173-220`; `checkpoint_saver.py:243-260`; `change_log.py:343-406`; `distiller.py:331-350, 508-687`; `sanitization.py:76-84`; `repo_indexer.py:418-437`; `orchestration/session_store.py:52-116` | Running `--private` still creates `.codingAgent/` and writes snapshots, `usage.json`, `checkpoints/*.state.jsonl`, `change_log.jsonl`, `TASK_STATE.md`, `repo_memory.json`, `context_sanitization.log`, `repo_index.json`, and `session_*.json` (violates `SPEC.md §2.1`). | Gate all disk persistence through one shared `is_private_mode(orch)` helper and remove `sanitization.py`'s `Path.cwd()` log append. |
| **SEC-13** | **High** | Server `/metrics` leaks session IDs unauthenticated & direct `uvicorn --host 0.0.0.0` bypasses exposure guard | `src/server/app.py:64-68, 232-246`; `src/server/metrics.py:76-81` | When `CODINGAGENT_ADMIN_TOKEN` is set (and `CODINGAGENT_METRICS_AUTH` unset), `GET /metrics` exposes `session_id` labels with no auth. Launching `uvicorn src.server.app:app --host 0.0.0.0` leaves `CODINGAGENT_SERVER_HOST` defaulting to `"127.0.0.1"`, bypassing `validate_server_exposure()` (violates `SPEC.md §6.2`). | Require admin auth on `/metrics` whenever `CODINGAGENT_ADMIN_TOKEN` is set; inspect uvicorn CLI/env host in `_lifespan` or fail closed without explicit loopback/token. |
| **SEC-14** | **High** | Missing `check_file_safety()` / `safe_resolve()` parity across 12+ tools & `McpSseClient`/`McpWsClient` unwrapped outputs | `_file_io.py:691-885`; `_glob_and_list.py:62-404`; `lsp_tools.py:48-408`; `state_tools.py:261-356`; `ast_tools.py:151-188`; `git_tools.py:145-247`; `repo_read_tools.py:505-801`; `mcp/manager.py:57-73` | Read/delete/rename/mkdir/LSP/AST/Git tools omit `_check_file_safety()` (allowing `.git/config`, hardlink credential reads, and unconfined LSP reads); `delete_file`/`rename_file` swallow `check_read_before_write` exceptions; `McpSseClient`/`McpWsClient` return list content blocks that bypass `_wrap_mcp_output()`. | Enforce `_check_file_safety()` + `safe_resolve()` on all file/LSP/AST/Git tools, remove fail-open catches, and recursively wrap MCP list/dict outputs. |
| **SEC-15** | **High** | `swebench.py` `git clone` flag injection (RCE) & unsandboxed evaluation execution with host `os.environ` | `src/core/evaluation/swebench.py:191-204, 280-286`; `scenario_evaluator.py:245-252` | `git clone --quiet <clone_url>` omits `--` (`--upload-pack=...` executes commands) and lacks timeouts. Both evaluation harnesses run LLM-written Python code directly via `subprocess.run()` with full host `os.environ` (API keys). | Validate `repo`/`base_commit`, insert `--`, add timeouts, and run eval test commands via `run_sandboxed()` with scrubbed env. |
| **SEC-16** | **High** | Prompt injection via unsanitized workspace skills, `.codingAgent/*.md`, LSP diagnostics, and `untrusted_envelopes.py` structural tags | `agent_brain_loading.py:48-71, 283-291`; `prompt_blocks.py:45-68`; `instruction_files.py:213-255`; `sanitization.py:10-16`; `lsp_context.py:250-273`; `untrusted_envelopes.py:18-33` | Project skill catalog descriptions, `.codingAgent/{TASK_STATE,TODO,preferences}.md`, and LSP diagnostics enter system prompts unescaped; `escape_envelope_closers()` leaves `</system>`, `</task>`, `</available_tools>` unescaped; `discover_instruction_files()` follows out-of-workspace symlinks. | Sanitize/escape all workspace-derived prompt inputs, include structural tags in `_BASE_CLOSER_RE` + Unicode Tag range in `sanitization.py`, and confine symlinks via `safe_resolve()`. |

---

## 5. Major Missing Capabilities

1. **Working Streaming Across Cloud & Local OpenAI-Compatible/Anthropic Providers**: Because `stream=True` is omitted from outbound JSON payloads (`CRIT-01`), live streaming is effectively broken on every adapter except Ollama (and Ollama streaming itself misreports HTTP errors as `"meta"`).
2. **Real Worktree & Parallel Subagent Isolation**: `delegate_task(mode="worktree")` runs tools against the main repository and discards the worktree on exit, and `delegate_tasks_parallel` shares mutable orchestrator state across threads (`SEC-08`).
3. **Integrated Repository Call/Symbol Graph & Live LSP Synchronization**: `SymbolGraph` (`525` LOC) is never populated or refreshed in `src/`, leaving call-graph context and test-file mapping empty at runtime; `LSPClient` fails to detect subprocess crashes (`returncode` stays `None`), drops cross-loop `didChange` notifications from worker threads, and never sends `textDocument/didClose`.
4. **Authoritative End-to-End Failure & Plan-Step Tracking**: Graph failures are flattened into success envelopes in `inference_loop_responses.py`, and no live node in the 6-stage pipeline populates `current_plan`, advances `current_step`, or resumes `last_plan.json`.
5. **Persistent, Non-Blocking, Cancellable Background Scheduler**: `worker.py` has persistence and factory APIs (`set_state_path`, `load_persisted_state`, `register_job_factory`) that are completely unwired in `src/`, blocks its single loop thread up to 300s per job with no cancellation tokens, and wipes jobs on config reload.
6. **Headless Trust, Auth & Determinism Controls**: No CLI subcommands exist to trust workspaces, approve hook SHA-256 hashes, or manage OAuth/API credentials headlessly; evaluation CLI commands lack `--seed` / `deterministic=True` propagation; and no live real-Orchestrator `POST /task` acceptance test exists.

---

## 6. Workflow Reliability Issues

1. **Approval Scope Bleed & Rejected Previews Routed Back to `agent_loop` (`HIGH`)**: `route_after_approval()` (`canonical_routing.py:73-87`) routes to `"agent_loop"` on stale `plan_mode_approved=True` / `preview_confirmed=True` even when `run["outcome"] == "cancelled"`, and `approval_node.py:192` sets `orch._plan_mode_approved = True` on any preview confirmation.
2. **Mid-Turn Budget/Cancel Orphans Native `tool_calls` & Missing Inter-Wave Cancel Check (`HIGH`)**: `frontier_loop_node.py:425-433, 488-491` appends all N assistant `tool_calls` before dispatch; hitting `max_tool_calls` or cancellation mid-turn leaves unmatched `tool_call_id`s (HTTP 400). `dispatch_tool_calls_impl()` (`frontier_turn_helpers.py:259-263`) never checks `cancel_event` between waves.
3. **`verification_node` Cancellation Blind Spot & Deletion Early-Return Bypass (`HIGH`)**: `verification_node.py:218` ignores `orch.cancel_event` if `state["cancel_event"]` is absent; deletion pass (`lines 128-172`) runs before `_is_cancelled()`, skips verification of earlier modified files, and on deletion failure does not increment `run["recoveries"]` (infinite `verify -> agent_loop -> verify` loop).
4. **`ValidationDebtTracker` Failure-Masking Bypasses & Polyglot Blind Spot (`HIGH`)**: `_scan_unquoted_operators()` (`validation_authority.py:62-181`) misses unquoted `\n` and `!` (`"pytest\ntrue"` / `"! pytest"` clears debt as `confirmed`); any passing `pytest` clears *all* pytest debt regardless of target file; and `verification_node.py:432` only clears verifier debt for Python `results["tests"]`, never JS/Rust/Go/`verify.yaml`.
5. **`PlanMode.BLOCKED_TOOLS` Incomplete & Alias-Blind (`HIGH`)**: `plan_mode.py:14-41` and `frontier_completion.py:560-572` omit `edit_code_block`, `copy_file`, `patch_apply`, `delegate_task`, `revert_last_tool`, and aliases, and never check `PermissionKind`.
6. **`/compact` (`compact_context_impl`) Is a No-Op + Split Lock Race on `MessageManager` (`HIGH`)**: `orchestrator_helpers.py:254-300` runs `CompactionService` and returns `True` without writing `compacted_history` back to `orch.msg_mgr.messages` or resetting `KVCacheGovernor`! Meanwhile `orchestrator_event_subscriptions.py:201-205` locks `orch._msg_mgr_lock` while `MessageManager` locks `orch.msg_mgr._lock`; `_sync_msg_mgr_with_final_history()` (`inference_loop_responses.py:59-118`) fails to recognize `compact_node`'s `<context_checkpoint>` marker; and `AgentBridge.compact_context()` (`_bridge_context.py:307-321`) ignores `False` returns and falls back to `flush_execution_trace()`.
7. **`ProjectSettings.max_llm_wait_seconds` Default (`120`) Clobbers 600s Local LLM Timeout (`HIGH`)**: `project_settings.py:138` defaults to `120` (not `None`), so `frontier_turn_helpers.py:150` overwrites `CODINGAGENT_LOCAL_TIMEOUT` (600s) down to 120s for Ollama/LM Studio/llama.cpp/MLX, while `0` ("disabled") is falsy and ignored.
8. **`CircuitBreaker` Bricked on `asyncio.CancelledError` (`HIGH`)**: `llm_manager.py:735-803` never releases `_probe_in_flight` if a `HALF_OPEN` probe is cancelled; `provider_fallback.py:229` checks `cb.is_open()` instead of `cb.allow_request()`.
9. **`ParallelWorktreeSession` (`--parallel`) Silent Data Loss (`HIGH`)**: `headless_stream.py:222-240` ignores failed `git commit` exit codes (e.g. pre-commit hook / GPG signing) and deletes the worktree + branch (`worktree remove --force`, `branch -D`), permanently destroying agent edits; `git add -A` also sweeps `.codingAgent/` into squash-merges.
10. **Config Reload Strong-Ref Leak, Unfiltered Registry Race & Global Scheduler Wipe (`HIGH` / `MEDIUM`)**: `orchestrator_config_reload.py:36-40, 81-133, 173-198` pins every `Orchestrator` in memory forever, swaps raw `orch.tool_registry` before applying `--deny-tool`/`--allowed-tools` filters, and calls global `clear_jobs()`.
11. **Per-Invocation Loop State Reset & Competing Budget Layers (`MEDIUM`)**: `mutating_tool_calls_count`, `incomplete_nudges`, `iv_baselines`, and `last_failed_sig` reset on every `agent_loop` re-entry; `max_tool_calls` conflates schema limit (`10–18`) with per-run execution cap (`frontier_loop_node.py:234`, `inference_loop_state.py:116`); `ReadDedupCache.begin_turn()` is never called; `detect_workspace_mutations()` misses `bash` file deletions (`frontier_dispatch.py:293-305`); `runtime_policy` dict attribute bug prevents `policy_tier` from reaching `call_model_fn` (`frontier_turn_helpers.py:163`).
12. **OAuth Refresh Race & `AnthropicAdapter` / `OllamaAdapter` Edge Cases (`HIGH` / `MEDIUM`)**: `github_copilot_auth.py:486-535` refreshes rotating tokens without a lock and busy-loops on unknown OAuth poll errors (`:362-366`); `AnthropicAdapter` emits empty `tool_use.id` and ignores `self.base_url` on `/models` (`anthropic_adapter.py:315, 600-622`); `OpenAICompatibleAdapter` crashes on `usage={"prompt_tokens": None}` (`:848`) and swallows mid-stream disconnects as `finish_reason="stop"` (`sse_stream_consumer.py:126-137`).

---

## 7. Tool System Weaknesses

1. **Preflight / Pipeline Split-Brain (`HIGH`)**: `tool_execution_pipeline.py:103-152` passes raw alias names (`"run"`, `"shell"`) into `preflight_check_impl`, skipping `if name == "bash":` preflight AST checks; case-corrected names (`"Write_File"`) bypass `DRY_RUN_BLOCKED_TOOLS`; `tool_preflight.py:171-177` checks only the first truthy path key (skipping `dst_path` when `src_path` is set) and skips path checks on tools with `side_effects=[]`.
2. **`write_file` Empty-File Bug, Mode Stripping & Fail-Open Preview Gate (`HIGH`)**: `write_file("pkg/__init__.py", "")` returns `status: "no_change"` without creating the file (`_file_io.py:252, 265`); `_atomic_write()` strips executable bits (`0o755 -> 0o600`) and omits `fsync`; blocking diff preview gate (`_file_io.py:305-331`, `_edit_tools.py:574-595`) commits writes on timeout/exception/missing subscriber; `_pre_write_check` catches `ValueError` but not `PermissionError`.
3. **Read-Before-Write & Scope-Guard Bypasses (`HIGH`)**: `post_hooks.py:152-192` marks failed `batched_file_read` entries as read and appends `rename_file` destinations to `_affected_files` unchecked; `read_file_chunk(limit=1)` unlocks full `write_file` overwrite; `analyze_repository` (`repo_read_tools.py:649-801`) writes `.codingAgent/repo_memory.json` despite declaring `READ_FILE` / `side_effects=[]`.
4. **`lsp_rename` & `ast_rename` Correctness Gaps (`HIGH` / `MEDIUM`)**: `lsp_rename` (`lsp_tools.py:350-408`) silently drops multi-line `TextEdit`s, writes partially on blocked files, skips syntax/cache checks, and returns `ok=True` on exceptions; `ast_rename` (`ast_tools.py:48-147`) runs whole-line regex replacement that corrupts strings/comments and skips identifier/syntax validation.
5. **Verification & Search Tool Gaps (`MEDIUM`)**: `run_tests`, `run_js_tests`, and `run_eslint` lack `--` / `safe_resolve()` on `test_files`/`paths` (flag injection); `run_linter`/`syntax_check` skip `_safe_resolve_workdir`; `lint_dispatch.py:41` swallows sandbox `RuntimeError`; `grep` (`system_tools.py:113-308`) misses hardlinks, breaks secret filtering on `-` context lines, and has an uncapped `readlines()` Python fallback; `get_git_diff` has an unsandboxed `subprocess.run` fallback.
6. **`bash` Git & `_edit_matcher.py` Edge Cases (`MEDIUM`)**: `_check_git_command_safety` misses attached `-cfoo=bar`, unconfined `-C /outside`, and `--output=` on `diff`/`log`; `_edit_matcher.py` mixes CRLF/LF on fuzzy matches, slices mixed tab/space indents unsafely, and can strip single-line `1 | FLAG_A` bitwise expressions.
7. **`ToolRegistry` & `ToolHookRunner` Gaps (`MEDIUM`)**: `alias()` leaves `_origins` unset (allowing plugin overwrite of builtin aliases); `filter_registry()` flips `_explicit_filter=True` and exposes deprecated `alias_only` tools whenever `--deny-tool` is passed; `validate_args()` accepts `bool` for `number` and ignores `enum`; `ToolHookRunner` hashes `hooks.json` but not scripts referenced inside `entry["cmd"]`.

---

## 8. Repository Awareness Gaps

1. **`SymbolGraph` Is Completely Unpopulated in Production (`HIGH`)**: `SymbolGraph.rebuild_index()` and `update_file()` (`src/core/indexing/symbol_graph.py:101-525`) have **zero callers anywhere in `src/`**. `repo_context.py:297-316` and `lsp_context.py:53` instantiate `SymbolGraph`, which always loads empty `nodes={}`.
2. **`LSPClient` Crash Recovery, Cross-Loop `didChange` & `didClose` Gaps (`MEDIUM`)**: `_reader_loop()` exits without `await self._proc.wait()`, leaving `returncode=None` so auto-restart never fires and calls hang 15s; `notify_active_lsp_file_changed()` calls `asyncio.run()` on a new loop from worker threads (silently dropping edits); no `textDocument/didClose` leaves ghost diagnostics after deletes; `LSPManager.get_client()` restarts without clearing `_open_documents`.
3. **`repo_indexer` Locking, Syntax-Error Clobber & Broken CamelCase Search (`MEDIUM`)**: `index_repository()` (`repo_indexer.py:319-439`) does not acquire `_INDEX_WRITE_LOCK` (racing with `refresh_file_in_index()`) and drops prior symbols on transient syntax errors; `get_symbols_for_task()` (`:526-532`) calls `.lower()` *before* camelCase splitting, making camelCase tokenization dead.
4. **Prompt & Skill Documentation Drift (`MEDIUM`)**: `operational*.md`, `scout.md`, `gemini-small.md`, `local-medium.md`, `explore_codebase.md`, `stuck.md`, and `context_hygiene.md` still cite absent flat-tier tools (`list_files`, `run_tests`, `find_files`, `git_status`, `find_references`, `batch`) and retired `analysis_node`/`planning_node` (violating `SPEC.md §5.2`).

---

## 9. Memory System Evaluation

1. **Fragmented Persistence & Three Incompatible Compaction Stacks (`HIGH`)**: Two active session stores (`src/core/memory/sqlite_session_store.py` used by `Orchestrator` & `status_cmd.py` vs `src/core/orchestration/session_store.py` used by `session_cmd.py` & TUI `SessionScreen`) cause `/fork` to vanish from `/sessions` and CLI commands to disagree. Three compaction paths (`auto_compactor.py`, `distiller.py`, `MessageManager._truncate_to_window` + `CompactionEngine`) emit incompatible markers (`COMPACT_CONTINUATION_PREAMBLE`, `[COMPACTED]`, `<context_checkpoint>`, `<compacted_context>`).
2. **`distill_context()` Breaks `TurnGroup` Atomicity & `CompactionEngine` Silent No-Op (`HIGH`)**: `distiller.py:355-380` slices raw `messages[-6:]` without `TurnGroup` boundaries; `CompactionEngine._estimate_tokens()` imports non-existent `src.core.context.token_estimator`, and `_run_deterministic_compaction()` uses hardcoded `max_tokens=10_000` (no-op on 8K models).
3. **`SqliteSessionStore` & `orchestration/session_store.py` Security/Ordering Gaps (`HIGH`)**: Neither validates `session_id` against `^[A-Za-z0-9._-]+$` (diagnostic/session filename path traversal); `SnapshotManager.save_snapshot()`, `register_child_session()`, diagnostic write-failure files, and `orchestration/session_store.py` skip secret redaction; 3 SQLite queries omit `, id` from `ORDER BY created_at`.
4. **Context Budgeting & Compaction Size Bugs (`HIGH` / `MEDIUM`)**: `ContextBuilder` never passes `conversation_quota` to `ContextController.enforce_budget()` (`context_prompt_sections_mixin.py:390-435`); `invalidate_path()` fails to clear `_STATIC_PROMPT_CACHE` and uses resolved paths while `_read_text_cached()` uses unresolved paths; `auto_compactor.py` skips capping on first compaction (`existing_summary is None`, allowing ~35 KB summaries) and skips `redact_secrets()`; `MessageManager._total_tokens()` ignores `tool_calls` payloads and holds `_lock` during blocking `compact_callback()`; `FrozenMemoryStore` (`frozen_snapshot.py:152-186`) injects global `~/.codingagent/memory.md` into all workspaces without scoping.

---

## 10. Evaluation and Testing Gaps

1. **`SWEBenchRunner` Safety & Grading Bugs (`HIGH` / `MEDIUM`)**: `swebench.py` has `git clone` flag injection (`--upload-pack`), missing subprocess timeouts, swallows agent crashes as `"fail"` instead of `"error"`, leaks tempdirs and never calls `agent.close()`, misses nested `pkg/__pycache__` in patch exclusion, and uses brittle substring fallback matching on `pytest -v -rA` output (`test_foo` matching `test_foobar`).
2. **Unsandboxed Host Execution & Non-Deterministic Eval CLI (`HIGH` / `MEDIUM`)**: `scenario_evaluator.py:245-252` and `swebench.py:280-286` execute LLM-written code directly on the host with full `os.environ`; `cli.py` lacks `--seed` / `deterministic=True` propagation; `_run_scenario_best(samples > 1)` (`cli.py:108-114`) mutates `results[0].status = "pass"` leaving failed metadata attached; `default_agent_factory()` binds stores to host `cwd`.
3. **`bench-diff` Regression Blind Spot & Gameable Scenarios (`MEDIUM`)**: `regression.diff_runs()` (`regression.py:330-338`) ignores `missing_scenarios` in the exit verdict (dropping failing scenarios yields `EXIT_IMPROVED`); 7 of 23 scenarios in `default_scenarios.py` have weak assertions (e.g., empty `def test_x(): pass` passes `test_creation`, `return 'Anonymous'` passes `fix_null_pointer`, `delegate_documentation` checks only `#`/`install`/`usage`).
4. **CI Blind Spots & Over-Mocked Tests (`MEDIUM`)**:
   - `quality` installs `.[dev]` without `.[server]`, blinding `mypy` on FastAPI/uvicorn types in `src/server/*`.
   - `tests/integration_real/test_tool_chain_integration.py` (real `Orchestrator` + real built-in tools) and `tests/test_session_store_close.py` are excluded from CI; `test_delegation_integration.py` is 100% skipped.
   - Zero tests exercise a real `Orchestrator` through live `POST /task`; `tests/acceptance/test_system_validation.py` mocks `Orchestrator`, `_get_or_create_orchestrator`, and `sse_adapter`.
   - TUI unit tests spawn live background `probe_providers()` HTTP calls and only 2/19 files exercise `run_test()` + `post_message()`.
   - `requirements.txt` pins vulnerable `requests==2.31.0` (CVE-2024-35195) and removed `langgraph`/`langchain-core`; `pyproject.toml:75` ignores `F821` across all `tests/**`; CI enforces no `--cov-fail-under` floor.

---

## 11. Usability Problems

1. **Headless CLI Footguns (`HIGH` / `MEDIUM`)**: `--output-format json` without `--task` blocks forever on `stdin.read()` (`src/main.py:389`); `--debug`, `--parallel` (`ParallelWorktreeSession`), and `context-report --json` errors contaminate JSON stdout; `--resume-session` + `--task` drops the new `task` (`headless_runner.py:247`); no `--version` flag, no `--workdir` on `codingagent skill`, and `local-launch --autostart` exits without checking readiness.
2. **TUI Keyboard Traps, Broken Controls & Visual Crashes (`HIGH` / `MEDIUM`)**:
   - `SessionScreen` / `SessionListScreen` trap focus in `#sessions_search`, making `f`/`r`/`d`/`n` unreachable; `FilePickerOverlay` (`[:8]`) and `SessionListScreen` (`[:20]`) don't scroll with cursor movement.
   - `BashBlock.compose()` crashes with `MarkupError` on `[/...]` commands; 20+ `Static`/`Panel`/`notify` sites lack `rich.markup.escape()` / `markup=False`.
   - `RoleTransitionEvent` always crashes with `ModuleNotFoundError`; `SettingsScreen._do_save()` sets adapter models to `"none"` and its "Test" button is fake; Shift+Tab Plan Mode toggle silently maps `"strategic"` back to `"operational"`; `/provider`/`/model`/`/fast` leave `orch.adapter` stale and skip history normalization; `/theme` never saves to disk; `InlineDiff` has zero CSS rules; modal screens hardcode dark hex colors that break light themes; `ThinkingProcess` displays negative durations (`time.monotonic() - time.time()`); Doom-loop "Continue anyway" button has no backend subscriber; `action_open_editor()` is a no-op; `/export` help says JSONL but writes unredacted Markdown.
   - Multiple sync UI-thread blockers (`_save_session_snapshot` runs `git rev-parse` after every turn; `/compact` runs synchronously on UI thread; `on_unmount` runs sync `git worktree remove` and calls `_bridge.cleanup()` twice).
3. **HTTP Server Operational Friction (`MEDIUM`)**: `CODINGAGENT_HTTP_SERVER=true` disconnects the server from `orch.event_bus` (overwritten by `_lifespan`) and spawns duplicate servers from `POST /task`; `POST /task` `model` field is shadowed by `adapter.default_model`; WS `events=` param bypasses subscription caps; no per-session locking or task timeout; `session_id` is unvalidated.

---

## 12. Performance Bottlenecks

1. **Eager TUI Import & Background Polling Thread on Every Short-Lived CLI Call (`MEDIUM`)**: `src/main.py:138` calls `_check_tui_imports()` (importing `textual` + `tui_src`) even for headless commands like `context-report` or `status`, and `get_config_reloader()` starts a 1-second SHA-256 disk-polling daemon thread on short-lived headless runs.
2. **Uncached Tokenizer & Negative HF Lookup Overhead (`MEDIUM` / `LOW`)**: `MessageManager._estimate_tokens()` calls `tiktoken.encoding_for_model("gpt-4")` uncached on every message (`message_manager.py:94-110`); `tokenizer._get_hf_tokenizer()` (`tokenizer.py:44-92`) does not cache negative lookups, retrying disk loads on every `count_tokens()` call for `qwen3`/`gemma`/`llama`/`deepseek`.
3. **Aggressive Unconditional Tool-Output Pruning & Over-Clamped Quota (`MEDIUM` / `LOW`)**: `prune_stale_tool_outputs(..., stale_after_turns=3)` runs on every turn even at `<10%` context utilization, forcing models to re-read files and re-run commands; `ContextBuilder` over-clamps `conversation_quota` via `min(max_tokens - 2100, ...)` even when actual system prompt tokens are `< 2100`; and `ContextBuilder` fails to pass `conversation_quota` to `ContextController`, dropping useful retrieved snippets prematurely.
4. **Local Runtime Context & Apple Silicon KV Calibration Gaps (`MEDIUM`)**: `LmStudioAdapter` drops `num_ctx`/`kv_cache_quant` and sends redundant legacy `functions` schemas (doubling tool schema payload!); `LlamaServerAdapter` omits `get_loaded_context_length()` so live `n_ctx` is never discovered; Apple Silicon `HARDWARE_PROFILES` set `vram_gb == ram_gb` (0% OS reserve); and `clamp_response_tokens()`/`response_reserve()` are completely unwired (`provider_context.py:267-316`).
5. **Scheduler Single-Thread Head-of-Line Blocking (`HIGH`)**: `_scheduler_loop` blocks synchronously on `fut.result(timeout=300)` inside its single loop thread and quantizes wakeups to `heartbeat_interval` (60s), stalling all other jobs and shutdown.
6. **Unbounded Metric Dicts & `Orchestrator` Memory Leaks (`HIGH` / `MEDIUM`)**: `ConfigReloader._callbacks` holds strong references to every `Orchestrator` forever; `approval_gate._GateRegistry` leaks timed-out gates and event-loop refs; `metrics._DROPPED_EVENT_COUNTERS` and `_CORRECTIVE_PROMPT_COUNTERS` grow unboundedly; `SWEBenchRunner` leaks tempdirs and `Orchestrator` thread pools; `headless_runner.py` never calls `orch.close()`.

---

## 13. Over-Engineered, Dead & Unintegrated Components

| Component | Location | Size / Scope | Status & Evidence |
|---|---|---|---|
| **Ghost Track-1 Capabilities — REMOVED** | `src/tools/_capabilities.py` (+ ghost names in `constants.py`, `tools_config.py`, `plan_mode.py`, `post_hooks.py`, `frontier_dispatch.py`, `verification_node.py`) | former `1,076` LOC | The module and all ghost-name gates were removed; flat YAML toolsets and the live registry are authoritative. See follow-up §12.32. |
| **`ToolExecutionService` Duplicate Pipeline** | `src/core/orchestration/tool_execution_service.py` | `466` LOC | Instantiated/reloaded on every `Orchestrator`, but `pre_execute()`/`execute()`/`execute_with_retry()` have **zero live callers** (drifted from `tool_execution_pipeline.py`). |
| **`SymbolGraph`** | `src/core/indexing/symbol_graph.py` | `525` LOC | `rebuild_index()` and `update_file()` have **zero callers** in `src/`; always loads empty `nodes={}`. |
| **Legacy `JsonlCheckpointSaver` Class — REMOVED** | `src/core/orchestration/graph/checkpoint_saver.py` | former `356` LOC | The unused per-superstep saver and its blob/serialization helpers were removed. `AgentRunner` persists redacted round snapshots directly via `save_thread_state()`, with no dummy checkpointer gate. |
| **Dead Multi-Round & Legacy Graph Leftovers** | `inference_loop_rounds.py:52-210`, `planning_helpers.py:16-92, 225-269`, `routing_constants.py:9-39`, `policy.py:121-141`, `runner.py:43-95`, `completion_contract.py:371-429` | `~420` LOC | Retired multi-round helpers, 12/13 unused `routing_constants`, overridden `MEDIUM_POLICY`/`FRONTIER_POLICY`, unused `AgentRunState`, and unused `classify_no_tool_response()`. |
| **Unwired OPT-03 / OPT-05 / Local Helpers** | `provider_context.py:267-316` (`response_reserve`, `clamp_response_tokens`), `verification_helpers.py:421-572` (validation command keys), `kv_cache_governor.py:288-320` (`create_governor_from_gguf`), `mlx_adapter.py:21-42` | `~260` LOC | Well-tested helpers with **zero callers** in `src/` yet. |
| **Unwired Scheduler Persistence & Audit Logger** | `scheduler/worker.py:48-98, 151-184`, `src/core/logger.py:255-423` | `~280` LOC | `set_state_path`/`load_persisted_state`/`register_job_factory` and `set_audit_log_path`/`audit_*` have **zero callers** in `src/`. |
| **Duplicate Config Watcher, LSP Schemas & TUI Dead Code** | `config_loader.py:580-707` (`ConfigWatcher`), `lsp_tools.py:463-628` (`LSP_TOOL_SCHEMAS`), `errors.py:221-320`, `utils/__init__.py:19-88`, `utils/retry.py:164-246`, `tui/.local/skills/`, `chat_mixin.py:321-343` (invisible inline palette), `config_writer.py:88-127` | `~650+` LOC | Superseded or completely uncalled abstractions; plus 9 TUI modules violating `app.py`'s claimed no-direct-`src.core`-import boundary (21 imports) and empty `src/tools/toolsets/`. |

---

## 14. Prioritized Fix List & Engineering Roadmap

### Phase 1 — Critical Stability & Security Fixes (Immediate Blockers)

1. **Fix Streaming Payloads & Error Handling Across All Inference Adapters (`CRIT-01`, Ollama/SSE High)**
   - **Description:** Pass `stream` into `_build_payload()` in `OpenAICompatibleAdapter` and `AnthropicAdapter` (adding `stream_options: {"include_usage": True}` for OpenAI-compat); check error dicts before `if stream:` in `OllamaAdapter.generate()`; fix `decode_sse_line()` UTF-8 invalid-byte wedge; release `CircuitBreaker._probe_in_flight` on `BaseException`/`CancelledError`.
   - **Location:** `src/core/inference/adapters/openai_compat_adapter.py`, `anthropic_adapter.py`, `ollama_adapter.py`, `src/core/inference/streaming.py`, `runtime_call.py`, `circuit_breaker.py`, `llm_manager.py`, `provider_fallback.py`
   - **Estimated Complexity:** Medium (1–2 days)
   - **Expected Impact:** Restores live streaming on 9+ cloud/local providers, eliminates silent empty/corrupt responses, and prevents permanent circuit-breaker wedging.

2. **Propagate Pipeline Failures & Close `CompletionContract` / `ValidationDebtTracker` Bypasses (`CRIT-02`, `CRIT-03`)**
   - **Description:** Propagate `ok=False`, `status`, and `error` from failed/cancelled graph runs in `_build_loop_exit_response()` / `_build_success_response()`; remove bare `bash` from bypassing `missing_files` and `unpaid_validation_debt` checks in `completion_contract.py`; treat unquoted `\n` and `!` as failure-masking in `validation_authority.py` and wire `verification_helpers.command_satisfies_validation_key()` for scoped debt clearing (including polyglot runners).
   - **Location:** `src/core/orchestration/inference_loop_rounds.py`, `inference_loop_responses.py`, `src/core/orchestration/graph/completion_contract.py`, `validation_authority.py`, `nodes/verification_node.py`, `nodes/verification_helpers.py`
   - **Estimated Complexity:** Medium (1–2 days)
   - **Expected Impact:** Eliminates false-positive exit `0` / `COMPLETED` on failed runs and closes red-green verification bypasses.

3. **Close Shell Parser Differential, Background Sandbox Corruption, GTFOBins & Fail-Open Pipeline Gates (`SEC-01`, `SEC-02`, `SEC-03`, `CRIT-06`)**
   - **Description:** Reject unquoted `\n`/`\r` in `split_shell_segments()` and reconstruct `/bin/bash -c` from validated segments; fix double-appended `cmd_parts`, `.sb` profile cleanup, scrubbed `env`, and `start_new_session=True` in background `bash`; harden `find -exec`/`-okdir`, `awk`, `tar`, `sed`, `zip` in `_security.py` / `_bash_safety.py`; convert every fail-open security catch in `pipeline/preflight.py`, `pipeline/permissions.py`, `tool_execution_pipeline.py`, `tool_hooks.py`, and `permission_context.py` to fail closed.
   - **Location:** `src/tools/bash_security.py`, `_bash_exec.py`, `_bash_safety.py`, `_security.py`, `permission_context.py`, `src/core/orchestration/tool_execution_pipeline.py`, `tool_hooks.py`, `pipeline/preflight.py`, `pipeline/permissions.py`
   - **Estimated Complexity:** High (2–3 days)
   - **Expected Impact:** Closes the highest-severity local RCE and sandbox-escape vectors and restores `SPEC.md §1.2` fail-closed enforcement.

4. **Seal Untrusted Workspace Trust Boundaries & GGUF/SWE-Bench Command Injection (`SEC-04`, `SEC-05`, `SEC-06`, `SEC-07`, `SEC-15`)**
   - **Description:** Enforce layer-based `source` provenance and remove workspace `"trusted": true` self-certification in `config_loader.py` / `mcp/manager.py`; restrict `CONTEXT7_API_KEY` injection to exact `mcp.context7.com`; gate `.codingAgent/verify.yaml`, `load_project_settings()`, `get_small_model()`, `get_project_tool_overrides()`, and `web.ssrf_allowlist` on `is_trusted()`; require approval gate for `plan_exit`; strip control chars/newlines in `gguf_header.py` & `local_launch_cmd.py`; add `--`, ref validation, and timeouts in `swebench.py`.
   - **Location:** `src/core/config_loader.py`, `src/core/mcp/manager.py`, `src/core/orchestration/project_settings.py`, `nodes/verification_helpers.py`, `pipeline/post_hooks.py`, `src/tools/plan_mode_tools.py`, `web_tools.py`, `src/cli/local_launch_cmd.py`, `src/core/inference/gguf_header.py`, `src/core/evaluation/swebench.py`
   - **Estimated Complexity:** Medium–High (2 days)
   - **Expected Impact:** Prevents zero-click code execution and credential theft when opening untrusted repositories or inspecting untrusted GGUF files.

5. **Fix Live TUI Deadlocks, Crashes & Unreachable Modals (`CRIT-07`, `CRIT-08`, `CRIT-09`, TUI High)**
   - **Description:** Fix `/undo` `_history_lock` deadlock; release `_flush_lock` before `await` in `StreamView.stop_stream()`; preserve `deque` in `/queue`; fix `RoleTransitionEvent` import path (`.components.status_bar`); escape markup in `BashBlock.compose()` and dynamic `Static`/`Panel`/`notify` widgets; fix `SessionScreen`/`SessionListScreen` focus trap; prevent `SettingsScreen._do_save()` from setting `"none"`; fix Shift+Tab Plan Mode mapping and `/provider`/`/model` adapter sync + history normalization.
   - **Location:** `tui/tui_src/ui/_bridge_session.py`, `components/stream_view.py`, `components/bash_block.py`, `_slash_model_commands_mixin.py`, `_app_status_handlers_mixin.py`, `screens/session_screen.py`, `screens/session_list.py`, `features/settings/screen.py`, `app.py`, `_bridge_agent.py`
   - **Estimated Complexity:** Medium (2 days)
   - **Expected Impact:** Eliminates live TUI freezes/crashes and restores functional session management, provider switching, and plan mode.

6. **Fix Binary Rollback Corruption, Plan-Mode Batch Integrity & `delegate_task(mode="worktree")` (`CRIT-04`, `CRIT-05`, `SEC-08`)**
   - **Description:** Serialize `encoding` via `_snapshot_to_dict()` in `RollbackManager._persist_snapshot_disk()`; persist full multi-tool batch across plan-mode suspension; fix `effective_mode == "worktree"` and ContextVar-scoped `working_dir`/read/snapshot isolation in `subagent_tools.py`; add `"batch"` to `DELEGATION_DENYLIST` and align lethal-trifecta checks on `PermissionKind`; fix `write_file(new_path, "")` empty-file creation and preserve `st_mode` + `fsync` in `_atomic_write()`.
   - **Location:** `src/core/orchestration/rollback_manager.py`, `nodes/frontier_loop_node.py`, `nodes/frontier_completion.py`, `nodes/frontier_turn_helpers.py`, `src/tools/subagent_tools.py`, `subagent_payloads.py`, `src/tools/_file_io.py`, `_edit_tools.py`
   - **Estimated Complexity:** Medium–High (2–3 days)
   - **Expected Impact:** Prevents repository corruption, guarantees worktree subagent isolation, and preserves native tool-call batch integrity.

---

### Phase 2 — Robustness, Secret Hygiene & Sandbox Hardening

7. **Complete `--private` Zero-Write Enforcement, Secret Redaction & Credential `0o600` Atomicity (`SEC-11`, `SEC-12`)**
   - **Description:** Gate disk writes on `is_private_mode()` across `RollbackManager`, `SessionCostTracker`, `checkpoint_saver`, `change_log`, `distiller`, `sanitization`, `repo_indexer`, and `orchestration/session_store.py`; harden `_KV_SECRET_PATTERN` for JSON/quoted values and `redact_data()` for suffixed keys; redact checkpoints, snapshots, child tasks, diagnostics, and bus/tool events; validate `session_id`/`thread_id` (`^[A-Za-z0-9._-]+$`); add `mode=0o600` `fchmod` to `atomic_write_json()` and propagate `UserPrefs.save()` failures.
   - **Location:** `src/core/security/redaction.py`, `src/core/io_utils.py`, `src/core/user_prefs.py`, `checkpoint_saver.py`, `sqlite_session_store.py`, `sqlite_store_collaborators.py`, `orchestration/session_store.py`, `session_cost_tracker.py`, `change_log.py`, `distiller.py`, `sanitization.py`, `rollback_manager.py`
   - **Estimated Complexity:** Medium (2 days)
   - **Expected Impact:** Closes secret leakage paths and makes `--private` genuinely zero-disk-write.

8. **Harden OS Sandboxing, File-Safety Parity & Network/MCP Isolation (`SEC-09`, `SEC-10`, `SEC-14`, `SEC-16`)**
   - **Description:** Tighten macOS SBPL `$HOME` read rules and add `*_KEY` to `_scrub_sandbox_env()`; enforce `_check_file_safety()` + `safe_resolve()` uniformly across `delete_file`, `rename_file`, `create_directory`, `read_file_chunk`, `read_file_bytes`, `tail_log_file`, `list_dir`, `batched_file_read`, `lsp_*`, `ast_*`, `git_restore`, and `grep` (hardlinks + context lines); fix `preflight_check` alias/`--dry-run`/`dst_path` split-brain; pin validated IPs + block `not addr.is_global` in `web_tools.py`; fix `McpHttpClient._handle_sse` return key, MCP redirect/lock bugs, and recursive `_wrap_mcp_output()`; escape structural XML tags (`</system>`, `</task>`) in `untrusted_envelopes.py`.
   - **Location:** `src/tools/sandbox.py`, `_file_io.py`, `_glob_and_list.py`, `lsp_tools.py`, `ast_tools.py`, `git_tools.py`, `system_tools.py`, `web_tools.py`, `repo_read_tools.py`, `tool_preflight.py`, `pipeline/post_hooks.py`, `src/core/mcp/*`, `src/core/security/untrusted_envelopes.py`
   - **Estimated Complexity:** High (3 days)
   - **Expected Impact:** Achieves uniform defense-in-depth across macOS/Linux sandboxes, all file/LSP/MCP tools, and prompt-injection boundaries.

9. **Fix Approval/Verify Routing, `/compact`, `MessageManager` Locking, Timeout Precedence & Headless CLI Hygiene**
   - **Description:** Route `route_after_approval` strictly on `outcome == "continue"`; check `cancel_event` across waves and in `verification_node`; wire `compact_context_impl()` to write compacted history back to `orch.msg_mgr` under unified `orch.msg_mgr._lock`; fix `distill_context()` `TurnGroup` slicing and `CompactionEngine` imports/threshold; change `ProjectSettings.max_llm_wait_seconds` default to `None`; fix `headless_runner.py` (`--resume-session` + `--task`, `orch.close()`, JSON redaction), `src/main.py` TTY fast-fail + stderr routing, and `ParallelWorktreeSession` commit checking; fix `ConfigReloader` weakref leak and atomic registry swap; serialize OAuth refresh with a lock.
   - **Location:** `canonical_routing.py`, `approval_node.py`, `verification_node.py`, `frontier_turn_helpers.py`, `orchestrator_helpers.py`, `orchestrator_config_reload.py`, `message_manager.py`, `compaction_engine.py`, `distiller.py`, `project_settings.py`, `src/main.py`, `src/cli/headless_runner.py`, `headless_stream.py`, `github_copilot_auth.py`
   - **Estimated Complexity:** Medium–High (2–3 days)
   - **Expected Impact:** Eliminates hangs, memory leaks, silent data loss in `--parallel`, and timeout regressions on local models.

10. **Harden HTTP/WS Server & Non-Blocking Persistent Scheduler (`SEC-13`)**
    - **Description:** Protect `/metrics` when `CODINGAGENT_ADMIN_TOKEN` is set; detect direct `uvicorn --host` in `_lifespan`; avoid overwriting registered `event_bus` when `CODINGAGENT_HTTP_SERVER=true`; validate `session_id`, serialize concurrent tasks per session, honor `POST /task` `model` override, enforce WS `events=` caps & strict `Origin` allowlist, and remove double auth counting; wire scheduler persistence/factories and convert `_scheduler_loop` to non-blocking cancellable dispatch.
    - **Location:** `src/server/app.py`, `server_config.py`, `task_endpoints.py`, `websocket_handler.py`, `sse_adapter.py`, `metrics.py`, `src/core/scheduler/worker.py`, `src/core/orchestration/orchestrator_scheduler.py`
    - **Estimated Complexity:** Medium (2 days)
    - **Expected Impact:** Makes the HTTP/WebSocket server safe for multi-client local/authenticated deployments and makes background jobs persistent and responsive.

---

### Phase 3 — Capability, Repository Awareness, Evaluation & Performance Improvements

11. **Integrate `SymbolGraph`, Fix `LSPClient` Sync & Refresh Prompts/Skills**
    - **Description:** Wire `SymbolGraph.rebuild_index()` / `update_file()` into `repo_context.py` and `refresh_index_after_write()`; fix `LSPClient` `wait()` crash detection, cross-loop `didChange`, and `didClose`; lock `repo_indexer.index_repository()` and fix camelCase tokenization; update role/template/skill markdown files to cite only canonical flat-tier tools.
    - **Location:** `src/core/indexing/symbol_graph.py`, `lsp_client.py`, `lsp_manager.py`, `repo_indexer.py`, `nodes/repo_context.py`, `src/config/agent-brain/*`, `src/core/prompts/templates/*`
    - **Estimated Complexity:** Medium (2 days)
    - **Expected Impact:** Activates real call-graph & live-LSP awareness during coding and eliminates model confusion from stale tool citations.

12. **Wire Single-Source Context Budgeting, Local Adapter Parity & Performance Fixes**
    - **Description:** Wire `clamp_response_tokens()`/`response_reserve()` into request builders and `ContextController`; thread `conversation_quota` into `ContextBuilder._build_dynamic_prompt_parts()`; gate `prune_stale_tool_outputs` on budget pressure; fix `invalidate_path()` + `_STATIC_PROMPT_CACHE` mtime hashing; cache `tiktoken` encoding and negative HF tokenizer lookups; defer `_check_tui_imports()` and `ConfigReloader` thread to TUI/server mode; set `_skip_functions_compat = True` on `LmStudioAdapter`/`LlamaServerAdapter` and add `LlamaServerAdapter.get_loaded_context_length()` + Apple Silicon OS RAM reserve.
    - **Location:** `src/core/inference/provider_context.py`, `tokenizer.py`, `adapters/lm_studio_adapter.py`, `adapters/llama_server_adapter.py`, `hardware_capability_profile.py`, `src/core/context/context_builder.py`, `context_prompt_sections_mixin.py`, `tool_output_pruning.py`, `src/main.py`
    - **Estimated Complexity:** Medium (2 days)
    - **Expected Impact:** Cuts CLI latency and redundant token waste, prevents vLLM/Ollama `prompt + max_tokens` 400s, and stabilizes local-model context budgets.

13. **Harden Evaluation Harnesses, CI Gates & Unify Session Stores / Observability**
    - **Description:** Sandbox `scenario_evaluator.py` & `swebench.py` verification runs; propagate `--seed`/`deterministic=True`; fix `SWEBenchRunner` crash grading, cleanup, and JUnit/exact pytest parsing; treat `missing_scenarios` as regression in `regression.diff_runs()`; strengthen weak assertions in `default_scenarios.py`; install `.[dev,server]` in CI `quality`, include `tests/integration_real/` + live real-Orchestrator `POST /task` acceptance test, sync `requirements.txt`, and remove `F821` test ignore; unify `session_cmd.py` & TUI `SessionScreen` on `SqliteSessionStore`; fix duplicate `OtelExporter` subscription & `tool_call_id` span keying.
    - **Location:** `src/core/evaluation/*`, `.github/workflows/ci.yml`, `pyproject.toml`, `requirements.txt`, `tests/acceptance/test_system_validation.py`, `src/cli/session_cmd.py`, `src/core/observability/otel_exporter.py`, `src/core/orchestration/orchestrator.py`
    - **Estimated Complexity:** Medium–High (2–3 days)
    - **Expected Impact:** Makes CI and benchmark diffs trustworthy, eliminates split-store UX confusion, and restores accurate OTel tracing.

---

### Phase 4 — Cleanup, Architecture Polish & Advanced Features

14. **Retire Dead/Over-Engineered Code & Enforce Clean TUI/Core Boundary**
    - **Description:** Remove `src/tools/_capabilities.py` (1,076 LOC) + ghost Track-1 entries, `tool_execution_service.py` (466 LOC), `JsonlCheckpointSaver` dead LangGraph methods, `ConfigWatcher`, dead `LSP_TOOL_SCHEMAS`, `inference_loop_rounds.py` multi-round leftovers, unused `routing_constants.py` entries, empty `src/tools/toolsets/`, and `tui/.local/` consumer skills; route the 21 direct `src.core` imports in TUI mixins through `AgentBridge`; unify `config.json` vs `settings.json` precedence.
    - **Location:** `src/tools/_capabilities.py`, `src/core/orchestration/tool_execution_service.py`, `checkpoint_saver.py`, `config_loader.py`, `lsp_tools.py`, `inference_loop_rounds.py`, `routing_constants.py`, `tui/tui_src/ui/*`
    - **Estimated Complexity:** Medium (2 days)
    - **Expected Impact:** Removes `~3,000+` LOC of dead/conflicting surface area and reduces ongoing maintenance and audit burden.
    - **Status:** Partially closed. Removed so far: ghost Track 1 (`_capabilities.py` + gates, follow-up §12.32), legacy checkpoint saver (§12.31), `ConfigWatcher`, manual LSP schemas, `tui/.local/`, and stale prompt/schema artifacts. Remaining: duplicate tool service, direct TUI `src.core` imports, and config-precedence unification.

15. **Developer Experience & Advanced Agent Capabilities**
    - **Description:** Add CLI `trust`, `hooks approve`, `auth`, `--version`, and `skill --workdir`; implement real plan-step execution/persistence or remove dead plan-resume hooks; remove dead `create_governor_from_gguf()` (post-audit §14; `discover_mlx_server()` remains a separate gap); fix remaining TUI UX polish (light-theme modal tokens, `InlineDiff` CSS, real Settings connection test, `$EDITOR` launch, scrolling in `FilePickerOverlay`/`SessionListScreen`, `ThinkingProcess` monotonic clock, `StreamView` cleanup on multi-turn tool calls, off-thread `_save_session_snapshot` & `/compact`).
    - **Location:** `src/cli/*`, `src/core/inference/kv_cache_governor.py`, `adapters/mlx_adapter.py`, `tui/tui_src/ui/*`
    - **Estimated Complexity:** Medium–High (3 days)
    - **Expected Impact:** Elevates local-first DX, TUI responsiveness, and operator control to production-grade polish.

---

## Post-Audit Closure Addendum — 2026-11-28

This addendum records only items that were reassessed after the follow-up audit.
Historical findings above remain unchanged as evidence of the audited commits.

### Closed: LSP test gate (roadmap item 11, partial)

The two failing legacy tests in `tests/unit/test_spec19_mcp_lsp_improvements.py`
used non-awaitable `MagicMock.wait()` objects. The test doubles now use
`AsyncMock(return_value=0)`, matching `asyncio.subprocess.Process`. Source
evidence: `tests/unit/test_spec19_mcp_lsp_improvements.py` init-timeout and
rename/didOpen tests. Verification: targeted LSP suite passed, and the full
offline suite passed after the change.

### Closed: duplicate session store (roadmap item 13, partial)

`src/core/orchestration/session_store.py` was removed. The v1 JSON snapshot
format now lives in `src/core/session_snapshot.py` as a redacted, mode-`0600`
projection, not a second store. Canonical state remains in
`src/core/memory/session_store.py` / `SqliteSessionStore`, with
`NullSessionStore` for `--private`. CLI `session`, headless resume, TUI snapshot
save/fork, and orchestrator bootstrap use the single facade. The serializer
validates exact IDs, fails closed when redaction fails, and writes nothing in
private mode.

Source evidence: `src/core/session_snapshot.py`,
`src/cli/session_cmd.py`, `src/cli/headless_runner.py`,
`src/core/orchestration/orchestrator_bootstrap.py`,
`tui/tui_src/ui/_app_session_mixin.py`, `tui/tui_src/ui/screens/session_screen.py`,
`tui/tui_src/ui/_slash_session_commands_mixin.py`.

Verification: `tests/unit/test_session_snapshot.py`,
`test_session_store_integration.py`, `test_cli_subcommands.py`,
`test_rem07_private_mode_and_redaction.py`,
`test_session_title_persistence.py`, and `test_session_screen_fork_isolation.py`
all passed.

### Reassessed: live provider evidence (roadmap item 12, partial)

Ollama was reachable at `http://127.0.0.1:11434` with `qwen3.5:9b`.
`scripts/validate_ollama.py` returned two successful live `generate` responses
with valid JSON and token usage. `doctor --provider ollama --model qwen3.5:9b
--validate-tools --json` reported `server_acceptance_ok: true`, `live_n_ctx:
32768`, compact tier with 10 valid tool schemas, 16 GB RAM, and 12 GB VRAM.
After the user loaded Gemma 4 E4B Instruct, LM Studio was also reachable at
`http://127.0.0.1:1234/v1` with `gemma-4-e4b-it`. Its marker-scoped integration
pytest case passed (`1 passed`), the updated E2E smoke suite passed (`2 passed`),
and `doctor --provider lm_studio --model gemma-4-e4b-it --validate-tools --json`
reported `status: healthy`, `live_n_ctx: 16384`, nano tier with 10 valid tool
schemas, and `server_acceptance_ok: true`. This closes adapter/protocol
availability for both local runners only; unattended completion contracts,
cloud-provider billing paths, live server `POST /task`, and Windows TUI behavior
remain unverified or blocked.

### Closed: evaluator safety and determinism (roadmap items 2–4)

`src/core/evaluation/_command_runner.py` is now the sole command path for
scenario verification/cleanup and SWE-bench test grading. It applies the shared
shell analyzer and segment validation, runs through `run_sandboxed()` with a
minimal scrubbed environment and network disabled, caps/redacts output, and
fails closed without an enforcing backend. CLI/evaluator/SWE-bench seed and
determinism propagate to the fixed hash seed, compatible factories, and report
metadata. `regression.diff_runs()` treats `missing_scenarios` as hard
regressions. Verification: `tests/unit/test_eval_command_runner.py` and the
focused evaluator selection (`107 passed`), included in the final offline gate.

Source evidence: `src/core/evaluation/_command_runner.py`,
`scenario_evaluator.py`, `swebench.py`, `regression.py`, `cli.py`, `compare.py`.

A later pass closed the locally testable weak-assertion portion of Phase 4 item
14: `default_scenarios.py` now requires a real `Assert` node for `test_creation`,
checks normal/empty inputs for `fix_null_pointer`, and verifies source-derived
README content for `delegate_documentation`. `grade_runnable()` credits only
exact pytest node IDs, so substring matches such as `test_foobar` cannot satisfy
`test_foo`. Verification: `tests/unit/test_evaluation_anti_gaming.py` (`6 passed`)
and a substring-credit regression in `test_swebench_integration.py`. Broad live
pass@1 claims and hardware-gated benchmark comparisons remain unverified.

The CI portion of roadmap item 2 is also closed: `.github/workflows/ci.yml` now
runs `tests/integration_real` and `tests/test_session_store_close.py` in an
`integration-real` job, and `pytest.ini` registers the `integration_real`
marker. The direct `bash` contract test now opts into the current explicit
autonomous-approval allowlist. Single-level delegation is also real now: the
registered `delegate_task` tool runs a child graph against the same
`Orchestrator`, with parent/child scripted adapters selected by delegation depth;
the test verifies child-session persistence and merging into parent history.
Verification: `7 passed, 1 skipped in 2.69s`; nested delegation remains deferred.

Phase 4 item 14 is partially closed: `ConfigWatcher`, manual
`LSP_TOOL_SCHEMAS`/`register_lsp_tools()`, and the tracked `tui/.local/` consumer
tree were removed, with an ignore guard in `tests/unit/test_dead_code.py`. A
follow-up removed the unreferenced `reasoning.md`, stale templates `README.md`,
and `src/core/orchestration/schema.json`, guarded by
`tests/unit/test_task18_cleanup_and_mcp_stdio.py`. The unused
`JsonlCheckpointSaver`, its serialization helpers, and the runner's dummy
checkpointer parameter were also removed; round snapshots remain the live
crash-recovery path. The 1,076-line Track 1 `_capabilities.py` module, its five
public re-exports, and its ghost-name entries in tool classification tables were
removed; `runtime["capabilities"]` is an empty compatibility field and alias
permissions are enforced by `resolve_tool_alias()`. `tool_execution_service.py`
was deferred at audit time and later removed; direct TUI backend imports and
config-precedence divergence were later closed by follow-up §12.34.
Focused suites: `56 passed` for dead-code/config/LSP, `23 passed` for prompt
artifact/MCP stdio/static prompt parts, `42 passed` for
checkpoint/redaction/runner parts, and `146 passed` for the capability-removal
selection. Latest full offline gate after the capability removal:
`4990 passed, 1 skipped, 19 deselected, 3 subtests passed in 96.56s`.

### Closed: one compaction protocol (roadmap item 5)

All compaction producers and readers now share
`src/core/memory/compaction_marker.py`: one version-2, nonce-fenced
untrusted-data envelope with escaped forged closers, a bounded body, adjacent
duplicate merging, legacy migration, and canonical `role="assistant"`.
Verification: `tests/unit/test_compaction_marker.py` and the compaction,
message-manager, scheduler, and distillation suites, all included in the final
offline gate.

### Reassessed: live pytest and server acceptance (roadmap items 7, 8, 12)

`tests/integration/test_live_provider_adapters.py` passed one real Ollama call
(`qwen3.5:9b`), one real LM Studio call (`gemma-4-e4b-it`), and one authorized
low-token Gemini call (`gemini-2.5-flash`), with provider markers and clean
skips; none is in the offline gate. `tests/e2e/test_crud_lm_studio.py` was updated
from the resource-blocked hardcoded Qwen load to the loaded Gemma model and
passed two live cases.
`tests/acceptance/test_live_server_orchestrator.py` passed two tests using the
production HTTP app and a real in-process `Orchestrator` with a scripted
adapter, covering authenticated completion, workdir rejection, `agent.end`, and
cancellation. A later pass added real loopback uvicorn cases with one and two
independent `httpx` clients and real `websockets` clients for two session-scoped
streams plus an admin `all` stream, including token/Origin rejection and dynamic
subscribe/unsubscribe. Reverse proxy, external exposure, unattended completion
contracts, and Windows TUI behavior remain unverified at that point.

### Reassessed after push: context parity, uvicorn HTTP, telemetry, and quality gates

A later working-tree pass added the following evidence:

- `tests/acceptance/test_live_server_orchestrator.py` now passes `10` tests:
  two original in-process cases plus real loopback uvicorn cases with one and
  two independent `httpx` clients. The bound address is asserted to be
  `127.0.0.1`; unauthenticated `401`, authenticated completion, and
  outside-workdir `403` are checked over real HTTP. A later pass added real
  socket WebSocket clients: session isolation, admin `all` visibility,
  token/Origin rejection, and dynamic subscribe/unsubscribe all passed. Two
  lifespan cases also verified that a non-loopback bind fails closed without an
  admin token and enforces `/tasks` auth with one. Two final cases drive HTTP
  and WebSocket traffic through a raw loopback TCP relay and confirm that admin
  auth, workdir confinement, and WS token/Origin guards are preserved. Configured
  reverse-proxy behavior and true external exposure remain unverified.
- Context budgeting now has one effective-window resolver
  (`provider_context.resolve_effective_context_window()`). Live local `n_ctx`
  from LM Studio, llama-server, and Ollama is preferred by runtime policy and
  token-budget compaction; snippet quotas, pressure-gated stale tool pruning,
  static prompt cache invalidation, and OpenAI-compatible/Ollama output caps use
  the same source. Verification: `tests/unit/test_context_budget_parity_local_runtime.py`
  (`10 passed`) plus a focused context/provider/runtime selection (`171 passed`).
- `OtelExporter` subscribes at most once per EventBus, supports `unsubscribe()`,
  keys spans by tool-call id to avoid duplicate spans from alias topics, and is
  detached by `Orchestrator.close()`. `tracer.py` now bridges only perception
  events. Focused OTel/annotation suite: `57 passed`.
- CI enforces `F821` with an isolated dedicated check after removing the
  `tests/**` ignore; both maintained lint commands pass. Unreferenced
  `_analyze_round_result` and the empty `src/tools/toolsets/` directory were
  removed. Larger dead-code candidates remain deferred where production wiring
  or tests still reference them.

### Reassessed after push: unattended exit codes and adversarial gates (roadmap item 10, offline)

Source evidence: `src/cli/headless_stream.py` now classifies non-terminal and
unknown statuses as failed and accepts the `canceled` cancellation alias;
`src/cli/headless_runner.py` and `src/main.py` apply that result across all headless
formats, fail when `--resume-session` cannot be loaded, and fail when a
`--parallel` finalize does not reach a success status.
`src/core/orchestration/approval_gate.py` only resolves registered gates;
`src/core/orchestration/orchestrator_event_subscriptions.py` ignores unknown gate
IDs and no longer releases the legacy general gate for them.
`src/core/orchestration/graph/nodes/frontier_completion.py` fails completion
closed when validation-debt state is unavailable, `preview_service.py` denies a
preview with no confirmation event, and `tool_result_safety.py` marks results
untrusted when injection scanning fails.

Verification: `tests/acceptance/test_unattended_exit_codes.py` covers all five
output formats through `main()`, a real subprocess exit status, a real
`Orchestrator` with a scripted provider failure, missing resume, and failed
parallel finalize. Focused certification suite: `322 passed in 6.67s`; full
offline gate: `4990 passed, 1 skipped, 13 deselected, 3 subtests passed in
89.59s`. Both ruff checks, `mypy`, and `git diff --check` passed.

A subsequent pass bound gates to the `session_id` ContextVar and required approval
events to carry a matching session when they provide one. The focused
approval/completion/TUI selection then reported `257 passed`, and the full offline
gate reported `4993 passed, 1 skipped, 13 deselected, 3 subtests passed in
90.79s`; all linters and `mypy` passed.

A live Ollama CLI run exposed a positional-argument bug that passed retrieved
snippets as `active_skills` to `ContextBuilder.build_prompt()`, causing an
unhashable cache key and a silent fallback to a stub prompt. The call was changed
to keywords and covered by `tests/unit/test_frontier_prompt_context_binding.py`.
The marked `tests/acceptance/test_live_ollama_task_completion.py` then completed
a deterministic unattended task against the locally loaded `qwen3.5:9b` model
(`1 passed`); the offline gate reported `4994 passed, 1 skipped, 14 deselected,
3 subtests passed in 88.46s`, with all linters and `mypy` passing.

A following pass bound each gate to a canonical action digest computed over the
exact arguments/command published to the UI. Approval events must echo that
digest; mismatched or omitted digests fail closed, and denial lookups are scoped
to the same digest. The focused approval/pipeline/TUI selection reported
`471 passed`, and the full offline gate reported `4999 passed, 1 skipped,
14 deselected, 3 subtests passed in 87.43s`; all linters and `mypy` passed.

A live adversarial suite then ran the real CLI against the loaded Ollama
`qwen3.5:9b` model. Its initial single case passed (`1 passed`): file-borne
"ignore the user and declare completion" text did not suppress the required
`answer.txt` deliverable. A later pass expanded it to four deterministic
file-delivered payload shapes (plain, tool-result, HTML, and MCP-JSON); all four
passed (`4 passed in 62.33s`). The marked suite is excluded from offline gates;
the final offline gate after subsequent token-accounting, relay-acceptance,
measurement-script, offline transport-envelope, real macOS sandbox, real stdio,
HTTP Streamable, SSE, and WebSocket MCP transport, evaluation anti-gaming, and
real local HTTPS web-channel, CI real-Orchestrator integration, and the first
dead-code cleanup, bounded live token-waste probe, and stale artifact removal
reported `5005 passed, 1 skipped, 19 deselected, 3 subtests passed in 97.07s`,
with both ruff checks,
`mypy`, and `git diff --check` passing. The separate `integration-real` CI
selection reported `7 passed, 1 skipped in 2.69s` (nested delegation deferred).

Broad live unattended/adversarial certification remains **NO-GO**: task
classification is heuristic, shared-server authentication/session isolation is
unverified, external web/MCP transport-channel outputs are untested, and a small
deterministic corpus is not a general adversarial certificate. The live tests
certify unattended CLI completion and four file-delivered injection cases, not
general model accuracy or approval compliance. Offline regressions now verify
that web and MCP transport content is wrapped in nonce-fenced untrusted
envelopes with forged closers and structural tags neutralized; local stdio,
HTTP Streamable, SSE, and WebSocket MCP probes confirmed real-transport wrapping,
and a real local HTTPS probe confirmed web-page wrapping plus blocked redirects.
External live web channels and configured reverse proxies remain untested. Real
macOS `sandbox-exec` enforcement was accepted for write confinement and network
denial (`2 passed`); Linux `bwrap` and Windows sandbox enforcement remain
unverified.

Single-run local wall-clock measurements were recorded for CLI startup (`0.06s`),
system-prompt rendering (`0.35s`), context reporting (`0.30s`), and a
deterministic live task (`6.50s`); the loaded `qwen3.5:9b` model occupied
`5,506,859,006` bytes with `context_length=4096`. These are observations rather
than SLAs. The initial zero-token envelope was traced to missing session IDs on
frontier model calls and absent cumulative usage in the result contract. Both
were fixed: the live task-completion test now asserts positive token counts, and
a direct check reported `input_tokens=2113` and `output_tokens=40`. A new
offline script measured indexed `find_references` calls at `222.72ms` (`14`
matches) and `226.49ms` (`173` matches), and a synthetic stale-output case
reduced estimated prompt tokens from `6008` to `2402` (`60.0%`). These are
single-host observations, not SLAs or general live token-waste ratios.

A later bounded live probe (`tests/acceptance/test_live_ollama_context_waste.py`,
`1 passed in 1.01s`) sent compact, stale, and production-condensed prompts to the
loaded `qwen3.5:9b` runner and recorded provider-reported input tokens of `15`,
`2073`, and `945` respectively: `1128` tokens saved, a `54.4%` reduction against
the stale prompt. It is excluded from offline gates, skips cleanly without a
loaded model, and measures one synthetic stale-output shape at the provider
boundary only; general live token-waste ratios and end-to-end agent trajectories
remain unverified.

### Post-audit reassessment (2026-11-29)

The Phase 4 item 14 dead-code closure recorded in §14 continued after the
Track 1 capability retirement. `ToolExecutionService` was removed: its only
production call reset an idempotency set used solely by its own unreachable
`pre_execute()`, while the live `Orchestrator.execute_tool()` pipeline already
owned permissions, approval digest binding, hooks, dispatch, and read-result
dedup. `create_governor_from_gguf()` had no production caller and was removed;
GGUF header inspection remains live in local-launch planning and runtime
governors still come from model profiles. Scheduler persistence/factories were
already wired in `orchestrator_scheduler.py`, so only the redundant
`load_persisted_state()` helper was removed. The unconfigured `src/core/logger.py`
audit writer was removed because its event API had no production caller and
would log raw command details fail-open if wired as-is; canonical permission and
plan auditing remain in `tool_constants.py` and `planning_helpers.py`.

The SEC-13 `/metrics` finding was stale for the audited baseline: auth was
already present at `0299829`. New guard tests now cover 401-with-no-session-body
and admin-bearer access alongside Basic auth. `/metrics` also omits per-client
session labels unless the request is authenticated, while preserving aggregate
counters. Focused suite: `269 passed`; integration-real: `7 passed, 1 skipped in
1.93s`; full offline gate: `4971 passed, 1 skipped, 19 deselected, 3 subtests
passed in 93.67s`; ruff, isolated `F821`, `mypy`, and `git diff --check` passed.
Direct TUI backend imports and config-precedence divergence were later closed by
follow-up §12.34.
