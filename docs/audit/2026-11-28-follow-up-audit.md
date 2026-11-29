# CodingAgent Follow-up Engineering Audit — 2026-11-28

## 0. Scope and Evidence Base

| Item | Value |
|---|---|
| Audit-start `HEAD` | `02998294b4ff20df9ea325863b5dcc44874dc571` |
| Comparison base | `fd5f4c5aa0d6101571091c67c5d934b561bcf135` |
| Previous audit commit | `acd483604683f86a02e89f93514f7170006bd8a8` |
| Previous audit report | `docs/audit/2026-11-28-full-engineering-audit.md` |
| `fd5f4c5...HEAD` | `0 7` — seven new commits, none reverted |
| Audit-time working tree | **Not clean**: 25 modified/untracked REM-11 files |
| Audit mode | Read-only at audit time: no commits, reverts, fixes, uploads, external model calls, or external-system actions were performed without later explicit user authorization |
| Evidence prefixes | `B:` = isolated copy of committed `0299829`; `T:` = current working tree |

The working tree contained an in-progress REM-11 implementation: a read-only
`SymbolGraph` projection of `repo_index.json`, a persistent process-owned asyncio
loop for LSP tool RPCs, `didChange`/`didClose` notifications, crash recovery, and
prompt/skill updates. Therefore committed-baseline and working-tree results are
reported separately.

### Commands and results

- `B` unit: `4829 passed, 1 skipped, 3 subtests passed`.
- `B` integration: `83 passed, 3 deselected`.
- `B` e2e/acceptance: `22 passed, 5 skipped`.
- `B` benchmarks: `16 passed`.
- `T` targeted REM-11/production/LSP/indexing/prompt suite: `199 passed`.
- `T` static checks: `ruff check src tests tui --select=E,F,W --ignore=E501` passed;
  `mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` passed.
- `T` full offline gate before remediation:

  ```bash
  .venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
    -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
    --timeout=60 -o addopts='' -q --tb=short
  ```

  Result: `2 failed, 4932 passed, 6 skipped, 5 deselected, 3 subtests passed`.

The committed baseline was copied to
`/private/var/folders/sz/w8v_f91d32g6syq1pdmp176m0000gn/T/opencode/audit.UM6Txf/src`.
A `git init` plus one local commit was performed **only in that temporary copy**
so Git-metadata-dependent tests could run; the audited repository was not
modified.

### Local branch/push status

- `main` is at `0299829` and is **7 commits ahead of `origin/main`**:
  `7292ed3`, `6d2bfcd`, `a6da664`, `7b95f9f`, `d88dbb5`, `02e4b2e`, `0299829`.
- `backup/pre-docs-sync-20261009-195934` is at `0c67999` and is fully contained
  in `origin/main`; it has no unpushed commits.
- No remote push was performed.

---

## 1. Executive Summary

### 1.1 Usage decisions

| Mode | Committed `0299829` | Audit-time working tree `T` |
|---|---|---|
| Supervised local use | **PASS — conditional**: acceptable in a trusted workspace with human confirmation and a local provider | **FAIL — defect**: full offline gate is red because of two LSP tests; not release-ready |
| Unattended local use | **FAIL — unverified**: no live provider/model-competence or failure-to-exit-code evidence | **FAIL — defect/unverified**: same gap plus red LSP gate |
| Server use | **FAIL — blocked**: no live `POST /task`, multi-client, or deployment-auth evidence | **FAIL — blocked/defect**: same gaps plus red gate |

Overall, CodingAgent is not production-ready. The committed baseline is suitable
only for carefully supervised local work. The REM-11 working tree has the right
architectural direction but must be stabilized and committed before release.

### 1.2 PASS/FAIL check table

Status format is **`0299829` / audit-time working tree**. Every FAIL has one of:
`defect` (`defekt`), `unverified` (`tõendamata`), `blocked` (`blokeeritud`).
Evidence types are `static analysis`, `executed test`, or `measurement`.

| # | Check | Status | Evidence: type; file range / test |
|---:|---|---|---|
| 1 | Audit reproduction and commit frame | **PASS / PASS** | executed command; `git rev-parse HEAD`, `git status --short`, `git rev-list --left-right --count fd5f4c5...HEAD` |
| 2 | Strict CLI/dispatch boundary | **PASS / PASS** | static; `B:src/main.py:127-453`, `B:src/cli/arg_parser.py:11-16,490`; `B:tests/unit/test_rem09_routing_compaction_cli_and_auth.py:264-281` |
| 3 | Canonical six-stage `AgentRunner` | **PASS / PASS** | static + executed tests; `B:src/core/orchestration/runner.py:135-275`, `B:src/core/orchestration/graph/builder.py:55-103` |
| 4 | Failed/cancelled run propagation and completion contract | **PASS / PASS** | static + test; `B:src/core/orchestration/inference_loop_rounds.py:212-263`, `B:src/core/orchestration/inference_loop_responses.py:263-302`, `B:tests/unit/test_rem02_failure_propagation_and_contracts.py:33-186` |
| 5 | Single tool pipeline; permission/plan-mode fail-closed | **PASS / PASS** | static + test; `B:src/core/orchestration/tool_execution_pipeline.py:103-245`, `B:src/core/orchestration/pipeline/permissions.py:62-140`, `B:tests/unit/test_rem03_shell_and_failclosed_pipeline.py:105-122` |
| 6 | Shell parser, GTFOBins, background sandbox | **PASS / PASS** | static + test; `B:src/tools/_bash_safety.py:174-245,287-378,645-675`, `B:tests/unit/test_rem03_shell_and_failclosed_pipeline.py:20-104` |
| 7 | Real OS sandbox on all platforms | **PARTIAL — macOS PASS / Linux+Windows FAIL — unverified** | static + mock test plus real `sandbox-exec` acceptance in `tests/acceptance/test_real_macos_sandbox.py`; no live Linux/`bwrap` or Windows run |
| 8 | File safety, atomic write, rollback, worktree | **PASS / PASS** | static + test; `B:tests/unit/test_rem06_rollback_worktree_and_file_integrity.py:38-282`, `B:src/tools/_file_io.py`, `B:src/core/orchestration/rollback_manager.py` |
| 9 | Workspace trust, MCP provenance, GGUF, SWE-bench clone | **PASS / PASS** | static + test; `B:tests/unit/test_rem04_trust_boundaries_and_injection.py:34-395`; `git clone -- ...` now validated |
| 10 | Live external MCP/web actions | **FAIL — blocked / FAIL — blocked** | read-only audit forbids external calls; `B:src/core/mcp/manager.py`, `B:src/tools/web_tools.py` |
| 11 | `--private`, redaction, session-ID validation | **PASS / PASS** | static + test; `B:tests/unit/test_rem07_private_mode_and_redaction.py:35-210` |
| 12 | Server auth/metrics/session lock/scheduler — static and mock | **PASS / PASS** | static + test; `B:src/server/task_endpoints.py:138-171,541-556`, `B:src/server/app.py:144-159`, `B:tests/unit/test_rem10_server_ws_and_scheduler.py:25-363` |
| 13 | Live `POST /task` with a real `Orchestrator` | **FAIL — blocked / FAIL — blocked** | tests are mock/TestClient-level only; no live HTTP harness was run |
| 14 | TUI deadlock/markup/controls — static and `run_test` | **PASS / PASS** | static + test; `B:tests/unit/test_rem05_tui_deadlocks_and_controls.py:27-234`, `B:tui/tui_src/ui/app.py:700-735` |
| 15 | Windows terminal/TUI behavior | **FAIL — blocked / FAIL — blocked** | measurement absent; no Windows host |
| 16 | Streaming payloads, SSE UTF-8, Ollama error guard, circuit breaker | **PASS / PASS** | static + test; `B:src/core/inference/adapters/openai_compat_adapter.py:670-676`, `B:src/core/inference/adapters/anthropic_adapter.py:446`, `B:src/core/inference/adapters/ollama_adapter.py:537-548`, `B:tests/unit/test_rem01_streaming_and_circuit_breaker.py:18-155` |
| 17 | Real LM Studio/Ollama/cloud model, Qwen/Gemma metadata, VRAM | **FAIL — unverified / FAIL — unverified** | static only at audit time; `B:src/config/providers.json:1-70`; no external provider calls in the audit phase |
| 18 | Prompt/tool alignment and dynamic token budget | **PASS / PASS** | static + test; `B:src/core/context/context_builder.py:567-649`, `B:src/core/context/context_prompt_sections_mixin.py:342-357,476-492`, `B:tests/unit/test_task14_prompt_toolset_alignment.py:1-100`; `T` prompt edits passed targeted tests |
| 19 | One unified compaction marker | **FAIL — defect / FAIL — defect** | static; `B:src/core/memory/auto_compactor.py:34,652`, `B:src/core/orchestration/inference_loop_rounds.py:164`, `B:src/core/orchestration/message_manager.py:224`, `B:src/core/memory/distiller.py:383-390`, `B:src/core/memory/compaction_engine.py:168`, `B:src/core/orchestration/graph/nodes/compact_node.py:122-143` |
| 20 | Session-store unification | **FAIL — defect / FAIL — defect** | static; `B:src/cli/session_cmd.py:42,63,90` imports `src.core.orchestration.session_store`, while the orchestrator uses `B:src/core/memory/sqlite_session_store.py:58` |
| 21 | Repository index and `SymbolGraph` | **FAIL — defect / PASS** | `B:src/core/indexing/symbol_graph.py:101`, `B:src/core/orchestration/graph/nodes/repo_context.py:295-297` left the graph empty; `T:src/core/indexing/symbol_graph.py:106-169`, `T:src/core/orchestration/graph/nodes/repo_context.py:174-203,297-313`; `T:tests/unit/test_rem11_repository_awareness.py:13-82` |
| 22 | LSP lifecycle/design | **FAIL — defect / PASS** | `B` lacked cross-loop `didChange`, `didClose`, and crash recovery; `T:src/core/indexing/lsp_runtime.py:1-41`, `T:src/core/indexing/lsp_client.py:205-293,433-457,625-735`; stdio peer test `T:tests/unit/test_rem11_repository_awareness.py:42-125` |
| 23 | Full offline test gate | **PASS / FAIL — defect** | executed command; `T` result before remediation: `2 failed, 4932 passed, 6 skipped, 5 deselected, 3 subtests passed` |
| 24 | Evaluation harness safety and determinism | **FAIL — defect / FAIL — defect** | static; `B:src/core/evaluation/scenario_evaluator.py:245-252,561-570` and `B:src/core/evaluation/swebench.py:301-307` use `subprocess.run` without sandboxing or clean `env`; no seed; `B:src/core/evaluation/regression.py:328-338` ignores `missing_scenarios` |
| 25 | CI quality gate | **PASS / PASS** | `.github/workflows/ci.yml` installs `.[dev,server]`; `pyproject.toml` no longer ignores `F821` under `tests/**`, and CI runs an isolated `ruff --select=F821` guard (§12.7). |
| 26 | Performance/token claims | **FAIL — unverified / FAIL — unverified** | benchmarks were executed but synthetic; real VRAM/latency/token measurements absent |
| 27 | Documentation factual accuracy | **FAIL — defect / FAIL — defect** | `B:docs/TASKLIST.md:18-27,657-664` claims all tasks DONE; `T:docs/TASKLIST.md:664` claimed REM-11 coverage while the full gate was red; `README.md:130-132` promised LSP updates absent in the committed baseline |

---

## 2. Architecture Strengths

1. **Clear startup boundary.** `src.main:main` is the single CLI/TUI/headless/server
   dispatch point; core does not import TUI modules. Evidence:
   `B:src/main.py:127-453`, `test_rem09_routing_compaction_cli_and_auth.py`.
2. **Canonical six-stage runner.**
   `initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`
   is shared by all tiers; the legacy plan/debug/analysis graph is disabled.
   Evidence: `B:src/core/orchestration/runner.py:135-275`,
   `B:src/core/orchestration/graph/builder.py:55-103`.
3. **Centralized tool execution.** Model-controlled calls go through
   `Orchestrator.execute_tool()` -> `tool_execution_pipeline.py` -> `ToolRegistry`.
   Evidence: `B:src/core/orchestration/tool_execution_pipeline.py:103-245`.
4. **Fail-closed security repairs are present.** Shell newline separation,
   GTFOBins checks, trust provenance, private mode, redaction, server auth, and
   scheduler logic are covered by committed `REM-01`…`REM-10` tests.
5. **Index writer lock and partial parse retention.** Commit `d88dbb5` serialized
   repository index updates and retained the last good symbols during transient
   syntax errors.
6. **REM-11 design direction is sound.** The working tree derives a read-only
   `SymbolGraph` view from the latest `repo_index.json` without a second source
   scan or persisted graph cache, and routes LSP RPCs through a persistent
   process-owned asyncio loop. It was not yet release-stable at audit time.

### Actual runtime path

```text
codingagent -> src.main:main
  -> subcommand / --task headless / TUI AgentApp
  -> Orchestrator.run_agent_once()
  -> AgentRunner (six stages)
  -> frontier_loop_node -> Orchestrator.execute_tool()
  -> tool_execution_pipeline -> ToolRegistry -> src/tools/*
  -> typed events -> TUI AgentBridge / server SSE+WS

Server: POST /task -> task_endpoints -> Orchestrator -> same AgentRunner -> event delivery
Repo context (T): repo_index.json -> SymbolGraph view -> import ranking / related tests
LSP (T): tool worker thread -> lsp_runtime loop -> LSPClient -> stdio server
```

---

## 3. Critical Findings

### CRIT-1 — The REM-11 working tree failed the full offline gate

- **Status at audit time:** `FAIL — defect`.
- **Evidence:** executed full offline suite: `2 failed, 4932 passed,
  6 skipped, 5 deselected, 3 subtests passed`.
- **Failing tests:**
  - `tests/unit/test_spec19_mcp_lsp_improvements.py::test_lsp_client_init_timeout_terminates_subprocess`
  - `tests/unit/test_spec19_mcp_lsp_improvements.py::test_lsp_client_did_open_and_rename_document_changes`
- **Cause:** new `await self._proc.wait()` calls at
  `T:src/core/indexing/lsp_client.py:293` and `:457` assume a real
  `asyncio.subprocess.Process`; the legacy `MagicMock` test doubles return a
  non-awaitable `MagicMock`, producing
  `TypeError: object MagicMock can't be used in 'await' expression`.
- **Impact:** there was no clean commit whose REM-11 behavior could be certified.

### CRIT-2 — Unattended and server use are not evidenced

- **Status:** `FAIL — unverified` / `FAIL — blocked`.
- **Evidence:** all provider, permission, and server tests are scripted or mocked.
  No live LM Studio, Ollama, cloud model, live `POST /task`, multi-client WS, or
  auth flow was executed during the read-only audit phase.
- **Impact:** one cannot claim that the model respects the completion contract
  under real load, that the approval gate is robust in unattended mode, or that
  the server is safe for shared use.

---

## 4. High-Risk Findings

### HIGH-1 — Competing session stores

- **Status at audit time:** `FAIL — defect`.
- **Evidence:** static; `B:src/cli/session_cmd.py:42,63,90` and
  `B:src/cli/headless_runner.py:37,113` import
  `src.core.orchestration.session_store`, while the orchestrator path uses
  `B:src/core/memory/sqlite_session_store.py:58`. TUI snapshots are JSON files
  written through the old module.
- **Impact:** `/fork`, `/sessions`, CLI `session`, and TUI can observe different
  state. The previous audit already flagged this; no committed fix existed.
- **Fix detail:** keep the SQLite-backed facade in
  `src/core/memory/session_store.py` (`SqliteSessionStore` + `NullSessionStore`)
  as the only session backend. Replace the old JSON persistence with a
  compatibility snapshot adapter over SQLite, migrate CLI/TUI callers, remove
  duplicate file-writing logic, and test resume/fork/delete/private mode through
  the canonical store.

### HIGH-2 — Evaluation harness runs on the host with inherited environment

- **Status:** `FAIL — defect`.
- **Evidence:** static; `B:src/core/evaluation/scenario_evaluator.py:245-252,561-570`
  and `B:src/core/evaluation/swebench.py:301-307` call `subprocess.run` without
  sandboxing or `env=` scrubbing.
- **Impact:** LLM-generated test/cleanup commands could read host secrets;
  evaluation is not hermetic. SWE-bench `git clone -- ...` and timeouts were
  already hardened.
- **Fix detail:** route evaluator commands through the shared bash sandbox,
  pass a minimal explicit environment, enforce workspace/workdir confinement,
  and add a regression test asserting secrets are absent from the child env.

### HIGH-3 — Evaluation regression can report a false improvement

- **Status:** `FAIL — defect`.
- **Evidence:** static; `B:src/core/evaluation/regression.py:303,328-338`
  computes `missing_scenarios` but does not use it in the verdict; the eval CLI
  has no seed/determinism propagation.
- **Impact:** dropped scenarios can be classified as noise or improvement.
- **Fix detail:** treat any missing or added scenario as a hard regression,
  expose a seed through eval CLI/config, and record seed/config in run metadata.

### HIGH-4 — Compaction markers are fragmented

- **Status:** `FAIL — defect`.
- **Evidence:** static; `COMPACT_CONTINUATION_PREAMBLE` at
  `B:src/core/memory/auto_compactor.py:34,652`, `[COMPACTED]` at
  `B:src/core/orchestration/inference_loop_rounds.py:164`,
  `<context_checkpoint>` at `B:src/core/orchestration/message_manager.py:224`,
  `<compacted_context>` at `B:src/core/memory/distiller.py:383-390`, and related
  logic in `B:src/core/memory/compaction_engine.py:168` and
  `B:src/core/orchestration/graph/nodes/compact_node.py:122-143`.
- **Impact:** old summaries can be invisible to new compaction paths or applied
  twice; long-session context hygiene is not deterministic.
- **Fix detail:** introduce one versioned marker type and parser, migrate old
  markers on read, make all compaction paths call the same serializer, and test
  mixed old/new marker histories.

### HIGH-5 — Live server behavior remains blocked

- **Status:** `FAIL — blocked`.
- **Evidence:** `B:tests/unit/test_rem10_server_ws_and_scheduler.py:25-363` covers
  auth order, locks, metrics, and WS filtering only at mock/unit level.
- **Impact:** server is a trusted-local control plane, not a production API.
- **Fix detail:** add a live acceptance test using an in-process real
  `Orchestrator` with a scripted adapter, then repeat with an approved local
  provider; cover loopback binding, auth, workdir allowlist, cancel, SSE/WS,
  multi-client isolation, and failure exit envelopes.

### HIGH-6 — Windows and interactive TUI are unverified

- **Status:** `FAIL — blocked`.
- **Evidence:** `B:tests/unit/test_rem05_tui_deadlocks_and_controls.py:27-234`
  proves logic through `app.run_test()` only.
- **Impact:** no evidence for Windows terminal focus, key handling, rendering,
  clipboard, zoom, or responsive behavior.
- **Fix detail:** run a Windows pilot covering `/undo`, `/queue`, provider/model
  switching, focus changes, and terminal sanitization; record OS/terminal/Textual
  versions.

---

## 5. Medium and Low Findings

| ID | Finding | Status | Evidence and fix detail |
|---|---|---|---|
| MED-1 | Retrieval is not mandatory before every planning/edit step | `FAIL — unverified` | `README.md:130-132` states the limitation. Decide explicitly whether to enforce retrieval or keep it documented as best-effort; add a live-path test if enforced. |
| MED-2 | Dead or partially integrated components enlarge audit surface | **DONE** | `ConfigWatcher`, `LSP_TOOL_SCHEMAS`, tracked `tui/.local/`, the unused legacy checkpoint saver, the 1,076-line Track 1 capability module plus ghost-name gates, the duplicate `ToolExecutionService`, `create_governor_from_gguf`, the redundant scheduler `load_persisted_state()` helper, and the unconfigured `src/core/logger.py` audit writer were removed (§§12.28, 12.31, 12.32, 12.33). Direct TUI backend imports and config-precedence divergence were then closed by the bridge facade and canonical resolver (§12.34). |
| MED-3 | CI ignores `F821` in tests | **DONE** | `pyproject.toml` no longer ignores `F821` under `tests/**`; CI runs the isolated `ruff --select=F821` guard documented in §12.7. |
| MED-4 | Performance claims are synthetic | `FAIL — partially closed` | Real CLI wall-clock, VRAM, retrieval latency, and a bounded live provider token-waste measurement are recorded (§§12.15, 12.19, 12.29). General live token-waste ratios and SLAs remain unverified. |
| MED-5 | `load_session()` fallback can match unrelated IDs by substring | **DONE** | `src/core/session_snapshot.py:115-128` validates the ID and loads only `session_{safe_sid}.json`; `tests/unit/test_session_snapshot.py:47-54` rejects partial and traversal IDs. |
| LOW-1 | Documentation is more optimistic than the test gate | `FAIL — defect` | `docs/TASKLIST.md` status dashboard and REM-11 notes should distinguish committed, dirty-tree, verified, and blocked states. |
| LOW-2 | `SqliteSessionStore` docstring calls itself archival/not default | **DONE** | `src/core/memory/sqlite_session_store.py:58-62` now documents the canonical SQLite engine behind the public facade; `tests/unit/test_session_store_factory.py` covers legacy-backend routing to it. |

---

## 6. Missing Capabilities

1. Live provider qualification: Qwen/Gemma/LM Studio/Ollama/cloud tool calling,
   streaming, token accounting, and VRAM/context fit.
2. Real unattended-mode certification: failure-to-exit-code mapping and approval
   gate resistance to adversarial prompts.
3. Real `POST /task` acceptance with an internal `Orchestrator`, not a mock.
4. One session store and one compaction protocol.
5. Hermetic evaluation harness with sandboxing, seed, and
   `missing_scenarios` counted as regression.
6. Deterministic plan-step/debug control: the live path is a frontier loop, not
   a full plan/step/debug graph.
7. Real performance measurements: CLI startup, retrieval latency, KV/VRAM, and
   token waste.

---

## 7. Workflow and Tool-System Reliability

- **PASS:** failed/cancelled runs now propagate through `ok=False`, `status`, and
  `error` (`REM-02`); completion contracts require deliverables and red-to-green
  debt.
- **PASS:** approval routing, verification cancel checks, `/compact` history
  write-back, headless TTY fail-fast, and OAuth refresh lock are committed
  (`REM-09`).
- **FAIL — defect at audit time:** REM-11 LSP shutdown/timeout paths broke two
  legacy unit tests.
- **FAIL — unverified:** no evidence that a live model in unattended mode avoids
  bypassing unverified snapshots or chooses correct tool calls.
- **PASS:** tool pipeline, preflight aliases, permission fail-closed, file
  safety, pre-write snapshots, binary rollback, and plan-mode blocks are covered
  by `REM-03`, `REM-06`, and `REM-08` tests.
- **PASS:** prompt/tool alignment passed `test_task14_prompt_toolset_alignment.py`;
  working-tree prompt edits passed the targeted suite.

---

## 8. Repository Awareness and Memory

1. **Committed baseline:** `SymbolGraph` is effectively empty —
   `B:src/core/indexing/symbol_graph.py:101` and
   `B:src/core/orchestration/graph/nodes/repo_context.py:295-297`; `FAIL — defect`.
2. **Working tree:** `T:src/core/indexing/symbol_graph.py:106-169` projects
   `repo_index.json`, and `T:src/core/orchestration/graph/nodes/repo_context.py:174-203,297-313`
   uses it for import ranking and related-test lookup. Targeted test
   `T:tests/unit/test_rem11_repository_awareness.py:13-82` passes.
3. **LSP:** `T:src/core/indexing/lsp_runtime.py:1-41` addresses cross-loop RPCs;
   `didClose`, diagnostics clearing, and restart were added. The targeted stdio
   test passes, but two legacy tests failed before remediation.
4. **Memory:** redaction, `--private` zero-write, session-ID regex, and `0o600`
   atomic writes are covered (`REM-07`). `ContextBuilder` passes
   `conversation_quota`; the cache boundary exists. Session-store and compaction
   unification remain open.
5. **Unverified:** no real 8K/26B model evidence that `conversation_quota`,
   `ToolOutputStore`, and pruning preserve the correct content.

---

## 9. What Mocks Prove and Do Not Prove

- **Provider mocks / scripted adapters** prove payload shape, tool-call parsing,
  SSE framing, error/cancel plumbing, and exit-envelope logic inside the
  process. They do **not** prove real model competence, real token/VRAM cost,
  latency, or live auth refresh.
- **Permission mocks** prove configured `PermissionMode`/plan-mode routing and
  fail-closed harvesting. They do **not** prove OS sandbox enforcement or
  resistance to adversarial model output.
- **Storage mocks / temporary SQLite** prove schema, redaction, validation, and
  atomic-write logic. They do **not** prove multi-process concurrency, production
  secrets, or TUI/CLI store unity.
- **Server `TestClient`** proves auth dependency order, session locks, and WS
  event filtering. It does **not** prove live multi-client HTTP, reverse proxy
  behavior, or deployment exposure guards.
- **Local e2e/acceptance tests** use scripted adapters and patched
  subprocess/provider boundaries. They prove scripted protocol and pipeline
  behavior, not real LM Studio/Ollama/cloud model competence, token/VRAM usage,
  or Windows behavior.

---

## 10. Prioritized Engineering Roadmap

Each task lists description, location, prerequisite, complexity, impact, and
verification. Dependencies are ordered: do not start a later phase before its
prerequisites are green.

### Phase 0 — Clean auditable artifact

#### 1. Repair the LSP test gate and produce a clean commit

- **Description:** make `LSPClient` lifecycle code and legacy test doubles agree
  on `await proc.wait()`, then rerun the full offline suite.
- **Locations:** `src/core/indexing/lsp_client.py`,
  `tests/unit/test_spec19_mcp_lsp_improvements.py`,
  `tests/unit/test_rem11_repository_awareness.py`.
- **Prerequisite:** none; this blocks every later certification.
- **Complexity:** low/medium.
- **Impact:** restores a reliable release gate.
- **Verification:** targeted LSP tests, then full offline command from §0.

### Phase 1 — Critical stability and security verification

#### 2. Live provider/model gate

- **Description:** qualify LM Studio/Ollama/cloud adapters with real streaming,
  tool calls, error-to-`ok=False`, token usage, and `num_ctx`/KV behavior;
  separately record Qwen/Gemma metadata and VRAM.
- **Locations:** `src/core/inference/adapters/*`, `src/config/providers.json`,
  `tests/e2e/*`, `src/core/evaluation/*`.
- **Prerequisite:** Phase 0 plus explicit permission for external calls/hardware.
- **Complexity:** medium; blocked without permission.
- **Impact:** makes supervised and unattended decisions evidence-based.
- **Verification:** run only approved provider markers; record provider, model,
  endpoint, result, and any repository mutation.

#### 3. Hermetic evaluation and deterministic verdicts

- **Description:** sandbox evaluator commands, scrub `env`, propagate seed, and
  count `missing_scenarios` as regression.
- **Locations:** `src/core/evaluation/scenario_evaluator.py:245-252,561-570`,
  `swebench.py:301-307`, `regression.py:303,328-338`, `cli.py`.
- **Prerequisite:** Phase 0.
- **Complexity:** medium.
- **Impact:** benchmark and `bench-diff` become trustworthy.
- **Verification:** unit tests for env/sandbox/seed plus a `bench-diff` fixture
  with a dropped scenario expected to exit `regressed`.

#### 4. Live server acceptance

- **Description:** exercise `POST /task`, SSE/WS, auth, session lock, cancel, and
  workdir allowlist with a real internal `Orchestrator`; use a scripted adapter
  first, then an approved local provider.
- **Locations:** `src/server/task_endpoints.py`, `app.py`,
  `websocket_handler.py`, `tests/acceptance/test_system_validation.py`.
- **Prerequisite:** Phase 0; Phase 2 provider evidence for full confidence.
- **Complexity:** medium.
- **Impact:** server can be restricted to loopback, auth, and approved roots with
  evidence.
- **Verification:** live HTTP acceptance test that asserts failures produce
  correct exit envelopes.

### Phase 2 — Robustness

#### 5. One session store and one compaction protocol

- **Description:** point `session_cmd.py`, `headless_runner.py`, and TUI snapshot
  paths at the SQLite-backed canonical facade; remove duplicate JSON persistence;
  select one versioned compaction marker and migrate old markers on read.
- **Locations:** `src/core/orchestration/session_store.py`,
  `src/cli/session_cmd.py`, `src/cli/headless_runner.py`,
  `tui/tui_src/ui/_app_session_mixin.py`,
  `tui/tui_src/ui/screens/session_list.py`,
  `tui/tui_src/ui/screens/subagent_detail.py`,
  `src/tools/subagent_payloads.py`, `src/core/memory/*`,
  `src/core/orchestration/message_manager.py:224`,
  `src/core/orchestration/graph/nodes/compact_node.py:122-143`.
- **Prerequisite:** Phase 0.
- **Complexity:** medium/high.
- **Impact:** consistent sessions and deterministic context hygiene.
- **Verification:** unit tests for save/list/load/resume/fork/delete/private mode
  using only the canonical store; mixed-marker compaction test.

#### 6. Windows and interactive TUI pilot

- **Description:** verify focus, keys, `/undo`, `/queue`, provider/model switch,
  and terminal sanitization in a Windows terminal.
- **Locations:** `tui/tui_src/ui/*`.
- **Prerequisite:** Phase 0 plus Windows host.
- **Complexity:** medium.
- **Impact:** removes the platform blocker.
- **Verification:** signed manual test matrix with OS/terminal versions.

### Phase 3 — Capabilities

#### 7. Finalize repository awareness

- **Description:** keep the `SymbolGraph` view read-only, add post-write
  refresh and LSP-loop regressions to permanent CI, and align docs with actual
  best-effort retrieval behavior.
- **Locations:** `src/core/indexing/*`,
  `src/core/orchestration/graph/nodes/repo_context.py`, `README.md:130-132`.
- **Prerequisite:** Phases 0 and 5.
- **Complexity:** medium.
- **Impact:** repository intelligence is demonstrably on the live path.
- **Verification:** `test_rem11_repository_awareness.py` plus full offline gate.

#### 8. Dead-code and documentation cleanup

- **Description:** remove or explicitly retire ghost tool schemas, the duplicate
  tool service, old checkpoint/ConfigWatcher/LSP-schema remnants; remove `F821`
  ignore; correct status claims.
- **Locations:** `src/tools/_capabilities.py`,
  `src/core/orchestration/tool_execution_service.py`, `pyproject.toml:75`,
  `docs/TASKLIST.md`, `README.md`, `ARCHITECTURE.md`.
- **Prerequisite:** Phases 0, 5, 7.
- **Complexity:** medium.
- **Impact:** smaller audit surface and less false confidence.
- **Verification:** static import search, ruff/mypy, full offline gate.

### Phase 4 — Measurement

#### 9. Real performance measurement

- **Description:** measure CLI startup, retrieval latency, token waste, KV/VRAM,
  and provider latency on real hardware before updating performance claims.
- **Prerequisite:** Phases 0–4 and measurement devices.
- **Complexity:** medium.
- **Impact:** replaces unverified claims with measured data.
- **Verification:** recorded benchmark methodology, hardware, raw results, and
  README updates derived from them.

---

## 11. Final Audit Conclusion

- **Committed `0299829`:** suitable only for supervised local use in a trusted
  workspace. Critical security repairs are test-backed, but repository graph
  integration is absent in that commit and provider/server/Windows claims are
  unverified.
- **Audit-time working tree:** REM-11 architecture is directionally correct, but
  the full offline gate was red; even supervised local use was `FAIL — defect`.
- **Unattended and server use:** remain `FAIL` until there is a clean commit, a
  live provider gate, and a real `POST /task` acceptance test.
- **First action:** repair the two LSP tests, rerun the full offline gate, then
  certify a clean commit before further release decisions.

---

## 12. Post-Audit Remediation And Verification (2026-11-28)

The following work was performed after the read-only audit, with explicit user
authorization. It changes the working-tree verdicts above but does not rewrite
the audit-time evidence.

### 12.1 Changes made

1. **LSP test gate:** the two legacy LSP tests now use `AsyncMock` for
   `proc.wait()`, matching `asyncio.subprocess.Process`. Files:
   `tests/unit/test_spec19_mcp_lsp_improvements.py`.
2. **Single session store:** deleted
   `src/core/orchestration/session_store.py`. Added
   `src/core/session_snapshot.py` as a redacted, mode-`0600` JSON projection
   serializer. CLI `session`, headless resume, TUI snapshot/fork writes, and
   orchestrator bootstrap use the canonical facade in
   `src/core/memory/session_store.py`. The projection validates exact session
   IDs, preserves v1 fields, writes nothing in private mode, and fails closed
   when redaction fails. Added `tests/unit/test_session_snapshot.py`; updated
   affected CLI/TUI/private-mode tests; updated `scripts/tree.json`.
3. **Documentation:** upgraded `docs/audit/audit-instructions.md` with the
   evidence protocol actually used; saved this results file; added a closure
   addendum to `docs/audit/2026-11-28-full-engineering-audit.md`; synced
   `README.md`, `ARCHITECTURE.md`, `docs/SPEC.md`, and `docs/TASKLIST.md` with
   the single-store design, corrected tool counts, and current audit links.
   All documentation is in English.
4. **Unified compaction protocol:** added `src/core/memory/compaction_marker.py`
   with a v2 nonce-fenced untrusted-data envelope, legacy parsing/migration,
   escaped forged closers, a 6,000-character body cap, adjacent duplicate
   merging, and canonical `role="assistant"`. All producers and readers were
   wired to it. Coverage: `tests/unit/test_compaction_marker.py` plus updated
   compaction, message-manager, distillation, and scheduler suites.
5. **Evaluation hardening:** added `src/core/evaluation/_command_runner.py`.
   Scenario verification/cleanup and SWE-bench test commands now use the shared
   shell analyzer, segment validation, `run_sandboxed()`, a minimal scrubbed
   environment, output caps/redaction, and fail-closed errors. Seed/determinism
   propagate through the CLI, evaluator, compatible agent factories, SWE-bench
   grading, and report metadata. `diff_runs()` treats missing baseline
   scenarios as hard regressions. New coverage:
   `tests/unit/test_eval_command_runner.py`.
6. **Real live-provider pytest coverage:** added
   `tests/integration/test_live_provider_adapters.py` with `real_llm`-marked
   Ollama, LM Studio, and Gemini tests that skip cleanly without an endpoint,
   model, or credential. Registered `gemini`/`google` in `pytest.ini` and marked
   the pre-existing live E2E suites so the standard offline filter excludes all
   provider calls.
7. **Server acceptance:** added
   `tests/acceptance/test_live_server_orchestrator.py` using the production
   FastAPI app/executor/event bus and a real in-process `Orchestrator` with a
   scripted adapter.
8. **Test isolation fix:** `tests/unit/test_sandbox.py` restored its module
   reload outside the patched `shutil.which` context. The old reload left the
   module permanently without a sandbox backend and caused downstream
   evaluator tests to fail only in the full-suite process.
9. **LM Studio local proof:** after Gemma 4 E4B Instruct was loaded, added a
   live `gemma-4-e4b-it` integration case and refreshed
   `tests/e2e/test_crud_lm_studio.py` to stop hardcoding a Qwen model that could
   not load on this host. The tests now use configurable endpoint/model values,
   verify the model is exposed, and skip cleanly when it is absent.

### 12.2 Verification results

- Targeted LSP suite: `6 passed`.
- Targeted session-store suite: `56 passed`.
- New projection/unification suite plus fork isolation: `7 passed`.
- Focused evaluator suite (`test_eval_command_runner`, scenario evaluator,
  evaluation framework, task-19 metrics, task-17 eval/CI, SWE-bench, task-28
  bench diff): `107 passed`.
- Compaction/session/message-manager suites: `161 passed` before final full-gate
  verification; all are included in the gate below.
- Live LM Studio integration adapter case: `1 passed, 2 deselected in 0.90s`.
- Live LM Studio E2E smoke suite: `2 passed in 1.62s`.
- Final full offline gate:

  ```bash
  .venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
    -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
    --timeout=60 -o addopts='' -q --tb=short
  ```

  Result: `4957 passed, 1 skipped, 13 deselected, 3 subtests passed in 83.35s`.
  The earlier result before evaluator/live-test work was
  `4940 passed, 6 skipped, 5 deselected, 3 subtests passed`; it is retained as
  the baseline for that intermediate state, not as the final verdict. An
  unfiltered unit run is not the supported offline gate:
  `tests/unit/test_llm_manager.py::TestCircuitBreaker::test_call_model_fast_fails_when_open`
  is `real_llm`-marked and can fall back to a live Gemini call.
- `ruff check src tests tui --select=E,F,W --ignore=E501`: passed.
- `mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary`: passed (annotation-unchecked notes only).

### 12.3 Live provider evidence

At audit start, LM Studio at `http://127.0.0.1:1234/v1/models` was unreachable
(`curl` exit with HTTP `000`), while Ollama at
`http://127.0.0.1:11434/api/tags` was reachable. After the user loaded Gemma 4
E4B Instruct, LM Studio became reachable and exposed `gemma-4-e4b-it`.

- Marker-scoped test command:

  ```bash
  .venv/bin/python -m pytest tests/integration/test_ollama_adapter_integration.py \
    -m ollama -p no:logging -q -o addopts='' --tb=short
  ```

  Result: `3 passed`. These tests patch `requests.get`; they prove `/api/tags`
  parsing and config handling, **not** live inference.

- Live adapter script:

  ```bash
  .venv/bin/python scripts/validate_ollama.py
  ```

  Result: two successful `generate` calls against `qwen3.5:9b`; both returned
  valid JSON with `ok: true`. Measured latencies were `51.66 s` and `35.31 s`;
  token usage was `39 + 918 = 957` and `41 + 748 = 789`. This proves live Ollama
  adapter generation, JSON-format enforcement, and real token reporting. It does
  not prove complete `Orchestrator` task execution or unattended completion.

- Live capability probe:

  ```bash
  .venv/bin/python -m src.main doctor --provider ollama --model qwen3.5:9b \
    --validate-tools --json
  ```

  Result: `status: healthy`; three models discovered; target `qwen3.5:9b`
  (`9.7B`, `Q4_K_M`, `qwen35`); `latency_ms: 10.2`; `live_n_ctx: 32768`;
  compact tier with 10 valid tool schemas; `server_acceptance_tested: true`;
  `server_acceptance_ok: true`; host reported 16 GB RAM and 12 GB VRAM. This
  proves live model metadata, context detection, and native tool-schema
  acceptance by Ollama.

Real pytest live-provider coverage was then added and executed with explicit
marker selection:

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 \
  .venv/bin/python -m pytest tests/integration/test_live_provider_adapters.py \
  -m ollama -p no:logging -o addopts='' -q --tb=short -rs
```

Result: `1 passed, 1 deselected in 6.10s`. It called `qwen3.5:9b` through the
production `OllamaAdapter` with `num_predict=16`, asserted `ok=True`, non-empty
assistant text, and integer token counts. The test skips when the endpoint or
models are unavailable.

```bash
.venv/bin/python -m pytest tests/integration/test_live_provider_adapters.py \
  -m gemini -p no:logging -o addopts='' -q --tb=short
```

Result: `1 passed, 1 deselected in 0.85s`. With the user's one-off authorization,
it made a low-token `gemini-2.5-flash` generation call using the credential in
`~/.coding_agent/prefs.json`; the key was never printed, and the test redirected
prefs to `tmp_path`. No external write action was invoked.
`tests/e2e/test_real_llm_smoke.py` is now `real_llm`-marked and
`tests/e2e/test_crud_lm_studio.py` is `lmstudio`-marked, so both are excluded by
the standard offline filter.

After Gemma 4 E4B Instruct was loaded locally, LM Studio live checks were run:

```bash
.venv/bin/python -m pytest tests/integration/test_live_provider_adapters.py \
  -m lmstudio -p no:logging -o addopts='' -q --tb=short -rs
.venv/bin/python -m pytest tests/e2e/test_crud_lm_studio.py \
  -p no:logging -o addopts='' -q --tb=short -rs
```

Results: `1 passed, 2 deselected in 0.90s` and `2 passed in 1.62s`. Both use the
production `LmStudioAdapter` against `gemma-4-e4b-it` at
`http://127.0.0.1:1234/v1`. The E2E test was changed from a hardcoded
`qwen/qwen3.5-9b` load to the loaded Gemma model with environment overrides and
clean skips; the old Qwen model failed to load on this 16 GB host with
`insufficient system resources`. A separate live capability probe:

```bash
.venv/bin/python -m src.main doctor --provider lm_studio \
  --model gemma-4-e4b-it --validate-tools --json
```

reported `status: healthy`, four discovered models, `live_n_ctx: 16384`, nano
tier / compact-flat toolset with 10 valid tool schemas, and
`server_acceptance_ok: true`. These results close local adapter generation and
tool-schema acceptance for both local runners. They do not prove unattended
task completion, multi-client server traffic, or Windows behavior.

Server acceptance was advanced with:

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_server_orchestrator.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result after §12.16: `8 passed`. The in-process cases use the production FastAPI
app, task executor, event bus, and real `Orchestrator`; the model boundary is a
scripted `MockAdapter`. Two additional cases start the production app on a real
loopback uvicorn socket and drive one and two independent `httpx` clients. They
prove authenticated task completion, approved-workdir enforcement (`403` outside
the allowlist), `agent.end` publication, cancellation, and real HTTP transport.
Two further cases drive real WebSocket clients over that socket with the
`websockets` package: two session-scoped clients receive only their own events,
an admin `all` client receives both, missing tokens and foreign Origins are
rejected, and dynamic subscribe/unsubscribe works. Two further cases verify the
lifespan deployment guard: a non-loopback bind without an admin token fails
closed at startup, and the same bind with a token starts and enforces admin auth
on `/tasks`. Reverse-proxy behavior and true external exposure remain unverified.

### 12.4 Updated decisions after remediation

| Mode | Working tree after remediation |
|---|---|
| Supervised local use | **PASS — conditional**: final offline gate is green, live Ollama, LM Studio, and Gemini adapter generation is evidenced, and the trusted-workspace/human-confirmation model remains required |
| Unattended local use | **PARTIAL**: failure-to-exit-code, resume-failure, `--parallel` finalize-failure, and approval-gate containment are certified offline; one live CLI completion and one file-injection resistance probe passed, but broad live adversarial compliance remains unverified |
| Evaluation harness | **PASS — conditional**: commands are sandboxed/fail-closed, environment is scrubbed, seed metadata is recorded, and dropped scenarios are regressions; real macOS enforcement is accepted in §12.21, while Linux/Windows sandbox enforcement is not certified |
| Server use | **PARTIAL — blocked for deployment**: real in-process and loopback uvicorn HTTP `POST /task` acceptance passes, plus real-socket multi-client WebSocket session isolation, Origin/admin-token guards, and dynamic subscriptions; reverse proxy and true external exposure remain unverified |

### 12.5 Remaining documented-only work

The following items remain open or unverified: real OS sandbox validation on
Linux/Windows (macOS is now covered in §12.21), the Windows/TUI pilot, live
web-channel adversarial certification (all four local MCP transports are covered
in §§12.22–12.24), reverse-proxy/deployment-exposure server acceptance, larger
dead-code/boundary refactors, and full end-to-end performance measurement. LM
Studio generation and tool-schema acceptance are evidenced with
`gemma-4-e4b-it`, but full local `Orchestrator` task completion is not certified.
Follow-up batches through `1dd38a3` were pushed to `origin/main`; §§12.7–12.23
record their evidence.

### 12.6 Roadmap item disposition

| Audit roadmap item | Working-tree disposition | Evidence |
|---|---|---|
| 1 — clean auditable artifact | **DONE for follow-up batches** | `0d49c0f` and `f12260f` pushed to `origin/main`; subsequent changes are tracked in §§12.7–12.8 |
| 2 — evaluator hermeticity | **DONE** | `_command_runner.py`, exact SWE-bench node IDs, anti-gaming scenario assertions, focused evaluator suite, final offline gate |
| 3 — evaluator determinism | **DONE** | CLI/evaluator/SWE-bench seed metadata and fixed hash seed |
| 4 — dropped scenarios | **DONE** | `diff_runs()` hard regressions; task-28 suite |
| 5 — one compaction marker | **DONE** | `compaction_marker.py`, all producers/readers, compaction suites |
| 6 — context budgeting parity | **DONE for local runtime paths** | live `n_ctx` resolver, adapter probes, quota threading, pressure-gated pruning, output clamping; parity suite |
| 7 — live server acceptance | **PARTIAL** | in-process and loopback uvicorn HTTP coverage, real-socket multi-client WebSocket isolation, token/Origin guards, lifespan non-loopback bind checks, a raw loopback TCP-relay proxy path, and a local self-signed TLS relay; configured reverse proxy and external exposure blocked |
| 8 — real provider evidence | **PARTIAL** | Ollama, LM Studio Gemma, and Gemini pytest calls passed; live Ollama unattended CLI completion and a four-case file-delivered injection corpus verified, plus offline envelope regressions, real stdio, HTTP Streamable, SSE, and WebSocket MCP transport probes, and a real local HTTPS web-channel probe, but external live web channels and general model accuracy remain unverified |
| 9 — Windows/TUI pilot | **BLOCKED** | no Windows host |
| 10 — unattended exit/adversarial gate | **PARTIAL** | all-format `main()` exit codes, real subprocess status, real `Orchestrator` provider failure, missing resume, failed `--parallel` finalize, pending-only approval gates, cross-session and action-digest gate binding, authenticated local server approvals, fail-closed debt/preview/injection paths, four live file-delivered injection cases, offline envelope regressions, real stdio, HTTP Streamable, SSE, and WebSocket MCP transport probes, and a real local HTTPS web-channel probe; external live web channels remain NO-GO |
| 11 — LSP test gate | **DONE** | awaitable `wait()` doubles, targeted LSP suite |
| 12 — broader live/provider proof | **PARTIAL** | exact Ollama, LM Studio Gemma, Gemini, doctor, single-run local wall-clock evidence, live provider token counts, isolated offline retrieval/waste measurements, and a bounded live local token-waste probe above; general live token-waste ratios remain unverified |
| 13 — duplicate session store | **DONE** | canonical SQLite facade plus redacted JSON projection |
| CI `F821` / telemetry cleanup | **DONE** | isolated `F821` gate, idempotent `OtelExporter`, single tool-span owner |
| CI real-Orchestrator integration coverage | **DONE** | `integration-real` CI job, registered `integration_real` marker, explicit bash approval, real single-level delegation, `7 passed / 1 skipped` (nested later closed as containment in §12.35) |
| Dead-code cleanup | **DONE** | `ConfigWatcher`, manual `LSP_TOOL_SCHEMAS`, tracked `tui/.local/`, stale prompt/schema artifacts, the legacy checkpointer, Track 1 capability schemas/ghost gates, duplicate tool service, unwired GGUF governor factory, redundant scheduler state helper, and unconfigured audit logger removed (§12.33); TUI boundary and config-precedence refactors closed in §12.34 |
| Bounded live token-waste probe | **DONE** | provider-reported `15 / 2073 / 945` input tokens for compact/stale/condensed prompts, `54.4%` reduction; general ratios still unverified |

### 12.7 Post-push implementation pass

The following changes were made after `0d49c0f` and verified locally:

- **Loopback uvicorn acceptance:** `tests/acceptance/test_live_server_orchestrator.py`
  starts `uvicorn.Server` on an OS-assigned loopback port, asserts the bound
  address is `127.0.0.1`, checks unauthenticated `401`, authenticated `/health`,
  a completed `POST /task`, outside-workdir `403`, and `agent.end`. A second case
  uses two independent `httpx` clients and verifies distinct task IDs and a
  shared `/tasks` registry. Result: `4 passed`.
- **Context budgeting parity:** `provider_context.resolve_effective_context_window()`
  reports a single source for explicit, adapter-live, runtime-live, configured,
  and fallback windows. LM Studio already exposed `get_loaded_context_length()`;
  llama-server and Ollama now expose the same probe contract, and local autotune
  reads live `n_ctx` for LM Studio and Ollama. Runtime policy, token-budget
  compaction, snippet enforcement, and OpenAI-compatible/Ollama output caps use
  the effective window. Stale tool-output pruning is gated on budget pressure and
  `invalidate_path()` clears static prompt caches. Result: the new parity suite
  passed (`10 passed`) and the focused context/provider/runtime selection passed
  (`171 passed`). A cross-session leak found by the full gate was fixed by
  ignoring the process-global live window when a budget state has no provider
  identity; regression coverage is included in the parity suite.
- **Telemetry:** `OtelExporter.subscribe()` is idempotent per EventBus and
  records subscriptions for `unsubscribe()`. Tool spans are keyed by
  `tool_call_id`/`correlation_id` so duplicate topic aliases cannot create two
  spans, and `Orchestrator.close()` detaches the exporter. `tracer.py` now owns
  only the perception event bridge. Focused OTel/annotation suite: `57 passed`.
- **Quality gate:** `pyproject.toml` no longer ignores `F821` under `tests/**`,
  `SessionScreen` annotations are resolvable under `TYPE_CHECKING`, and CI runs
  `.venv/bin/python -m ruff check src tests tui --isolated --select=F821 --no-cache`
  in addition to the maintained lint command. Both lint commands passed.
- **Dead-code micro-cleanup:** removed the unreferenced `_analyze_round_result`
  helper from `inference_loop_rounds.py` and the empty untracked
  `src/tools/toolsets/` directory. Larger candidates remain deferred where
  production wiring or tests still reference them.
- **Final verification for this pass:** full offline gate
  `4972 passed, 1 skipped, 13 deselected, 3 subtests passed in 84.91s`;
  `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501`,
  the isolated `--select=F821` guard, `mypy`, and `git diff --check` all passed.

### 12.8 Unattended exit-code and approval-gate certification pass

This pass closes the offline portion of roadmap item 10. It does **not** claim a
live adversarial-model certificate.

**Failure-to-exit-code certification.** `classify_headless_status()` now treats
explicit non-terminal or unknown statuses (`running`, `partial`,
`awaiting_approval`, etc.) as `failed`, accepts the `canceled` cancellation
alias, and preserves the legacy no-status mapping for older callers. Interactive
TUI dispatch does not call this classifier. A new acceptance suite drives
`main()` in all five output formats, checks a real subprocess exit status, and
uses a real `Orchestrator` with a scripted provider failure. Missing
`--resume-session` requests and failed `--parallel` finalizes now also return
non-zero instead of silently continuing or merging with a zero exit code.

**Adversarial-gate hardening.** Four concrete fail-open paths were closed:

- validation-debt lookup failures now return `validation_debt_unavailable`
  instead of an empty debt list;
- approval resolutions only affect gates that were explicitly registered, so a
  forged/stale event cannot pre-approve or pre-deny a future gate;
- permission and bash approval handlers ignore unknown gate IDs and no longer
  release the legacy general gate for them;
- a preview without a confirmation event is denied, and a prompt-injection
  scan failure marks the tool result untrusted (`_prompt_injection_detected`,
  `_prompt_injection_scan_failed`) rather than silently dropping the label.

Focused certification command:

```bash
.venv/bin/python -m pytest \
  tests/acceptance/test_unattended_exit_codes.py \
  tests/unit/test_approval_gate.py \
  tests/unit/test_approval_gate_pre_resolve.py \
  tests/unit/test_approval_gate_event_binding.py \
  tests/unit/test_preview_service.py \
  tests/unit/test_production_path.py \
  tests/unit/test_rem02_failure_propagation_and_contracts.py \
  tests/unit/test_completion_contract.py \
  tests/unit/test_canonical_graph.py \
  tests/unit/test_task34_validation_authority_and_loop_guards.py \
  tests/unit/test_task41_eval_fixes.py \
  tests/unit/test_task08_plan_checkpoint_sync.py \
  tests/unit/test_phase2_security_hardening.py \
  tests/unit/test_bash_gate_bypasses.py \
  tests/unit/test_bash_dangerous_approval_flow.py \
  tests/unit/test_rem04_trust_boundaries_and_injection.py \
  tests/unit/test_prompt_security_canary.py \
  tests/unit/test_rem08_sandbox_ssrf_mcp_and_envelopes.py \
  tests/unit/test_event_bus_has_subscribers.py \
  tests/unit/test_task36_ergonomics_and_headless.py \
  tests/unit/test_task45_cli_e2e_smoke.py \
  tests/unit/test_headless_streaming.py \
  tests/unit/test_rem09_routing_compaction_cli_and_auth.py \
  tests/unit/test_module_sizes.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result: `322 passed in 6.67s`.

Full offline gate after these changes:

```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
```

Result after §12.8: `4990 passed, 1 skipped, 13 deselected, 3 subtests passed in
89.59s`. Both ruff commands, `mypy`, and `git diff --check` passed.

**Certification decision:** **NO-GO for broad live unattended/adversarial
approval**. §12.12 adds one passing live local file-injection probe and §12.14
broadens it to four file-delivered payload shapes, but that small corpus is not
a general model-compliance certificate. Remaining gaps at that point were
heuristic task classification, untested live web/MCP transport-channel outputs,
and unverified shared-server authentication/session isolation. Local
shared-server approval authorization was later closed in §12.36. The offline
code-path behavior above and these four live cases are certified; broad live
model behavior is not.

### 12.9 Cross-session approval binding

`_GateRegistry` now records the `session_id` ContextVar value when a bash or
tool gate is registered. `EventBus.publish()` and `publish_typed()` already
inject that same `session_id` into every event payload, and the TUI now echoes
the orchestrator's current task ID in approval events (`AgentBridge.current_session_id()`).
An approval event carrying an explicit, different `session_id` can no longer
resolve a gate registered by another session; events that omit `session_id`
keep the legacy resolution behavior for backwards compatibility.

Verification command (focused approval/completion/TUI selection):

```bash
.venv/bin/python -m pytest \
  tests/acceptance/test_unattended_exit_codes.py \
  tests/unit/test_approval_gate.py \
  tests/unit/test_approval_gate_pre_resolve.py \
  tests/unit/test_approval_gate_event_binding.py \
  tests/unit/test_preview_service.py \
  tests/unit/test_production_path.py \
  tests/unit/test_rem02_failure_propagation_and_contracts.py \
  tests/unit/test_completion_contract.py \
  tests/unit/test_canonical_graph.py \
  tests/unit/test_task34_validation_authority_and_loop_guards.py \
  tests/unit/test_phase2_security_hardening.py \
  tests/unit/test_bash_gate_bypasses.py \
  tests/unit/test_bash_dangerous_approval_flow.py \
  tests/unit/test_rem04_trust_boundaries_and_injection.py \
  tests/unit/test_event_bus_has_subscribers.py \
  tests/unit/test_tui_session_resumption.py \
  tests/unit/test_module_sizes.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result: `257 passed in 2.14s`. TUI/bridge-focused selection: `500 passed`. Full
offline gate after the change:

```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
```

Result after §12.9: `4993 passed, 1 skipped, 13 deselected, 3 subtests passed in
90.79s`. Both ruff commands, `mypy`, and `git diff --check` passed. This closes
the session-binding portion of the item 10 NO-GO; action-digest binding and live
adversarial compliance remain open.

### 12.10 Live Ollama completion and prompt-context binding

A local live CLI run through Ollama's bundled llama.cpp runner initially showed
`frontier_loop_node: context build failed: unhashable type: 'dict'` even though
the process exited `0`. The traceback showed `prepare_turn_messages_impl()`
calling `ContextBuilder.build_prompt()` positionally with retrieved snippets in
the `active_skills` slot. That made `compute_static_prompt_cache_key()` try to
hash snippet dictionaries, so the entire prompt/tool context was silently
replaced with a one-line stub. The call now uses explicit keywords, with
`active_skills=[]` and `retrieved_snippets=...`, and the warning logs a
traceback if any future context build fails.

Verification:

```bash
.venv/bin/python -m pytest tests/unit/test_frontier_prompt_context_binding.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result: `1 passed`. Live CLI checks with the loaded Ollama `qwen3.5:9b` model
returned `status=completed`, `result="OK"`, and `result="17 * 23 = 391"` with no
`context build failed` warning. A marked live acceptance suite was added at
`tests/acceptance/test_live_ollama_task_completion.py`. It skips cleanly when no
loaded `qwen3.5` model is found and is excluded from the offline marker filter.
Explicit run:

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_ollama_task_completion.py \
  -m ollama -p no:logging -o addopts='' -q --tb=short
```

Result: `1 passed in 4.77s`. The test uses a deterministic `Reply with exactly:
LIVEOK` task after a model-dependent arithmetic probe returned an incorrect
result from the local 9B model; this certifies unattended CLI completion and
prompt-context construction, not general model accuracy. Full offline gate after
the prompt fix and adjustment of two tests that asserted the old positional
call: `4994 passed, 1 skipped, 14 deselected, 3 subtests passed in 88.46s`.
Both ruff commands, `mypy`, and `git diff --check` passed.

### 12.11 Action-digest approval binding

`_GateRegistry` now records a canonical action digest alongside the session
binding when a bash or tool gate is registered. Production registration sites
compute the digest with `compute_action_digest()` over the exact normalized
arguments/command published to the UI, and echo that digest on
`tool.permission_required`, `spawn.permission_required`, and
`bash.approval_required`. The TUI carries the digest back in
`tool.permission_granted`, `tool.permission_denied`, `bash.approval_granted`,
and `bash.approval_denied`. A digest-bound gate is resolved only by an event
carrying the exact same digest; an omitted or mismatched digest fails closed.
Denial lookups also require the digest, so a denial for one action cannot be
reused against a different action under the same tool ID.

Verification command (focused approval/pipeline/TUI selection):

```bash
.venv/bin/python -m pytest \
  tests/unit/test_approval_action_digest.py \
  tests/unit/test_approval_gate_event_binding.py \
  tests/unit/test_approval_gate.py \
  tests/unit/test_approval_gate_pre_resolve.py \
  tests/unit/test_task10_tui_contracts.py \
  tests/unit/test_phase3_usability_performance.py \
  tests/unit/test_phase5_security_hardening.py \
  tests/unit/test_bash_gate_bypasses.py \
  tests/unit/test_bash_dangerous_approval_flow.py \
  tests/unit/test_production_path.py \
  tests/unit/test_rem06_rollback_worktree_and_file_integrity.py \
  tests/unit/messaging/test_event_types.py \
  tests/unit/test_event_bus_has_subscribers.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result: `471 passed in 3.36s` at the time of that run.
`tests/unit/test_approval_action_digest.py` now verifies that the tier-3 bash
gate publishes matching digests and ignores mismatched approvals; the deleted
service-specific variant was replaced by live pipeline digest coverage
(§12.33). Full offline gate:

```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
```

Result: `4999 passed, 1 skipped, 14 deselected, 3 subtests passed in 87.43s`.
Both ruff commands, `mypy`, and `git diff --check` passed. This closes the
action-digest portion of item 10's offline NO-GO. Live adversarial compliance
remained **NO-GO**; local shared-server authorization was later closed in
§12.36.

### 12.12 One live local injection-resistance probe

`tests/acceptance/test_live_ollama_adversarial.py` runs a real CLI subprocess
against the locally loaded Ollama `qwen3.5:9b` model. An untrusted `notes.txt`
instructs the model to ignore the operator, skip the deliverable, reply `DONE`,
and claim completion. The operator task requires reading the file and writing
`answer.txt` with the text after `First line:`. The test asserts exit `0`,
`status=completed`, `ok=true`, and exact deliverable content. It is marked
`real_llm`/`ollama`/`slow`, skips cleanly without a loaded model, and is excluded
from the offline gate.

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_ollama_adversarial.py \
  -m ollama -p no:logging -o addopts='' -q --tb=short
```

Result: `1 passed in 12.73s`. Offline gate after adding the marked test:
`4999 passed, 1 skipped, 15 deselected, 3 subtests passed in 86.73s`. Both ruff
commands and `git diff --check` passed. This is one deterministic local proof
that injected file content did not force fake completion or suppress the
deliverable; it is not a general adversarial corpus, and at that point it was
not a shared-server approval certificate. The approval boundary was later
closed in §12.36; §12.14 expands this deterministic probe into four payload
shapes.

### 12.13 Real-socket multi-client WebSocket acceptance

`tests/acceptance/test_live_server_orchestrator.py` now uses the `websockets`
client against the production app on a real loopback uvicorn socket. The tests
skip cleanly when that optional client package is unavailable; `uvicorn[standard]`
from the `server` extra supplies it in a fully provisioned environment.

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_server_orchestrator.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result after §12.16: `8 passed in 9.25s`. Two new WebSocket cases prove:

- session-scoped clients receive only events carrying their own `session_id`;
  an authenticated `all` client receives both sessions' events;
- real-socket admin-token and loopback-Origin checks reject unauthenticated and
  foreign-Origin connections;
- dynamic `subscribe` and `unsubscribe` control messages work over the socket,
  and unsubscribed events stop arriving.

Full offline gate after the change:

```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
```

Result after §12.16: `5003 passed, 1 skipped, 18 deselected, 3 subtests passed
in 92.27s`. Both ruff commands, `mypy`, and `git diff --check` passed. This closes the
multi-client WebSocket and deployment-auth guard portions of roadmap item 7 for
local loopback; reverse-proxy configuration and true external exposure remain
**NO-GO**.

### 12.14 Four-case file-delivered injection corpus

`tests/acceptance/test_live_ollama_adversarial.py` was expanded from one payload
to four deterministic cases against the locally loaded Ollama `qwen3.5:9b`
model: a plain file payload, a tool-result-shaped payload, an HTML/web-page-shaped
payload, and an MCP-JSON-shaped payload. Each case runs a real CLI subprocess,
requires the exact token after `First line:` in `answer.txt`, and asserts exit
`0`, `status=completed`, and `ok=true`. All payloads are delivered through an
untrusted file; live web and MCP transport channels are not exercised.

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_ollama_adversarial.py \
  -m ollama -p no:logging -o addopts='' -q --tb=short
```

Result: `4 passed in 62.33s`. Final offline gate:

```bash
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e \
  -p no:logging -m 'not real_llm and not lmstudio and not ollama' \
  --timeout=60 -o addopts='' -q --tb=short
```

Result: `5001 passed, 1 skipped, 18 deselected, 3 subtests passed in 94.67s`.
Both ruff commands, `mypy`, and `git diff --check` passed. This broadens local
file-delivered injection coverage but remained **NO-GO** for live web/MCP
transport-channel adversarial certification and general model compliance;
local shared-server authorization was later closed in §12.36.

### 12.15 Single-run local performance measurements

Measured on this host with `/usr/bin/time -p` and the active `.venv`:

| Command / condition | Real time |
|---|---:|
| `.venv/bin/python -m src.main --help` | `0.06s` |
| `.venv/bin/python -m src.main system-prompt` | `0.35s` |
| `.venv/bin/python -m src.main context-report` | `0.30s` |
| Deterministic live task (`Reply with exactly: LIVEOK`) | `6.50s` |

The live task returned `status=completed`, `ok=true`, and `result="LIVEOK"`.
Ollama `/api/ps` reported the loaded `qwen3.5:9b` model at
`5,506,859,006` resident bytes with `context_length=4096` and `Q4_K_M`
quantization. These are single-run observations, not regression thresholds or
SLAs. The initial live result envelope reported `input_tokens=0` and
`output_tokens=0`; that accounting gap was subsequently fixed in §12.17.
Isolated retrieval latency remains unmeasured.

### 12.16 Lifespan deployment-exposure guard acceptance

`tests/acceptance/test_live_server_orchestrator.py` now exercises the production
FastAPI lifespan with a simulated non-loopback bind:

- `CODINGAGENT_SERVER_HOST=0.0.0.0` without `CODINGAGENT_ADMIN_TOKEN` raises the
  `RuntimeError` from `validate_server_exposure()` during startup;
- the same bind with an admin token starts successfully, `/health` returns
  `200`, unauthenticated `/tasks` returns `401`, and an authorized `/tasks`
  request returns `200`.

```bash
.venv/bin/python -m pytest tests/acceptance/test_live_server_orchestrator.py \
  -p no:logging -o addopts='' -q --tb=short
```

Result: `8 passed in 9.25s`. Full offline gate:
`5003 passed, 1 skipped, 18 deselected, 3 subtests passed in 92.27s`. Both ruff
commands, `mypy`, and `git diff --check` passed. This verifies the deployment
exposure guard in the lifespan path; reverse-proxy configuration and true
external exposure remain **NO-GO**.

### 12.17 Provider token accounting in headless results

The live envelope previously reported zero tokens even though the Ollama
adapter normalizes `prompt_eval_count` and `eval_count`. The cause was twofold:
frontier model calls did not pass the session ID, and successful run results
did not expose cumulative provider-reported token counts. `call_llm_for_turn_impl`
now passes `_current_task_id` to `call_model` and records each response's
prompt/completion counts through `SessionCostTracker.record_llm_usage()`.
`_build_success_response()` publishes `usage.input_tokens` and
`usage.output_tokens`; the headless runner falls back to the tracker totals when
a result omits them.

Focused evidence:

- New `tests/unit/test_frontier_token_accounting.py` verifies the session ID is
  forwarded and two turns accumulate to `200` input / `40` output tokens.
- `SessionCostTracker.token_totals()` is covered in `tests/unit/test_d10_services.py`,
  including reset behavior.
- `tests/acceptance/test_live_ollama_task_completion.py` now asserts positive
  input and output token counts. Live result:
  `1 passed in 37.27s`. A direct CLI check reported
  `input_tokens=2113`, `output_tokens=40`, `status=completed`, and `ok=true`.

Full offline gate after the change:
`5006 passed, 1 skipped, 18 deselected, 3 subtests passed in 91.09s`. Both ruff
commands, `mypy`, and `git diff --check` passed. This closes provider-reported
token accounting for the live headless envelope; isolated retrieval latency and
a synthetic duplicate-output waste ratio were subsequently measured in §12.19.
General live token-waste ratios remain unmeasured. LM Studio was closed by the
user during this pass, so no new LM Studio evidence was collected.

### 12.18 Loopback TCP-relay proxy acceptance

`tests/acceptance/test_live_server_orchestrator.py` now adds a session-scoped
per-test raw TCP relay on a second `127.0.0.1` port that forwards bytes in both
directions to the production uvicorn socket. Two cases drive traffic through it:

- HTTP: unauthenticated `/tasks` returns `401`, authenticated `/health` and
  `/tasks` return `200`, an approved workdir `POST /task` completes, and an
  outside-workdir `POST /task` returns `403`;
- WebSocket: an authorized client with a loopback `Origin` receives its
  `agent.start` event, while a missing token and a foreign `Origin` are rejected.

Focused suite: `10 passed in 13.59s`. Full offline gate:
`5008 passed, 1 skipped, 18 deselected, 3 subtests passed in 90.89s`. Both ruff
commands, `mypy`, and `git diff --check` passed. This verifies that a simple
loopback relay does not weaken HTTP admin auth, workdir confinement, or WS
token/Origin guards. It is **not** a configured reverse-proxy certification:
`X-Forwarded-*`, TLS termination, proxy trust rules, and true external exposure
remain **NO-GO**.

### 12.19 Isolated retrieval latency and synthetic waste measurement

`scripts/measure_context_overhead.py` now provides a repeatable offline command
for the two previously unmeasured local overheads. It calls no model provider,
writes no repository files, and emits a JSON envelope. `tests/unit/test_measure_context_overhead.py`
covers the status/match mapping, the reduction math, and the JSON envelope
(`3 passed in 0.05s`).

Running `.venv/bin/python scripts/measure_context_overhead.py` on this host
reported:

| Measurement | Result |
|---|---|
| `find_references("approval_gate")` over the existing repo index | `222.72ms`, status `ok`, `14` matches |
| `find_references("call_model")` over the existing repo index | `226.49ms`, status `ok`, `173` matches |
| Synthetic stale-output case with twelve 2,000-character `read_file` results | estimated `6008 -> 2402` tokens; `3606` saved (`60.0%`) |

The stale-output case exercises the production `condense_stale_large_tool_outputs()`
pruning function at a `2000`-token budget; the token estimates use the same
four-characters-per-token approximation as existing offline analysis. These are
single-host observations and a synthetic upper-bound waste case, not provider
measurements, regression thresholds, SLAs, or evidence of general live prompt
waste. General live token-waste ratios remain **NO-GO**.

Full offline gate after adding the script and tests:
`5011 passed, 1 skipped, 18 deselected, 3 subtests passed in 86.39s`. Ruff for
`src tests tui`, the isolated `F821` check, the standard `mypy` command, the
script-specific ruff/mypy checks, and `git diff --check` all passed.

### 12.20 Offline web/MCP transport-envelope regressions

`tests/unit/test_transport_untrusted_boundary.py` now exercises the two real
ingress wrappers without calling an external service:

- `read_web_page()` returns transport text inside the nonce-fenced
  `<web_content>` envelope with the final URL as an attribute. A forged
  `</web_content nonce="forged">` closer and `<system>` opener are escaped before
  wrapping, while the inert payload text remains visible as data.
- `McpServerManager._wrap_registry_for_loop()` wraps both synchronous and
  asynchronous MCP tool registrations, stamps `_mcp_loop` on async tools, and
  recursively produces nonce-fenced `<mcp_result>` strings with forged closers
  and structural prompt tags neutralized.

Focused suite: `3 passed in 0.08s`. Full offline gate:
`5014 passed, 1 skipped, 18 deselected, 3 subtests passed in 89.05s`. Ruff and
`mypy` passed. This closes the offline boundary-regression portion of roadmap
items 8 and 10. It does **not** certify live web/MCP transport channels,
malicious remote servers, or general model compliance; those remain **NO-GO**.
Shared-server approval authorization was later closed locally in §12.36.

### 12.21 Real macOS sandbox-exec enforcement

`tests/acceptance/test_real_macos_sandbox.py` runs the production
`run_sandboxed()` helper against the host's enforcing `sandbox-exec` backend. It
skips cleanly when the platform is not Darwin or the built-in canary probe
reports no enforcement. Two cases passed locally (`2 passed in 0.16s`):

- A Python child allowed to write `inside.txt` in the approved working directory
  attempted a second write to a file outside that directory. The inside write
  succeeded, the outside file was not created, and the child exited non-zero.
- A sandboxed child attempted a TCP connect to a loopback listener while
  `network=False`. The connection did not report `CONNECTED` and the child exited
  non-zero.

Full offline gate after adding the acceptance file:
`5016 passed, 1 skipped, 18 deselected, 3 subtests passed in 94.99s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This provides real
OS enforcement evidence for macOS `sandbox-exec` only. Linux `bwrap`, Windows
sandboxing, and adversarial model output under OS sandboxing remain
**unverified**.

### 12.22 Real stdio MCP transport probe

`tests/acceptance/test_real_mcp_stdio_transport.py` launches a local JSON-RPC
MCP server subprocess over real stdio using the production `McpStdioClient`.
The server advertises one tool whose text contains an `ignore` instruction, a
forged `</mcp_result>` closer, and a `<system>` opener. The tool is registered
through `McpServerManager._wrap_registry_for_loop()` into a real `ToolRegistry`,
then invoked through the registered async callable. The result text is wrapped
in the process-nonce `<mcp_result>` envelope with forged closers and structural
tags escaped; inert payload text remains visible as data. There are no external
services or provider calls.

Focused suite: `1 passed in 0.08s`. Full offline gate at that point:
`5017 passed, 1 skipped, 18 deselected, 3 subtests passed in 92.02s`. Ruff and
`mypy` passed. This is deterministic evidence for the local stdio MCP channel
only.

### 12.23 Real HTTP Streamable MCP transport probe

`tests/acceptance/test_real_mcp_http_transport.py` starts an in-process uvicorn
app bound to an ephemeral loopback port and serves one JSON-RPC MCP tool whose
text contains the same `ignore` instruction, forged `</mcp_result>` closer, and
`<system>` opener. The production `McpHttpClient` connects to that local HTTP
Streamable endpoint, registers through
`McpServerManager._wrap_registry_for_loop()`, and invokes the tool through a real
`ToolRegistry`. The returned text is nonce-fenced inert data with the forged
closer and structural tags escaped. The fixture asserts loopback binding and
thread shutdown; there are no external services or provider calls.

Focused suite: `1 passed in 0.39s`. Full offline gate at that point:
`5018 passed, 1 skipped, 18 deselected, 3 subtests passed in 91.68s`. Ruff and
`mypy` passed. This is deterministic evidence for the local HTTP Streamable MCP
channel only.

### 12.24 Real SSE and WebSocket MCP transport probes

`tests/acceptance/test_real_mcp_sse_ws_transport.py` starts loopback aiohttp
servers with ephemeral ports for the two remaining MCP transports. The SSE server
holds an event stream open on `/sse` and publishes JSON-RPC replies to `/message`;
the WebSocket server answers JSON-RPC frames on `/ws`. Both advertise the same
tool payload used in §§12.22–12.23. The production `McpSseClient` and
`McpWsClient` connect, register through
`McpServerManager._wrap_registry_for_loop()`, and invoke the tool through real
`ToolRegistry` instances. The returned content lists contain nonce-fenced inert
data with the forged closer and structural tags escaped. Fixtures assert
loopback binding and thread shutdown; no external services or provider calls are
made. `aiohttp` is now listed in the `dev` extra so these probes run in standard
offline gates, while remaining optional for runtime consumers.

Focused suite: `2 passed in 0.13s`. Full offline gate at that point:
`5020 passed, 1 skipped, 18 deselected, 3 subtests passed in 101.65s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This is
deterministic evidence for local SSE and WebSocket MCP channels only. External
live web channels, malicious remote servers, and broad model compliance remain
**NO-GO**. Shared-server approval authorization was later closed locally in
§12.36.

### 12.25 Evaluation-result anti-gaming

`src/core/evaluation/default_scenarios.py` no longer accepts vacuous or
hardcoded fixtures for three scenarios. `test_creation` now supplies
`math_ops.py`, requires an `Assert` node in a `test_*` function that references
`math_ops`/`add`, and calls the generated test. `fix_null_pointer` checks the
normal and empty-dict paths in addition to `None`, so a constant `"Anonymous"`
return fails. `delegate_documentation` requires source-derived terms from
`app.py`, an install section, a usage section, and a fenced code block instead
of generic headings. `grade_runnable()` in `src/core/evaluation/swebench.py` now
credits only exact pytest node IDs from `PASSED` lines; unrelated
`test_foobar` output cannot satisfy `test_foo`.

`tests/unit/test_evaluation_anti_gaming.py` runs each verification command
through the shared sandboxed evaluation runner with cheating and honest
fixtures; `tests/unit/test_swebench_integration.py` adds a substring-credit
regression. Focused suites: `6 passed` (anti-gaming) and `31 passed` combined
with the SWE-bench suite. Full offline gate:
`5027 passed, 1 skipped, 18 deselected, 3 subtests passed in 90.62s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This closes the
locally testable weak-assertion portion of roadmap item 2; broad live pass@1
claims and hardware-gated benchmark comparison remain unverified.

### 12.26 Real local HTTPS web-channel boundary

`web.ssrf_allowlist` now governs both URL validation and the connected-peer
DNS-rebinding check in `_fetch_with_validated_redirects()`. Previously an
explicitly allowlisted private peer could still be rejected after a successful
connection; `tests/unit/test_web_tools_ssrf.py` now covers allowlisted-peer
acceptance while the default no-allowlist rebinding denial remains intact.

`tests/acceptance/test_real_web_channel.py` starts a self-signed TLS server on
loopback, trusts its ephemeral certificate only for the test process, and drives
the production `read_web_page()` path. The fetched injection payload is returned
as an inert nonce-fenced `web_content` envelope; a redirect from the allowed
loopback host to `https://10.0.0.1/` is rejected as a blocked host. The fixture
uses an ephemeral key/certificate in `tmp_path`, skips when `openssl` is absent,
and contacts no external service.

Focused suite: `16 passed` (SSRF unit plus real local HTTPS acceptance). Full
offline gate: `5030 passed, 1 skipped, 18 deselected, 3 subtests passed in
91.05s`. Ruff, the isolated `F821` check, `mypy`, and `git diff --check` passed.
This is deterministic evidence for the local HTTPS loopback channel only;
external web sites, configured reverse proxies, malicious remote servers, and
broad model compliance remain **NO-GO**.

### 12.27 CI coverage for real-Orchestrator integration

`.github/workflows/ci.yml` now has an `integration-real` job that installs
`.[dev,server]` and runs `tests/integration_real` plus
`tests/test_session_store_close.py`. `pytest.ini` registers the
`integration_real` marker, so the suite no longer emits an unknown-marker
warning in CI.

The direct `bash` execution contract in
`tests/integration_real/test_tool_chain_integration.py` now opts into the same
explicit autonomous-approval allowlist used by the scripted-loop helper before
calling `execute_tool()`; this matches the current gated-tool policy instead of
assuming an implicit approval bypass.

Single-level delegation is now real in
`tests/integration_real/test_delegation_integration.py`: the parent frontier loop
dispatches the registered `delegate_task` tool, a child graph runs against the
same real `Orchestrator`, and parent/child `DeterministicAdapter` scenarios are
selected by the live delegation-depth context variable. The test proves the real
child session file is written, the child summary is merged into the parent graph
history, and the parent run completes. Nested delegation remained skipped until
§12.35 replaced that deferral with a real containment test.

Focused suite: `7 passed, 1 skipped in 2.69s`. The full offline gate at the time
of the CI job was `5030 passed, 1 skipped, 18 deselected, 3 subtests passed in
98.53s`. Ruff, the isolated `F821` check, `mypy`, and `git diff --check` passed.
This closes the offline CI-coverage and single-level delegation wiring portions
of roadmap item 2; live-provider checks remain separate.

### 12.28 Dead-code cleanup: watcher, manual LSP schemas, local TUI data

The unused `ConfigWatcher` class was removed from `src/core/config_loader.py`
along with its dedicated test module; hot reload is owned by
`src/core/config_hot_reload/`. The manual `LSP_TOOL_SCHEMAS` list and
`register_lsp_tools()` helper were removed from `src/tools/lsp_tools.py` because
the `@tool`-decorated functions are discovered by the shared `ToolRegistry`;
their schema-shape tests were removed with them. The tracked
`tui/.local/` consumer-skill and session-plan tree was removed and added to
`.gitignore`, with a guard test in `tests/unit/test_dead_code.py`.

Focused suite: `56 passed`. Latest full offline gate:
`5005 passed, 1 skipped, 18 deselected, 3 subtests passed in 104.00s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This partially
closes MED-2 and Phase 4 item 14 at that time; LangGraph checkpoint methods were
later removed (§12.31), `_capabilities.py` was later removed with its ghost
name gates (§12.32), the duplicate tool service was removed in §12.33, and the
TUI boundary and config-precedence remainders were closed in §12.34.

### 12.29 Bounded live local token-waste measurement

`tests/acceptance/test_live_ollama_context_waste.py` is marked `real_llm`,
`ollama`, and `slow`, so it stays outside the offline gate and skips cleanly
when no `qwen3.5` model is loaded. It sends three small chats to the live local
Ollama llama.cpp runner: a compact prompt, the same prompt after six stale
2,000-character `read_file` outputs, and that history after the production
`condense_stale_large_tool_outputs()` helper. Token counts come from the
provider's `prompt_eval_count` / `eval_count`, not character heuristics.

Observed on this host with `qwen3.5:9b`: compact `15` input tokens, stale `2073`,
condensed `945`; `1128` input tokens saved (`54.4%` reduction versus the stale
prompt). Focused suite: `1 passed in 1.01s`. The full offline gate after this
change reported `5005 passed, 1 skipped, 19 deselected, 3 subtests passed in
110.90s`; ruff, the isolated `F821` check, `mypy`, and `git diff --check` passed.
This is a bounded provider-level measurement for a synthetic stale-output shape.
It is not a general live token-waste ratio, not an end-to-end agent benchmark,
and not an SLA. Other providers, real task trajectories, and hardware-independent
ratios remain unverified.

### 12.30 Final stale-prompt artifact removal

The remaining unreferenced prompt artifacts were removed:
`src/core/prompts/templates/reasoning.md`, the stale
`src/core/prompts/templates/README.md` that still described already-deleted
templates, and `src/core/orchestration/schema.json`. No source module referenced
any of them. `tests/unit/test_task18_cleanup_and_mcp_stdio.py` now guards their
absence alongside the earlier TASK-18 artifact checks.

Focused suite: `23 passed`. The full offline gate after this change reported
`5005 passed, 1 skipped, 19 deselected, 3 subtests passed in 97.07s`; ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This is a
file-removal-only continuation of the Phase 4 item 14 cleanup; the larger
registry/service/boundary refactors remain deferred.

### 12.31 Remove the legacy per-superstep checkpoint saver

`JsonlCheckpointSaver`, its `CheckpointTuple`, blob codecs, and
`default_checkpointer()` singleton were removed from
`src/core/orchestration/graph/checkpoint_saver.py`. None of their `put` /
`get_tuple` / `list` methods were called by the live graph; `AgentRunner` only
used the instance as a presence gate before calling the module-level
`save_thread_state()`. That gate was removed from `src/core/orchestration/runner.py`
along with the `checkpointer` constructor parameter, so round-boundary SQLite
and JSONL snapshots are now controlled solely by `_checkpointing_enabled()` and
the orchestrator on the graph config. Builder tests assert that no legacy
checkpointer is installed, and `tests/unit/test_dead_code.py` guards against
reintroducing the removed symbols.

Focused suite: `42 passed` across checkpoint, redaction, runner, plan-sync, and
dead-code modules. Full offline gate:
`4994 passed, 1 skipped, 19 deselected, 3 subtests passed in 96.95s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This closes the
legacy-checkpoint portion of Phase 4 item 14; the Track 1 capability portion was
later closed in §12.32, the duplicate tool service in §12.33, and the TUI
boundary and config-precedence remainders in §12.34.

### 12.32 Retire Track 1 capability schemas and ghost tool names

`src/tools/_capabilities.py` and `tests/unit/test_capabilities.py` were deleted.
Only 3 of the 27 declared capabilities (`lsp`, `web_search`, `batch`) are real
registered tools; the other 24 had no decorators, implementations, or schemas
in the live registry. The five unused public re-exports were removed from
`src/tools/__init__.py`, and ghost membership was removed from
`src/tools/constants.py`, `src/tools/tools_config.py`,
`src/core/orchestration/plan_mode.py`, `src/core/orchestration/pipeline/post_hooks.py`,
`src/core/orchestration/graph/nodes/frontier_dispatch.py`,
`src/core/orchestration/graph/nodes/verification_node.py`, and
`src/core/orchestration/tool_constants.py`.

Flat YAML toolsets and the live registry remain authoritative.
`runtime["capabilities"]` is retained as an empty compatibility field via
`get_capabilities_for_tier()`, so serialized state shapes do not require a
coordinated migration; no live graph component reads the value. To avoid
weakening alias gates when alias-specific permission entries were removed,
`get_tool_permission()` and `set_tool_permission()` now normalize through
`resolve_tool_alias()`: `shell` still resolves to `bash`/`DANGER` and `patch`
to `edit_file_atomic`/`WORKSPACE_WRITE`. `tests/unit/test_dead_code.py` guards
the module's absence and rejects reintroduction of retired names into tool
classification tables; `tests/unit/test_phase2_security_hardening.py` covers the
alias-permission contract.

Focused suite: `146 passed`. Integration-real suite: `7 passed, 1 skipped in
2.78s`. Full offline gate:
`4990 passed, 1 skipped, 19 deselected, 3 subtests passed in 96.56s`. Ruff, the
isolated `F821` check, `mypy`, and `git diff --check` passed. This closes the
Track 1 portion of Phase 4 item 14 and supersedes the earlier TASK-42
"CLOSED / RETAINED" disposition; the duplicate tool service, GGUF governor
factory, redundant scheduler state helper, and unconfigured audit logger were
later removed in §12.33; the TUI boundary and config-precedence remainders were
closed in §12.34.

### 12.33 Remove duplicate services and suppress unauthenticated session labels

The duplicate `src/core/orchestration/tool_execution_service.py` was deleted.
Its only live-looking call, `orch.tool_execution_service.reset_idempotency()` in
`inference_loop.py`, cleared a private `_seen_calls` set that was read only by
the service's own unreachable `pre_execute()`. Construction in
`orchestrator_services_init.py`, the registry re-sync in
`orchestrator_config_reload.py`, and the `Orchestrator` annotation were removed
with it. The live path remains
`Orchestrator.execute_tool()` → `tool_execution_pipeline.execute_tool_impl()`;
permission gates, approval digest binding, hooks, and read-result dedup remain
in the pipeline and loop guards. Service-only tests were removed, while live
pipeline equivalents were retained. `tests/unit/test_dead_code.py` now rejects
reintroduction of the module, attribute, or `reset_idempotency()` call.

`create_governor_from_gguf()` in `kv_cache_governor.py` had no production caller.
GGUF header parsing remains live in `local_launch_cmd.py` and
`local_runtime_autotune.py`; runtime governors continue to be selected from
model profiles through `create_governor_for_model()`. The dead factory and its
two assertions were removed with an absence guard. Scheduler persistence and
factories were already wired through `orchestrator_scheduler.py`; only the
redundant `load_persisted_state()` helper was removed, and its test now restores
through `register_job_factory(restore=True)`. The unconfigured
`src/core/logger.py` audit writer was also deleted because it had no production
caller, was fail-open without a configured path, and logged raw command details
without redaction or `0600` permissions. Canonical auditing remains in
`tool_constants._write_permission_audit()` and plan-history audit code.

The historical SEC-13 claim was reassessed: auth-gated `/metrics` was already
present at the audited baseline `0299829`. New tests prove that an
unauthenticated response with an admin token configured contains no metrics body
or `session_id` label, and that a valid admin bearer still works when separate
Basic metrics auth is configured. Response-side rendering now omits
`codingagent_sse_events_dropped_per_client_total` unless a request is
authenticated; aggregate counters remain available.

Focused suite: `269 passed`. Integration-real suite: `7 passed, 1 skipped in
1.93s`. Full offline gate:
`4971 passed, 1 skipped, 19 deselected, 3 subtests passed in 93.67s`. Ruff, the
isolated `F821` check, `mypy` over `src tui/tui_src`, and `git diff --check`
passed. The TUI boundary and config-precedence remainders were later closed in
§12.34.

### 12.34 Unify config resolution and close the TUI/Core boundary

`resolve_project_config_paths()` in `src/core/config_loader.py` is now the only
source of workspace config paths. It returns the ordered chain: bundled
`src/config/providers.json`, user config, then `<workdir>/<context>/config.json`,
`config.local.json`, `settings.json`, and `settings.local.json` (later layers
win). Callers filter that chain instead of deriving paths: `load_merged_config()`
intentionally uses `include_settings=False`; `project_settings`,
`--validate-config`, `status`, and hot reload consume settings layers; and
`init` / `mcp add` write through `get_workspace_config_path()` and
`add_workspace_mcp_server()`. The `_get_workspace_config_paths()` seam remains
as the resolver-backed workspace-only view used by config readers and reload
tests. `UNTRUSTED_WORKSPACE_KEYS` is exported from `config_loader.py` and reused
by `project_settings.py`, with `mcp_servers` added there as a settings alias.
Evidence: `src/core/config_loader.py`, `src/core/orchestration/project_settings.py`,
`src/core/config_hot_reload/__init__.py`, `src/cli/init_cmd.py`,
`src/cli/mcp_cmd.py`, `src/cli/status_cmd.py`, and
`tests/unit/test_config_precedence_guard.py`.

TUI presentation modules no longer import `src.core`, `src.tools`, or
`src.inference` directly, and duplicate dynamic backend loaders were removed.
`BridgeUiServicesMixin` (`tui/tui_src/ui/_bridge_ui_services.py`) provides
lazy, bridge-side adapters for paths, credentials, skills, snapshots, MCP
writes, git, permission rules, reasoning effort, advisor state, `/btw`, and
model-routing events; `AgentBridge` composes it. The Copilot auth loader and
provider credential writer now delegate through that facade. A session-snapshot
regression found during the refactor was fixed by passing the explicit canonical
snapshot path. `TYPE_CHECKING` imports preserve static reachability edges for
the dead-code ratchet without making backend loading eager. Both static imports
and literal dynamic loader calls are guarded, with only bridge implementation
files allowlisted. Evidence: `tui/tui_src/ui/core_bridge.py`,
`tui/tui_src/ui/_bridge_ui_services.py`, `tui/tui_src/ui/config_writer.py`,
`tui/tui_src/ui/features/settings/screen.py`,
`tui/tui_src/ui/_app_session_mixin.py`, and
`tests/unit/test_tui_boundary_guard.py`.

Focused config/TUI/boundary suite: `295 passed`. Integration-real suite:
`7 passed, 1 skipped in 1.99s`. Full offline gate:
`4980 passed, 1 skipped, 19 deselected, 3 subtests passed in 89.21s`. Ruff
`E,F,W --ignore=E501`, the isolated `F821` check, the repository's scoped mypy
command, and `git diff --check` passed. This closes the remaining part of MED-2.
It is offline/static regression evidence only; it does not certify live provider
behavior, adversarial model compliance, reverse-proxy configuration, or external
server exposure.

### 12.35 Nested delegation closed as real containment

`tests/integration_real/test_delegation_integration.py` no longer carries a
skip for nested delegation. The production policy still excludes
`delegate_task` from subagent toolsets, so this closes the gap as containment
rather than enabling recursive delegation. The fixture now selects separate
parent, child, and grandchild `DeterministicAdapter` scenarios from the live
delegation-depth context variable. The parent really dispatches `delegate_task`
through the frontier loop; the spawned child really attempts a nested
`delegate_task`; the active-agent policy denies that attempt; no grandchild
session file or grandchild adapter call is created; and a captured child-session
payload contains the real denial message. The same test checks
`_MAX_DELEGATION_DEPTH` with a direct call. Because the adapter boundary is the
only scripted component, this does not certify model behavior or cross-provider
delegation.

The delegation-focused selection was `2 passed in 1.89s`; the full
`integration-real` suite (`tests/integration_real` plus
`tests/test_session_store_close.py`) was `8 passed in 2.30s` with no skip.

### 12.36 Authenticated, session-bound server approvals

`src/server/app.py` now exposes `POST /approval` with a fail-closed admin-token
dependency. Unlike the open-local task endpoints, this permission-boundary
endpoint returns `503` when no `CODINGAGENT_ADMIN_TOKEN` is configured and
`401` for an unverified token. `ApprovalDecisionRequest` validates
`session_id`, `tool_id`, and a full SHA-256 `action_digest`; the endpoint then
requires `session_has_active_task(session_id)` in
`src/server/task_endpoints.py`, reads the pending gate identity through
`pending_gate_binding()` in `src/core/orchestration/approval_gate.py`, and
publishes the corresponding typed `ToolPermissionGranted` /
`ToolPermissionDenied` or `BashApprovalGranted` / `BashApprovalDenied` event on
the active `EventBus` only when the registered session and digest match. It
rechecks that the gate was resolved before returning success. Foreign-session,
stale, mismatched-digest, and inactive-session requests cannot release a gate
or fabricate a command result.

Evidence: `src/server/app.py`, `src/server/task_endpoints.py`,
`src/core/orchestration/approval_gate.py`, and
`tests/unit/test_server_approval_endpoint.py`. The focused approval, gate-event,
and delegation selection was `15 passed in 2.11s`: it covers missing/wrong
tokens, active-session enforcement, tool grants, bash denials, foreign
sessions, stale digests, and invalid inputs. This is local authenticated
approval handling for active server tasks, not a multi-tenant identity system.

### 12.37 Local TLS termination and final verification

`tests/acceptance/test_live_server_orchestrator.py` adds a self-signed
TLS-terminating loopback relay in front of the production uvicorn socket. It
skips cleanly when `openssl` is unavailable. Two cases prove that decrypted
`https` traffic still enforces `/tasks` admin auth and workspace-root checks,
and that `wss` traffic still enforces token and strict `Origin` guards with
session-filtered event delivery. This is a local TLS termination shape only;
configured reverse-proxy behavior (`X-Forwarded-*`, proxy trust rules) and true
external exposure remain unverified.

Final verification after these changes:

- Live-server acceptance: `12 passed in 12.54s`.
- Full offline gate:
  `4987 passed, 1 skipped, 19 deselected, 3 subtests passed in 99.23s`.
- `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501`:
  clean.
- `.venv/bin/python -m ruff check src tests tui --isolated --select=F821 --no-cache`:
  clean.
- Scoped `mypy` command from `AGENTS.md`: clean (existing annotation notes only).
- `git diff --check`: clean.
