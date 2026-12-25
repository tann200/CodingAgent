# CodingAgent Tool Catalog

**Repo:** this repository, at commit `722738e` (working tree clean at investigation time).
**Method:** Every claim below was verified against live source with file+line citations. The tool count was verified by running `src.tools._registry.build_registry()` in-process with bytecode writing disabled (`python -B`, `PYTHONDONTWRITEBYTECODE=1`) and enumerating `ToolRegistry.list()`; per-tool metadata (descriptions, OpenAI schemas, `PermissionKind`, side effects, tags) was dumped from the live `ToolDefinition` objects.

---

## 1. Tool count — verified

**Current registered built-in tool count: 25.**

- The registry auto-discovers every `@tool`-decorated function in every public (non-`_`-prefixed, non-`__init__`) module under `src/tools/` via `pkgutil.iter_modules` (`src/tools/_registry.py:50-68`). Built-in module import/discovery failures fail closed with `RuntimeError` (`src/tools/_registry.py:334-372`).
- `example_registry()` in `src/core/orchestration/registry_builder.py:13-15` delegates directly to `build_registry(include_echo=False)` — the single authoritative factory (`src/tools/_registry.py:739-839`).
- The 2026-12-22 evaluation doc lists **24** tools (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:1,35-60`). The doc and its results JSON live under `docs/measurements/`. The delta is **`lsp_rename`**, registered as a first-class write tool in commit `dca135e` (2026-12-23, "SEC23/FU23 audit remediation…"; FU23-H1 rationale at `src/tools/lsp_tools.py:528-531`). The eval doc's "24/24 PASS" was accurate when written.
- Non-builtin origins (not part of the built-in count): MCP tools (`origin='mcp'`) and plugin tools (`origin='plugin'`, capped at 50 by default via `TOOL_POOL_MAX_PLUGINS`, `src/tools/_registry.py:39-42,104-111,235-241`). Plugin/MCP tools may not overwrite builtin names (`ValueError`, `src/tools/_registry.py:227-232`). MCP descriptions are envelope-closer-escaped and truncated to 500 chars (`src/tools/_registry.py:217-220`).
- Legacy/short names are **aliases resolved before any policy check**, not registrations: e.g. `edit_file`→`edit_file_atomic`, `shell`/`run`/`cmd`→`bash`, `ls`→`glob`, `read`/`cat`→`read_file` (`src/tools/constants.py:211-247`; resolution at `src/tools/tools_config.py:147-155` and pipeline step 0, `src/core/orchestration/tool_execution_pipeline.py:106-115`). Built-in `fs.read`/`fs.write`/`fs.list` aliases also exist (`src/tools/_registry.py:71-75`).
- A test-only `echo` tool is registered only when `include_echo=True` (`src/tools/_registry.py:803-810`); the production factory passes `include_echo=False` (`src/core/orchestration/registry_builder.py:15`).

### The 25 tools (live enumeration, alphabetical)

`apply_patch`, `ask_user`, `bash`, `check_background_task`, `create_directory`, `delete_file`, `edit_file_atomic`, `find_symbol`, `git_commit`, `git_read`, `git_restore`, `git_stash`, `glob`, `grep`, `load_skill`, `load_tool_group`, `lsp`, `lsp_rename`, `manage_todo`, `read_file`, `read_tool_output`, `read_web_page`, `security_scan`, `web_search`, `write_file`.

### Per-tier exposure (toolsets)

The full registry holds 25 tools, but sessions filter to tier toolsets (`src/config/toolsets/`): `compact-flat` (10 tools), `standard-flat` (14), `frontier-flat` (18) — e.g. `src/config/toolsets/frontier-flat.yaml:1-19`. `git_commit`/`git_stash`/`git_restore` and `security_scan` are **not** in any flat toolset; they are unlocked on demand via `load_tool_group` (`src/tools/tool_group_tools.py:17-20`). Validation of all toolsets against the registry is fail-closed at build time (`src/tools/_registry.py:561-571,836-837`).

---

## 2. Summary table

Permission tiers: **Kind** = `PermissionKind` declared on the `@tool` decorator (`src/tools/_tool.py:44-68`); **Level** = `PermissionLevel` from `TOOL_PERMISSIONS` (`src/tools/tools_config.py:27-41,48-108`), ordering `read_only < workspace_write < danger < prompt < allow` (`src/tools/constants.py:100-107`). Tools absent from the level table fall back to `DEFAULT_PERMISSION_LEVEL = workspace_write` (`src/tools/tools_config.py:44-45,118-132`).

| Tool | Read-only / Mutating | Kind / Level | Key guardrails |
|---|---|---|---|
| `apply_patch` | Mutating | WriteFile / workspace_write | Full pre-write chain via legacy `edit_file`; read-before-write; binary/UTF-8 check; unified-diff format check; pipeline snapshot |
| `ask_user` | Neither (interactive) | None / prompt | Non-empty question; ≥2 choices validation; autonomous/headless → structured error (`interaction_tools.py:84-90`) |
| `bash` | Mutating (arbitrary) | ExecuteBash / danger | NFKC normalize; Gate1+Gate2 shell analysis; denylist; git-flag safety; tier-3 approval; sandbox (`network=False`); output truncation+redaction |
| `check_background_task` | Read-only (poll) | None / *default* | PID must be in session-tracked set (`_bash_exec.py:622-626`) |
| `create_directory` | Mutating | WriteFile / workspace_write | check_file_safety; safe_resolve; WorkspaceGuard; deny-write; cancel check; preview gate |
| `delete_file` | Mutating (destructive) | WriteFile / danger | Always approval-gated (`permissions.py:177-178`); WorkspaceGuard ×2; read-before-write fail-closed; git-tracked warning; preview gate |
| `edit_file_atomic` | Mutating | WriteFile / workspace_write | Uniqueness (exactly-once) match; pre-write chain; syntax pre-validation; atomic write; diff preview gate |
| `find_symbol` | Read-only | LSP / read_only | Index or AST fallback; skips symlinks/secret paths/noise dirs |
| `git_commit` | Mutating (history) | GitWrite / workspace_write | Non-empty message; secret-path refusal on `add_all`; clean-tree idempotency guard |
| `git_read` | Read-only | GitRead / read_only | Sandbox `network=False`; redacted output; path/secret checks on `diff -- <path>` |
| `git_restore` | Mutating (destructive) | GitWrite / workspace_write | Pre-write chain; files only (no dirs); approval-gated via MODIFYING_TOOLS membership |
| `git_stash` | Mutating | GitWrite / workspace_write | Sandbox; `--include-untracked`; redaction |
| `glob` | Read-only | ReadFile / read_only | `..` traversal block; workspace-boundary check; secret/git-internals filtering; result limit |
| `grep` | Read-only | ReadFile / read_only | safe_resolve; check_file_safety; secret-path block; 200-match cap; sandboxed ripgrep |
| `load_skill` | Read-only | ReadFile / read_only | Name must not be a path; scope discovery; nonce-fenced untrusted envelope for project skills |
| `load_tool_group` | Neither (session state) | None / read_only | Group must be `git-write`/`security`; records load in orchestrator state |
| `lsp` | Read-only | LSP / read_only | Action enum; graceful degradation without language server |
| `lsp_rename` | Mutating | LSPWrite / prompt | Read-only-mode guard; int line/col validation; path validation; preimage snapshot contract (SPEC.md:94); honest failure receipt |
| `manage_todo` | Mutating (state) | WriteFile / workspace_write | Action allowlist; writes under `.codingAgent/`; read-before-write membership |
| `read_file` | Read-only | ReadFile / read_only | check_file_safety; safe_resolve; secret-path deny; binary detection; 2 000-line/100 k-char caps; redaction |
| `read_tool_output` | Read-only | ReadFile / read_only | Handle must exist in session output store; capped slices (8 k default / 32 k max) |
| `read_web_page` | Read-only (network egress) | Network / danger | SSRF guard (scheme/host/IP/DNS fail-closed); per-hop redirect validation; HTTPS upgrade; 100 k chars / 512 KiB / 5 redirects; untrusted envelope |
| `security_scan` | Read-only | ReadFile / *default* | Deterministic scanner; 500-file cap; sandboxed optional ruff |
| `web_search` | Read-only (network egress) | Network / danger | Query non-empty; max_results clamped 1–10; untrusted envelope on titles/snippets |
| `write_file` | Mutating | WriteFile / workspace_write | Full pre-write chain; 500-line hard limit; idempotency no-op; syntax pre-validation; diff preview gate; atomic write |

\* `check_background_task` and `security_scan` have no `TOOL_PERMISSIONS` entry → default `workspace_write` level despite read-only `PermissionKind` (see Observation O5).

**Execution path (all 25):** every model-controlled call goes through `Orchestrator.execute_tool()` (`src/core/orchestration/orchestrator.py:413-420`) → `tool_execution_pipeline.execute_tool_impl()` (`src/core/orchestration/tool_execution_pipeline.py:85-307`). `ToolRegistry.call()` also routes through the orchestrator and raises `RuntimeError` ("Refusing unguarded tool call") if orchestrator setup fails (`src/tools/_registry.py:442-475`). No builtin tool bypasses the pipeline (see §5 for the one internal-delegation nuance and §7 exceptions).

---

## 3. Execution pipeline (shared by every tool)

`execute_tool_impl` stages (`src/core/orchestration/tool_execution_pipeline.py:85-307`; stage docs at `:88-96`):

0. **Alias normalization before any policy check** (SEC-2/HS-4) — fail-closed on normalization error (`:106-115`).
1. **Dry-run short-circuit** for `DRY_RUN_BLOCKED_TOOLS`, args redacted (`:117-125`; set at `src/tools/constants.py:52-72`).
2. **Guards**: read-before-write, workspace-scope (`_affected_files` plan scope), plan-mode, explore-mode, permission-mode — each fails closed on exception (`:129-137`; implementations `src/core/orchestration/pipeline/preflight.py:41-140`, `pipeline/permissions.py:67-147`).
3. **Preflight + registry lookup** with closest-match hints for unknown tools (`pipeline/preflight.py:143-188`; hints `src/core/orchestration/loop_guards.py:146-177`), delegated-agent `allowed_tools` restriction, role tool restrictions, agent permission-override policy check (`pipeline/preflight.py:190-233`; `pipeline/permissions.py:198-240`).
4. **Permission audit** append to `.codingAgent/permission_audit.jsonl` — args deliberately NOT logged (`src/core/orchestration/tool_constants.py:40-87`; call site `tool_execution_pipeline.py:172-177`).
5. **Workdir confinement + approval gate** (`pipeline/permissions.py:150-179,243-400`): gate required for `PERMISSION_REQUIRED_TOOLS` (`delete_file`, `run_bash`; `src/tools/constants.py:92-98`), DANGER/PROMPT-level tools, external workdir, or `delete_file` unconditionally; `Behavior.ASK` policy rules force the gate; autonomous mode only auto-approves via the explicit allowlists (§6.3); interactive gate waits `APPROVAL_TIMEOUT_SECONDS = 120.0` (`pipeline/permissions.py:60`) on a `ToolPermissionRequired` event bound to an action digest; denial is the default on timeout/error (fail-closed, `:365-394`).
6. **Injection-watch forced gate**: a recent prompt-injection detection in the session forces approval for `_LETHAL_TRIFECTA_MUTATING_TOOLS` (`tool_execution_pipeline.py:185-202`; `pipeline/injection_watch.py:111-135`; set at `src/core/orchestration/tool_constants.py:126-141`).
7. **`ToolExecuteStart` event** with redacted, 200-char-truncated args, `content` excluded (`:207-217`).
8. **Input contract validation** (pydantic `ToolContract.model_validate`) — fail-closed (`:219-243`).
9. **LLM-injected `user_approved` stripped** to prevent WorkspaceGuard bypass (`:245-246`).
10. **Sandbox syntax pre-validation** of candidate write content (Python `ast.parse`; JS `node --check`; TS `tsc --noEmit`, all sandboxed) + **rollback preimage snapshot** for write tools — blocked with `rollback_preimage_unavailable` if capture fails (`pipeline/preflight.py:272-399`; `src/tools/constants.py:74-90` `WRITE_TOOL_NAMES`).
11. **PreToolUse hooks** run strictly AFTER the permission gate, can only deny, never escalate; fail-closed on hook error (`:253-278`; `src/core/orchestration/tool_hooks.py:73-75,136-163` SHA-256 trust for project hooks; SPEC.md:105).
12. **Threaded dispatch** with per-tool timeout, cancellation events, process-group kill on timeout; `TOOL_EXECUTOR_MAX_WORKERS = 5` (`pipeline/dispatch.py:23,191-326`); workdir args are injected and confined to the effective workdir (`:145-188`).
13. **Timeout results**: idempotent tools get `tool.timeout`; non-idempotent tools get `tool.outcome_unknown` with explicit "do NOT re-run blindly" guidance (`pipeline/dispatch.py:114-142`; idempotency allowlist `src/tools/constants.py:142-204`, fail-closed default at `src/tools/tools_config.py:172-181`).
14. **Post-execution** (`pipeline/post_hooks.py:217-386`): result normalization → output reduction into `ToolOutputStore` with `read_tool_output` handles → `redact_data` → post-hooks → output contract validation → `ToolInvoked`/`ToolExecuteFinish`/`ToolExecuteError` events (redacted) → execution-trace append → session-store persistence (redacted args+result) → token-budget events.

Output caps: `RESULT_MAX_CHARS = 8_000`; per-policy-tier caps `nano 6k / compact 12k / standard 24k / frontier 48k` (`post_hooks.py:68-73`); recursive string truncation to depth 6 (`:109-124`).

---

## 4. Per-tool catalog

### 4.1 `apply_patch`

- **Purpose/registration:** `src/tools/patch_tools.py:84-99` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "Apply a unified diff patch to a file by delegating to file_tools.edit_file logic."
- **Schema:** required `path: string`, `patch: string`; `additionalProperties: false` (live schema dump).
- **Permission:** Kind `WriteFile`; Level `workspace_write` (`src/tools/tools_config.py:84`). In `WRITE_TOOLS_REQUIRING_READ` / `MODIFYING_TOOLS` / `WRITE_TOOL_NAMES` / `DRY_RUN_BLOCKED_TOOLS` (`src/tools/constants.py:27,60,83`).
- **Mutating.** Delegates to the legacy `edit_file(path, patch, ...)` in `src/tools/_edit_tools.py:284-330+` (not itself registered; the name `edit_file` is an alias to `edit_file_atomic`, `src/tools/constants.py:223`). The legacy function enforces `_pre_write_check` (check_file_safety → safe_resolve → WorkspaceGuard → deny-write → read-before-write → binary check, `src/tools/_file_io.py:144-163`), rejects patches not starting with `---`/`@@` (`_edit_tools.py:313-318`), and applies via `_apply_unified_diff` (`:320-327`). Pipeline-level read-before-write and snapshot also apply by tool name.
- **Known issue:** line-ending sensitivity (CRLF file vs LF patch context rejected) — eval doc finding F3 (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:108-112`).

### 4.2 `edit_file_atomic`

- **Purpose/registration:** `src/tools/_edit_tools.py:511-527` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "edit_file_atomic(path, old_string, new_string) -> Replace old_string (must appear exactly once) with new_string. Preferred for surgical edits: no line-number drift, fails loudly if ambiguous."
- **Schema:** required `path`, `old_string`, `new_string` (all string).
- **Permission:** Kind `WriteFile`; Level `workspace_write` (`tools_config.py:82`). Alias targets: `edit`, `edit_file`, `edit_by_line_range`, `edit_code_block`, `multiedit`, `patch` all normalize to it (`src/tools/constants.py:221-227`).
- **Mutating.** Guardrails: `_pre_write_check` with `check_binary=True`, `check_read=True` (relaxed only for surgical-preview edits, `_edit_tools.py:543-556`); exactly-once match with ambiguity rejection and multi-strategy fallback (exact → line-prefix strip → trailing-whitespace → normalized-whitespace → indentation-flexible) with closest-block hints (`:571-596`); idempotency no-op when replacement equals original (`:600-607`); pre-write content verification (`:610-612`); diff preview gate `review_write_preview` (`:616-617`); atomic write via `_atomic_write` (mkstemp+os.replace per SPEC.md:101); best-effort auto-format after write (`:625-637`); nested-instruction collection in result (`:646-652`). Pipeline adds syntax pre-validation and preimage snapshot (§3 steps 10).
- **Eval doc:** exercised successfully, first-attempt generation (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:46`).

### 4.3 `write_file`

- **Purpose/registration:** `src/tools/_file_io.py:227-236` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "Write content to a file. Returns diff in result for TUI display."
- **Schema:** required `path`, `content` (string).
- **Permission:** Kind `WriteFile`; Level `workspace_write` (`tools_config.py:80`). Aliases `write`, `save` (`constants.py:219-220`).
- **Mutating.** Guardrails: full `_pre_write_check` chain (`_file_io.py:239-242`); D-04 idempotency guard — no-op only when existing content identical, never skips new empty files (`:264-273`); diff generated pre-write for preview (F14, `:275-278`); **500-line hard limit** `_WRITE_HARD_LINE_LIMIT` refuses oversized writes pre-write (`:59,281-290`); 200-line warn limit (`:60,418`); candidate verification `_verify_write_candidate` (`:292-293`); diff preview gate (`:295-297`); parent dirs created only after all gates pass (`:299-300`); atomic write. Pipeline: syntax pre-validation + snapshot (§3). Preview-confirmation flag `requires_preview_confirmation()` can make writes block on TUI Accept/Reject (default off, `tools_config.py:200-204,400-421`).

### 4.4 `delete_file`

- **Purpose/registration:** `src/tools/_file_io.py:679-687` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "Delete a file or directory at the specified path within the workspace."
- **Schema:** required `path` (string).
- **Permission:** Kind `WriteFile`; Level **`danger`** (`tools_config.py:89`) → always approval-gated (`permissions.py:163-168`); also unconditionally gated (`:177-178`); member of `PERMISSION_REQUIRED_TOOLS` (`constants.py:93-98`).
- **Mutating (destructive).** Guardrails: WorkspaceGuard `guard_operation` before and after resolution (`_file_io.py:691-708`); `check_file_safety` (git internals, secrets, dangling symlink, hardlink laundering — `_workspace_guard.py:57-146`); workspace-root deletion refused (`:700-702`); `_check_project_deny_write` (`:705-709`); **read-before-write fail-closed** — exception ⇒ error (`:712-722`); git-tracked warning via fixed-argv `git ls-files` subprocess (TS-4, `:727-742`); cancellation check before commit (`:744-755`); preview gate with DELETE scope description (`:757-761`); `shutil.rmtree` for dirs (`:763-766`). `FileDeleted` event published post-hoc (`post_hooks.py:204-214`).

### 4.5 `create_directory`

- **Purpose/registration:** `src/tools/_glob_and_list.py:347-354` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "Create a directory and all necessary parents."
- **Schema:** required `path` (string).
- **Permission:** Kind `WriteFile`; Level `workspace_write` (`tools_config.py:88`). In `MODIFYING_TOOLS`/`DRY_RUN_BLOCKED_TOOLS`/`WRITE_TOOL_NAMES` (`constants.py:45,65,86`).
- **Mutating.** Guardrails: `check_file_safety(for_write=True)` (`_glob_and_list.py:355-358`); `safe_resolve` confinement (`:359-364`); WorkspaceGuard (`:365-369`); `_check_project_deny_write` (`:370-376`); cancellation check (`:377-388`); existing-path handling (idempotent `already_exists` for dirs; error for non-dir); preview gate with CREATE-directory pseudo-diff (`:395-401`); `mkdir(parents=True, exist_ok=False)` (`:402`). Snapshot capture passes `create_directories=True` (`preflight.py:381-386`).

### 4.6 `read_file`

- **Purpose/registration:** `src/tools/_file_io.py:486-497` — `@tool(tags=["coding","planning","debug","review"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Read UTF-8 contents of a file, optionally sliced to 1-based inclusive [start_line, end_line]."
- **Schema:** required `path`; optional `summarize: bool`, `start_line/end_line: int`.
- **Permission:** Kind `ReadFile`; Level `read_only` (`tools_config.py:50`). Aliases `read`, `cat`, `open`, `fs.read` (`constants.py:215-217,245`).
- **Read-only.** Guardrails: `check_file_safety(for_write=False)` (`_file_io.py:500-502`); `safe_resolve` (`:503`); protected-secret deny (`:507-512`); directory reads list ≤50 non-junk non-secret items (`:515-521`); binary detection via 512-byte null-byte probe without full load (OOM-1, `:523-527`); caps `_READ_FILE_MAX_LINE = 2_000`, `_READ_FILE_MAX_CHARS = 100_000` (`:61-62`); per-line truncation marker (`:566-567`); slice truncation flag (`:571-573,586-587`); content passed through `redact_secrets` (`:553`); read-guard char/line limits resolved from runtime policy tier (`:435-457,600-614`); success marks file read for read-before-write (`mark_file_read`, `guardrails.py:48-67`; call sites `_file_io.py:515,575,626`). Truncated reads feed the surgical-preview-edit allowance (`post_hooks.py:138-147`; `preflight.py:66-68`).
- **Injection defense:** results pass through `sanitize_tool_result` + untrusted-read envelope step (SPEC.md:141; `src/core/orchestration/graph/nodes/tool_result_safety.py:48-92`).

### 4.7 `glob`

- **Purpose/registration:** `src/tools/_glob_and_list.py:163-170` — `@tool(tags=["coding"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Find files matching a glob pattern (or list files under optional ``path``). Supports ** for recursive matching."
- **Schema:** optional `pattern: string` (default `*`), `path: string`.
- **Permission:** Kind `ReadFile`; Level `read_only` (`tools_config.py:62`). Aliases `ls`, `dir`, `list_files`, `find_files`, `find`, `fs.list` (`constants.py:228-233,247`).
- **Read-only.** Guardrails: `..` rejected in both pattern and path ("Path traversal outside the working directory is not allowed", `_glob_and_list.py:176-190`); resolved walk root must stay `is_relative_to(base)` (`:191-195`); `os.walk(followlinks=False)` with pruned dirs + `.git` skipped (`:197-203`); matches filtered through `is_secret_path` / `is_git_internals_path` (`:222-224`); results capped at `_GLOB_RESULT_LIMIT`, sorted by mtime desc, `truncated` flag (`:227-231`).

### 4.8 `grep`

- **Purpose/registration:** `src/tools/system_tools.py:52-63` — `@tool(tags=["coding"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Regex search in the specified path." (docstring adds: returns `output` + structured `matches` list of `{file_path, line_number, content}`.)
- **Schema:** required `pattern`; optional `path` (default `.`), `include` (glob filter), `context: int`.
- **Permission:** Kind `ReadFile`; Level `read_only` (`tools_config.py:63`). Aliases `search`, `rg` (`constants.py:235-236`).
- **Read-only.** Guardrails: `safe_resolve` with `ToolResult.failure(...PERMISSION)` (`system_tools.py:76-79`); `check_file_safety` (`:85-92`); secret-path block (`:94-99`); noise dirs excluded (`.codingAgent`, caches, venvs, node_modules, `:101-112`); `_GREP_MAX_MATCHES = 200` and 50 000-line per-file fallback cap (`:114-118`); ripgrep path runs **sandboxed** via `run_sandboxed` with `--max-filesize=1M --max-count=50` (`:120-140+`); secret-search exclusion dirs/globs from redaction module (`:81-84`). Output passes the untrusted-envelope/sanitize step (SPEC.md:141: `grep` → `output`).

### 4.9 `find_symbol`

- **Purpose/registration:** `src/tools/repo_read_tools.py:195-198` — `@tool(tags=["coding"], permission_kind=PermissionKind.LSP_READ)`.
- **Model-facing description (verbatim):** "Finds a symbol (class or function) by its exact name."
- **Schema:** required `name: string` (plus internal `workdir`).
- **Permission:** Kind `LSP_READ`; Level `read_only` (`tools_config.py:66`).
- **Read-only.** Guardrails: reads `.codingAgent/repo_index.json` when present; otherwise in-memory `ast` fallback that skips `.git/.venv/venv/node_modules/__pycache__`, symlinks, and `is_secret_path` files (`repo_read_tools.py:203-227`). Results report `source: "ast_fallback"` (`:227`).

### 4.10 `read_tool_output`

- **Purpose/registration:** `src/tools/repo_read_tools.py:298-311` — `@tool(side_effects=[], tags=["repo","coding","debug","review","planning"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Read a slice of raw (secret-redacted) tool output stored under *handle* (e.g. 'out_1')."
- **Schema:** required `handle: string`; optional `offset: int`, `limit: int` (default 8000).
- **Permission:** Kind `ReadFile`; Level `read_only` (`tools_config.py:51`).
- **Read-only.** Guardrails: requires an active orchestrator-bound `ToolOutputStore` (`guardrails._ACTIVE_ORCHESTRATOR_VAR`), else structured recoverable error (`repo_read_tools.py:312-322`); store caps: 32 entries, 4 MiB total, 512 KiB per entry, read limit default 8 000 / max 32 000 (`src/core/orchestration/tool_output_reducer.py:26-30,135-150`); stored output is already secret-redacted by the pipeline (`post_hooks.py:234-238`). This is the recovery path for truncated tool output (eval doc row 3, `docs/measurements/2026-12-22-basalt-tool-evaluation.md:39`).

### 4.11 `lsp`

- **Purpose/registration:** `src/tools/lsp_tools.py:601-615` — `@tool(name="lsp", permission_kind=PermissionKind.LSP_READ, tags=["coding","debug"])`; async function.
- **Model-facing description (verbatim):** "Unified read-only LSP query (`diagnostics`, `definition`, `references`, `symbols`, `hover`)."
- **Schema:** required `action` (enum: the five query types), `path`; optional 0-based `line`, `col` (docstring: required for definition/references/hover, `lsp_tools.py:617-624`).
- **Permission:** Kind `LSP_READ`; Level `read_only` (`tools_config.py:107`).
- **Read-only.** Dispatches to per-action helpers (`lsp_tools.py:626-631`); graceful degradation with install hint when no language server is available (eval doc `:63,85-86` — structured degradation counted as PASS). Read-only roles may admit it (`make_readonly_policy`, `permission_policy.py:533`).

### 4.12 `lsp_rename`

- **Purpose/registration:** `src/tools/lsp_tools.py:507-527` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.LSP_WRITE)`; async. **Not in the 2026-12-22 eval's 24** (added 2026-12-23, commit `dca135e`).
- **Model-facing description (verbatim):** "lsp_rename(path, line, col, new_name) -> rename the symbol at the 0-based line/col of *path* and all references across the workspace. Mutating: read the file first; every edited file is snapshotted for rollback before any write; blocked in explore/plan/read-only modes."
- **Schema:** required `path: string`, `line: int`, `col: int`, `new_name: string`.
- **Permission:** Kind `LSPWrite`; Level **`prompt`** (`tools_config.py:105`) → always approval-gated. In `WRITE_TOOLS_REQUIRING_READ` / `WRITE_TOOL_NAMES` (`constants.py:33,87`).
- **Mutating.** Guardrails: `_readonly_mode_guard_error()` blocks explore/plan/read-only modes (`lsp_tools.py:545-547`); non-empty `new_name` and strict int (bool-rejecting) line/col validation (`:548-563`); `_validate_lsp_path(for_write=True)` (`:565-567`); clean degradation when no LSP (`:578-580`); FU23-H1 honest failure receipt — unexpected errors never disguised as "LSP unavailable" success (`:582-596`); errors redacted via `redact_secrets` (`:575,592`); DP-7 preimage/snapshot contract per SPEC.md:94 (docstring `:528-531`); pipeline read-before-write + snapshot by tool name.

### 4.13 `load_skill`

- **Purpose/registration:** `src/tools/skill_tools.py:63-70` — `@tool(tags=["coding","planning","debug","review"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Load a named skill playbook on demand across workspace, user, and bundled scopes."
- **Schema:** required `name: string` with a **dynamic enum** of available skill names populated at schema-generation time (`src/tools/_tool.py:228-229,312-323`; live dump shows 19 names, e.g. `code_review`, `security_review`, `polyglot-verify`).
- **Permission:** Kind `ReadFile`; Level `read_only` (`tools_config.py:75`).
- **Read-only.** Guardrails: name must be a simple name — rejects `..`, `/`, `\` ("Must be a simple name, not a path", `skill_tools.py:76-84`); discovery across workspace `.codingagent/.agents/.claude/skills`, user `~/.codingagent/skills`, and bundled dirs (module docstring `:1-12`); project-scoped skills are `safe_resolve`-confined and wrapped in a per-process **nonce-fenced `<project_skill>` untrusted envelope** (docstring `:11-12`; `src/core/security/untrusted_envelopes.py:16,124-149`); not-found returns the available-names list (`skill_tools.py:86-92`). Workspace discovery resolves against the orchestrator bound via `_ACTIVE_ORCHESTRATOR_VAR` (`skill_tools.py:34-45`; harness caveat = eval doc F4, `docs/measurements/2026-12-22-basalt-tool-evaluation.md:113-118`).

### 4.14 `load_tool_group`

- **Purpose/registration:** `src/tools/tool_group_tools.py:27-34` — `@tool(tags=["coding"], permission_kind=PermissionKind.NONE)`.
- **Model-facing description (verbatim):** "Load an optional specialist tool group for subsequent turns."
- **Schema:** required `group` (enum: `git-write`, `security`).
- **Permission:** Kind `None`; Level `read_only` (`tools_config.py:76`).
- **Non-mutating** (session state only): records the loaded group on the orchestrator (`_loaded_tool_groups`, `tool_group_tools.py:49-62`); unknown group → error listing available groups (`:39-46`); groups map to `git_commit/git_stash/git_restore` and `security_scan` (`:17-20`). Keeps default flat toolsets lean at "zero idle schema cost" (module docstring `:1-6`).

### 4.15 `manage_todo`

- **Purpose/registration:** `src/tools/todo_tools.py:365-376` — `@tool(side_effects=["write"], tags=["planning"], permission_kind=PermissionKind.WRITE_FILE)`.
- **Model-facing description (verbatim):** "Manage the agent TODO list." (docstring `:377-405` enumerates 9 actions and the ticket-dict schema.)
- **Schema:** required `action: string` (free-form string, **not** an enum in the generated schema — validation is runtime: allowlist `{create, check, update, read, clear, start, block, verify, next}`, `todo_tools.py:406-424`); optional `description`, `step_id`, `steps` (array of str|dict), `depends_on` (DAG deps), `reason`, `goal`.
- **Permission:** Kind `WriteFile`; Level `workspace_write` (`tools_config.py:91`). Member of `WRITE_TOOLS_REQUIRING_READ` with comment "SEC-2: previously must stay in sync across modules" (`constants.py:35`).
- **Mutating (agent state).** Writes under `.codingAgent/` context dir (`tools_config.agent_context_path`, `tools_config.py:272-285`). Deliberately excluded from `IDEMPOTENT_TOOLS` because calls append (`constants.py:157`).

### 4.16 `ask_user`

- **Purpose/registration:** `src/tools/interaction_tools.py:36-43` — `@tool(tags=["coding","planning","debug","review"], permission_kind=PermissionKind.NONE)`.
- **Model-facing description (verbatim):** "Pause and ask the user a clarifying question." (docstring: use for ambiguity/destructive-action confirmation; "Do NOT use for routine status updates.")
- **Schema:** required `question: string`; optional `choices: string[]`.
- **Permission:** Kind `None`; Level `prompt` (`tools_config.py:102`).
- **Non-mutating (interactive).** Guardrails: non-empty question; `choices` must be a list with ≥2 items (`interaction_tools.py:55-63`); request/response correlated by random `request_id` with cancellation support (`:69-80+`); **autonomous/headless mode returns a structured error** "ask_user is unavailable in autonomous/headless mode; proceed with best-effort assumptions." (`:84-90`; observed in eval doc `:83-86`). Note: `WORKDIR_SAFE_TOOLS` includes `ask_user` ("always auto-approved… produces no filesystem side-effects", `constants.py:113-118`) but that set is currently referenced only by tests (see Observation O8).

### 4.17 `check_background_task`

- **Purpose/registration:** `src/tools/_bash_exec.py:596-604` — `@tool(tags=["coding"], permission_kind=PermissionKind.NONE)`.
- **Model-facing description (verbatim):** "Poll the status of a background process started with bash(run_in_background=True)."
- **Schema:** required `task_id: string` (a PID string).
- **Permission:** Kind `None`; **no `TOOL_PERMISSIONS` entry** → default level `workspace_write` (`tools_config.py:44-45,118-132`) despite being read-only (Observation O5).
- **Read-only.** Guardrails: `task_id` must parse as int; PID must be present in the session-tracked spawn sets `_SPAWNED_BG_PIDS`/`_SPAWNED_BG_PROCS`, else "Only processes started with bash(run_in_background=True) in this session can be checked" (`_bash_exec.py:610-626`) — prevents arbitrary-PID probing; tracked processes are reaped with Seatbelt-profile cleanup and Windows job-object release (SEC23-M1, `:632-651`); untracked PIDs use `os.kill(pid, 0)` liveness probing (`:653-662`). Eval doc F1: on Windows, live background spawn was refused under autonomous mode at eval time (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:93-100`); since then SEC23-M1 added the Win32 Job Object background path (`_bash_exec.py:223-261`) but job objects do **not** enforce FS/network isolation ("AU-13 honesty" comment, `:227-229`).

### 4.18 `bash`

- **Purpose/registration:** `src/tools/_bash_exec.py:85-101` — `@tool(side_effects=["execute"], tags=["coding"], permission_kind=PermissionKind.EXECUTE_BASH)`.
- **Model-facing description (verbatim):** "Execute a shell command and return its output."
- **Schema:** required `command: string`; optional `description: string` ("advisory; logged for auditability"), `timeout_secs: number` (default 60, ignored for background), `run_in_background: boolean`.
- **Permission:** Kind `ExecuteBash`; Level **`danger`** (`tools_config.py:96`) → approval-gated (`permissions.py:163-168`); autonomous mode requires an **exact command** allowlist entry, never a broad tool entry (`tools_config.py:359-375`; `src/tools/command_approval.py:116-136`; gate at `permissions.py:290-327`). Aliases `shell`, `run`, `cmd` (`constants.py:237-240`). Member of `DRY_RUN_BLOCKED_TOOLS`, `_LETHAL_TRIFECTA_MUTATING_TOOLS`, `WORKDIR_SAFE_TOOLS` (workdir-bound approval exemption logic), and excluded from `IDEMPOTENT_TOOLS` by design (`constants.py:154-156`).
- **Mutating (arbitrary side effects).** Guardrail stack (in order):
  1. **NFKC Unicode normalization** — homoglyphs/control chars stripped (`_bash_exec.py:109-111`; `_bash_safety.py:65-79`).
  2. **Gate 1** — when no OS sandbox is enforced, strict dangerous-pattern block (no shell operators/destructive commands) (`_bash_exec.py:115-126`; `_bash_gate1.py`).
  3. **Gate 2** — AST-level analysis **always active**: `analyze_bash_command` returns SAFE/WORKSPACE_WRITE/DANGEROUS/BLOCKED (`src/tools/bash_security.py:41-48`); BLOCKED patterns include `$()`, backticks, process substitution, pipe-to-shell, `dd/mkfs/fdisk/shred/wipefs`, fork bombs, absolute-path `shell -c`, env-var-prefixed shell (`bash_security.py:55-84`); DANGEROUS (approval-required) includes sudo/su, curl/wget/nc, package installs, recursive rm, chmod/chown, ssh/rsync/scp, systemctl/kill, `git clean`, `git reset --hard`, `git checkout -f`, `git push --force`, `find -delete`, truncation redirects (`:86-152`); path-escape detection for `mv/cp/install/rsync` destinations leaving the workdir (`:154-204`). DANGEROUS is hard-blocked with `requires_approval: True` in the tool itself (`_bash_exec.py:138-146`).
  4. **Segment validation** when sandboxed: quote-aware segmentation; only `| && || ;` operators allowed; redirections/background operators rejected; per-segment `_validate_bash_segment` (`_bash_exec.py:150-178`; `_bash_safety.py:665+`).
  5. **Command denylist** (no-flag block): nc/ncat/netcat/telnet/ftp/sftp/scp/rsync, mkfs/fdisk/parted, shutdown/reboot/halt/poweroff, crontab (`_bash_safety.py:89-132`); operator-extendable via `agent_config.yaml bash_tool.command_denylist_extras` (`:91`).
  6. **Git command safety**: dangerous flags (`-c`, `--config-env`, `--exec-path`, `--git-dir`, `--work-tree`, `--upload-pack`, `--receive-pack`, `--output`, `--ext-diff`, `--no-index`) hard-blocked; mutating branch/tag flags gated (`_bash_safety.py:135-200+`).
  7. **Secret-path argument blocking** (`_bash_safety.py:569-604`; SPEC.md:103).
  8. **Tier-3 approval gate** for dangerous commands: publishes `bash.approval_required` with an action digest, waits 120 s, autonomous suppression requires exact-command approval (`_bash_safety.py:823-878`; digest `command_approval.py:77-96`).
  9. **Network policy (MC-6)**: `run_sandboxed(network=False)`; network-capable commands refused when the deny cannot be enforced and enforcement is required; interactive fallback warns via `system.warning` event (`_bash_safety.py:881-943`).
  10. **Sandboxed execution**: `run_sandboxed(..., network=False)` with process-group timeout kill (`_bash_exec.py:318-326`; `sandbox.py:548-766`).
  11. **Background spawn**: sandbox-wrapped when a backend exists (bwrap/SBPL), Win32 Job Object path on Windows (SEC23-M1), refused when enforcement required and no backend (`_bash_exec.py:207-313`; `_bash_safety.py:946+`). Pipelines/chains rejected with `run_in_background=True` (`:166-170`).
  12. **Output controls**: truncation caps stdout 16 384 chars / 2 000 tokens, stderr 6 000 / 600 tokens (`_bash_safety.py:81-87`); `redact_secrets` on stdout/stderr (`_bash_exec.py:330-331`); `sandbox_enforced` receipt field (`:339`); truncation flags (`:345-348`); validation-authority classification for verification commands (`:349-358`).
- **Audit:** advisory `description` logged (`_bash_exec.py:106-107`); permission audit + execution trace per §3.
- **Eval doc:** bash safety gates fired as designed — `ping` (not allowlisted) and `python -c` (inline code) both refused with actionable messages (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:87-89`).
- **Related:** `bash_readonly` (`_bash_exec.py:391+`) exists and is permission-tabled (`READ_ONLY`, `tools_config.py:64`) but is **not** `@tool`-decorated / not in the registered 25.

### 4.19 `git_read`

- **Purpose/registration:** `src/tools/git_tools.py:57-65` — `@tool(tags=["coding"], permission_kind=PermissionKind.GIT_READ)`.
- **Model-facing description (verbatim):** "Read-only git inspection (`status`, `diff`, or `log`)."
- **Schema:** optional `action` (enum `status|diff|log`, default `status`), `staged: bool`, `path: string`, `max_count: int` (default 10).
- **Permission:** Kind `GitRead`; Level `read_only` (`tools_config.py:68`).
- **Read-only.** Guardrails: all git runs through `run_sandboxed(["git", ...], network=False, timeout=30)` (`git_tools.py:27-40`); stdout/stderr `redact_secrets` (`:43-49`); `diff -- <path>` variant runs `safe_resolve` + `check_file_safety` + `is_secret_path` before invoking git (`:139-155`). Sub-helpers `git_status`/`git_log`/`git_diff` are plain functions (aliases `git_status`, `git_log`, `git_diff` exist in the permission table and readonly policy, `tools_config.py:69-71`; `permission_policy.py:527-529`) but only `git_read` is registered.

### 4.20 `git_commit`

- **Purpose/registration:** `src/tools/git_tools.py:166-174` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)`.
- **Model-facing description (verbatim):** "Stage changes and create a commit with the given message."
- **Schema:** required `message: string` ("must be non-empty"); optional `add_all: bool` (default False "to prevent accidental mass-commits").
- **Permission:** Kind `GitWrite`; Level `workspace_write` (`tools_config.py:92`). In `MODIFYING_TOOLS`/`DRY_RUN_BLOCKED_TOOLS`/`_LETHAL_TRIFECTA_MUTATING_TOOLS` (`constants.py:46,61`; `tool_constants.py:139`). Deliberately non-idempotent (`constants.py:156`). Unlocked via `load_tool_group("git-write")`.
- **Mutating (git history).** Guardrails: empty-message rejection (`git_tools.py:181-182`); `add_all=True` pre-scans `git status --porcelain` and **refuses to stage protected secret paths** (`:185-195`); D-04 clean-tree idempotency guard → `no_change` (`:198-204`); sandboxed execution + redaction (`:27-53`). **Known gap (eval F2):** `add_all` does not exclude internal `.codingagent/` session artifacts (`session.db`, `permission_audit.jsonl`, `execution_trace.json`) — `docs/measurements/2026-12-22-basalt-tool-evaluation.md:101-107`; still true in current code (no such exclusion at `git_tools.py:184-196`).

### 4.21 `git_stash`

- **Purpose/registration:** `src/tools/git_tools.py:216-223` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)`.
- **Model-facing description (verbatim):** "Stash all local modifications."
- **Schema:** optional `message: string`.
- **Permission:** Kind `GitWrite`; Level `workspace_write` (`tools_config.py:93`). `MODIFYING_TOOLS`/`DRY_RUN_BLOCKED_TOOLS` member (`constants.py:47,63`).
- **Mutating.** Runs `git stash push --include-untracked [-m msg]` sandboxed with redaction (`git_tools.py:230-232`). Non-idempotent by design (`constants.py:156`).

### 4.22 `git_restore`

- **Purpose/registration:** `src/tools/git_tools.py:233-241` — `@tool(side_effects=["write"], tags=["coding"], permission_kind=PermissionKind.GIT_WRITE)`.
- **Model-facing description (verbatim):** "Discard working-tree changes to a file (`git restore`)."
- **Schema:** required `path: string`; optional `staged: bool` (`git restore --staged`).
- **Permission:** Kind `GitWrite`; Level `workspace_write` (`tools_config.py:94`). `MODIFYING_TOOLS`/`DRY_RUN_BLOCKED_TOOLS`/`WRITE_TOOL_NAMES`-adjacent (`constants.py:48,64`; snapshot set includes it via pipeline path-arg extraction, `preflight.py:360-373`).
- **Mutating (destructive — discards uncommitted work).** Guardrails: empty-path rejection (`git_tools.py:249-250`); `_pre_write_check(operation="git_restore", check_read=False)` (`:251-262`); **directories refused** — "prevents bypassing protected/deny_write guards" (`:263-266`); `--` separator before the path (`:270`); sandboxed + redacted (`:27-53`).

### 4.23 `web_search`

- **Purpose/registration:** `src/tools/web_tools.py:372-379` — `@tool(tags=["coding","planning","debug"], permission_kind=PermissionKind.NETWORK)`.
- **Model-facing description (verbatim):** "Search the web for documentation, error messages, or package information." (docstring: use for API docs, error solutions, PyPI/npm availability, GitHub issues.)
- **Schema:** required `query: string`; optional `max_results: int` (default 5, max 10).
- **Permission:** Kind `NetworkFetch`; Level **`danger`** (`tools_config.py:73`) → approval-gated in interactive mode; autonomous allowlist required. Excluded from lethal-trifecta mutation checks as a read-only web tool (`tool_constants.py:142-144,175-176`).
- **Read-only (network egress).** Guardrails: empty-query rejection and `max_results` clamp to 1–10 (`web_tools.py:388-391`); primary path `duckduckgo_search.DDGS`, fallback direct DDG HTML scraping with 15 s timeout (`:393-447`; deprecation-warning finding F5, eval doc `:119-121`); **all titles/snippets wrapped in nonce-fenced `web_content` untrusted envelopes** with source-URL attrs, snippets truncated to 300 chars (`:400-408,432-440`; `untrusted_envelopes.py:124-149`).

### 4.24 `read_web_page`

- **Purpose/registration:** `src/tools/web_tools.py:559-566` — `@tool(tags=["coding","planning"], permission_kind=PermissionKind.NETWORK)`.
- **Model-facing description (verbatim):** "Fetch and return the text content of a web page." (docstring: "Returns up to 100,000 characters of extracted text.")
- **Schema:** required `url: string` ("HTTP URLs are upgraded to HTTPS automatically"); optional `format` (`markdown` default via html2text, or `text`).
- **Permission:** Kind `NetworkFetch`; Level **`danger`** (`tools_config.py:72`). Alias `fetch`, `browse` (`constants.py:242-243`).
- **Read-only (network egress).** Guardrails: HTTP→HTTPS upgrade (`web_tools.py:578-581`); **SSRF guard** `_is_ssrf_blocked` — scheme allowlist http/https, userinfo-credential rejection, backslash/control-char rejection, dual-parser (urlparse vs urllib3) differential check, DNS resolution with **fail-closed on resolution failure**, private/internal/loopback IP blocking, optional `web.ssrf_allowlist` config (`:18-27,81-113,144-238`); **manual redirect following with per-hop validation** (`_fetch_with_validated_redirects`, `:449-475+`), HTTPS→HTTP downgrade blocked (`:540-547`), max 5 redirects (`:27`); body streamed with 512 KiB byte cap (`:25-26,594-611`); html2text/`_strip_html` extraction; content capped at 100 k chars and wrapped in `web_content` untrusted envelope with final-URL attr (`:617-627`); response always closed (`:645-650`). MCP outbound URLs share the same validator family (`validate_mcp_url`, `:244-291`).

### 4.25 `security_scan`

- **Purpose/registration:** `src/tools/security_tools.py:19-26` — `@tool(tags=["coding","review","security"], permission_kind=PermissionKind.READ_FILE)`.
- **Model-facing description (verbatim):** "Run deterministic security checks on the workspace (secrets, SAST, deps, or git diff)."
- **Schema:** optional `action` (enum `all|secrets|sast|deps|diff`), `path` (default `"."`), `include_external: bool` (runs `ruff --select S` if installed in the sandbox).
- **Permission:** Kind `ReadFile`; **no `TOOL_PERMISSIONS` entry** → default `workspace_write` (Observation O5). Unlocked via `load_tool_group("security")` (`tool_group_tools.py:18-20`).
- **Read-only.** Backed by `src/core/security/static_scanner.run_security_scan` (`security_tools.py:37-43`): secret-leak detection reusing redaction patterns, Python AST + polyglot (JS/TS/Go/Rust) dangerous-sink SAST, dependency hygiene, diff-scoped audits; scan capped at `_MAX_FILES_SCANNED = 500` files with structured gap reporting (`static_scanner.py:59-62,180-200`). Eval doc: found the seeded critical finding end-to-end (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:77-79`).

---

## 5. Execution-path verification & exceptions

- **Rule (AGENTS.md "Architecture Rules"):** "Model-controlled calls must go through `Orchestrator.execute_tool()` and `tool_execution_pipeline.py`. Do not call registered tool functions or `ToolRegistry.call()` from a new agent integration."
- **Verified:** `Orchestrator.execute_tool` is a thin delegation to `execute_tool_impl` inside a `gate_scope`, with a closed-orchestrator check (`src/core/orchestration/orchestrator.py:413-420`). `ToolRegistry.call()` resolves aliases, obtains the orchestrator (bound instance or `_ACTIVE_ORCHESTRATOR_VAR` ContextVar), and if none exists **creates one or raises** — "Refusing unguarded tool call" (`src/tools/_registry.py:442-475`). SPEC.md mandates this: "`ToolRegistry.call()` MUST route through `Orchestrator.execute_tool()` and fail closed" (`docs/SPEC.md:89`).
- **Exceptions / nuances (all internal, not model-facing bypasses):**
  - `apply_patch` delegates in-process to the unregistered legacy `edit_file` (`src/tools/patch_tools.py:96-98` → `src/tools/_edit_tools.py:284`); `edit_code_block`/`multiedit` similarly delegate to `file_tools.write_file` (`_edit_tools.py:660-662+`). These are Python-level reuse inside a tool already running under the pipeline; the inner functions re-run their own `_pre_write_check` chains.
  - `delete_file` uses a fixed-argv `subprocess.run(["git", "ls-files", ...])` for the TS-4 warning (`_file_io.py:727-733`) — not model-generated input, so it does not violate the "no raw subprocess for model input" rule (AGENTS.md Security/Architecture rules).
  - The eval harness and tests call tools through the pipeline as well (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:5-8,18-19`).
  - No registered builtin tool was found that dispatches around `execute_tool_impl`.

## 6. Cross-cutting infrastructure

### 6.1 Registry & metadata contract

- `ToolDefinition` carries `name, fn, description, side_effects, tags, permission_kind, permission_kind_explicit, schema_visibility` (`src/tools/_tool.py:97-118`). `permission_kind` is "the authoritative, semantically richer field"; `side_effects` kept for backward compat (`:52-54`). All built-ins declare `permission_kind` explicitly and "contract tests enforce that" (`:112-115`).
- OpenAI schema generation: typed params from `get_type_hints`/`get_origin`/`get_args` (no string matching), `additionalProperties: False` unless `**kwargs`, internal params (`self, cls, workdir, working_dir, user_approved`) skipped, per-param descriptions pulled from docstrings, dynamic enums for `load_skill`/toolset params (`_tool.py:120-243,312-342`). SPEC.md:90-91 mandates explicit typed params without `**kwargs` for flat toolsets.
- `validate_args` enforces required fields, types (bool≠int), enum membership, and undeclared-field rejection (`_tool.py:245-310`).
- Registry: thread-safe, origin tracking, builtin-conflict rejection, plugin cap, alias map, `filter_by_tags`/`filter_by_names`/`resolve_toolset` (`_registry.py:78-590`). Process-level builtin snapshot cache with lock (`:698-736`).
- **New-mutating-tool contract (AGENTS.md):** "New mutating tools require explicit permission metadata, workspace confinement, read-before-write behavior where applicable, input validation, audit/trace events, and rollback behavior or an explicit non-revertible contract." Implemented as: `permission_kind` + `TOOL_PERMISSIONS` level; `safe_resolve`/`check_file_safety`/WorkspaceGuard; `WRITE_TOOLS_REQUIRING_READ` membership (`constants.py:20-37`); pipeline contract validation (§3 step 8); audit/trace (§6.5); `WRITE_TOOL_NAMES` snapshot set (`constants.py:74-90`) or explicit non-revertibility (e.g. `bash` excluded from idempotency, `constants.py:154-156`). SPEC.md:94-101 adds the mandatory 7-step pre-write ordering for all mutating file/LSP/Git tools and SPEC.md:16 the global fail-closed rule.

### 6.2 Permission policy tiers

- **`PermissionKind`** (semantic, per-tool, declared at definition time): ReadFile, WriteFile, ExecuteBash, NetworkFetch, GitRead, GitWrite, MemoryWrite, Delegate, LSP, LSPWrite, Plan, None (`_tool.py:44-68`); maps to permission-table kinds (`:71-89`).
- **`PermissionLevel`** (gating): `read_only` (auto-allowed), `workspace_write` (auto-allowed by default), `danger` (user approval), `prompt` (always ask), `allow` (explicit override) (`tools_config.py:27-41`); per-tool table `:48-108`; default `workspace_write` (`:45`); **MCP tools default to `prompt`** (`:129-131`, SPEC-03); alias-normalized lookup so `shell` can't evade `bash` rules (`:118-125`).
- **`PermissionPolicy`** (config-level glob rules, `permissions.json`): ordered rules, **last-match-wins**, default ALLOW; reserved `doom_loop` token hard-denied by default (`check_doom_loop`, `permission_policy.py:224-240`); malformed/corrupt config **fails closed to DENY** (`:128-137,304-331,366-409`); `make_readonly_policy()` = default DENY + explicit read allowlist (`:509-540`); singleton loader (`:550-568`); atomic JSON persistence (`:411-485`). Sits above CLI context and agent rules — union of restrictions, either DENY wins (`:26-33,246-278`).
- **Mode guards:** active permission mode override blocks higher-level tools (`permissions.py:121-147`; `tools_config.py:424-444`); plan mode blocks `PlanMode.BLOCKED_TOOLS` until plan approval (SPEC.md:67 requires all mutating kinds blocked; `permissions.py:67-92`); explore mode admits only analyst-role read-only tools (`permissions.py:95-118`); read-only/untrusted-ingestion roles (`scout, analyst, explore, researcher, planner, strategic`) fail closed via `assert_lethal_trifecta_isolated()` if any mutating tool is admitted (`tool_constants.py:145-206`; SPEC.md:106).
- **Autonomous mode (HS-1):** suppresses prompts **only** for tools in the explicit operator allowlist (`set_autonomous_approve` / `CODINGAGENT_AUTONOMOUS_APPROVE`, `tools_config.py:338-387`); empty allowlist = fail-closed denial; **bash never auto-approves via a tool entry** — requires an exact canonicalized command entry (`command_approval.py:21-136`; env `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`, wildcards rejected, `tools_config.py:253-256`).
- **Approval gate:** `register_tool_gate`/`is_tool_denied`/bash-digest registry with session scoping and shutdown-cancel cleanup (`src/core/orchestration/approval_gate.py:173-347,517-558`); gate events carry `action_digest` so an approval binds to the exact action; stale approved-bash channel cleared before every evaluation (`permissions.py:251-253`); interactive Allow for bash records the digest for dispatch (`:396-399`).
- **Preview/confirmation:** diff-preview gate with 300 s review timeout and TTL'd pre-resolutions (`src/tools/_diff_gate.py:22-47`); optional blocking Accept/Reject for writes (`tools_config.py:200-204,400-421`).

### 6.3 Sandbox enforcement & `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED`

- Levels: `off` / `workspace` (default) / `full` via `CODINGAGENT_SANDBOX_LEVEL` (`sandbox.py:93,857-867`).
- Backend chain in `run_sandboxed`: bwrap (Linux; `--unshare-net` unless network allowed) → macOS `sandbox-exec` **only if available AND actually enforcing** (runtime probe; Apple-Silicon deprecation warning + `system.warning` event, `sandbox.py:133-167,614-631`) → Windows (WSL2 bwrap delegation opt-in, or native Win32 Job Object with `KILL_ON_JOB_CLOSE`, UI isolation, private TEMP, scrubbed env — `_sandbox_windows.py:1-55,147-215`) → final fallback.
- **Fail-closed by default:** `_enforcement_required()` returns True unless the operator explicitly sets `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` (or legacy `SANDBOX_ALLOW_UNENFORCED=1`) — "Explicit unsafe opt-out: by default, un-enforced host execution is denied (fail closed)" (`sandbox.py:102-107,833-854`). `SANDBOX_REQUIRE_ENFORCEMENT=1` or autonomous mode makes enforcement mandatory **regardless of opt-outs** and forbids `level="off"` (`:95-100,584-589,850-853`). Unenforced fallback prints a stderr warning + `system.warning` event (`:747-765`).
- Environment scrubbing removes secret-looking env values and dangerous loader vars before sandboxed runs (`sandbox.py:48-85`); macOS profiles mask home credential dirs/files and XDG dirs (`:180-267`); all runs go through `_run_subprocess_proc_group` so timeouts/cancellation kill the whole tree (SPEC.md:109-110; `sandbox.py:446+`).
- Receipts: successful sandboxed runs stamp `sandbox_enforced=True` (`:606,695`); `bash` surfaces it in results (`_bash_exec.py:339`); `sandbox_enforces_fs_and_network()` distinguishes real FS/network isolation from process-tree cleanup (`sandbox.py:769-783`) — the Windows Job Object path honestly reports `sandbox_enforced: False` for background tasks (`_bash_exec.py:253-254`).

### 6.4 Prompt-injection defenses

- **Sanitizer + flag:** `sanitize_tool_result` sets `_prompt_injection_detected` on results matching injection heuristics (`src/core/orchestration/graph/nodes/tool_result_safety.py:48-90`).
- **Untrusted envelopes:** web content and project skills are wrapped in nonce-fenced `<web_content nonce="…">` / `<project_skill>` envelopes; forged closers and nonce attributes escaped (`src/core/security/untrusted_envelopes.py:16,90-149`); MCP descriptions escaped at registration (`_registry.py:217-220`). SPEC.md:141 mandates order: sanitize → injection note → envelope, with `command` never wrapped.
- **Injection watch (SEC23-M2):** detections recorded per-session (tool name + timestamp only, never content; bounded 64 sessions × 32 notes, 300 s TTL); while recent, the permission stage **forces an approval gate** for `_LETHAL_TRIFECTA_MUTATING_TOOLS`; registry failure fails closed to gating (`pipeline/injection_watch.py:1-135`; `tool_execution_pipeline.py:185-202`).
- **MCP/remote URL validation:** `validate_mcp_url` shares the SSRF validator family for outbound MCP clients (`web_tools.py:244-291`); AGENTS.md requires revalidation of both initial and final redirect destinations.

### 6.5 Audit trail, traces, redaction

- **Permission audit:** `.codingAgent/permission_audit.jsonl`, JSONL `{ts, tool, decision, reason}`, 1 MiB rotation keeping last 1 000 lines, **args never logged**, failures never block execution (`tool_constants.py:36-101`). Decisions recorded: allow ("passed_all_gates"), deny ("agent_permission_rules", "spawn_allowed_tools", "role_tool_restriction").
- **Execution trace:** per-call entries `{tool, args(redacted, normalized), ts, result_ok, duration_ms, error_code}` buffered in memory and flushed per task to `.codingAgent/execution_trace.json` (PB-4 O(n²) I/O fix) (`src/core/orchestration/execution_trace.py:32-141`; append call `post_hooks.py:309-323`).
- **Session store:** every call persisted with redacted args/result (`post_hooks.py:368-377`); errors also recorded as "mistakes" (`dispatch.py:379-389`).
- **Event bus:** typed events `ToolExecuteStart`, `ToolPermissionRequired`, `ToolInvoked`, `ToolExecuteFinish`, `ToolExecuteError`, `FileModified`, `FileDeleted`, `TokenBudget(Update)` (`src/core/messaging/event_types.py` via pipeline/post_hooks call sites).
- **Redaction (`src/core/security/redaction.py`):** provider-token patterns (`:17-50`), private-key patterns (`:51-73`), URI passwords (`:74-79`), KV assignments (`:80-110`), sensitive key-name matching (`:112-146`); `is_git_internals_path` (`:262-300`), `is_secret_path` with safe doc variants/browser-profile awareness (`:148-260,301-359`); `detect_secrets`/`contains_secrets` (`:362-382`); `redact_secrets` replaces with `[REDACTED]` (`:14,385-412`); `redact_data` recursive, cycle-safe, handles bytes/keys/sensitive names (`:415-492`). Applied at: pipeline events, dry-run log, post-execution results, trace, session store, error paths, bash stdout/stderr, git output, read_file content, lsp_rename errors.

### 6.6 Rollback / revertibility

- `RollbackManager` (`src/core/orchestration/rollback_manager.py:32+`): checksummed file snapshots, directory-children snapshots, `capture_preimages` (`:721`), `rollback`/`preview_rollback` (`:370-497`), per-step commit (`:1058`), disk persistence (`:827`), retention cleanup (`:1040`).
- Pipeline captures preimages for every write-tool path arg (plus `paths/files/target_files/file_paths`, `new_path/dst_path/dst/new_name`) with revision-bound expectations; **capture failure blocks the write** (`rollback_preimage_unavailable`, `preflight.py:360-393`). SPEC.md:76: "A supported tracked write MUST NOT dispatch if any declared preimage cannot be recorded."
- Revertible set = `WRITE_TOOL_NAMES` (`constants.py:74-90`). Explicitly **non-revertible**: `bash` (arbitrary side effects), `git_commit`/`git_stash` (new history), `manage_todo` (append), delegate/checkpoint tools — documented rationale at `constants.py:148-162`.

## 7. Observations (strengths & gaps)

- **O1 — Strength: single chokepoint, defense in depth.** Every model call passes one pipeline with ~14 ordered guard stages, each failing closed (`tool_execution_pipeline.py:85-307`); alias normalization happens *before* policy checks so deny/approval rules can't be evaded via `shell`/`edit`/`ls` aliases (`tool_execution_pipeline.py:106-115`; `constants.py:211-212`).
- **O2 — Strength: uniform pre-write contract.** SPEC.md:94-101 mandates an identical 7-step order (file-safety → safe_resolve → WorkspaceGuard → deny-write → read-before-write → binary/UTF-8 → atomic write) for all 12 mutating file/LSP/Git tools, implemented via shared `_pre_write_check`/`check_file_safety`/`safe_resolve` helpers (`_file_io.py:144-163`; `_workspace_guard.py:57-146`; `_path_utils.py:14-52`). Hardlink-laundering and dangling-symlink defenses (`st_nlink > 1`, realpath checks) go beyond typical agent tooling.
- **O3 — Strength: sandbox fail-closed with honest receipts.** Unenforced execution requires an explicit env opt-out and is impossible under autonomous/`SANDBOX_REQUIRE_ENFORCEMENT` (`sandbox.py:841-854`); macOS enforcement is probed at runtime rather than assumed (`:133-167`); results carry `sandbox_enforced` receipts (`_bash_exec.py:339`).
- **O4 — Gap: Windows isolation is process-tree-only.** The Win32 Job Object backend provides KILL_ON_JOB_CLOSE cleanup/UI isolation/private TEMP but **no FS/network enforcement** ("AU-13 honesty", `_bash_exec.py:227-229`; `_sandbox_windows.py:23-25`); background spawns on Windows therefore run with `sandbox_enforced: False` (`_bash_exec.py:247-255`). Eval doc F1 (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:93-100`) predates the SEC23-M1 job-object spawn path but the isolation caveat remains.
- **O5 — Gap: permission-table drift for two read-only tools.** `security_scan` and `check_background_task` have `PermissionKind.READ_FILE`/`NONE` but **no `TOOL_PERMISSIONS` entry**, silently defaulting to `workspace_write` (`tools_config.py:44-45,118-132`). No approval is triggered today (gates fire only on danger/prompt), but the Kind↔Level tables can drift; `security_scan` also sits outside every flat toolset, reachable only via `load_tool_group("security")`.
- **O6 — Gap: `git_commit(add_all=True)` stages internal `.codingagent/` artifacts.** Secret paths are refused (`git_tools.py:185-195`) but session DB/audit/trace files are not excluded — eval finding F2 (`docs/measurements/2026-12-22-basalt-tool-evaluation.md:101-107`) still applies to current code.
- **O7 — Strength: fail-closed idempotency by construction.** `IDEMPOTENT_TOOLS` is an allowlist with the documented rationale that "a newly added tool is safe by default" (`constants.py:142-163`); timeout results distinguish `tool.timeout` from `tool.outcome_unknown` with explicit re-run guidance for non-idempotent tools (`dispatch.py:114-142`).
- **O8 — Observation: dead-ish constant.** `WORKDIR_SAFE_TOOLS` (`constants.py:113-118`) is referenced only by tests (`tests/unit/test_tool_constants.py:135`, `tests/unit/test_security_hardening_pipeline.py:131-134`) — no production consumer remains (the `permission_gateway` copy was removed); stale `.pyc` matches confirm former use.
- **O9 — Observation: count/doc drift is explainable.** Eval doc says 24 (2026-12-22, `docs/measurements/…`); current code registers 25 — `lsp_rename` landed 2026-12-23 in `dca135e` (FU23-H1). `apply_patch`'s delegation target (legacy `edit_file`) is intentionally unregistered because the name `edit_file` aliases to `edit_file_atomic` (`constants.py:223`) — a subtle dual meaning worth a doc note.
- **O10 — Strength: injection watch gives detections teeth.** The `_prompt_injection_detected` flag is no longer advisory: recent detections force approval gates on the lethal-trifecta mutating set, bounded/TTL'd, fail-closed (`injection_watch.py:1-16,111-135`; SPEC.md:141), and untrusted content is nonce-enveloped end-to-end (web, skills, MCP descriptions).

---

*All line numbers refer to the working tree at commit `722738e` (2026-12-25).*
