# CodingAgent System Engineering Specification (`docs/SPEC.md`)

**Status:** Normative System Specification  
**Applies To:** All changes in `src/`, `tui/`, `tests/`, `.github/`, and configuration manifests (`src/config/`).  
**Companion Documents:**
- [`AGENTS.md`](../AGENTS.md) (Contributor Rules & Development Commands)
- [`ARCHITECTURE.md`](../ARCHITECTURE.md) (Runtime Overview)
- [`docs/audit/2026-12-10-full-engineering-audit.md`](audit/2026-12-10-full-engineering-audit.md) (Full-Repository Audit)
- [`docs/TASKLIST.md`](TASKLIST.md) (Detailed Remediation & Gap-Closure Tasklist)

---

## 1. Normative Precedence & Change Enforcement Rules

1. **Mandatory Compliance:** Every pull request, refactor, bug fix, or new feature MUST satisfy all **MUST** / **MUST NOT** invariants in this specification alongside [`AGENTS.md`](../AGENTS.md).
2. **Fail-Closed Default:** Whenever a permission check, workspace boundary, trust verification, sandbox backend, contract validation, or config resolution fails unexpectedly, execution **MUST fail closed** (deny/abort with structured error). Catching broad exceptions to return `None` / `True` / raw host fallback is prohibited in security gates.
3. **Hermetic & Behavioral Verification:**
   - Every behavioral change MUST include focused regression tests exercising the **live dispatch path** (not bypassing `Orchestrator.execute_tool()`, `AgentRunner` node boundaries, or Textual message posting).
   - Unit and mock-integration tests MUST NOT require live LLM providers or bypass sandbox enforcement globally in shared fixtures.
   - Any change affecting system boundaries, runtime paths, CLI commands, or security contracts MUST update [`ARCHITECTURE.md`](../ARCHITECTURE.md) and [`README.md`](../README.md) in the same change set.

---

## 2. Entrypoints, CLI & Workspace Trust Specification

### 2.1 Strict Entry Boundary (`src/main.py`)
- `src/main.py` MUST remain the strict CLI/dispatch boundary. Core packages under `src/core/` and `src/tools/` MUST NOT import modules from `tui/`. TUI presentation modules MUST NOT import `src.core`, `src.tools`, `src.inference`, or `src.cli` directly or dynamically load those backends; only explicitly allowlisted bridge implementation modules MAY do so, and static/dynamic boundary tests MUST enforce the allowlist.
- CLI argument parsing (`_parse_args`) MUST reject unrecognized flags cleanly (`parse_args()`) rather than silently discarding typos on security flags (`--permission-mode`, `--untrusted`, `--sandbox-level`, `--deny-tool`).
- When launching the TUI, `src/main.py` MUST pass `--workdir`, `--trusted` / `--untrusted`, and `--plugin-dir` directly into `AgentApp.__init__(...)` before `AgentBridge` or `Orchestrator` is constructed.
- Headless structured outputs (`--output-format json | raw | stream | stream-json`, `--output text | json | stream-json`) MUST keep `stdout` strictly machine-readable and secret-redacted across all formats and error paths: diagnostic/info logs (`GUILogger` and adapter warnings) MUST be redacted and write to `sys.stderr`, never `stdout`. `--output stream-json` MUST omit raw secrets and raw tool bodies from NDJSON lifecycle events, terminate with an authoritative `{type: "result", status, result, usage}` envelope, and exit `0` strictly when `status == "complete"`.
- `--private` (`CODINGAGENT_PRIVATE=1`) MUST disable SQLite session writes, snapshot/memory persistence, `execution_trace.json`, and `timings.json` disk artifacts while permitting normal workspace file edits.
- `--parallel` MUST isolate work inside a timestamped temporary git worktree, locally squash-merge on exit without ever auto-pushing, and prompt `[a]bort / [l]eave / [h]elp` on merge conflict.
- Cross-model switches (`/model`, `/provider`, or CLI override on `--resume`) MUST normalize conversation history via `history_normalizer.py` (flattening native tool calls/results into labeled text blocks and stripping provider-specific reasoning signatures/IDs).
- Model escalation MUST be disabled by default and require an explicit target provider+model plus confirmation from a trusted source (`cli`, `tui`, `user_config`). It MUST be capped at one use per run (never double-consumed across CLI and loop entrypoints), MUST NOT be inferred from credentials or fallback availability, MUST NOT be a graph node or model-callable tool, and MUST NOT persist a new default. Workspace config keys MUST NOT enable or configure escalation. Reasons MUST be redacted and approval digests MUST bind run, session, and target.
- `codingagent` invoked with `--output-format json` without `--task` and without piped stdin MUST fail fast with a structured JSON error rather than blocking indefinitely on `stdin.read()`.

### 2.2 Workspace Configuration & Trust Boundary
- Workspace-local configuration under `<workdir>/.codingAgent/` (`config.json`, `config.local.json`, `settings.json`, `settings.local.json`, `hooks.json`, `hooks/`, `.mcp.json`, `checkpoints/`) is **untrusted input**.
- **Trust Gate Invariant:** Unless `is_trusted(orchestrator)` is explicitly `True`:
  1. Workspace config/settings MUST NOT escalate `PermissionLevel` (e.g., `permissionMode: "allow"`), inject/override active providers or endpoints, or enable `hooks_enabled` / `.codingAgent/hooks/*` execution (`ToolHookRunner`).
  2. Workspace MCP servers MUST require explicit user trust confirmation across **all transports** (`stdio`, `http`, `sse`, `ws`), never only `stdio`. TUI `/mcp add` MUST show a trust-and-add confirmation before writing config (never bypassed by `--yes`); headless MCP setup mutations MUST fail closed without an explicit `--yes`.
- MCP configuration MUST resolve from one canonical shape: `mcp.servers` as a list or map, with `mcpServers` aliases and workspace `.mcp.json` imported through the same resolver; `${workspaceFolder}` MAY be interpolated. Provenance MUST come from the config path, never from a self-tagged `source` or `trusted` field, and a workspace entry MUST NOT re-enable a globally disabled server, clear a global read-only annotation, or widen a global tool allowlist.
- MCP setup and diagnostics MUST persist and print secret references only as environment-variable or header *names*; values MUST NOT be written to config, status output, traces, logs, or exports.
- Project configuration schemas (`config.json` vs `settings.json`) MUST resolve from one documented precedence chain: bundled defaults, user config, workspace `config.json`, workspace `config.local.json`, workspace `settings.json`, then workspace `settings.local.json` (later layers win). Callers MUST filter that chain instead of deriving paths independently; `codingagent init` MUST NOT scaffold dead/unread keys (`autonomous`, `permission_mode`, `sandbox_level`) unless wired into startup resolution, and `--validate-config` MUST validate the active config files.
- `CODINGAGENT_CONTEXT_DIR` MUST be validated as a single relative directory name (rejecting `/`, `\`, `..`, and empty strings).
- Credential persistence (`UserPrefs`, OAuth caches) MUST enforce `0o600` file permissions on temporary files *before* atomic move/replace and MUST surface write failures instead of swallowing exceptions.

---

## 3. Canonical Graph & Orchestration State Specification

### 3.1 Canonical Pipeline Topology & Reducer Safety (`src/core/orchestration/runner.py`, `graph/`)
- All model-tier executions MUST run on the canonical 6-stage native async `AgentRunner` pipeline (`initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`) constructed by [`builder.py`](../src/core/orchestration/graph/builder.py) and executed by [`runner.py`](../src/core/orchestration/runner.py).
- **Explicit State Spec Declaration:** Every state key read or written between stages (including `_verified_file_hashes`) MUST be declared in `_AgentStateSpec` ([`state.py`](../src/core/orchestration/graph/state.py)) and validated under `NodeOutputSchema` ([`state_schemas.py`](../src/core/orchestration/graph/state_schemas.py)) with strict mode enabled (`CODINGAGENT_STATE_SCHEMAS_STRICT=1`).
- **`merge_or_replace_list` Reducer Rule:** Any stage returning a `history` update MUST return either:
  - strictly the new **delta** slice (`history[initial_len:]`), **or**
  - the full list explicitly wrapped via `replace_state_list(...)`.
  Returning an unwrapped full `list` of prior + new history is forbidden (causes $O(2^k)$ exponential history duplication).

### 3.2 Loop Termination, Cancellation & Routing Invariants
- **Bounded Execution:** Cumulative `run["turns"]` MUST count monotonically across re-entries (`agent_loop` MUST subtract `state["run"]["turns"]` from `effective_max_turns`), and `max_tool_calls` MUST honor `runtime_policy["tool_limit"]`.
- **No Infinite Self-Loops:** When `tool_call_count >= max_tool_calls` or when `_call_llm_for_turn` raises a non-recoverable LLM/connection error, `frontier_loop_node` MUST record explicit failure metadata (`errors`, `run["outcome"] = "failed"` / `"complete"`), and `route_after_agent_loop` MUST NOT route back to `agent_loop`.
- **Flag Reset Hygiene:** Transient exit flags (`replan_required`, `action_failed`) MUST be explicitly reset (`None` / `False`) on clean recovery turns in `build_exit_result()` so stale flags cannot hijack later verified/completed routing.
- **Cooperative Cancellation:** `frontier_loop_node` MUST check `cancel_event.is_set()` before every LLM call and between tool execution waves. Any cancellation detected in `agent_loop` or `verification_node` MUST set `run["status"] = "cancelled"` and `run["outcome"] = "cancelled"`, routing exclusively to `finalize` (rolling back open snapshots) and NEVER re-entering `agent_loop`.

### 3.3 Approval, Plan Mode & Checkpointing Invariants
- **Plan Mode Completeness:** `PlanMode.BLOCKED_TOOLS` MUST block **all** mutating/exec tools (`PermissionKind.WRITE_FILE`, `EXECUTE_BASH`, `GIT_WRITE`, `LSP_WRITE`, including `edit_file_atomic`, `multiedit`, `rename_file`, `create_directory`, `bash`, `git_commit`).
- **Batch Integrity on Suspension:** Blocking for approval during a multi-tool assistant turn MUST NOT discard sibling tool calls or mismatch `tool_call_id`s upon resumption.
- **Digest & Scope Isolation:** `approval_node` MUST require a non-empty `digest` match against the exact action being resumed and MUST NOT allow an earlier `plan_mode_approved=True` flag to auto-approve subsequent file diff previews (`preview_confirmed`). Session-bound approval gates MUST reject empty or mismatched `session_id` resolutions.
- **File Preview Scope:** When confirmation is required, `write_file` and `edit_file_atomic` MUST use a unique pending review request, reject writes with no responder or no approval, and MUST NOT change the reviewed content via a post-write formatter.
- **Stale Path Reviews:** Required delete/rename reviews MUST reject a changed source or occupied rename destination at commit revalidation. Required diff views MUST render the full bounded backend preview and disclose truncation and redaction.
- **Safe Checkpointing:** `checkpoint_saver.py` MUST serialize/deserialize using JSON + fail-closed `redact_data` schema validation; `pickle` deserialization on workspace files is prohibited. Cancelled or terminal runs MUST be purged/quarantined so stale `task` / `run` state never overwrites a new prompt.

### 3.4 Verification & Transaction Settlement Invariants
- **Deletion Verification:** Confirming `delete_file` removal in `verification_node` MUST set `"verification_passed": True`, structured `"verification"` evidence, and terminal `run` status so `finalize_node` commits instead of rolling back valid deletions.
- **Transaction Snapshot Lifecycle:** `begin_step_transaction` -> `capture_preimages` (`exists=False` for new paths) -> `commit_step` / `rollback_step` MUST share consistent snapshot keys. A supported tracked write MUST NOT dispatch if any declared preimage cannot be recorded. Journal persistence MUST be atomic outside private mode; later capture failures MUST NOT replace earlier preimages.
- **Directory Creation:** `create_directory` MUST record absent parent directories before dispatch. Rollback MUST remove these entries only when empty and report unexpected residual contents rather than recursively deleting them.
- **Failed Settlement Visibility:** A rollback MUST be reported as `rolled_back` only when the transaction manager returns `ok is True`; on failure the snapshot MUST stay open and `finalize` MUST mark the run failed (even when cancellation was requested), set `settlement="rollback_failed"`, and attach a bounded, secret-redacted residual-file manifest to errors and the quality report. The snapshot identity and residual paths MUST be persisted in the canonical SQLite error table, survive task reset and process restart, and be readable only through a redacted `codingagent session errors` projection; the record is operator recovery metadata, not a claim that disk state was restored.
- **Exceptional Run Exit:** An unexpected graph exception or worker failure MUST settle the open step before returning a terminal receipt. The exception handler MUST NOT rerun the graph or issue a model request. The normal rollback failure contract also applies to this path.
- **Verification Security Precedence:** `.codingagent/verify.yaml` tampering and allowlist validation MUST execute *before* any non-code asset bypass heuristic, and relative modified paths MUST resolve against `working_dir` (never process `cwd`).
- **Lifecycle Resource Cleanup:** `Orchestrator` shutdown hooks (`atexit`) MUST hold `weakref.ref(orch)` (and unregister on `close()`), never strong references; `MessageManager` mutations MUST hold `_msg_mgr_lock` and sync native `tool_calls`/`tool_call_id`/`name` cleanly after compaction.

---

## 4. Tool System, Execution Pipeline & Sandbox Specification

### 4.1 Single Tool Registry & Schema Contract
- `example_registry()` and `ToolRegistry` MUST expose one unified contract preserving `ToolDefinition` metadata (`__tool_meta__`), `schema_visibility`, `PermissionKind`, and wrapper unwrapping (`inspect.unwrap`).
- `ToolRegistry.call()` MUST route through `Orchestrator.execute_tool()` and fail closed (raising `RuntimeError`) if orchestrator/pipeline setup fails.
- Every model-facing tool in `compact-flat` / `standard-flat` / `frontier-flat` MUST declare explicit typed parameters without `**kwargs` (preserving `"additionalProperties": False`), and `to_openai_schema()` MUST inspect `typing.get_origin` / `typing.get_args` rather than string matching.
- Pre-execution input contracts and post-execution `ToolResult` output contracts MUST align with tool signatures and normalized outputs (`grep`, `generate_patch`, etc.); auto-corrected tool names from `preflight_check_impl` MUST propagate to all downstream guards and dispatch.

### 4.2 File Safety & Pre-Write Guardrail Parity
All mutating file/LSP/Git tools (`write_file`, `edit_file`, `edit_file_atomic`, `edit_by_line_range`, `multiedit`, `edit_code_block`, `apply_patch`, `delete_file`, `rename_file`, `create_directory`, `lsp_rename`, `git_restore`) MUST enforce in order:
1. `check_file_safety()` lexical + `os.path.realpath()` check blocking `.git` internals (`git_internals_protected`), secret files (while keeping `.env.example`/`.sample`/`.template` and `*.pub` readable), dangling symlink writes (`dangling_symlink_protected`), and multi-hardlink regular files (`st_nlink > 1`, `multi_link_file_protected`).
2. `safe_resolve(path, workdir)` confinement (`Path.cwd()` MUST NOT substitute for `workdir`).
3. `WorkspaceGuard` check (exact basename / path-boundary suffix matching, never unanchored `.endswith()`).
4. `_check_project_deny_write` check (normalized relative to resolved `workdir`).
5. `check_read_before_write` (resolving against `workdir`; a Context-Aware Read Guard preview MUST NOT satisfy full-file overwrite).
6. Binary & UTF-8 text validation before textual edits (rejecting `\x00` or invalid UTF-8 cleanly; storing binary snapshots losslessly without `errors="replace"` corruption on rollback).
7. Atomic writes via `mkstemp` + `os.replace` (`_atomic_write`).

### 4.3 Shell Security, Sandboxing & Network Isolation
- `_check_workdir_confinement()` MUST NOT exempt `bash` or `run_tests` from `PermissionPolicy` / `PermissionLevel` gating.
- `PreToolUse` hooks MUST run strictly after `PermissionPolicy` / permission gating (never escalating a `deny`/`ask` verdict), and project `.codingAgent/hooks*` files require SHA-256 trust confirmation in live runs.
- Read-only / untrusted-ingestion roles (`scout`, `analyst`, `explore`, `researcher`, `planner`, `strategic`) MUST fail closed via `assert_lethal_trifecta_isolated()` if any mutating tool is admitted.
- Shell analysis in both `bash()` and `bash_readonly()` MUST enforce recursive interpreter/flag checks across `env`, `xargs`, `find -exec`, versioned binaries (`python3.11`), and combined short flags (`-Bc`), plus `is_secret_path` argument blocking.
- `run_sandboxed()` (`src/tools/sandbox.py`) MUST:
  1. Execute via `_run_subprocess_proc_group()` so timeouts and cancellations kill the entire process tree.
  2. Reject `sandbox_level="off"` whenever mandatory enforcement (`_REQUIRE_ENFORCEMENT` or autonomous mode) is active.
  3. Distinguish `env={}` from `env=None` and scrub sensitive environment variables (`*_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`) by default.
  4. Mask host credential directories (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.docker`, `$XDG_CONFIG_HOME/{gh,gcloud,op,sops/age}`) using SBPL last-match-wins `(deny file-read*)` or `bwrap --tmpfs`, honoring explicit `--sandbox-expose` overrides placed after the deny/tmpfs mask.
  5. Never allow callers (`lint_dispatch.py`, `verification_tools.py`, `tool_execution_pipeline.py`) to catch sandbox `RuntimeError` and fall back to unsandboxed `subprocess.run()`.
- Network tools (`web_tools.py`) and remote outbound MCP clients (`http`, `sse`, `ws`) MUST reject octal/hex/private/link-local IPs, fail closed on DNS failures, disable automatic redirects (blocking unvalidated redirects on HTTP/SSE/WS), pin validated socket peer IPs where applicable, and wrap untrusted outputs in nonce-fenced envelopes. SSE/WS MCP transports MUST require the optional `codingagent[mcp]` dependency (`aiohttp`) and fail closed with an actionable install error when it is absent.
- **Sandbox Honesty (AU-13/SEC23-H1):** A native-Windows Job-Object backend result MUST report `process_isolated=True`, `sandbox_enforced=False`, and backend `windows_job_object`; downstream `authority` MUST derive from `passed and sandbox_enforced` (never from the raw outcome), and host-enforcement predicates MUST fail closed (treat as not enforced) on any import or evaluation error. Background Windows tasks MUST spawn with the job handle kept open for the child's lifetime and released only at reap (`release_windows_background`); when the job object is available the background spawn MUST be confined, with refusal reserved for no-backend cases. The user setting `"sandbox": "optional"` (user file only, FA26-57) lets a passing check pay red->green debt without a sandbox; receipts and `authority` stay unchanged.

---

## 5. Local-First Inference, Context, Prompting & Memory Specification

### 5.1 Local Inference & Runtime Parity
- **Circuit Breaker:** `CircuitBreaker._current_state()`, `.state`, and `.is_open()` MUST remain strictly side-effect free; only `allow_request()` may transition/claim `_probe_in_flight`.
- **Streaming Error Handling:** Streaming calls (`stream=True`) MUST check HTTP status codes, run retries, and trigger auth refresh handlers (e.g., Copilot 401) *before* entering SSE parsing; HTTP 4xx/5xx errors MUST NEVER succeed as `{"ok": True, "text": ""}`. Mid-stream exceptions, provider error objects, malformed SSE data lines, and truncation before OpenAI `[DONE]` or Anthropic `message_stop` MUST produce an explicit redacted `error`, `finish_reason="error"`, and `ok:false` at the adapter-result boundary; interrupted turns MUST NOT dispatch tool calls or report partial text as a clean successful turn.
- **Stream Decoding:** SSE line parsers MUST buffer complete lines before UTF-8 decoding (preventing split multi-byte character drops), track `<think>` / `</think>` across chunk boundaries, preserve provider `thinking` deltas, and tag chunk events with the true active provider.
- **Local Runtime Context & KV Control:**
  - Local inference engines are served through the generic OpenAI-compatible adapter. Configured `num_ctx` / `context_window` / `kv_cache_quant` overrides MUST be honored via generic budgeting and routing — `effective_route` reads `num_ctx`/`context_length`/`context_window`, and the adapter consumes `num_ctx`/`kv_cache_quant` as internal keys, never as engine-native payload fields — overriding conservative 2K–4K runtime defaults. Engine-native payload forwarding (per-engine `num_ctx`→`options`, `kv_cache_quant`→`kv_bits`/`max_kv_size`, `cache_prompt`/`id_slot` hints) is retired with the per-engine adapters.
  - `KVCacheGovernor` MUST reserve realistic OS/wired-memory headroom on Apple Silicon unified memory, calibrate sparse/MoE KV memory estimates accurately, and call `reset()` after compaction.
- **Adapter Contract:** `AnthropicAdapter` MUST honor `self.base_url` and synthesize deterministic non-empty `tool_use` IDs; `OpenAICompatibleAdapter` MUST forward `timeout`/`format_json` and guard `usage is None`.

### 5.2 Prompt Hygiene, Context Budgeting & Caching
- **Verification Authority (`validation_authority.py`):** Piped POSIX validation commands executed via `bash` MUST wrap with `set -o pipefail;` when `/bin/bash` is used. Commands containing unquoted failure-masking operators (`;`, `||`, `&`) MUST be demoted to `authority="unconfirmed"` and MUST NOT clear required verification or red→green debt. Any recognized test/build command that fails before the first workspace mutation creates `red_debt` that MUST pass after the last mutation before `CompletionContract` accepts completion. Debt MAY be paid only by an observed, sandbox-enforced pass whose normalized command targets that debt; an unrelated suite, a broad suite without the named target, a command with no observable target, or an unconfined run MUST NOT pay it. A green pass counts toward debt payment only when observed with exit code 0, `authority="confirmed"`, and started at the current mutation revision; a later workspace mutation MUST invalidate prior green passes. Non-failure outcomes (skipped runs, pytest exit 5 / no tests collected, shell 126/127) MUST NOT create red debt.
- **Deterministic Loop Guards (`loop_guards.py` & `workspace_bootstrap.py`):** Turn-1 bootstrap summaries MUST be stat-only (zero subprocesses) and `<= 5` body lines. `ReadDedupCache` MUST invalidate completely on any mutating tool or `bash` invocation. Unknown tool errors MUST include closest-match hints via `difflib.get_close_matches`.
- **Single-Truth Prompts & Roles:** Every tool name, parameter signature, and state directory (`.codingAgent/`) cited in `src/core/prompts/templates/*` and `src/config/agent-brain/*` MUST match the live registered flat toolset for that tier and native tool-calling contract. Contradictory YAML-vs-JSON instructions are prohibited. CodingAgent operates as a single-agent + progressive-disclosure skills loop over the 3 canonical flat toolsets (`compact-flat`, `standard-flat`, `frontier-flat`); legacy role YAML toolsets (`analysis`/`coding`/`debug`/`planning`/`review`) and in-process subagent delegation are retired, and `get_toolset_for_role` maps exploratory roles fail-closed to `compact-flat`.
- **Prompt Cache Boundary:** `SYSTEM_PROMPT_DYNAMIC_BOUNDARY` MUST sit *after* all static blocks (identity, role, rules, `<active_skills>`, `<available_tools>`, `<output_format>`) so static tool schemas remain cached across turns.
- **Dynamic Token Budgeting:** `ContextBuilder.build_prompt()` MUST measure actual `full_system` tokens via `token_estimator` before setting `conversation_quota`, budget `ContextController` against the *post-truncation* conversation budget ordered by relevance, and preserve targeted retrieved snippets over generic head/tail summaries.
- **Model-Dependent Context Budget (`provider_context.py`):** `get_context_budget()` MUST prefer the live probed window (`set_active_context_length()`) over static config values. The pre-probe fallback MUST derive a default window from the model-type tier (`small` 32K, `medium` 128K, `large`/`frontier` 256K, nano 16K, cached per model-id) so the tier fraction yields an honest budget before the server reports `n_ctx`. The `standard`/`medium`/`large`/`frontier` tiers MUST guarantee a 100K minimum usable budget, but ONLY when the active window is at least 100K (capped at 85% of the window so output headroom survives); `nano`/`compact`/`small` MUST NOT raise the caller's floor. Small real windows MUST NEVER be over-budgeted.
- **Node-Quality Guidance:** Live turns MUST inject at most one bounded `engineering-lifecycle` phase card, selected deterministically from role/request and node handoff state, read only from the installed bundle, and placed after `SYSTEM_PROMPT_DYNAMIC_BOUNDARY`; an unknown phase, a missing bundle, or an insufficient budget MUST omit the card rather than fail or truncate it. Workspace/user skills MUST NOT shadow the card text. Advisory profiles MUST be limited to `minimal / standard / strict` from trusted sources only (workspace config MUST NOT select a profile); profile selection MUST affect only card verbosity and MUST NOT change permissions, cancellation, budgets, routing, verification verdicts, validation debt, transaction settlement, or report shape. Guidance MUST NOT affect permissions, cancellation, budgets, routing, verification verdicts, validation debt, or transaction settlement.
- **Quality Evidence Projection:** Successful run responses MUST expose only a bounded `quality_report` with normalized check outcomes, verification coverage, validation-debt status, settlement state, and modified-file count. They MUST NOT echo diagnostic text, file paths, command arguments, or raw tool output, and a model claim MUST NOT promote a skipped, failed, errored, unavailable, or unverified check to `passed`. A failed `rollback_failed` settlement is the sole exception: it MAY expose only a bounded, secret-redacted `residual_files` path manifest in `errors` and the quality report so the unsafe disk state cannot be hidden.
- **Sanitization:** Untrusted repository, tool, memory, and web inputs MUST be scanned for invisible Unicode obfuscation and escaped/delimited against XML structural boundary injection (`</task>`, `</system>`, `</available_tools>`).
- **Context-Block Hygiene (AU-14/SEC23-H2):** `TASK_STATE.md`, `TODO.md` and `preferences.md` blocks MUST pass `_sanitize_context_block()` before prompt injection: flagged content is omitted with a warning, a scan or sanitization error omits the block (fail closed), benign content is escaped against forged envelope closers/openers and secret-redacted, getters MUST NOT add label prefixes, and the min-chars floor MUST drop weak blocks.
- **Injection Watch & Untrusted-Read Envelopes (SEC23-M2/M3):** Tool results MUST be sanitized first, then run through the injection-detection note, then a separate untrusted-read envelope step (`read_file*` → `content`, `grep` → `output`, `bash` → `stdout`/`stderr`; `command` MUST NOT be wrapped), so detection warnings stay inside the envelope. Recent detections MUST force an approval gate on subsequent mutating tool calls, and a registry failure MUST fail closed to gating.

### 5.3 Memory, Indexing & LSP
- **Atomic Compaction:** `auto_compactor.compact_messages()` and `MessageManager._truncate_to_window()` MUST slice strictly on `TurnGroup` boundaries (preserving `[assistant(tool_calls), role="tool"...]`), include `tool_calls` payloads in token estimates, and bound summary growth across repeated compactions.
- **Single Compaction Protocol:** Every producer and reader (`auto_compactor`, `compaction_engine`, `distiller`, `compact_node`, inference-loop helpers, `MessageManager`, message assembly, and session projection) MUST use `src.core.memory.compaction_marker.py`. The canonical wire form MUST be a version-2, nonce-fenced untrusted-data envelope with `source="data"`, escaped forged closers, a bounded body, and canonical `role="assistant"`. Legacy marker shapes MUST be parsed as data and migrated on read; summary text MUST NOT be interpreted as instructions.
- **Single Session Store & Projection Security:** All persistent session state MUST pass through the SQLite-backed `src.core.memory.session_store` facade (or `NullSessionStore` in private mode). JSON files in the sessions directory MUST be produced only by `src.core.session_snapshot` as redacted, mode-`0600` projections for CLI/TUI listing and resume; they MUST NOT be treated as a second source of truth. The projection serializer MUST validate `session_id` (`^[A-Za-z0-9._-]{1,128}$`, rejecting `..`), load by exact ID only, fail closed when redaction fails, write zero bytes in private mode, and preserve the v1 schema for backward compatibility. Canonical SQLite queries MUST be deterministic (`ORDER BY created_at, id`) and redact secrets across error/plan/state/search surfaces.
- **Indexing & LSP Freshness:**
  - `repo_indexer.refresh_file_in_index()` MUST hold a file/thread lock during read-modify-write and retain prior valid metadata during transient syntax errors.
  - Production `SymbolGraph` queries MUST use the same repository index snapshot as symbol retrieval, without a second source scan or cache write. Explicit standalone graph rebuilds MUST use pruned `walk_language_files` and persist once per batch.
  - `LSPClient` MUST synchronize `stdin` writes, clear document versions and cached diagnostics on restart, and deliver `textDocument/didChange` and `didClose` on the loop that owns the server transport.

---

## 6. Textual UI, Bridge & Outbound MCP Specification

### 6.1 Textual UI & Bridge (`tui/tui_src/`)
- **Live Message Dispatch Invariant:** Every `@on(...)` / `on_<msg>` handler on `AgentApp` and its mixins (including `SlashCommand`) MUST be verified as registered in Textual's dispatch table (`app._get_dispatch_methods(...)`) via live `app.run_test()` `post_message` tests.
- **Markup & CSS Safety:**
  - Plain-text widgets (`Static`, `Label`, `notify`) rendering dynamic user prompts, errors, file paths, diffs, branch names, or tool output MUST set `markup=False`, use Rich `Text`, or wrap dynamic values with `rich.markup.escape(...)`.
  - Dynamic DOM widget IDs MUST be sanitized (`[a-zA-Z0-9_-]`).
  - Layout chips (`#mcp_status_chip`, `InlineDiff`) MUST define valid Textual CSS (no browser-only properties like `cursor: pointer;`) and maintain non-overlapping bounds.
- **UI-Thread Non-Blocking Invariant:** `AgentApp.__init__`, `on_mount`, `handle_start_github_device_flow`, `@` file walking (including initial cold cache), `SessionScreen` session scanning, and `git` revert MUST NOT block the UI event loop. Background log handlers (`ConsolePanel` / `InMemoryHandler`) MUST synchronize buffers with `threading.Lock` and marshal widget updates via `call_from_thread`.
- **Single-Source Bridge Contracts:**
  - `AgentBridge.publish_typed` MUST forward typed routing events (`ModelRouting`) so `LLMManager` switches adapters/models live.
  - Bash Tier-3 approval (`BashApprovalRequired`), doom-loop abort (`force_interrupt()`), and `delete_file` prompt enforcement (no TUI "Allow Always" bypass) MUST share consistent IDs and event names across Core and TUI. In autonomous mode, `bash` MUST be approved only for exact canonical commands from `--autonomous-approve-bash` / `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`; broad tool allowlists (including `*`) MUST NOT suppress a shell gate. Sole exception (TG-8): when the operator explicitly enables the permissive unattended policy (`--autonomous-permissive` / `CODINGAGENT_AUTONOMOUS_PERMISSIVE` / the TUI autonomy switches), the approval gates MUST be suppressed for every gated tool and every shell command — while the command-safety layers (Gate 1/2 analysis, denylist, git-flag safety, sandbox, workspace confinement) and audit/trace recording MUST remain in force, and the policy MUST be settable by the operator only (untrusted workspace configuration MUST NOT enable it). Approval digests MUST bind the canonical command and resolved workdir.
  - Session lifecycle (`/new`, `/fork`, `/rename`, `/sessions`, `/share` secret-redacted export, Revert `git_sha`), provider credential stores (`prefs.json` vs `providers.json`), `working_dir` propagation, and `StreamView` cleanup MUST stay synchronized without orphaned widgets or colliding IDs.
  - Bridge tool results MUST strip ANSI escape sequences and cap output size (`<= 100 KB`) before UI rendering.
  - `/mcp status` MUST read live state from `McpServerManager` when available and otherwise label output as configuration-only. Any rich `servers` event payload MUST preserve per-server status fields without copying credential, header, or environment values.

### 6.2 Outbound MCP Configuration & Tool Surface
- `create_mcp_client()` and `McpServerManager` MUST use the same transport mapping: `http` is HTTP Streamable; `sse` and `ws` are explicit alternatives. Unsupported or unknown transports and config keys MUST fail closed.
- MCP tools MUST be model-visible as `mcp__<server>__<tool>` with collision-safe suffixes that never shadow built-ins. Historical `<server>/<tool>` keys MUST remain executable aliases but MUST NOT be advertised in model-facing schemas.
- Exposure (`direct`, `deferred`, `codemode`, `hidden`), explicit tool allowlists, and read-only annotations MUST be stamped on live registrations. Unknown or hidden MCP tools MUST stay registered but absent from the model-facing schema. Visible MCP tools MUST be capped per policy tier (2/3/6/10 for `nano`/`compact`/`standard`/`frontier`) inside the same global tool-schema budget used by built-ins.
- **Global Schema Budget:** The live flat-toolset selector MUST apply both the configured tool count and the deterministic serialized-size budget. Unavailable policy MUST NOT expose the unfiltered registry, and size enforcement MUST NOT emit partial schema definitions.
- `McpServerManager.status_snapshot()` and every CLI/TUI status renderer MUST expose only redacted per-server fields (`name`, `status`, `connected`, `needs_auth`, `tool_count`, `error`). The headless CLI holds no live manager and MUST say so when `--live` is requested.
- *(Note: The former HTTP/WebSocket server `src/server/`, background scheduler `src/core/scheduler/`, inbound stdio MCP server, and OpenTelemetry exporter `src/core/telemetry/` have been retired.)*

---

## 7. Evaluation, Diagnostics & Testing Specification

- **Diagnostics & Redaction Alignment:** `GUILogger` (`src/core/logger.py`), `change_log.jsonl`, `checkpoint_saver.py`, `execution_trace.json`, and `task_receipt.py` MUST redact secrets fail-closed before emitting to `stderr`, EventBus, SQLite, or workspace files.
- **Stdlib & TUI Log Redaction (SEC23-M6/M7):** The stdlib root handler installed by `main()` (`install_stdlib_handler()`) and the TUI `FileHandler`/`InMemoryHandler` MUST run a redacting filter over `record.msg` and string `record.args`, failing closed with a placeholder when redaction is unavailable. TUI presentation modules MUST obtain redaction only through the bridge-owned `load_redaction_module()` (via `_redaction_loader`), never `importlib` directly, and ask-user questions, bridge exception strings, and chat error paths MUST be pre-redacted before logging.
- **Evaluation Ground Truth:**
  - `ScenarioEvaluator` MUST validate behaviors via executable `test_command` / AST / test assertions rather than trivial keyword substrings, record uncaught agent exceptions as `"error"` (never `"pass"`), always call `agent.close()` in `finally:`, and fail `regression.py` when baseline scenarios are missing. Dropped baseline scenarios MUST be hard regressions in `diff_runs()`.
  - `swebench.py` MUST exclude `.codingAgent/` artifacts from generated patches, parse JSON-encoded `FAIL_TO_PASS`/`PASS_TO_PASS` lists reliably, use `pytest -v -rA` (or JUnit XML) for test grading, and guard `git` commands with `--`, timeouts, and disabled hooks/filters/fsmonitor (`core.hooksPath=/dev/null`, `core.fsmonitor=false`, `filter.lfs.smudge=`, `protocol.ext.allow=never`). Scenario verification/cleanup and SWE-bench test commands MUST NOT use raw `subprocess.run()`; they MUST pass through `src.core.evaluation._command_runner.run_eval_command()`, which applies the shared shell analyzer and segment validation, executes via `run_sandboxed()` with network disabled, supplies a minimal secret-free environment, caps/redacts output, and fails closed when no enforcing sandbox exists. `--seed` / `--deterministic` MUST propagate to the hash seed, compatible agent factories, and run metadata.
- **Test Harness Hygiene:**
  - `tests/conftest.py` MUST NOT globally disable `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` or permanently mutate `os.environ["HOME"]`.
  - CI MUST cover `tests/acceptance/`, full-package `mypy`, and TUI pilot `post_message` flows without masking contract failures behind over-mocked stubs. Tests that make real provider calls MUST be excluded by the standard offline marker filter (`not real_llm and not strata and not basalt and not quarantine`), skip cleanly when credentials or endpoints are absent, and be run only through an explicit marker-scoped command.
