# Concurrency & Speed Assessment — CodingAgent

**Date:** 2026-12-22
**Status:** Proposal for review — no code changes made for this item.
**Goal:** Increase wall-clock speed of `AgentRunner` sessions while preserving every quality
gate (permission pipeline, bash multi-gate safety, completion contracts, cancellation,
timeout/token-budget/loop limits, deterministic history ordering).

---

## 1. Current state (evidence, with file references)

### 1.1 What is already concurrent

| Mechanism | Location | Notes |
|---|---|---|
| Wave-based tool dispatch | `src/core/orchestration/graph/nodes/frontier_dispatch.py` (`partition_tool_call_waves`), `frontier_turn_helpers.py` (`dispatch_tool_calls_impl`) | Contiguous parallel-safe **read-only** calls are grouped into waves executed via `asyncio.gather`. Mutating, shell, and interactive calls always form single-element **serial barrier waves**. |
| Parallel-safe read set | `frontier_dispatch.py:23` `_PARALLEL_SAFE_READ_TOOLS` | `read_file*`, `fs.read`, `list_files`, `glob`, `grep`, `find_symbol`, `search_code`, `git_read/status/diff/log`, `lsp*`, `check_background_task`; plus registry fallback on `PermissionKind.READ_FILE`. |
| Never-parallel set | `frontier_dispatch.py:46` `_NEVER_PARALLEL_TOOLS` | All `_MODIFYING_TOOL_NAMES` + `ask_user`, `manage_todo`, `load_skill`, `run_tests`, `run_linter`, `run_js_tests`, `run_ts_check`. |
| Per-tier parallel budget | `src/core/orchestration/graph/runtime_policy.py:126-204` | `max_parallel_reads`: nano=1, compact=3, standard=5, frontier=6. `frontier_loop_node.py:235` falls back to **1** when the policy field is absent. |
| Tool executor | `src/core/orchestration/orchestrator_bootstrap.py:91-95` | Single `ThreadPoolExecutor(max_workers=5)` for tool timeouts, sized for up to 5 concurrent reads (HR-3). |
| Graph executor | `orchestrator_bootstrap.py:97-100` | `max_workers=1` (MED-5) — graph runs are serialized by design. |
| Background bash | `src/tools/_bash_exec.py` (`run_in_background` / `check_background_task`) | Long shell jobs can be detached; `check_background_task` is parallel-safe. |
| Context propagation | `src/core/inference/llm_manager.py` (`run_with_correlation`) | ContextVars (correlation IDs, approval digests) are copied into worker threads — the plumbing needed for safe thread fan-out already exists. |

### 1.2 What is strictly serial

1. **LLM inference turns** — one completion per turn; no speculative decoding/prefetch.
2. **Every mutating tool call and every `bash` call** — serial barrier waves regardless of
   actual independence (e.g. `grep a.py` then `grep b.py` inside one bash call is fine, but
   two separate `bash` calls never overlap even when both are read-only).
3. **Verification tools** — `run_tests`, `run_linter`, `run_ts_check` are hard-excluded from
   parallelism and run one after another.
4. **Approval waits** — `approval_node.py` blocks the whole run on interactive
   Allow/Deny; wall-clock user latency is pure dead time.
5. **History mutation & index refresh** — appended/refreshed inline after each wave result
   (already offloaded to `asyncio.to_thread` for bash mutation tracking).

### 1.3 Where the time actually goes (hypothesis — needs Phase 0 measurement)

For a local-server model (same weights both sides of the face-off), the expected split per
turn is roughly: **LLM inference ≫ tool execution ≥ approval wait**. Waves only
parallelize the tool-execution slice, so raising read budgets alone has a bounded win;
the larger levers are (a) making the model emit more parallelizable tool calls per turn,
(b) shrinking inference time itself, and (c) removing serial barriers that don't need to
be serial. This must be measured, not assumed.

---

## 2. Opportunities, ranked by (impact × safety)

### Phase 0 — Instrument before optimizing (prerequisite, low risk)
- Add per-stage wall-clock counters to `AgentRunner.ainvoke` and `dispatch_tool_calls_impl`:
  `inference_ms`, `tool_exec_ms`, `approval_wait_ms`, `index_refresh_ms`, `inline_verify_ms`,
  per wave (parallel vs serial).
- Store under `docs/measurements/` as baseline runs on a fixed task set (the existing
  face-off task corpus works).
- **Quality impact:** none (observability only). This tells us whether Phase 1–4 are worth it.

### Phase 1 — Tune existing read-wave parallelism (low risk)
- The standard-tier executor has `max_workers=5` matching `max_parallel_reads=5`; frontier
  allows 6 but the tool executor is still 5. Make executor size derive from the tier policy
  (`ceil(max_parallel_reads) + headroom`) instead of the hardcoded 5.
- Evidence-check whether raising standard from 5→8 helps (only if Phase 0 shows tool exec is
  a material share of wall time).
- **Gate preservation:** waves already execute through `execute_raw_tool` → `Orchestrator
  .execute_tool()` pipeline; per-call permission gates, sanitization, truncation, repeat-block
  and inline verification are unchanged. History append order already follows *wave order*,
  not completion order — that determinism property must be preserved (it is; keep tests
  asserting tool-result ordering matches tool-call ordering).

### Phase 2 — Read-only bash classification + parallel bash waves (medium risk, biggest win)
- Today every `bash` call is a serial barrier. Add a conservative classifier that marks a
  bash call parallel-safe only when **all** segments pass the existing Gate-1/Gate-2/Gate-3
  static checks **and** every command token is in a read-only allowlist (`ls`, `cat`, `grep`,
  `git status/diff/log`, `wc`, `head`, `tail`, …), with no redirections, pipes into writers,
  or command substitution. Anything ambiguous → serial (fail closed).
- Parallel bash waves must run the **full permission gate per command** (digest approval
  per exact command+workdir, exactly like the serial path — the new `_approved_bash_digests`
  channel semantics apply per item), plus per-command workspace-state capture.
- **Gate preservation:** classification is a strict *subset* of what Gate 1 already allows;
  mutation tracking (`record_bash_mutations`) still runs per command. Risk: concurrent
  read-only bash still shares the workspace — acceptable for pure reads, and the fail-closed
  classifier keeps mutations serial.
- Required tests: classifier unit tests (allowed/denied token matrix), gate tests proving a
  parallel wave still produces N individual permission events, history-order test.

### Phase 3 — Parallel verification tools (medium risk)
- `run_linter` / `run_ts_check` / type-check runs are read-only on the workspace; they can
  share one verification wave when they target disjoint files or when the workspace is
  quiescent (no pending mutation wave). `run_tests` stays serial unless run in a sandboxed
  temp copy (tests may mutate).
- Inline verifications (`run_inline_check`) already run after each wave; this extends the
  same idea to the `verify` stage: gather lint+mypy+ruff concurrently.
- **Gate preservation:** verification results feed `ValidationDebtTracker` unchanged; only
  execution overlap changes, not evidence semantics.

### Phase 4 — Approval latency reduction (medium risk, UX-bound)
- **Batch approvals:** when a turn produces N contiguous identical digests (same command,
  same workdir), present one Allow that authorizes the batch explicitly (N shown), instead
  of N sequential prompts. Digest-binding semantics stay exact — the batch is enumerated,
  never open-ended.
- **Prefetch classification:** compute digests and gate classification while inference is
  still streaming later tokens is not possible (calls arrive only at turn end), but the
  approval prompt can be prepared/published on the event bus the instant the wave partitions.
- **Gate preservation:** interactive Allow remains the only source of approved digests
  (per the current fix in `pipeline/permissions.py`); autonomous skips and `permissions.json`
  ALLOW rules must never populate the channel.

### Phase 5 — Provider-level batching (low risk, prompt-bound)
- `provider_capabilities.py` already tracks `provider_supports_parallel_tools`. Ensure the
  system prompt for parallel-capable providers explicitly encourages emitting independent
  read-only calls together (the model is the source of parallelism; the dispatcher can only
  exploit what it emits). Compare opencode-style guidance: "run independent tool calls in
  parallel, batch them in one block."
- **Gate preservation:** none touched — this is prompting only.

### Explicitly out of scope (high risk, do not pursue without new evidence)
- **Concurrent graph runs** (`_graph_executor` > 1 worker): workspace locks, message-manager
  lock, usage buffer, and state lock all assume single-run serialization. Revisit only for
  multi-session isolation with per-workspace run keys.
- **Speculative inference** (predicting next tool calls): correctness risk against
  repeat-guard and completion contracts outweighs gains.

---

## 3. Quality-gate invariants every phase must preserve

1. All model-controlled calls flow through `Orchestrator.execute_tool()` /
   `tool_execution_pipeline.py` — no direct registry calls in any new path (AGENTS.md rule).
2. Per-call permission metadata, workspace confinement, read-before-write, audit/trace events.
3. Bash multi-gate safety evaluated **per command**, never amortized across a parallel wave;
   fail closed on any classification ambiguity.
4. Cancellation (`cancel_event` checked per wave, mid-wave gather must be cancel-safe),
   timeout, token-budget, and loop-limit behavior unchanged.
5. Deterministic history: `role="tool"` messages appear in tool-call order regardless of
   execution completion order; every committed `tool_call_id` gets a paired stub
   (existing REM-06 guarantee).
6. Secret redaction and untrusted-content handling on all result paths (already per-result).
7. `ValidationDebtTracker` / completion-contract evidence semantics unchanged by
   parallel verification.

## 4. Verification plan per phase

- Focused regression tests (wave partitioning, classifier matrix, approval channel wiring,
  history ordering) — same style as `tests/unit/test_bash_gate_bypasses.py` and
  `test_permission_policy_enforcement.py`.
- e2e: bash-approval batches in `tests/e2e` must stay green (they are the guard against
  parallel waves bypassing interactive approval).
- Module-size guards (`test_module_sizes.py`, pipeline ≤400 LOC) apply to every new module;
  new logic goes into new focused modules, not `_bash_safety.py` or `permissions.py`.
- Phase 0 benchmark harness: fixed task set, before/after wall-clock per stage, recorded in
  `docs/measurements/`.

## 5. Suggested sequencing

Phase 0 → decide with data. If tool exec < ~20% of wall time, stop at Phase 4/5 (prompting +
approval UX). If ≥ ~20%, implement Phase 1 (cheap), then Phase 2 (biggest structural win),
then Phase 3. Each phase lands independently behind its own regression suite; none of them
touches the fail-closed defaults.
