# CodingAgent: remediation recheck and five local harnesses — 2026-11-30

## 1. Executive summary

**Keep CodingAgent for supervised local work. Do not promote this tree to unattended mutation or externally exposed server use on the strength of the green tests.** The six-node runtime, centralized tool pipeline, local-model support and session store are useful foundations. The immediate problem is narrower: the system can lose the connection between a successful check and the revision it checked, between a failed rollback and the reported terminal status, or between a provider error and the returned turn.

The November 29 findings warranted a **delta audit**, not another clean-slate inventory. [The full audit](2026-11-29-full-engineering-audit.md) remains the source for system-wide findings. Its §§20–21 contain genuine regression evidence. Five new, offline contract probes below qualify the H-2/H-3/H-4 verdicts: the particular fixes work, but none of those three broader guarantees is closed. This is not evidence of five production incidents. The findings below remain the historical audit record; §15 records the later, offline-verified remediation work on the same tree.

**Artifacts.** `B` is local HEAD `a1b872f3d091b19e52bb10924bc446b7abcb2ba0`. `origin/main` locally and the two latest hosted runs were at `450ab52bb91998fc58ac26428a5ca414e40dbed2`; `git rev-list --left-right --count 450ab52...HEAD` returned `0 1`. `T` is B plus the pre-existing dirty working tree. B contains C-1/C-2; H-2/H-3/H-4 and both CI fixture fixes are in T only. No separate execution against pristine B in this audit.

T at entry, grouped by path (`.py` omitted from module basenames):

- `src/core/inference/`: `runtime_call`, `sse_stream_consumer`, `streaming`.
- `src/core/orchestration/`: `orchestrator`, `orchestrator_helpers`; `graph/`: `validation_authority`, `quality_report`, `state`, `state_schemas`; `graph/nodes/`: `finalize_node`, `verification_node`.
- `tests/unit/`: `test_quality_profiles`, `test_rem02_failure_propagation_and_contracts`, `test_rem04_trust_boundaries_and_injection`, `test_state_schemas`, and the untracked `test_h2_h3_h4_remediations`.
- `README.md`, `ARCHITECTURE.md`, `docs/SPEC.md`, `docs/audit/2026-11-29-full-engineering-audit.md`. This report is additional.

## 2. Architecture strengths

Keep one graph, one model-facing execution pipeline, and one canonical `SqliteSessionStore`. `graph/builder.py:44–72` wires the live nodes; `graph/completion_contract.py:210–347` distinguishes mutating work from text-only completion. `context/context_builder.py:638–678` fits advisory guidance inside the budget; it does not let the model set the verdict. These are better places to improve than a new planner, memory backend or agent hierarchy. Paths starting with `graph/` below are under `src/core/orchestration/`.

## 3. Critical architectural findings: baseline versus tree

| Check | Verdict and evidence |
|---|---|
| C-1: graph failure reported as server success | **PASS**, bounded to the offline envelope/server contract. B/T static: `src/core/orchestration/inference_loop_responses.py:218–283`; executed evidence in full audit §20.1, including `tests/unit/test_run_envelope_contract.py`. This does not establish the correct priority between cancellation and failed rollback (P3). |
| C-2: blanket shell allowance | **PASS**, bounded to the identified command families and analyzer/approval tests. B/T static: `src/tools/_security.py:119–178,274–300`; executed evidence and command in §20.1. Not a new independent sandbox certification. |
| Hosted build of T | **FAIL — unverified**. Measurement: `gh run list --limit 2` showed [scheduled 46402895563](https://github.com/tann200/CodingAgent/actions/runs/46402895563) and [push 46308906969](https://github.com/tann200/CodingAgent/actions/runs/46308906969) failed on the earlier remote SHA. Both reported the same budget-fixture and case-sensitive settings-fixture failures. T fixes are test-only and pass locally; those hosted runs never saw B or T. |

No new Critical finding assigned. The following High findings matter independently of whether CI passes.

## 4. High-risk findings and executed evidence

All probes called **T** Python functions using `.venv/bin/python -` with an isolated temporary `HOME`. No shell validation command was executed by a probe: command names below are synthetic tracker inputs. The stream tests called the real `call_adapter_with_fallbacks(stream=True)` and consumer, with an in-memory `chat` response and synchronous executor callback. The settlement test used the real finalizer and envelope classifier with a stub transaction manager. The table records inputs and observed results to make these checks repeatable.

| Check | Evidence, expected behavior, observed result |
|---|---|
| **P1 · H-2: green must follow the last edit** | **FAIL — defect** (executed test + static). `ValidationDebtTracker`: record a failed `pytest tests/test_math.py`, mutation, matching pass, then another mutation. Expected that obligation to need a fresh pass. `unpaid_debt()` returned `[]`. `graph/validation_authority.py:257–265,292–309` forgets paid debt; clearing the green set does not recreate the baseline obligation. |
| **P2 · H-2: suite targets must match** | **FAIL — defect** (executed test + static). Baseline `pytest tests/unit`; after mutation pass `pytest tests/integration` via `mark_debt_paid_by_verifier(..., enforcing_sandbox=True)`. Returned paid list `['pytest tests/unit']`. At `graph/validation_authority.py:205–230`, directories are not recognized as targets. Moreover, `:233–250` samples sandbox availability/configuration, not the receipt for a particular invocation; the direct recorder at `:266–309` has no enforcement field. These latter observations are static, not an OS confinement test. |
| **P3 · H-3: cancelled run with failed rollback** | **FAIL — defect** (executed test + static). A cancelled state, active `example` snapshot and rollback result `{ok: false, failed_files: ['demo.py']}` produced `quality_report.settlement=rollback_failed` **and** `_derive_run_status(... )[:2] == ('cancelled', None)`. The manifest exists, but the terminal error does not. `graph/nodes/finalize_node.py:235–268,280–284`; `src/core/orchestration/inference_loop_responses.py:238–255`. Nobody should interpret ordinary cancellation as a clean disk guarantee. |
| **P4 · H-4: valid JSON carrying a provider error** | **FAIL — defect** (executed test + static). Feed an SSE `data:` object containing only a synthetic provider `error`, then the legitimate `[DONE]` terminator. Runtime returned `ok=True, streamed=True`, no error. `src/core/inference/sse_stream_consumer.py:74–94` rejects invalid JSON but does not branch on this valid error object before delta extraction. A terminal frame does not reverse an earlier error. |
| **P5 · H-4: native stream ends before its terminal message** | **FAIL — defect** (executed test + static). Feed one Ollama-shaped native generator chunk with `done=False` and partial text, then normal iterator exhaustion. Runtime returned `ok=True, streamed=True`, no error. `src/core/inference/streaming.py:496–538,577–585` catches raised exceptions but does not require native completion. `adapters/ollama_adapter.py:917–934` (under `src/core/inference/`) can also yield a `raw` placeholder on JSON decode failure. Fix the protocol-specific adapter; generic text iterators need not share Ollama's framing. |
| Positive controls for H-2/H-3/H-4 | **PASS** for the scoped cases (T executed tests; command in §10). `tests/unit/test_h2_h3_h4_remediations.py:27–100,142–207,229–312` covers named-file mismatch, masked/targetless verifier results, ordinary rollback success/failure/exception, malformed JSON, truncated SSE, raised generator errors and explicit runtime failure. Retain these tests when adding P1–P5. |

**Other High findings:** treat H-5 and H-6 as open. Static B/T: the stdio MCP resource handlers in `src/core/orchestration/mcp_stdio_server.py:247–324` do not apply the read-tool secret policy; no real files were queried. `src/core/evaluation/swebench.py:346–370` still assigns all declared tests credit on a zero exit; only the other branch matches observed node IDs. This matters to the comparison: a harness must not grade its own success by this path. H-1/H-13 overlap C-1/C-2; no broader adjudication here. H-7–H-12 and H-14–H-15 retain their prior findings (scheduler, escalation identity, provider preprocessing, permission parsing, host confinement, hook trust, telemetry lifecycle and redaction). No new exploit, deployment, or live-model test was needed to prioritize them.

## 5. Missing capabilities: five local implementations compared

**Method:** static analysis of the named checkouts under `~/repositories/`, not online descriptions of potentially different releases. Haze, LocalHarness and Zerostack each had only an untracked `.idea/`; SmallCode and Oh My Pi were clean. References in each peer row are relative to that checkout. “Useful” below is an engineering judgment for CodingAgent, not a benchmark result or an endorsement of a peer's security.

| Local artifact | What it implements and how it differs from CodingAgent | Useful transfer and trade-off |
|---|---|---|
| **haze** `33a0ebb` | A terminal agent that records **which check ran at which mutation revision**. `src/core/agent/workState.ts:172–182,332–344` compares the green check's command and revision to the red evidence; `completionController.ts:190–200` separates failed, stale and absent validation. `src/core/session/sessionStore.ts:23–48,205–225` has appendable session/goal evidence for resume. Its `README.md:19` explicitly says file tools are scoped but shell commands lack a sandbox and approval layer. | **Adopt the revision check first.** CodingAgent already borrowed command normalization (`graph/nodes/verification_helpers.py:438,511–577`); that alone did not prevent P1/P2. Keep one obligation per failed target, CodingAgent's executor provenance, and SQLite; do not import a parallel JSONL authority or Haze's shell trust assumptions. |
| **LocalHarness** `acbda6e` | Local model serving/selection plus YAML agents, scoped helpers and plugins, rather than a coding-specific verification graph. `src/localharness/tools/capabilities.py:32–46,60–95` classifies tools by untrusted input and dangerous host effects; `tools/registry.py:312,691` checks combinations when composing toolsets. Default-on, configurable, not proof of OS confinement. `src/localharness/bench/orchestrator.py:137–183` probes one model entry and runs scenarios against it. | **Adopt capability declarations at tool admission** and a per-runtime test matrix. CodingAgent already has GGUF/context fitting and a read-only scout check (`src/core/orchestration/tool_constants.py:151–205`); introducing a second launcher or prohibiting all legitimate supervised mixed-tool tasks would solve the wrong problem. Test effective combinations, including newly registered tools. |
| **Zerostack** `3060f27` | Rust terminal agent with optional long-running plan loops and explicit build features. `Cargo.toml:14–35` distinguishes default worktrees/MCP/subagents from optional memory, ACP and advisor. `src/extras/loop/plan.rs:24–46` offers to resume an existing plan; `headless.rs:28–75,141–152` rebuilds each iteration from plan/summary rather than replaying full chat. `src/sandbox.rs:210–245,456–477` distinguishes configured, effective and required sandboxing. | **Show effective runtime state** in doctor/quality output and persist a compact, human-reviewable recovery checkpoint. Plan text is useful for resumption, not a receipt that a test passed. Keep CodingAgent's hard budgets and fail-closed default; no evidence here justifies a Rust rewrite or a speed claim. |
| **SmallCode** `624970c` | Small-model-focused harness: the CLI conditionally asks for a numbered plan, resets the tracker and reinjects guidance (`bin/smallcode.js:725–752`; `src/session/plan_tracker.js:35–71,85–110`). A family-specific parser normalizes non-native calls into structured candidates (`src/tools/tool_call_extractor.js:89`; `liquid_tool_parser.js:17–30,44–66` in the same directory). Planning is advisory and can fail without stopping the loop. | **Measure targeted parser/plan aids on small models**, not more prompting by default. CodingAgent already renders a bounded `ACTIVE PLAN` (`src/core/orchestration/loop_guards.py:167–186`). Count correctly parsed *and authorized* calls and exact-target success; ambiguous output should not become a mutation. Every recovered candidate must traverse the normal permission and execution pipeline. |
| **Oh My Pi** `0b04850` | An IDE-oriented agent stack: Rust hash-anchored editing reports mismatches and stale/ambiguous line context (`crates/edit/src/modes/hashline/patcher.rs:67–127,241–289`); TypeScript exposes LSP diagnostics/write-through and DAP sessions (`packages/coding-agent/src/lsp/index.ts:1–9`, `dap/index.ts:1–4`). The agent loop distinguishes interruption after content and snapshots partial messages with an error (`packages/agent/src/agent-loop.ts:143–153,2834–2841,2890–2901`). Its documented project-input model intentionally loads repo extensions and tools (`README.md:595–604`). | **Borrow interrupted-turn semantics now; trial hash-anchored edits later.** Preserve partial output for display without treating it as executable or verified. Anchors complement read-before-write, snapshots and tests; they do not replace them. Importing the entire IDE or project-extension trust model would expand CodingAgent's maintenance and trust surface. |

For the concrete task “fix a failing test across two files,” these are different contributions, not competing checklists: SmallCode can remind a small model of the next step; Oh My Pi can catch an edit against changed lines; Haze can distinguish verification of the old tree from verification of the new one; Zerostack can make an interrupted plan resumable; LocalHarness can restrict which tools the resumed agent receives. CodingAgent can use all five ideas without delegating the final verdict to the model.

**Resume, undo and isolation are different features.** Haze's session ledger and Zerostack's plan file answer “where do I continue?”; LocalHarness has local SQLite memory (`src/localharness/memory/sqlite.py`; documented scope in `README.md:15–24`). None of those facts establishes that files were restored. SmallCode's `src/session/snapshot.js:69–88,111–130` captures first-write preimages and accounts for files it could not capture. Oh My Pi goes a level lower: `crates/iso/src/lib.rs:1–19,267–301` defines a writable view and a change-diff interface, while its session-tree tests separately specify conversation branching (`packages/coding-agent/test/agent-session-tree-navigation.test.ts:90–120,187–222`; read, not run). CodingAgent already has `SqliteSessionStore.save_plan` and task snapshots. Its missing operator feature is the link from the failed run to **outstanding changes that still need recovery**, not another way to save chat history.

## 6. Workflow reliability

The largest gap is **handoff consistency**. Verification has an immediate rollback branch (`graph/nodes/verification_node.py:470–495`) as well as deferred settlement in `finalize`. A failed finalizer rollback can retain its snapshot ID within the run, but task reset clears that pointer (`src/core/orchestration/task_lifecycle.py:89–96`). That does **not** prove on-disk snapshots are deleted; it means the pointer is not a durable recovery queue. Preserve the failure as the primary outcome, record cancellation as its cause, and make recovery discoverable after a restart. Test the final envelope as well as disk state.

## 7. Tool system and trust

Keep the existing executor as the authority for tool calls, including any future model-specific parser. For H-2 let it issue bounded command, target, workspace revision and actual sandbox evidence at execution time. A post-hoc host capability probe is not equivalent. For H-5 use the same admission policy for listing and reading resources as for normal file reads; measure with synthetic filenames and fixtures only.

## 8. Repository awareness

The prior audit found active symbol/LSP context, not a dead index (`src/core/indexing/lsp_context.py:49–67`; `graph/nodes/repo_context.py:295–316`). Retrieval is best effort. Rather than require repo-wide indexing before every edit, measure whether changed symbols bring relevant tests into context. Use stale-edit detection independently: correct retrieval does not prove a file still matches what the agent read.

## 9. Memory and session state

Keep SQLite canonical and JSON files as redacted projections (`src/core/memory/sqlite_session_store.py`, `src/core/session_snapshot.py`; `README.md:158`). Persist only the minimal recovery identity, mutation revision, outstanding check IDs and bounded settlement disposition. An entire prompt, command environment, tool output, or extra transcript store is neither necessary nor appropriate for this. Validate resume from a fresh process; an in-memory tracker test cannot establish crash recovery.

## 10. Evaluation, CI and evidence limits

New focused command (T; isolated `HOME`, `CI=true`):

```sh
.venv/bin/python -m pytest tests/unit/test_h2_h3_h4_remediations.py \
  tests/unit/test_run_envelope_contract.py tests/unit/test_quality_profiles.py \
  tests/unit/test_rem04_trust_boundaries_and_injection.py \
  -m 'not real_llm and not lmstudio and not ollama' -p no:logging --tb=no
```

**Focused result: PASS — 51 passed in 0.30s.** The broader command used `tests/unit tests/integration tests/acceptance tests/e2e` with the same marker filter and `--timeout=60`: **PASS — 5,090 passed, 1 skipped, 19 deselected by marker, 3 subtests passed in 89.03s.** No individual test was deselected. This distinguishes the current run from the earlier explicitly deselected gate in §21 of the November 29 audit. It is a local, marker-filtered result, not a new green hosted run.

**What we do not know:** comparative task success, runtime latency, VRAM, cost, relative security and deployment readiness are **FAIL — unverified** for this comparison. No peer agent was launched. No live provider, external server, real credential access or adversarial model was tested. A scripted adapter proves result mapping, not model behavior; a stub rollback manager proves status precedence, not filesystem restoration. Peer benchmark figures are not comparable across different tasks, hardware and graders.

**Next comparison experiment:** after fixing H-6, use the same immutable repository fixtures, exact external test IDs, model digest/quantization, Ollama or llama.cpp backend, context cap, hardware and tool/time budget. Include (a) a multi-file fix with an unrelated green suite, (b) an edit after a previously passing check, (c) a stale file edit, and (d) a cancellation/resume. Separate a deterministic protocol-fault lane from model trials. Repeat runs; report exact-target pass rate, false-success count, residual changes, median/p95 time, tokens and peak memory, plus unsupported features as such. Release gate: zero false success on the deterministic fixtures **before** comparing speed. No results for that proposed experiment are implied.

## 11. Usability and observability

**Medium:** cancellation and rollback failure need different operator actions. Show “cancelled; rollback failed; recovery required” in CLI/TUI and structured output while keeping failure authoritative. A public quality report must not include raw diagnostics. `README.md:158–160` also describes a residual-path exception alongside a general no-path statement; document successful and failed projections separately after testing the public boundary. Historical dashboard entries in `docs/TASKLIST.md:21–37` are not current release gates.

## 12. Performance

No measured bottleneck justifies changing languages, adding another model or raising all token budgets. Candidate costs worth measuring are stale-edit retries, repeated checks, replay after compaction and optional per-step reviewer calls. Preserve small-tier tool budgets and the stable prompt prefix; compare useful completed tasks per token, not throughput alone.

## 13. Over-engineering and lower-priority findings

Do not add a second plan executor, memory database or telemetry exporter for the new evidence. A small typed record shared by the existing consumers would remove more ambiguity. **Medium/Low carry-forward:** e.g. marker selection in unit/acceptance CI (`.github/workflows/ci.yml:93–98,241–245`) and the documented timeout dependency (`docs/TASKLIST.md:10–16`, `pyproject.toml` dev extra) still deserve alignment. The two test fixture fixes do not address that drift. Other M/L findings remain indexed in the previous audit §1; they were not silently promoted to PASS.

## 14. Prioritized engineering roadmap

| Phase / priority | Work, location and prerequisite | Complexity / expected impact / acceptance |
|---|---|---|
| 1 · High: trustworthy completion | Preserve red obligations, revision-stamp passes, use structured suite identities and execution-time provenance (`validation_authority`, `frontier_dispatch`, `verification_node`). No prerequisite. | Medium / prevents false completion. P1/P2 must remain outstanding; an exact, enforced pass at the latest revision must clear only its own debt. |
| 1 · High: trustworthy settlement | Share a settlement result between verification, finalization and envelope construction. Preserve failed snapshot identity across task reset in the canonical store. No dependency on debt changes. | Medium–high / protects recovery. Cancel during a partial rollback in a temporary workspace; assert residual file, failed external status, bounded manifest and discoverability by a new process. |
| 1 · High: trustworthy streaming | Add explicit provider-error and protocol-specific terminal states to SSE, native adapters and `runtime_call`; take inspiration from Oh My Pi. No dependency on settlement. | Medium / prevents partial or empty successes. P4/P5 must fail; clean native `done:true`, OpenAI `[DONE]` and Anthropic `message_stop` controls must pass. No tool calls may be dispatched from an interrupted turn. |
| 2 · High: trust and evaluation | Apply shared secret policy to MCP resources, fail closed on invalid permissions/hook trust/redaction, and fix `evaluation/swebench.py` grading. Gate unattended/server use on the relevant prior H findings. Fix grading before peer benchmarks. | Medium–high / protects data and makes scores interpretable. Independently verify declared test IDs even on exit zero; use synthetic privacy fixtures and deployment-specific checks. |
| 2 · Medium/Low: reproducible CI | Align dependency/marker policy and test clean Ubuntu/macOS checkouts (`pyproject.toml`, `.github/workflows/ci.yml`). Hosted confirmation requires publishing the intended revision. | Small / makes failures actionable. Record the SHA, selected tests and explicit difference between offline and optional live jobs. |
| 3 · Capability: small-model and edit pilot | After Phases 1–2, A/B one change at a time: parser fallback or stale-edit anchors (`tool_parser.py`, existing edit tools, `core/evaluation/`). | Medium / could reduce retries. Adopt only if exact-target success improves or time/tokens fall without more false success. |
| 4 · Advanced: resume and IDE features | After durable recovery and a measured need, trial plan replay, deeper LSP/DAP or session navigation through existing bridge/tool contracts. | High / situational benefit. Keep optional; never interpret an advisory plan or debugger output as completion proof. |

**Change boundary:** this audit adds this English report only. The five observations, suggested tests and engineering roadmap are findings, not implemented remediations. The earlier audit and all five peer checkouts remain untouched by this review. §15 below records the subsequent implementation and verification; it does not change these historical findings.

---

## 15. Post-Audit Remediation Evidence

> **Scope:** this section covers only the worktree changes made after the audit above, on top of local `HEAD` `a1b872f3d091b19e52bb10924bc446b7abcb2ba0`. They are **uncommitted and unpushed**. Every result below is offline/scripted evidence: no hosted run, live provider, adversarial model, external MCP server, peer-agent execution, production deployment or comparative performance claim is made.

| Item | Remediation now present | Offline evidence |
|---|---|---|
| H-2 · red→green debt | `ValidationDebtTracker` is revision-bound: a mutation increments `revision`, a pass pays a debt only when `proven_at == revision`; `record_command` stores `started_at`, requires `sandbox_enforced=True` from an execution receipt, `exit_code == 0`, confirmed shell authority and a matching normalized command key. `mark_debt_paid_by_verifier()` now consumes the actual verifier result mapping and command/sandbox receipts from `run_tests`, `run_linter`, `bash` and JS/Rust/Go paths. A failed rollback/deletion or task reset cannot silently clear the obligation. | `tests/unit/test_h2_h3_h4_remediations.py`, `test_task34_validation_authority_and_loop_guards.py`, `test_rem02_failure_propagation_and_contracts.py`, `test_prompt_token_optimization.py`; full gate below. |
| H-3 · settlement precedence and recovery | A rollback is `rolled_back` only on `ok is True`; every other path is `rollback_failed`, keeps the snapshot open, reports `settlement="rollback_failed"` in `errors` and the quality report, and outranks cancellation in the final envelope. The finalizer writes a bounded, redacted snapshot ID and residual-path manifest to the canonical SQLite store; `codingagent session errors <id>` reads it after reset/restart. | `tests/unit/test_h2_h3_h4_remediations.py` includes a fresh-store restart check and residual-file preservation; `test_settlement_guard_cancellation_rollback.py`, `test_run_envelope_contract.py`, `test_quality_profiles.py`, `test_cli_subcommands.py`; full gate below. |
| H-4 · stream results | SSE consumers expose an explicit redacted error, `finish_reason="error"`, no tool calls and `ok:false` at the runtime boundary for provider error objects, malformed data and truncation before `[DONE]`/`message_stop`. Native Ollama streams require `done:true`; malformed frames and generator failures are rejected instead of becoming empty successes. | `tests/unit/test_h2_h3_h4_remediations.py`, `test_streaming_telemetry_and_sandbox_python.py`, `test_task09_streaming_adapters_stores.py`, `test_anthropic_adapter_messages.py`, `test_headless_streaming.py`; full gate below. |
| H-5 · MCP resource reads | `src/core/orchestration/mcp_workspace_resources.py` is the single admission policy for stdio `resources/list` and `resources/read`: bounded listing, no symlink following, anchored `O_NOFOLLOW` reads, regular-file/size limits, shared secret-path and content redaction, and JSON-RPC `-32602` for denied reads. | `tests/unit/test_mcp_resource_policy.py`; full gate below. No external MCP server was contacted. |
| H-6 · SWE-bench grading | `grade_runnable()` parses pytest verbose rows on every exit path and requires every declared fail-to-pass and pass-to-pass node ID to be observed as `PASSED`; a zero exit code alone no longer grants credit. | `tests/unit/test_swebench_integration.py`, including exit codes 0 and 1; full gate below. |
| CI reproducibility | Unit and acceptance jobs now use the same `not real_llm and not lmstudio and not ollama` marker filter as the local gate; `pytest-timeout` is declared in the dev extra and minimally represented in `uv.lock`. | `git diff --check` clean. `uv lock --check` still fails on this tree, but the same command fails on unmodified `HEAD` because the committed lock is already stale relative to `pyproject.toml`; the dependency source of truth remains `pyproject.toml`. Hosted CI has not run this uncommitted revision. |

Final focused command (isolated `HOME`, `CI=true`, provider markers excluded):

```sh
.venv/bin/python -m pytest tests/unit/test_h2_h3_h4_remediations.py \
  tests/unit/test_mcp_resource_policy.py tests/unit/test_cli_subcommands.py \
  tests/unit/test_swebench_integration.py tests/unit/test_run_envelope_contract.py \
  tests/unit/test_quality_profiles.py tests/unit/test_rem04_trust_boundaries_and_injection.py \
  tests/unit/test_streaming_telemetry_and_sandbox_python.py \
  tests/unit/test_task09_streaming_adapters_stores.py tests/unit/test_module_sizes.py \
  -m 'not real_llm and not lmstudio and not ollama' -p no:logging --tb=short
```

Result: **PASS — 133 passed**. Final full offline gate: `tests/unit tests/integration tests/acceptance tests/e2e` with the same marker filter, `--timeout=60`, `-o addopts=''`, `-q --tb=short` → **PASS — 5,105 passed, 1 skipped, 19 deselected by marker, 3 subtests passed in 89.02s**. `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501` → **All checks passed**. `.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` → **exit 0, no errors**. `git diff --check` → **clean**.

**Still unverified:** live-provider stream behavior, real filesystem rollback beyond the scripted transaction manager, hosted CI on this SHA, peer-agent comparisons, deployment and externally exposed server safety. The durable record is recovery metadata for an operator; it does not automatically restore files. CLI output, quality reports and SQLite context are redacted, but no real-credential scan was performed.
