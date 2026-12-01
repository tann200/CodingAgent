# CodingAgent

CodingAgent is a local Python coding agent with a Textual terminal UI and a headless CLI. It runs LLM-backed coding tasks against a selected working directory, exposing file, patch, shell, repository, LSP, planning, memory, and verification tools through an orchestration layer.

This document is generated from the live codebase. For architecture, see [ARCHITECTURE.md](ARCHITECTURE.md). For the current engineering assessment, see [docs/audit/2026-11-28-full-engineering-audit.md](docs/audit/2026-11-28-full-engineering-audit.md) and the [follow-up verification audit](docs/audit/2026-11-28-follow-up-audit.md).

## Requirements

- Python 3.11 or later
- A configured model provider. Bundled provider defaults live in `src/config/providers.json` (including local Ollama, LM Studio, MLX, `llama_server`, plus cloud adapters for Groq [`qwen/qwen3.8-27b`, `openai/gpt-oss-20b`], Google Gemini via AI Studio OpenAI-compatible API [`gemini-2.5-flash`, `gemini-2.5-pro`], Anthropic [`claude-sonnet-4-6`, `claude-opus-4-6`], GitHub Copilot, and LiteLLM). API keys, active provider/model choices, and optional `policy_tier` / `model_policy_tiers` overrides are stored strictly outside the repository in user preferences (`~/.coding_agent/prefs.json`, `0o600`) or environment variables (`GROQ_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`). The TUI reports a failed preferences write instead of claiming the save succeeded, keeps the dialog open for retry, and does not switch providers on failure. A successful save refreshes any already-loaded adapter and re-probes configured providers in the background, so a new key or endpoint applies without a restart. A saved key or endpoint still marks a provider configured, not connected: the status bar distinguishes `configured` (before any probe starts), `checking…`, `reachable` (server up, selected model missing), and `model ready` (selected model confirmed by a live probe). `codingagent status`, `codingagent doctor`, the TUI startup banner, `/status`, and the TUI Settings screen all consume the same read-only effective-route projection (`src/core/inference/effective_route.py`), showing the winning source, `local`/`remote` destination, requested vs. served context, credential presence/source (never raw keys), workspace trust/permission mode, and any ignored workspace overrides; one-run `--provider`/`--model` CLI flags stay run-scoped without mutating saved user preferences. First-time local users can run `codingagent setup` (or `/setup` in the TUI) for a guided loopback-only setup (runtime discovery, installed model selection, context-capacity inspection, minimal native tool exchange, atomic save preserving prior routes on failure, and an optional disposable sample workspace); existing users can skip or ignore setup. Both headless CLI (`--output json` / `stream-json` / `text`) and the TUI report a single monotonic lifecycle status line and terminal receipt agreeing on `success`, `blocked`, `cancelled`, and `recovery-required` (with expandable check evidence and timings in the TUI), keep stalled model calls cancellable via `Esc`, and skip unnecessary summary-only model turns once final-revision verification passes.
- Optional server dependencies for HTTP/SSE/WebSocket support: `pip install -e '.[server]'`
- `aiohttp` is included in the `dev` extra for SSE/WS MCP transport acceptance; it remains optional for runtime consumers of those MCP clients.

Install the application and development dependencies:

```bash
python -m pip install -e '.[dev,server]'
```

The project metadata is authoritative for dependencies. `requirements.txt` exists for the legacy startup script and is not guaranteed to match the package constraints.

## Run

Launch the terminal UI:

```bash
codingagent
```

Run one task without the UI:

```bash
codingagent --task "Explain the current repository structure" --workdir /path/to/repository
```

Start a project-local agent workspace:

```bash
codingagent init --dir /path/to/repository
```

`init` creates the configured workspace context directory (`.codingAgent/` by default) with agent configuration, hooks, and a project instruction file. `src.core.config_loader.resolve_project_config_paths()` is the single precedence chain: bundled defaults < user config < `<workdir>/<context>/config.json` < `config.local.json` < `settings.json` < `settings.local.json` (later entries win). `init`, `mcp add`, `--validate-config`, `status`, hot reload, and project settings all consume this resolver; untrusted workspace keys cannot escalate permissions or provider configuration. Use `codingagent --help` for the complete command surface. Key commands include `init`, `setup`, `system-prompt`, `session`, `status`, `doctor`, `local-launch`, `context-report`, `bench-diff`, `skill`, `mcp`, and `diff`.

MCP setup is opt-in and conservative. `codingagent mcp init --preset common --dry-run` previews the reviewed filesystem/git/docs subset; remove `--dry-run` and add `--yes` in headless shells to write it. `codingagent mcp add docs --url https://example.com/mcp --bearer-token-env-var DOCS_TOKEN --expose codemode --read-only --yes` stores only the token *variable name* in config. `mcp list`, `mcp inspect <name>`, `mcp doctor`, `mcp enable|disable|remove`, and `mcp status` are offline and redacted. Canonical entries live in `mcp.servers` (list or map); `mcpServers` and workspace `.mcp.json` are imported through the MCP resolver, `${workspaceFolder}` is interpolated, and workspace entries cannot self-certify as global or trusted. Live tools register as `mcp__<server>__<tool>` with `<server>/<tool>` executable aliases that are not advertised; unknown or hidden MCP tools stay out of the model schema. The interactive TUI `/mcp add` requires a **Trust and add** confirmation; `/mcp status --live` reads manager state. Headless `mcp status --live` reports that no live manager exists in the CLI process.

Diagnose local model engines (Ollama, LM Studio, MLX, llama-server, vLLM, LiteLLM), inspect zero-config local runtime auto-tuning (`n_ctx`, KV quant, RAM headroom, recommended flat toolset), size local `.gguf` files safely (`local-launch` uses a pure-stdlib DoS-bounded GGUF v2/v3 header reader with `O_NOFOLLOW` + regular-file verification), and validate native tool schemas (automatically probing the live discovered local model with a cold-load-safe 30s timeout):

```bash
codingagent doctor
codingagent doctor --json
codingagent doctor --provider ollama --validate-tools
codingagent local-launch /path/to/model.gguf --script
codingagent local-launch /path/to/model.gguf --json --memory-gb 16
codingagent context-report --tier nano
codingagent context-report --tier frontier-flat --json
codingagent bench-diff baseline.json candidate.json --threshold 0.02
python -m src.core.evaluation protocol-check --manifest protocol.json --results trials.json --json
```

`protocol-check` is the offline SWE-bench comparison gate: it rejects a report
unless frozen fixtures, identical runtime settings, a complete deterministic
fault lane, exact observed pytest node IDs, and zero false success are present.
Speed/latency claims are not eligible until it exits `0`; see
[the comparison protocol](docs/measurements/2026-11-30-swebench-comparison-protocol.md).
No benchmark run or peer comparison is implied by this check.

`context-report` estimates token cost with the same deterministic ~4 chars/token rule used by the prompt builder, not a provider tokenizer. Effective tool-schema ceilings are 10/10/14/18 visible tools for `nano`/`compact`/`standard`/`frontier`; dynamic extras and explicitly exposed MCP tools count toward the same ceiling, while unknown MCP tools stay hidden. Within that ceiling, visible MCP tools are further capped at 2/3/6/10 per tier. Add `--include-mcp` to register config-declared MCP tool names offline and include them in that budget. `doctor` reports the same budget without contacting a provider. See [ARCHITECTURE.md](ARCHITECTURE.md) for the language decision and [docs/plan/2026-11-29-python-viability-tools-mcp-plan.md](docs/plan/2026-11-29-python-viability-tools-mcp-plan.md) for the staged MCP work.

List, inspect, and export progressive-disclosure `SKILL.md` skills (discovered in precedence order `.codingagent/skills/` > `.agents/skills/` > `.claude/skills/` > `~/.codingagent/skills/` > bundled; single-agent playbooks loaded on demand via `load_skill` over the 3 canonical flat toolsets `compact-flat` / `standard-flat` / `frontier-flat`, with opt-in `delegate_task(mode="scout"|"worktree")` excluded from `compact-flat`) for Agensi, Claude Code, and Cursor:

```bash
codingagent skill list
codingagent skill export polyglot-verify --target claude
codingagent skill export --all --target agensi
```

In the interactive Textual TUI (`codingagent`), the prompt opens directly for input (use `Ctrl+P` / `Ctrl+O` for the native Command Palette, `Ctrl+B` to toggle the responsive sidebar — auto-hidden below 110 columns — `Shift+Tab` to toggle Plan Mode, and `Ctrl+R` or `/sessions` to browse past sessions). Use slash commands in the prompt:
- `/setup` — Open the keyboard-only guided loopback setup wizard (discover local runtimes, pick an installed model, verify context and a minimal tool exchange, save atomically, and optionally launch a disposable sample).
- `/status` — Inspect active provider, model, `ModelRuntimePolicy` tier, flat toolset, verification mode, parallel read limit, and character output ceiling.
- `/doctor` — Run local model reachability, latency, context estimation, and tool schema diagnosis directly inside chat.
- `/skills` or `/skills <name>` — List discovered workspace/user/bundled skills or inspect skill instructions; type `/<skill-name> <request>` to invoke a skill directly.
- `/theme [name]` — List or switch between all built-in Textual dark & light themes (persisted in TUI settings).
- `/advisor [status|model <name|off>|handoff on|off|reset]` — Configure the opt-in budgeted strategic advisor (`ask_advisor`, dormant by default, hard-capped at `max_uses=3` per session, with optional human handoff).
- `/btw <question>` — Run a parallel read-only side question (`read_file`, `grep`, `list_files`, `find_files`) over a frozen context snapshot without mutating main conversation history.
- `/queue [ls|pop|clear|<prompt>]` — Inspect, edit, or enqueue plain-text follow-up prompts replayed sequentially once idle.
- `/reasoning [off|low|medium|high|unset|status]` (aliases `/effort`, `/thinking`) — Control portable reasoning effort / thinking-token budgets across local (`llama-server`, Ollama) and cloud providers (also configurable headlessly via `--reasoning`).
- `/compact` — Trigger deterministic compaction of conversation context.

Headless and CI automation flags include:

```bash
# Live sanitized NDJSON lifecycle stream terminated by authoritative {type:"result", status, result, usage} (exit 0 only on complete)
codingagent --task "Run tests and fix failures" --output stream-json
# Ephemeral private session: zero SQLite, memory, or trace writes to .codingAgent/ while allowing workspace edits
codingagent --task "Refactor parser" --private
# Isolated timestamped git worktree with local squash-merge on exit (never auto-pushes; interactive conflict prompt)
codingagent --task "Add feature" --parallel
```

All headless formats return `0` only for a terminal complete status, `130` for
cancellation, and `1` for failure, non-terminal, or unknown statuses. A missing
`--resume-session` and a failed `--parallel` finalize also exit non-zero. These
are offline-certified process-boundary guarantees; they do not certify live
adversarial model compliance.

Project instructions are loaded from ancestor `AGENTS.md` / `CLAUDE.md` files with tier-scaled prompt budgets (`nano`: 1,600 chars, `compact`/`small`: 3,200 chars omitting `ARCHITECTURE.md`, `standard`/`medium`: 8,000 chars, `frontier`/`large`: 12,000 chars including root `ARCHITECTURE.md` capped at 3,000 chars), and nested subtree `AGENTS.md` / `CLAUDE.md` files are loaded lazily (deduplicated by SHA-256 and wrapped in nonce-fenced `<project_instructions>` envelopes) when reading or editing files beneath the workspace root.

## Safety Model

Normal agent tool calls go through a centralized execution pipeline that applies tool normalization, permission checks, read-before-write rules, workspace checks, approval handling, validation, snapshots, hooks, and telemetry. Interactive approval gates are pending-only and bound to both the originating session and a canonical digest of the action shown to the operator; forged, stale, foreign-session, mismatched-digest, or digest-less resolutions cannot approve a different digest-bound action. Subagent roles do not receive `delegate_task`; a real child attempt is denied by the pipeline before any grandchild session can be created. Tool output strings are dynamically capped using tier-adaptive truncation scaled to the active `ModelRuntimePolicy` (nano: 6,000 chars; compact: 12,000 chars; standard: 24,000 chars; frontier: 48,000 chars). Use the least permissive mode that satisfies the task:

```bash
codingagent --task "Inspect this repository" --permission-mode read_only
codingagent --task "Update one test" --permission-mode workspace_write
codingagent --task "Plan an upgrade" --dry-run
```

`--autonomous` does not approve gated tools unless their canonical names are explicitly passed with `--autonomous-approve`. Do not use `--autonomous-approve '*'` unless you accept every gated action. Shell commands are stricter: even `--autonomous-approve bash` or `*` never authorizes `bash`; each command must be listed verbatim via `--autonomous-approve-bash` (repeatable) or newline-separated `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`. Wildcards and malformed shell are rejected, and approvals are workdir-bound.

Shell containment fails closed by default when an enforcing sandbox backend is unavailable (or can be configured via `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`). Inside enforcing sandboxes (`bwrap` / macOS `sandbox-exec`), host credential directories (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.docker`, `$XDG_CONFIG_HOME/{gh,gcloud,op,sops/age}`) are masked by default; pass `--sandbox-expose <path>` (repeatable) to expose a specific path read-only when required. File reads/writes and `grep` enforce lexical + realpath checks blocking secret files (while keeping `.env.example`/`.sample`/`.template` and `*.pub` readable), `.git` internals, dangling symlink writes, and multi-hardlink (`st_nlink > 1`) files. Evaluation and SWE-bench test commands use the same sandbox analyzer and OS backend with a minimal scrubbed environment; a missing enforcing backend is a verification error, not a silent host fallback. Default scenario checks reject vacuous tests and hardcoded returns, and SWE-bench grading credits only exact pytest node IDs. An explicit `web.ssrf_allowlist` entry applies to both URL validation and the connected-peer rebinding check; local HTTPS loopback fetches are accepted as inert nonce-fenced `web_content`, while external sites and configured reverse proxies remain unverified. Treat server-enabled deployments as trusted local use only.

## Test And Quality Commands

```bash
python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
python -m ruff check src tests tui --select=E,F,W --ignore=E501
python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary
```

The offline gate excludes `real_llm`, `lmstudio`, and `ollama` tests. `tests/integration/test_live_provider_adapters.py` also registers `gemini`/`google` but remains `real_llm`-marked, so the same filter excludes it. Live checks must be requested explicitly and skip cleanly when the endpoint, model, or credential is unavailable:

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 \
  python -m pytest tests/integration/test_live_provider_adapters.py \
  -m ollama -p no:logging -o addopts='' -q
python -m pytest tests/integration/test_live_provider_adapters.py \
  -m lmstudio -p no:logging -o addopts='' -q
python -m pytest tests/e2e/test_crud_lm_studio.py \
  -m lmstudio -p no:logging -o addopts='' -q
python -m pytest tests/integration/test_live_provider_adapters.py \
  -m gemini -p no:logging -o addopts='' -q
```

On 2026-11-28 the Ollama selection passed against `http://127.0.0.1:11434` using `qwen3.5:9b` (`1 passed`), and the Gemini selection passed with a low-token `gemini-2.5-flash` call using a locally stored credential (`1 passed`); no credential was printed. After Gemma 4 E4B Instruct was loaded into LM Studio, the LM Studio adapter integration test passed (`1 passed`) and the updated LM Studio E2E smoke suite passed (`2 passed`) against `gemma-4-e4b-it`. `doctor --provider lm_studio --model gemma-4-e4b-it --validate-tools --json` reported `status: healthy`, `live_n_ctx: 16384`, a nano/compact-flat policy with 10 valid tool schemas, and `server_acceptance_ok: true`. The older hardcoded Qwen LM Studio case was updated because that model could not be loaded on this 16 GB host. These are adapter-generation and schema-acceptance proofs.

A marked live unattended acceptance suite now runs a real CLI subprocess against the local Ollama llama.cpp runner (`tests/acceptance/test_live_ollama_task_completion.py`, `1 passed` on 2026-11-29). It skips cleanly when no `qwen3.5` model is loaded and is excluded from offline gates. It certifies unattended task completion and prompt-context construction, not general model accuracy. A second marked suite (`tests/acceptance/test_live_ollama_adversarial.py`, `4 passed`) showed that plain, tool-result-shaped, HTML-shaped, and MCP-JSON-shaped file-delivered injections did not suppress the required deliverable; these are deterministic file-delivered cases, not a general adversarial certificate or live web/MCP transport-channel proof. Single-run local wall-clock measurements on this host were `0.06s` for `--help`, `0.35s` for `system-prompt`, `0.30s` for `context-report`, and `6.50s` for a deterministic live CLI task; these observations are not SLAs. The live CLI result now reports provider token counts (`2113` input / `40` output on a direct check). `.venv/bin/python scripts/measure_context_overhead.py` provides offline local observations for indexed repository retrieval (`222.72ms` / `14` matches and `226.49ms` / `173` matches) and a synthetic stale-output case that reduced estimated tokens from `6008` to `2402` (`60.0%`). A separate marked live probe (`tests/acceptance/test_live_ollama_context_waste.py`, `1 passed`) measured provider-reported input tokens of `15` compact, `2073` stale, and `945` after production condensation on the loaded `qwen3.5:9b` model (`1128` saved, `54.4%`); it is a bounded provider-level observation, not an end-to-end benchmark, SLA, or general cross-provider ratio. Offline regressions plus real local stdio, HTTP Streamable, SSE, and WebSocket MCP probes and a real local HTTPS web-page probe verify that web and MCP content is wrapped in nonce-fenced untrusted envelopes; external live web channels remain untested.

The CI workflow defines the maintained quality (including TUI single-source tree enforcement), mock integration, mock E2E, acceptance, platform smoke, benchmark, and optional live-provider jobs. Full test collection requires the `server` extras because server tests import FastAPI and Uvicorn.

## Repository Layout

- `src/main.py`: installed CLI entry point and TUI/headless dispatch.
- `src/core/`: orchestration, graph workflows, providers, memory, indexing, evaluation, telemetry, and configuration.
- `src/tools/`: registered tool implementations and local safety helpers.
- `src/server/`: optional FastAPI task, event-streaming, scheduler, and WebSocket interfaces.
  Tasks sharing a session ID run one at a time. `CODINGAGENT_TASK_TIMEOUT` sets a cooperative execution timeout in seconds. When `CODINGAGENT_ADMIN_TOKEN` or `CODINGAGENT_METRICS_AUTH` is set, `/metrics` requires authentication; only authenticated responses include per-client `session_id` labels, while aggregate counters remain available.
- `tui/`: Textual UI and bridge to the core event bus. Presentation modules use `AgentBridge` / `BridgeUiServicesMixin`; static and dynamic guards allow only bridge implementation files to import backend packages directly.
- `src/config/`: providers, toolsets, roles, skills, formatters, and LSP configuration.
- `tests/`: unit, integration, E2E, benchmark, acceptance, and real-provider test suites.
- `docs/audit/`: audit instructions and the source-derived audit reports.

## Current Limitations

- The live execution engine uses a native async 6-stage `AgentRunner` (`initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`) across all model profiles (`nano` `<8.5B` and `compact` `9-14B` with 10 flat tools, `standard` `15-70B` dense/MoE with 14 flat tools, and `frontier` with 18 flat tools); read-only `git_read` and `lsp` are dynamically omitted outside `.git` workspaces or without an installed LSP server, `check_background_task` and `read_tool_output` are omitted until a background task or evicted output exists in the session, and `frontier-flat` exposes `load_tool_group(group="git-write|memory|ast")` for on-demand specialized tools. `ModelRuntimePolicy` scales budgets, read-only wave parallelism, content-type tool output reduction (with on-demand `read_tool_output(handle)` inspection and Context-Aware Read Guard previews on `read_file`), and targeted vs. full verification rather than diverging pipeline topology.
- Session persistence uses a single canonical SQLite `SessionStore` (WAL + FTS5) with portable redacted JSONL export/import (`jsonl_io.py`), transactional file rollback via `RollbackManager`, on-demand `TurnGroup`-atomic compaction (`CompactionEngine`), and strictly opt-in `VectorStore` semantic embeddings (`CODINGAGENT_ENABLE_VECTOR_STORE=1`). A failed rollback keeps the transaction open and reports a bounded, redacted residual-file manifest instead of claiming a clean settlement; the snapshot identity and residual paths stay in SQLite across task reset and restart and can be inspected with `codingagent session errors <session_id> [--workdir DIR] [--json]`. Files under the sessions directory are redacted JSON projections (`src/core/session_snapshot.py`) for CLI/TUI listing and resume; they are not a second session store. All compaction producers and readers share one v2, nonce-fenced untrusted-data marker (`src/core/memory/compaction_marker.py`); legacy shapes are migrated on read, never interpreted as instructions.
- Mutating task completion is governed by evidence-based completion contracts, polyglot verification with Deferred Rollback during bounded retries, and a fail-closed Transaction Settlement Guard in `finalize` that rolls back unverified snapshots on failure or cancellation.
- Quality engineering is built into the turn lifecycle through one bundled `engineering-lifecycle` playbook with seven bounded phase cards (`scope`, `implement`, `review`, `repair`, `approval`, `resume`, `acceptance`). The live loop selects one card per turn from deterministic handoff state, reads it only from the installed skill bundle, and injects it after the cached prompt prefix; workspace skills cannot shadow it. Advisory `minimal / standard / strict` quality profiles control card verbosity: `nano`/`compact` tiers default to `minimal`, `standard` to `standard`, and `frontier` to `strict` (which adds an installed `Acceptance` evidence footer). Profiles never alter permissions, budgets, routing, verification verdicts, settlement, or report shape; cards are omitted rather than truncated when over budget. Final responses expose a redacted `quality_report` with check outcomes (`passed`/`failed`/`error`/`skipped`/`unknown`), verification coverage, validation-debt status, settlement state, and modified-file count; diagnostic text, paths, and command output are never echoed, except the bounded redacted residual-path manifest required to reveal a failed rollback settlement.
- Model escalation is opt-in and disabled by default. A run can switch provider/model only when an operator supplies an explicit target and confirmation through `--escalate-provider`, `--escalate-model`, and `--confirm-escalation` (or a trusted `cli`/`tui`/`user_config` source). It is capped at one confirmed use per run, never inferred from credentials or fallback candidates, never exposed as a graph node or model-callable tool, and never persisted as a new default. Workspace and workspace-skill configuration cannot enable escalation.
- Code retrieval is symbol-oriented and is not guaranteed before every planning or editing path.
  It can match parts of a camelCase identifier. If an edit temporarily leaves a file unparseable, lookup may return its last successfully indexed symbols until the file parses again or is removed.
  Repository context can also show files ranked by imports and matching test filenames. Active language servers receive edit and deletion notifications, so later LSP queries see the updated documents.
- HTTP task execution, when enabled, must remain loopback-bound and restricted to approved workspace roots; it is not a multi-tenant service boundary. Acceptance coverage exercises a real in-process `Orchestrator` behind the HTTP app with a scripted model adapter, authentication, workdir rejection, `agent.end`, and cancellation. A real loopback uvicorn socket is also accepted with one and two independent HTTP clients and with real multi-client WebSocket clients proving session isolation, admin `all` visibility, token/Origin rejection, and dynamic subscribe/unsubscribe. Lifespan cases verify that a non-loopback bind fails closed without an admin token and enforces `/tasks` auth with one. A raw loopback TCP relay verifies that HTTP auth/workdir checks and WebSocket token/Origin guards survive a proxy socket; a local self-signed TLS-terminating relay verifies them again over `https`/`wss`. `POST /approval` fails closed without `CODINGAGENT_ADMIN_TOKEN`, requires an active task, and only resolves a pending gate whose registered session and SHA-256 action digest both match. Configured reverse-proxy behavior (`X-Forwarded-*`, proxy trust rules) and true external exposure have not been accepted.
- Local context budgeting now prefers live runtime `n_ctx` values from LM Studio, llama-server, and Ollama when available, and uses the same window for prompt/snippet quotas, compaction monitoring, and request output caps. Providers without a live probe keep their existing static defaults.
- Real macOS `sandbox-exec` enforcement is acceptance-tested for write confinement and network denial; Linux `bwrap` and Windows sandbox enforcement remain unverified. Sandbox availability still fails closed by default unless an explicit unconfined opt-out is set.

See the audit for evidence, severity, and the prioritized remediation roadmap.
