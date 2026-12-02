# Lean Local-First CodingAgent Plan: Pruning, Test Rationalization, and Dual-GPU (5070 Ti + 5060 Ti) Validation

**Date:** 2026-12-02  
**Baseline:** `main` @ `5c9edbe` (**114,764 LOC** across `src/` + `tui/`; **91,593 LOC** across 496 files in `tests/`; **4,027 LOC** across 35 files in `scripts/`).  
**Goal:** Cut maintenance surface area by **40–50%** so one developer can iterate quickly on what actually differentiates CodingAgent — **truthful, verifiable, sandboxed local-model coding** — and use the Windows RTX 5070 Ti + RTX 5060 Ti (32 GB VRAM) machine to test real 14B–32B models, Linux `bwrap` (via WSL2), and Windows compatibility.

---

## 1. Test Suite Audit: What Is Needed vs. Redundant vs. Missing

### Current inventory (`91,593 LOC`, 496 files)
- `tests/unit/`: `83,932 LOC` (448 files), including:
  - `44` `test_task*.py` files (`9,736 LOC`) — historical numbered task regressions
  - `11` `test_rem*.py` files (`2,884 LOC`) — historical audit remediation files
  - `6` `test_phase*/p*/s*.py` files (`2,164 LOC`) — historical sprint files
  - `24` server / WebSocket / SSE / scheduler test files (`2,724 LOC`)
  - `36` provider / adapter / streaming test files (`7,476 LOC`)
- `tests/integration/` + `tests/integration_real/` + `tests/acceptance/` + `tests/e2e/`: `6,605 LOC` (36 files)

### Are all tests needed? **No.**
Roughly **30–40% of `tests/unit/`** adds refactor friction without protecting user-facing behavior:
1. **Tests for subsystems slated for removal** (`src/server`, `scheduler`, `distiller`, `mcp_stdio_server`, `github_copilot`, `litellm`, `openrouter`, `advisor`, `todo_tools`, `subagent_tools`) — delete them alongside the code they test.
2. **Overlapping sprint/task-numbered mock tests** (`61` `test_task*`/`test_rem*`/`test_phase*` files = `14,784 LOC`) — many assert private helper internals or duplicate assertions already covered by canonical contract suites, causing 4–5 unrelated files to break whenever an internal helper is simplified.

### Tests to KEEP strictly (non-negotiable core invariants)
- Tool pipeline, path confinement, secret-file blocking, bash security analyzer, exact `--autonomous-approve-bash`, and OS sandbox enforcement (`test_sandbox*`, `test_scoped_command_approval.py`, `test_rem03_*`, `test_rem04_*`).
- Revision-bound validation debt, completion contracts, transactional rollback + failed-rollback recovery (`test_h2_h3_h4_remediations.py`, `test_settlement_guard_*`, `test_task_lifecycle_receipt.py`).
- Effective route projection, truthful settings writes, local setup wizard, and TUI boundary/usability matrix (`test_effective_route.py`, `test_provider_settings_retry.py`, `test_local_setup.py`, `test_tui_usability_matrix.py`, `test_tui_boundary_guard.py`).
- Offline 7-class fault matrix & `protocol-check` (`test_held_out_local_eval.py`, `test_comparison_protocol.py`, `test_swebench_integration.py`).
- Real-Orchestrator integration & headless exit-code contracts (`tests/integration_real/`, `tests/acceptance/`).

### Critical tests that are MISSING today
1. **Multi-task live local-model benchmark (12–20 real repairs):** Today we only have 1 live invoice fixture (`invoice-v1`, 10 LOC) plus 1 trivial Ollama smoke test. Missing: multi-file refactors, unfamiliar-repo navigation, failing-test diagnosis, and edit-retry failure rate across 9B / 14B / 24B / 32B models.
2. **Real Linux `bwrap` sandbox acceptance test:** Only macOS `sandbox-exec` is live-tested (`tests/acceptance/test_real_macos_sandbox.py`); Linux `bwrap` is mock-tested only.
3. **Native Windows compatibility & sandbox contract:** `src/tools/sandbox.py` currently has **zero Windows enforcement** (macOS `sandbox-exec` + Linux `bwrap` only). Windows CRLF edits, backslash path confinement, process-tree termination, and Textual TUI rendering on Windows Terminal are untested.
4. **Equal-context peer comparison (`32K` context):** Today's OpenCode comparison exposed Ollama's `/v1` `4,096` reload; we have not yet measured CodingAgent vs. OpenCode when *both* receive `32,768` context on a 14B–32B model.

---

## 2. How to Use the Windows Rig (RTX 5070 Ti + RTX 5060 Ti = 32 GB VRAM)

With ~32 GB of dedicated NVIDIA VRAM across the 5070 Ti (16 GB) and 5060 Ti (16 GB), that machine is far better suited than the 16 GB M1 Pro for **both** real model evaluation and platform coverage:

1. **Run the live evaluation harness inside WSL2 (Ubuntu + NVIDIA CUDA + `bwrap`):**
   - Gives you **native Linux `bwrap` sandboxing** (closing the unverified Linux `bwrap` audit gap immediately with a real acceptance test!).
   - Runs `llama-server` or `ollama serve` with `OLLAMA_CONTEXT_LENGTH=32768` (or `65536`) across both GPUs at **3×–6× the M1 Pro's tokens/sec**.
   - Unlocks real coding-grade local models that cannot fit comfortably on a 16 GB laptop:
     - **Single-GPU fast lane (16 GB):** `qwen3.5:9b`, `qwen2.5-coder:14b`, `gemma-4:e4b` at 32K–64K context.
     - **Dual-GPU strong lane (32 GB):** `qwen2.5-coder:32b` (Q4_K_M ~19 GB), `qwen3:30b-a3b` MoE (~18 GB, very fast), `devstral:24b` (~14 GB) at 32K–64K context.
   - Enables running a **15-task real-repo benchmark in ~5–10 minutes** (instead of hours on M1 Pro), including an equal-`32K` head-to-head against OpenCode.
2. **Run a small native Windows 11 smoke job (outside WSL2):**
   - Verify `codingagent setup`, `status`, `doctor`, CRLF `edit_file_atomic`, `Path` confinement, and Textual TUI rendering in Windows Terminal.
   - Make an explicit product decision on Windows sandboxing: either **recommend WSL2 (`bwrap`) as the supported enforcing sandbox on Windows** (simplest for a solo dev, zero new Win32 security code to maintain) or build a minimal Windows Job Object wrapper later.

---

## 3. Staged Code & Feature Pruning Plan (Target: −40% to −50% LOC)

Every phase is a separate PR/commit that keeps `ruff`, full `mypy src tui/tui_src`, and the offline pytest suite 100% green. **Never delete safety invariants** (pipeline, permissions, bash analyzer, sandbox, rollback, validation debt, receipts).

### Phase 0 — Delete dead scripts & add NVIDIA NIM provider *(~2,500 LOC removed; +~90 LOC added)*
- **Add NVIDIA NIM (`nvidia`):**
  - `src/core/inference/adapters/nvidia_adapter.py` — thin subclass of `OpenAICompatibleAdapter` (`https://integrate.api.nvidia.com/v1`, `REQUIRES_API_KEY = True`, key precedence: constructor arg > `NVIDIA_API_KEY` > `UserPrefs.get_provider_key("nvidia")`, `skip_functions_compat = True`, `supports_native_tools = True`).
  - `src/config/providers.json` — add inactive `Nvidia` (`type: "nvidia"`) preset with `qwen/qwen3-235b-a22b`, `nvidia/llama-3.3-nemotron-super-49b-v1`, `deepseek-ai/deepseek-r1`, `meta/llama-3.3-70b-instruct`.
  - Wire `"nvidia"` into `effective_route.py` (`_CLOUD_PROVIDER_ENV_VARS`, `_CLOUD_PROVIDERS`), `provider_config.py` (`canonical_provider_name`), `provider_manager.py` (`provider_family = "openai"`), and `local_setup.py` (opt-in hosted check).
  - Unit tests in `tests/unit/test_nvidia_adapter.py`.
- **Delete obsolete scripts in `scripts/`:**
  - `test_langgraph_node.py` (LangGraph removed), `run_tests_settings.py` (0 bytes), `diagnose_lmstudio.py`, `test_real_lmstudio.py`, `test_real_lmstudio_file_edit.py`, `validate_ollama.py`, `check_providers_and_models.py`, `add_provider.py`, `list_prompts.py`, `fetch_ollama.py`, `tree.json` (30 KB stale dump).
- **Acceptance gate:** `ruff`, `F821`, full `mypy src tui/tui_src`, `test_nvidia_adapter.py`, `test_effective_route.py`.

### Phase 1 — Remove non-core server, scheduler, inbound MCP server, telemetry/OTel, remote skills, and vector store *(~5,000+ LOC source + ~4,500 LOC tests)*
CodingAgent is a local CLI + TUI coding agent; running an HTTP/WebSocket daemon, background cron scheduler, OTel exporter, inbound MCP server, and vector embeddings adds major security & test burden with zero local-agent payoff.
- **Keep:**
  - Outbound MCP client (`src/core/mcp/`, `src/cli/mcp_cmd.py`, TUI `/mcp`) — required for Playwright MCP and similar external tool servers.
  - `src/core/memory/distiller.py` — actively used by `compaction_engine.py`, `/compact`, and session titles (`inference_loop.py`); remove only its optional `vector_store` hook.
- **Delete & unwire (verified exact callers):**
  1. **HTTP/WS Server (`2,359 LOC`, 11 files):** delete `src/server/`, remove `server` extra from `pyproject.toml`, update `.github/workflows/ci.yml` (`pip install -e .[dev]`), unwire `_http_server_thread` / `CODINGAGENT_HTTP_SERVER` in `orchestrator.py` and `orchestrator_services_init.py`, delete 22 server/WS/SSE tests.
  2. **Scheduler (`495 LOC`):** delete `src/core/scheduler/` and `src/core/orchestration/orchestrator_scheduler.py`, unwire in `orchestrator_bootstrap.py`, `orchestrator_config_reload.py`, `orchestrator_services_init.py`, delete scheduler tests.
  3. **Inbound MCP stdio server (`770 LOC`):** delete `src/core/orchestration/mcp_stdio_server.py` and `src/core/orchestration/mcp_workspace_resources.py`, unwire in `orchestrator_helpers.py` and `orchestrator.py`, delete their 4 tests.
  4. **Telemetry & OTel (`789 LOC`):** delete `src/core/telemetry/` and `src/core/observability/` + `otel` extra in `pyproject.toml`, unwire in `orchestrator.py`, `orchestrator_bootstrap.py`, `orchestrator_services_init.py`, `node_utils.py`, `state_schemas.py`, delete their 6 tests.
  5. **Remote skills (`246 LOC`):** delete `src/core/orchestration/remote_skills.py`, unwire in `config_loader.py` and `agent_brain.py`, delete its test.
  6. **Vector store (`semantic` extra):** delete `src/core/indexing/vector_store.py`, remove `semantic` extra from `pyproject.toml`, unwire in `context_builder.py`, `context_memory_mixin.py`, `distiller.py`, `repo_read_tools.py`, `repo_write_tools.py`, delete vector-store tests.
- **Acceptance gate:** `ruff`, `F821`, full `mypy src tui/tui_src`, `test_module_sizes.py`, `test_tui_boundary_guard.py`, full offline `pytest`.

### Phase 2 — Purge in-process subagents and prune overlapping low-leverage tools *(~3,500 LOC source + ~4,500 LOC tests)*
- **Providers:** keep all existing adapters + newly added `nvidia` NIM preset.
- **Purge in-process subagent machinery completely (40 src/tui files, 39 tests):**
  - `compact-flat` and `standard-flat` already exclude `delegate_task`; on local GPUs parallel subagents contend on VRAM and bust KV prefix caching, while progressive-disclosure skills (`load_skill`) + `glob`/`grep`/`find_symbol` + compaction handle single-agent task switching cleanly (and CLI `--parallel` already provides OS-level git worktree isolation when needed).
  - **Delete:** `src/tools/subagent_tools.py` (`400 LOC`), `src/tools/subagent_payloads.py` (`315 LOC`), `src/config/agent-brain/roles/scout.md`, `SpawnPermissionRequired` / subagent event types, TUI `SubagentProgress` / `SubagentDetail` / `#subagent_footer_chip`, `delegate_task` entries in `frontier-flat.yaml`, `delegation_results` plumbing across orchestration & TUI, and subagent tests.
- **Prune overlapping low-leverage tools (keep core primitives + outbound MCP + LSP):**
  - **Keep:** `read_file`, `read_tool_output`, `edit_file_atomic`, `write_file`, `delete_file`, `apply_patch`, `glob`, `grep`, `bash`, `run_tests`, `git_read`, `load_skill`, `ask_user`, `lsp`, `read_web_page`, `manage_todo` (optional review in Phase 3 since `loop_guards.py` reads it), and outbound MCP tools (Playwright).
  - **Remove:** `src/tools/advisor_tool.py` (`243 LOC`), `src/core/orchestration/btw_query.py` (`126 LOC`), `src/tools/ast_tools.py` (`278 LOC`), `src/tools/memory_tools.py` + `src/core/memory/memory_tools.py` (`350 LOC`), plus their TUI slash commands (`/advisor`, `/btw`) and tests.
- **Acceptance gate:** `ruff`, `F821`, full `mypy src tui/tui_src`, `test_module_sizes.py`, `test_tui_boundary_guard.py`, `context-report` CLI, full offline `pytest`.

### Phase 3 — Simplify TUI & Orchestrator glue + deduplicate historical tests *(~10,000+ LOC source + ~15,000 LOC tests)*
- **TUI (`14,377 LOC` → target `<8,000 LOC`):**
  - Remove UI widgets/screens tied to deleted features (subagent progress/detail screens, todo list panel, advisor/btw/queue slash commands, old provider wizard superseded by `SetupScreen` + `SettingsScreen`).
  - Keep: chat stream (`StreamView`), single lifecycle status bar (`configured/checking/reachable/model ready` + phase/elapsed/action), expandable `TaskReceiptCard`, `SetupScreen`, `SettingsScreen`, approval modal, session switcher, and `/status` / `/doctor` / `/setup` / `/compact` / `/theme`.
- **Orchestrator (`30,860 LOC` → target `<18,000 LOC`):**
  - Remove dead/legacy shims (`registry_builder.py` wrappers, unused `preview_coordinator`/`preview_service` if unused, duplicate `agent_session_manager` / `change_log` helpers).
- **Tests (`83,932 LOC` unit → target `~40,000–45,000 LOC`):**
  - After Phases 1–2 delete tests for removed subsystems, audit the `61` historical `test_task*`/`test_rem*`/`test_phase*` files: merge unique regression cases into their canonical module test files and delete redundant private-helper mock tests.

### Phase 4 — Real Usability & Capability Loop on the 32 GB VRAM Rig
Only after Phases 0–2 shrink the codebase, invest engineering time where it directly raises local repair quality:
1. Build a **12–15 task local multi-file benchmark** (Python + TS/JS + bug fixes + refactors + cross-file regressions) and run it on the 5070 Ti + 5060 Ti rig in WSL2 (`bwrap` enabled) with `OLLAMA_CONTEXT_LENGTH=32768`:
   - `qwen3.5:9b`, `qwen2.5-coder:14b`, `qwen3:30b-a3b` / `qwen2.5-coder:32b`
   - Pair CodingAgent against OpenCode at equal `32K` context.
2. Add a live Linux `bwrap` acceptance test (`tests/acceptance/test_real_linux_bwrap_sandbox.py`) verified on WSL2.
3. Measure actual failure modes from the 15-task run (e.g., failed `edit_file_atomic` string matches → trial hash-anchored edits; wasted post-edit turns → tune fast-exit and verification feedback).

---

## 4. Expected Outcome

| Metric | Today (`5c9edbe`) | After Phases 0–3 |
|---|---:|---:|
| Application source (`src/` + `tui/`) | 114,764 LOC | ~60,000–70,000 LOC (−40% to −48%) |
| Test suite (`tests/`) | 91,593 LOC (496 files) | ~45,000–55,000 LOC |
| Standalone products maintained | 6 | 1 (local-first CLI + TUI coding agent) |
| Enforcing OS sandboxes verified live | macOS only | macOS `sandbox-exec` + Linux/WSL2 `bwrap` |
| Local model benchmark | 1 task (9B only) | 12–15 tasks (9B / 14B / 24B–32B @ 32K) |

---

## 5. Recommended Execution Order (Locked Decisions)
1. **Add NVIDIA NIM (`nvidia`) preset** (`https://integrate.api.nvidia.com/v1`, `NVIDIA_API_KEY` via `OpenAICompatAdapter`) + **Phase 0** (dead scripts cleanup) — small, immediate win.
2. **Execute Phase 1** — remove `src/server/`, `scheduler`, `mcp_stdio_server.py` (keeping outbound MCP client for Playwright), `telemetry`/`observability`, `distiller.py`, `remote_skills.py`, and vector-store extras (~10k LOC removed).
3. **Execute Phase 2** — purge all in-process subagent machinery (`subagent_tools`, `subagent_payloads`, `SpawnPermissionRequired`, TUI subagent chips/screens) and overlapping low-value tools (`todo_tools`, `advisor_tool`, `ast_tools`, `memory_tools`, `btw_query`), while keeping all existing provider adapters + outbound MCP + LSP.
4. **Execute Phase 4 on the Windows WSL2 5070 Ti + 5060 Ti rig** — add real Linux `bwrap` acceptance test and run the 12–15 task multi-model benchmark (9B / 14B / 24B–32B @ `32K` + NVIDIA NIM) paired against OpenCode.
5. **Execute Phase 3** — slim remaining TUI/orchestrator glue and consolidate the 61 historical `test_task*`/`test_rem*`/`test_phase*` files into canonical module suites.

## Execution Log (2026-12-02)

- **Phase 0 (`5a42efc`):** Added NVIDIA NIM provider (`src/core/inference/adapters/nvidia_adapter.py`, `src/config/providers.json`, `provider_config.py`, `effective_route.py`, `provider_manager.py`, `tests/unit/test_nvidia_adapter.py`) and removed 11 obsolete scripts (`+279 / -1,824`).
- **Phase 1 (`3207028`):** Removed HTTP/WS server (`src/server/`), scheduler (`src/core/scheduler/`), inbound MCP stdio server (`mcp_stdio_server.py`, `mcp_workspace_resources.py`), telemetry/OTel (`src/core/telemetry/`, `src/core/observability/`), remote skills (`remote_skills.py`), `vector_store.py`, and 29 pure-subsystem test files; removed `server`/`semantic`/`otel` extras from `pyproject.toml` and CI (`80 files changed, +36 / -11,224`). Retained outbound MCP client (`src/core/mcp/`), `distiller.py`, `SymbolGraph`/`lsp_tools`, and all existing provider adapters.
- **Phase 2A (`24e1c16`):** Removed `/advisor` (`advisor_tool.py`), `/btw` (`btw_query.py`), `ast_tools.py`, `memory_tools.py`, and newly orphaned `src/core/memory/file_lock.py`; trimmed `TOOL_GROUPS` to `git-write` (`22 files changed, +4 / -1,815`).
- **Phase 2B (`37ddf9c`):** Extracted shared `_ACTIVE_ORCHESTRATOR_VAR` into `src/tools/guardrails.py` and inlined `build_graph_state_base` into `inference_loop_state.py`; purged `subagent_tools.py`, `subagent_payloads.py`, `scout.md`, `SubagentProgress`, `SubagentDetailScreen`, subagent event classes/handlers, and 10 pure subagent test suites (`90 files changed, +191 / -4,027`).
- **Phase 3A (`4072c98`):** Removed 6 unexposed tool modules (`state_tools.py`, `project_tools.py`, `repo_write_tools.py`, `batch_tools.py`, `plan_mode_tools.py`, `rollback_tools.py`) and `tests/unit/test_state_tools.py`; moved `WRITE_TOOL_NAMES` into `src/tools/constants.py` (`24 files changed, +30 / -1,655`).
- **Phase 3B (`57a6661`):** Slimmed `src/core/orchestration/agent_types.py` (`877 -> 346 LOC`) via shared tool-set constants and `atomic_write_json`; removed deprecated `get_git_diff`, `summarize_structure_detailed`, and `run_tests_legacy` wrappers (`11 files changed, +116 / -704`).
- **Phase 3C (`ecba17e`):** Merged 4 tiny fragment suites (`test_task14`, `test_task15`, `test_task18`, `test_task33`) into canonical suites, renamed all 54 remaining numbered/sprint test files (`test_task*`, `test_rem*`, `test_phase*`, `test_op*`, `test_gap_*`) to clean domain filenames, and updated `.github/workflows/ci.yml` (`61 files changed, +239 / -272`).
- **Cumulative reduction (Phases 0–3C):** `260+ files changed, ~21,540 lines removed` (`src/`: 90,892 LOC, `tui/tui_src/`: 13,648 LOC, `tests/`: 82,891 LOC across 452 files, 0 numbered sprint test filenames remaining). Next: **Phase 4** (Windows WSL2 5070 Ti + 5060 Ti real `bwrap` acceptance test + 12–15 task multi-model benchmark).
