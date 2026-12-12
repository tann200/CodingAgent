# CodingAgent

CodingAgent is a local Python coding agent with a Textual terminal UI and a headless CLI. It runs LLM-backed coding tasks against a selected working directory, exposing file, patch, shell, repository, LSP, task-tracking, web/MCP, and verification tools through an orchestration layer.

This document is generated from the live codebase. For architecture, see [ARCHITECTURE.md](ARCHITECTURE.md). For the latest engineering assessment, see the [December 10 audit](docs/audit/2026-12-10-full-engineering-audit.md).

## Requirements

- Python 3.11 or later
- A configured model provider. Bundled provider defaults live in `src/config/providers.json` (including local Ollama, LM Studio, MLX, `llama_server`, plus cloud presets for Anthropic [`claude-sonnet-4-6`, `claude-opus-4-6`, `claude-haiku-4-5`], OpenAI [`gpt-5`, `gpt-4o`, `o3`, `o4-mini`], OpenRouter, Groq [`qwen/qwen3.8-27b`, `openai/gpt-oss-20b`], Google Gemini via AI Studio OpenAI-compatible API [`gemini-3.5-flash`, `gemini-2.5-flash`], NVIDIA NIM [`https://integrate.api.nvidia.com/v1`], GitHub Copilot, and LiteLLM). API keys, active provider/model choices, and optional `policy_tier` / `model_policy_tiers` overrides are stored strictly outside the repository in user preferences (`~/.coding_agent/prefs.json`, `0o600`) or environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `NVIDIA_API_KEY`). The TUI reports a failed preferences write instead of claiming the save succeeded, keeps the dialog open for retry, and does not switch providers on failure. A successful save refreshes any already-loaded adapter and re-probes configured providers in the background, so a new key or endpoint applies without a restart. A saved key or endpoint still marks a provider configured, not connected: the status bar distinguishes `configured` (before any probe starts), `checking…`, `reachable` (server up, selected model missing), and `model ready` (selected model confirmed by a live probe). `codingagent status`, `codingagent doctor`, the TUI startup banner, `/status`, and the TUI Settings screen all consume the same read-only effective-route projection (`src/core/inference/effective_route.py`), showing the winning source, `local`/`remote` destination, requested vs. served context, credential presence/source (never raw keys), workspace trust/permission mode, and any ignored workspace overrides; one-run `--provider`/`--model` CLI flags stay run-scoped without mutating saved user preferences. First-time local users can run `codingagent setup` (or `/setup` in the TUI) for a guided loopback-only setup (runtime discovery, installed model selection, context-capacity inspection, minimal native tool exchange, atomic save preserving prior routes on failure, and an optional disposable sample workspace); existing users can skip or ignore setup. Both headless CLI (`--output json` / `stream-json` / `text`) and the TUI report a single monotonic lifecycle status line and terminal receipt agreeing on `success`, `blocked`, `cancelled`, and `recovery-required` (with expandable check evidence and timings in the TUI), keep stalled model calls cancellable via `Esc`, and skip unnecessary summary-only model turns once final-revision verification passes.
- For SSE or WebSocket MCP, install `python -m pip install '.[mcp]'` from the checkout. The base install supports stdio and Streamable HTTP without `aiohttp`; the `dev` extra also includes it for acceptance tests.

Install the application and development dependencies:

```bash
python -m pip install -e '.[dev]'
```

The project metadata is authoritative for dependencies. `requirements.txt` exists for the legacy startup script and is not guaranteed to match the package constraints.

## Run

Launch using the OS startup script (auto-bootstraps Python 3.11+ `.venv` from `pyproject.toml`, preserves your current working directory, and forwards all CLI arguments):

```bash
# macOS
./scripts/start_macos.sh

# Generic Linux (Debian/Ubuntu, Fedora/RHEL, Arch, Alpine, WSL2)
./scripts/start_linux.sh

# Windows (PowerShell or Command Prompt)
.\scripts\start_windows.ps1
scripts\start_windows.bat
```

Or launch directly once installed into your active environment:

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

`init` creates the configured workspace context directory (`.codingAgent/` by default) with agent configuration, hooks, and a project instruction file. `src.core.config_loader.resolve_project_config_paths()` is the single precedence chain: bundled defaults < user config < `<workdir>/<context>/config.json` < `config.local.json` < `settings.json` < `settings.local.json` (later entries win). `init`, `mcp add`, `--validate-config`, `status`, hot reload, and project settings all consume this resolver; untrusted workspace keys cannot escalate permissions or provider configuration. Use `codingagent --help` for the complete command surface. Key commands include `init`, `setup`, `system-prompt`, `session`, `status`, `doctor`, `local-launch`, `context-report`, `bench-diff`, `eval`, `hooks`, `security`, `skill`, `mcp`, and `diff`.

MCP setup is opt-in and conservative. `codingagent mcp init --preset common --dry-run` previews the reviewed filesystem/git/docs subset; remove `--dry-run` and add `--yes` in headless shells to write it. `codingagent mcp add docs --url https://example.com/mcp --bearer-token-env-var DOCS_TOKEN --expose codemode --read-only --yes` stores only the token *variable name* in config. `mcp list`, `mcp inspect <name>`, `mcp doctor`, `mcp enable|disable|remove`, and `mcp status` are offline and redacted. Canonical entries live in `mcp.servers` (list or map); `mcpServers` and workspace `.mcp.json` are imported through the MCP resolver, `${workspaceFolder}` is interpolated, and workspace entries cannot self-certify as global or trusted. Live tools register as `mcp__<server>__<tool>` with `<server>/<tool>` executable aliases that are not advertised; unknown or hidden MCP tools stay out of the model schema. The interactive TUI `/mcp add` requires a **Trust and add** confirmation; `/mcp status --live` reads manager state. Headless `mcp status --live` reports that no live manager exists in the CLI process.

Diagnose local model engines (Ollama, LM Studio, MLX, llama-server, vLLM, LiteLLM), inspect zero-config local runtime auto-tuning (`n_ctx`, KV quant, RAM headroom, recommended flat toolset), size local `.gguf` files safely (`local-launch` uses a pure-stdlib DoS-bounded GGUF v2/v3 header reader with `O_NOFOLLOW` + regular-file verification), and validate native tool schemas (automatically probing the live discovered local model with a cold-load-safe 30s timeout):

```bash
codingagent doctor
codingagent doctor --json
codingagent doctor --provider ollama --validate-tools
codingagent local-launch /path/to/model.gguf --script
codingagent local-launch /path/to/model.gguf --json --memory-gb 16
codingagent local-launch /path/to/Qwen4-35B-A3B-IQ3_XXS-00001-of-00002.gguf --memory-gb 8 --system-ram-gb 32 --script
codingagent context-report --tier nano
codingagent context-report --tier frontier-flat --json
codingagent bench-diff baseline.json candidate.json --threshold 0.02
codingagent eval list
codingagent eval protocol-check --manifest protocol.json --results trials.json --json
codingagent hooks status --workdir /path/to/repository
codingagent hooks approve --workdir /path/to/repository
codingagent security all --workdir /path/to/repository
codingagent security diff --fail-on high --json
```

Local provider defaults (`lm_studio`, `ollama`, `llama_server`, `mlx_lm`, `litellm`) bind `127.0.0.1` instead of `localhost` to avoid Windows IPv6 (`::1`) connect-timeout stalls on IPv4-only local servers. On heterogeneous multi-GPU Windows/Linux hosts (e.g., an RTX 5070 Ti + RTX 5060 Ti with a ~2:1 bandwidth ratio), launch `llama-server` directly with tensor splitting matched to the GPU bandwidth ratio and point CodingAgent at `--provider llama_server` (`LLAMA_SERVER_URL=http://127.0.0.1:8080/v1`) for +25–36% higher decode throughput than an even 50/50 layer split (see [2026-12-05-windows-dual-gpu-qwen38-27b-benchmark.md](docs/measurements/2026-12-05-windows-dual-gpu-qwen38-27b-benchmark.md); cloud 12-task reference runs are recorded in [2026-12-07-gemini-35-flash-lite-benchmark.md](docs/measurements/2026-12-07-gemini-35-flash-lite-benchmark.md) and [2026-12-07-nvidia-nemotron-35-super-120b-benchmark.md](docs/measurements/2026-12-07-nvidia-nemotron-35-super-120b-benchmark.md)):

```bash
llama-server -m /path/to/model.gguf --host 127.0.0.1 --port 8080 \
  --ctx-size 32768 --parallel 1 --flash-attn on \
  --split-mode tensor --tensor-split 67,33 --no-mmproj \
  --cache-type-k f16 --cache-type-v f16
```

`protocol-check` is the offline SWE-bench comparison gate: it rejects a report
unless frozen fixtures, identical runtime settings, a complete deterministic
fault lane, exact observed pytest node IDs, and zero false success are present.
Speed/latency claims are not eligible until it exits `0`; see
[the comparison protocol](docs/measurements/2026-11-30-swebench-comparison-protocol.md).
No benchmark run or peer comparison is implied by this check.

`context-report` estimates token cost with a deterministic ~4 chars/token rule, not a provider tokenizer. The live schema selector enforces both the 10/10/14/18 tool ceilings and estimated 1,300/1,300/1,900/2,500 schema-token ceilings for `nano`/`compact`/`standard`/`frontier`. It skips schemas that do not fit rather than sending incomplete definitions. Explicitly exposed MCP tools share those budgets and have additional per-tier caps of 2/3/6/10. Add `--include-mcp` to include config-declared MCP tools in the offline report.

List, inspect, and export progressive-disclosure `SKILL.md` skills (discovered in precedence order `.codingagent/skills/` > `.agents/skills/` > `.claude/skills/` > `~/.codingagent/skills/` > bundled; single-agent playbooks loaded on demand via `load_skill` over the 3 canonical flat toolsets `compact-flat` / `standard-flat` / `frontier-flat`) for Agensi, Claude Code, and Cursor:

```bash
codingagent skill list
codingagent skill export polyglot-verify --target claude
codingagent skill export --all --target agensi
```

In the interactive Textual TUI (`codingagent`), the prompt opens directly for input. Global keybindings:
- `Ctrl+P` / `Ctrl+O` — Native Command Palette
- `Ctrl+B` — Toggle responsive right sidebar (auto-hidden below 110 columns)
- `Ctrl+L` — Toggle Console log drawer
- `Ctrl+R` — Browse saved sessions (`/sessions`)
- `Shift+Tab` — Toggle Plan Mode
- `Esc` — Cancel the running agent / active prompt
- `Alt+Y` / `Alt+A` / `Alt+N` — Allow / Always Allow / Deny in the docked Approval Bar

Offline approval UI tests exercise inline bash buttons and keyboard decisions, checking that the tool ID, session ID, and action digest reach the bridge unchanged. These tests do not certify platform sandbox enforcement.

Shared Python, Node/JavaScript, TypeScript, and Go coding exercises can be run
through either the real headless CLI or the Textual TUI. See
[`tests/exercises/README.md`](tests/exercises/README.md) for offline fixture checks,
explicit live-Google opt-in, toolchain requirements, and pass criteria.

Use slash commands in the prompt:
- `/setup` — Open the keyboard-only guided loopback setup wizard (discover local runtimes, pick an installed model, verify context and a minimal tool exchange, save atomically, and optionally launch a disposable sample).
- `/status` — Inspect active provider, model, `ModelRuntimePolicy` tier, flat toolset, verification mode, parallel read limit, and character output ceiling.
- `/doctor` — Run local model reachability, latency, context estimation, and tool schema diagnosis directly inside chat.
- `/security [all|diff|secrets|sast|deps] [path]` — Run deterministic workspace security scans (secret leaks, Python AST & polyglot SAST, dependency hygiene, or git diff) directly inside chat.
- `/skills` or `/skills <name>` (alias `/skill`) — List discovered workspace/user/bundled skills (including `quality-engineering`, `security-testing`, `engineering-lifecycle`, and `polyglot-verify`) or inspect skill instructions; type `/<skill-name> <request>` to invoke a skill directly.
- `/theme [name]` — List or switch between all built-in Textual dark & light themes (persisted in TUI settings).
- `/queue [ls|pop|clear|<prompt>]` — Inspect, edit, or enqueue plain-text follow-up prompts replayed sequentially once idle.
- `/reasoning [off|low|medium|high|unset|status]` (aliases `/effort`, `/thinking`) — Control portable reasoning effort / thinking-token budgets across local (`llama-server`, Ollama) and cloud providers (also configurable headlessly via `--reasoning`).
- `/revert [id]` — Revert file mutations to an existing saved workspace snapshot (no effect if no snapshot exists for the selected step/session).
- `/compact` — Trigger deterministic compaction of conversation context.
- `/share` / `/export` — Export conversation to a Markdown file (and clipboard if `pyperclip` is installed).
- Interactive agent clarification questions (`ask_user`) render in the docked inline Question Prompt Bar with numbered choices and free-text fallback (`ask_user` is automatically omitted in headless/autonomous runs).

Both TUI diff layouts show the entire bounded, redacted preview for confirmation-required edits. If a preview is incomplete, it is labeled as such. Delete and rename approvals are refused if the observed source changes while review is pending or the rename destination is no longer absent. This is a stale-review check, not a filesystem lock. Rollback of folders explicitly created by `create_directory` removes only empty new directories, including new parents; unexpected contents are left for operator recovery.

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

Normal agent tool calls go through a centralized execution pipeline that applies tool normalization, permission checks, read-before-write rules, workspace checks, approval handling, validation, snapshots, and hooks. Interactive approval gates are pending-only and bound to both the originating session and a canonical digest of the action shown to the operator; forged, stale, foreign-session, mismatched-digest, or digest-less resolutions cannot approve a different digest-bound action. Tool output strings are dynamically capped using tier-adaptive truncation scaled to the active `ModelRuntimePolicy` (nano: 6,000 chars; compact: 12,000 chars; standard: 24,000 chars; frontier: 48,000 chars). Use the least permissive mode that satisfies the task:

```bash
codingagent --task "Inspect this repository" --permission-mode read_only
codingagent --task "Update one test" --permission-mode workspace_write
codingagent --task "Plan an upgrade" --dry-run
```

`--autonomous` does not approve gated tools unless their canonical names are explicitly passed with `--autonomous-approve`. Do not use `--autonomous-approve '*'` unless you accept every gated action. Shell commands are stricter: even `--autonomous-approve bash` or `*` never authorizes `bash`; each command must be listed verbatim via `--autonomous-approve-bash` (repeatable) or newline-separated `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`. Wildcards and malformed shell are rejected, and approvals are workdir-bound.

Shell containment fails closed by default when an enforcing sandbox backend is unavailable (or can be configured via `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`). Only Linux `bwrap`, enforcing macOS `sandbox-exec`, and opted-in Windows WSL2 `bwrap` delegation (`CODINGAGENT_WINDOWS_WSL_SANDBOX=1`, requiring WSL2 + `bubblewrap`) satisfy `sandbox_enforces_fs_and_network()`; default Windows Job Objects provide process/UI/temp limits only and do not unlock sandbox-only shell relaxations. Inside enforcing sandboxes (`bwrap` / macOS `sandbox-exec`), host credential directories (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, `~/.docker`, `$XDG_CONFIG_HOME/{gh,gcloud,op,sops/age}`) and sensitive dotfiles (`.netrc`, `.pgpass`, `.pypirc`, `.npmrc`, `.git-credentials`, shell histories) are masked by default, and macOS SBPL additionally denies `/private/var/folders`, cross-process signals, AppleEvents, and sensitive Mach services (Keychain/pasteboard); pass `--sandbox-expose <path>` (repeatable) to expose a specific path read-only when required. `--private` disables cross-provider/model fallback as well as disk persistence. File reads/writes and `grep` enforce lexical + realpath checks blocking secret files (while keeping `.env.example`/`.sample`/`.template` and `*.pub` readable), `.git` internals, dangling symlink writes, and multi-hardlink (`st_nlink > 1`) files. Evaluation and SWE-bench test commands use the same sandbox analyzer and OS backend with a minimal scrubbed environment; a missing enforcing backend is a verification error, not a silent host fallback. Default scenario checks reject vacuous tests and hardcoded returns, and SWE-bench grading credits only exact pytest node IDs. An explicit `web.ssrf_allowlist` entry (leading `.` required for subdomain suffixes) applies to both URL validation and the connected-peer rebinding check; local HTTPS loopback fetches are accepted as inert nonce-fenced `web_content`, while external sites and configured reverse proxies remain unverified.

For supported file writes, the tool pipeline blocks mutation if it cannot record the target's original state. An unexpected graph error rolls back any open step before returning, without asking another model for an explanation. If rollback fails, the CLI and TUI report that recovery is required; use `codingagent session errors <session_id>` for the recovery record when persistence is enabled. Shell and remote tool side effects are not covered by file rollback.

When diff confirmation is enabled, `write_file` and `edit_file_atomic` need an interactive responder. Approval is specific to the displayed request, and the tool does not auto-format the content after approval.

## Environment Variables

| Variable | Purpose |
| --- | --- |
| `CODINGAGENT_DATA_DIR` | Override user data/config/sessions/prefs directory (default `~/.coding_agent` on Unix/macOS, `%LOCALAPPDATA%/CodingAgent` on Windows). |
| `CODINGAGENT_PREFS` | Override path to `prefs.json`. |
| `CODINGAGENT_CONTEXT_DIR` | Override workspace state folder name (single relative segment, default `.codingAgent`). |
| `CODINGAGENT_PRIVATE` | Set `1` to enable ephemeral private mode (zero `.codingAgent/` writes, no fallback). |
| `CODINGAGENT_SANDBOX_LEVEL` | Sandbox isolation level (`off`, `workspace`, `full`). |
| `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED` | Set `1` to opt out of fail-closed sandbox enforcement when no OS sandbox is available. |
| `CODINGAGENT_SANDBOX_EXPOSE` | Path-separator-delimited read-only host paths exposed inside the sandbox (`--sandbox-expose`). |
| `CODINGAGENT_WINDOWS_WSL_SANDBOX` | Set `1` on Windows to delegate sandboxed commands to `wsl.exe --exec bwrap` (requires WSL2 + `bubblewrap`; optional `CODINGAGENT_WINDOWS_WSL_DISTRO`). |
| `CODINGAGENT_AUTONOMOUS_APPROVE_BASH` | Newline-separated exact shell commands authorized in `--autonomous` mode. |
| `CODINGAGENT_DEBUG` | Set `1` to enable verbose stderr startup/runtime diagnostics. |
| `CODINGAGENT_LSP_CONTEXT` | Set `1` to inject live LSP `didChange` diagnostics into context (trusted workspaces). |
| `CODINGAGENT_LLM_SESSION_TITLES` | Set `1` to enable LLM-generated session titles (default deterministic). |
| `CODINGAGENT_LOCAL_TIMEOUT` | Request timeout in seconds for local Ollama / `llama-server` adapters (default `600`). |
| `CODINGAGENT_LLAMA_SLOT` | `llama-server` KV-cache slot ID (default `0`). |
| `CODINGAGENT_STATE_SCHEMAS_STRICT` | Set `1` to enforce strict `NodeOutputSchema` validation. |
| `CODINGAGENT_EVAL_SEED` / `CODINGAGENT_EVAL_DETERMINISTIC` / `CODINGAGENT_EVAL_DEBUG` | Seed, deterministic mode, and per-turn trace logging for `codingagent eval`. |
| `LLM_PROVIDER_FALLBACK_ENABLED` / `LLM_PROVIDER_FALLBACK_MAX` / `LLM_PROVIDER_FALLBACK_ORDER` | Control automatic cross-provider fallback (disabled in `--private` mode). |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `NVIDIA_API_KEY`, `LLAMA_SERVER_URL`, `OLLAMA_BASE_URL`, `LM_STUDIO_URL` | Provider credentials and local endpoint overrides. |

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

The CI workflow defines the maintained quality (including TUI single-source tree enforcement), mock integration, mock E2E, acceptance, platform smoke, benchmark, and optional live-provider jobs.

## Repository Layout

- `src/main.py`: installed CLI entry point and TUI/headless dispatch.
- `src/core/`: orchestration, graph workflows, providers, outbound MCP client, memory, indexing, evaluation, and configuration.
- `src/tools/`: registered tool implementations and local safety helpers.
- `tui/`: Textual UI and per-session scoped bridge to the core event bus (`AgentBridge` / `BridgeUiServicesMixin` / `BridgeProviderServicesMixin`; static and dynamic guards allow only bridge implementation files to import backend packages directly). Includes docked keyboard-first approvals (`Alt+Y` allow, `Alt+A` always, `Alt+N` deny), priority `Shift+Tab` Plan Mode toggle, dynamic `CODINGAGENT_DATA_DIR` path resolution, and full-stack headless E2E coverage in `tests/e2e/test_tui_system_e2e.py`.
- `src/config/`: providers, toolsets, roles, skills, formatters, and LSP configuration.
- `tests/`: unit, integration, E2E, benchmark, acceptance, and real-provider test suites.
- `docs/audit/`: audit instructions and the source-derived audit reports.

## Current Limitations

- The live execution engine uses a native async 6-stage `AgentRunner` (`initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`) across all model profiles over a slimmed 24-tool canonical registry (`apply_patch`, `ask_user`, `bash`, `check_background_task`, `create_directory`, `delete_file`, `edit_file_atomic`, `find_symbol`, `git_commit`, `git_read`, `git_restore`, `git_stash`, `glob`, `grep`, `load_skill`, `load_tool_group`, `lsp` [including `rename`], `manage_todo`, `read_file`, `read_tool_output`, `read_web_page`, `security_scan`, `web_search`, `write_file`; legacy aliases resolve transparently via `ToolRegistry._aliases`). `nano` (`<8.5B`) and `compact` (`9-14B`) expose 10 flat tools, `standard` (`15-70B` dense/MoE) exposes 14 flat tools, and `frontier` exposes 17 flat tools; OpenAI/GPT models on `standard`/`frontier` additionally receive `apply_patch`. Read-only `git_read` and `load_tool_group` are dynamically omitted outside `.git` workspaces, `lsp` is omitted unless a language server binary is installed for a language present in the workspace, `ask_user` is omitted in autonomous/headless runs without an interactive subscriber, `check_background_task` and `read_tool_output` are omitted until a background task or evicted output exists in the session, and `frontier-flat` exposes `load_tool_group(group="git-write")` for on-demand git write tools. `ModelRuntimePolicy` scales budgets, read-only wave parallelism (`1/3/5/6` for `nano`/`compact`/`standard`/`frontier`), content-type tool output reduction (with on-demand `read_tool_output(handle)` inspection and Context-Aware Read Guard previews on `read_file`), and targeted vs. full verification rather than diverging pipeline topology.
- Session persistence uses a single canonical SQLite `SessionStore` (WAL + FTS5) with portable redacted JSONL export/import (`jsonl_io.py`), transactional file rollback via `RollbackManager`, and on-demand `TurnGroup`-atomic compaction (`CompactionEngine`). A failed rollback keeps the transaction open and reports a bounded, redacted residual-file manifest instead of claiming a clean settlement; the snapshot identity and residual paths stay in SQLite across task reset and restart and can be inspected with `codingagent session errors <session_id> [--workdir DIR] [--json]`. Files under the sessions directory are redacted JSON projections (`src/core/session_snapshot.py`) for CLI/TUI listing and resume; they are not a second session store. All compaction producers and readers share one v2, nonce-fenced untrusted-data marker (`src/core/memory/compaction_marker.py`); legacy shapes are migrated on read, never interpreted as instructions.
- Mutating task completion is governed by evidence-based completion contracts, polyglot verification with Deferred Rollback during bounded retries, and a fail-closed Transaction Settlement Guard in `finalize` that rolls back unverified snapshots on failure or cancellation.
- Quality engineering is built into the turn lifecycle through one bundled `engineering-lifecycle` playbook with seven bounded phase cards (`scope`, `implement`, `review`, `repair`, `approval`, `resume`, `acceptance`). The live loop selects one card per turn from deterministic handoff state, reads it only from the installed skill bundle, and injects it after the cached prompt prefix; workspace skills cannot shadow it. Advisory `minimal / standard / strict` quality profiles control card verbosity: `nano`/`compact` tiers default to `minimal`, `standard` to `standard`, and `frontier` to `strict` (which adds an installed `Acceptance` evidence footer). Profiles never alter permissions, budgets, routing, verification verdicts, settlement, or report shape; cards are omitted rather than truncated when over budget. Final responses expose a redacted `quality_report` with check outcomes (`passed`/`failed`/`error`/`skipped`/`unknown`), verification coverage, validation-debt status, settlement state, and modified-file count; diagnostic text, paths, and command output are never echoed, except the bounded redacted residual-path manifest required to reveal a failed rollback settlement.
- Model escalation is opt-in and disabled by default. A run can switch provider/model only when an operator supplies an explicit target and confirmation through `--escalate-provider`, `--escalate-model`, and `--confirm-escalation` (or a trusted `cli`/`tui`/`user_config` source). It is capped at one confirmed use per run, never inferred from credentials or fallback candidates, never exposed as a graph node or model-callable tool, and never persisted as a new default. Workspace and workspace-skill configuration cannot enable escalation.
- Code retrieval is symbol-oriented and is not guaranteed before every planning or editing path.
  It can match parts of a camelCase identifier. If an edit temporarily leaves a file unparseable, lookup may return its last successfully indexed symbols until the file parses again or is removed.
  Repository context can also show files ranked by imports and matching test filenames. Active language servers receive edit and deletion notifications, so later LSP queries see the updated documents.
- Local context budgeting now prefers live runtime `n_ctx` values from LM Studio, llama-server, and Ollama when available, and uses the same window for prompt/snippet quotas, compaction monitoring, and request output caps. Providers without a live probe keep their existing static defaults.
- Real macOS `sandbox-exec` enforcement is acceptance-tested in CI (`macos-latest`) for write confinement, `$HOME` read denial, and network denial; Linux `bwrap` acceptance runs where user namespaces are permitted, and Windows Job Objects (`windows-latest`) enforce process/UI/temp limits only (`sandbox_enforces_fs_and_network()` returns `False` on Windows). Sandbox availability still fails closed by default unless an explicit unconfined opt-out is set.

See the audit for evidence, severity, and the prioritized remediation roadmap.
