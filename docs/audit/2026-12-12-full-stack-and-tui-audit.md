# Full-stack and TUI engineering audit — 2026-12-12

## 1. Executive Summary

**Keep the single native Python runner and Textual/AgentBridge architecture.
Recommend supervised local use on a reviewed branch, not an unconditional
unattended or hostile-workspace readiness claim.** The offline gate is green,
but lifecycle ownership and platform evidence remain material limitations.
Helper extraction is not evidence that the TUI is faster or lighter.

This is a repository-wide, risk-based review of active boundaries, not a claim
to have re-proved every line, historical finding, provider, or platform. The
December 10 audit is frozen and has not been edited.

### Artifacts, provenance and execution scope

- **B at task entry:** `7ae420c382edb4c4a94c03104b4c954d8dbc9d8d`.
  `git rev-list --left-right --count 819a13d...HEAD` returned `0 24`.
  `main` was one commit ahead of the local `origin/main` tracking ref;
  `git log --oneline --decorate --all --not --remotes` listed only `7ae420c`.
  No remote refresh or hosted CI result is inferred.
- **T:** the dirty working tree containing the TUI corrections, registry
  refactor, polyglot exercise catalog/drivers, new tests and updated docs.
  Tests below ran on **T**, not an isolated checkout of B. The B-only missing
  bash-handler regression must not be described as fixed in B.
- Entry changes: `ARCHITECTURE.md`, `README.md`, `docs/TASKLIST.md`;
  `tui/tui_src/ui/{app.py,_app_slash_commands_mixin.py,_app_tool_handlers_mixin.py,
  approval_ui.py,slash_command_registry.py,tool_formatting.py}`;
  `tests/e2e/{test_tui_slash_commands_e2e.py,test_tui_system_e2e.py}`;
  `tests/unit/{test_tui_approval_ui.py,test_tui_slash_registry.py,
  test_tui_tool_formatting.py}`. New files included the TUI plan,
  `tests/e2e/{test_stack_exercises_live.py,test_tui_approval_dispatch_e2e.py,
  test_tui_google_live.py}`, `tests/exercises/`, and
  `tests/unit/test_shared_exercises.py`. This audit/report and probe are further
  T-only additions until committed.
- **C (new code commit, frozen before finalizing this audit):**
  `e3e0a114ce5524840fcea5ce1d00a728639b5bd1`. The tested T runtime/tests are now
  committed in C without further runtime edits. C is 25 commits ahead of the
  December 10 baseline (`0 25`) and two ahead of the unchanged local
  `origin/main` tracking ref. At this freeze only this report and the lifecycle
  probe were untracked additions to C. Validation below was executed on T before
  commit; it is not misrepresented as a separate clean-C rerun.
- **D (published documentation/test consolidation commit):**
  `5552360a4ebf6136c1e677fe71ee0e9176d2d261`. It adds this audit, the
  consolidated backlog, dated measurement, archive/redirect set, factual
  README/architecture rewrite and maintained test renames. Product runtime code
  is unchanged from C. Hosted CI [run 49000143408](https://github.com/tann200/CodingAgent/actions/runs/49000143408)
  passed every required job for D; the optional live-provider job was skipped
  by its workflow condition.
- Host: macOS, project Python 3.11 environment. Initial broad run inherited the
  host HOME and is not a hermetic release certification. A second fresh-HOME,
  credential-free repeat also passed, although some tests still wrote ignored
  diagnostics under the checkout. The live matrix was launched separately.

### Deployment decisions

| Mode | Verdict | Artifact / evidence |
| --- | --- | --- |
| Supervised trusted local CLI/TUI | PASS, conditional recommendation | T; executed full offline gate F1 and sampled live/real-tool paths; use a branch, review actual diffs, and require an enforcing sandbox |
| Unattended mutation across all supported stacks | FAIL — unverified | T; new matrix has limited language/runtime tasks, not production framework/monorepo coverage; platform and lifecycle gaps remain |
| Hostile workspace / platform parity | FAIL — blocked | B/T; static `src/tools/sandbox.py:762–804`, `_sandbox_windows.py:375–395`; no Windows/WSL2/Linux-host certification performed here |
| Server or multi-tenant deployment | FAIL — blocked | B/T; retired inbound serving architecture, not a supported product mode; scoped event buses do not establish tenant isolation |

### Validation ledger

| ID | Check / verdict | Artifact, evidence type, command and result |
| --- | --- | --- |
| S1 | PASS — lint/types | T/D; static checks; `python -m ruff check src tests tui --select=E,F,W --ignore=E501`, isolated `--select=F821 --no-cache`, and `python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary`; exit 0, informational mypy notes only |
| F1 | PASS — broad assertions | T; executed test; `python -m pytest tests/unit tests/integration tests/integration_real tests/acceptance tests/e2e tests/benchmarks -p no:logging -m 'not real_llm and not lmstudio and not ollama' --timeout=60 -o addopts='' -q --tb=short -r fEs`; **4,981 passed, 7 skipped, 28 deselected, 3 subtests passed in 125.48s** |
| F2 | PASS — fresh-HOME assertions | T; executed test with fresh HOME/TMPDIR outside the checkout and allowlisted environment without provider credentials; same selector as F1; **4,981 passed, 7 skipped, 28 deselected, 3 subtests passed in 121.12s** |
| F3 | PASS — lifecycle defect reproduction | T; executed probe; `python docs/audit/2026-12-12-tui-lifecycle-probe.py`; B pending `True → False`, B denied `True` on A cleanup; one config callback retained after orchestrator close |
| F4 | PASS — opt-in lock diagnostic | T; executed test; `RUN_LOCK_DIAG=1 python -m pytest tests/unit/test_lock_diag_runner.py -p no:logging --timeout=60 -o addopts='' -q --tb=short`; **1 passed in 0.73s** |
| F5 | PASS — post-commit audit regressions | C; executed test; `python -m pytest tests/integration/test_audit_2026_12_10_remediation.py tests/integration/test_audit_b1_hardening.py tests/unit/test_repository_awareness.py tests/unit/test_tui_boundary_guard.py tests/unit/test_skill_consolidation.py tests/unit/test_progressive_skills_and_nested_agents.py tests/acceptance/test_real_mcp_http_transport.py tests/acceptance/test_real_mcp_sse_ws_transport.py tests/acceptance/test_real_web_channel.py tests/acceptance/test_real_macos_sandbox.py tests/e2e/test_tui_approval_dispatch_e2e.py tests/e2e/test_tui_slash_commands_e2e.py` with the F1 selector; **87 passed in 15.72s** |
| F6 | PASS — final consolidation assertions | D; executed test; same offline selector as F1; **4,999 passed, 7 skipped, 28 deselected, 3 subtests passed in 127.71s**. Ruff E/F/W, isolated F821, mypy and `git diff --check` also exit 0; focused documentation/CLI checks **27 passed** |
| F7 | PASS — installed wheel smoke | D; built with `uv build --wheel`, installed the wheel and declared base dependencies into an isolated temporary venv, then ran `codingagent --help` and imported the installed `src.main`, packaged TUI CSS and canonical Copilot auth module. This is packaging evidence, not provider/OS certification |
| CI1 | PASS — hosted required jobs | D; hosted CI [49000143408](https://github.com/tann200/CodingAgent/actions/runs/49000143408); `quality`, unit tests on Python 3.11/3.12, macOS/Ubuntu/Windows platform smoke, mock/real integration, e2e, benchmarks and acceptance all succeeded. Platform smoke is not parity certification. `live-provider-checks` was skipped by workflow condition and is not claimed |
| L1 | FAIL — defect (observed task/driver noncompletion, not isolated model attribution) | T/C-equivalent; live measurement/test; `CODINGAGENT_RUN_STACK_EXERCISES=1 python -m pytest tests/e2e/test_stack_exercises_live.py -p no:logging --timeout=300 -o addopts='' -q --tb=short -r fEs`; **2 passed, 6 failed, 4 skipped in 1,389.93s**; Google `gemini-3.5-flash-lite`, official AI Studio endpoint; details below |
| M1 | PASS — inventory only | T; source measurement; 284 `src` Python files / 93,203 lines; 63 `tui` Python files / 14,809 lines; 453 test Python files / 88,737 lines; `get_default_scenarios()` returns 21. Counts do not establish usefulness or performance |

F1 JUnit: `full-stack-offline.xml`; F2: `full-stack-fresh-home.xml`; F6:
`final-consolidation-offline-release.xml`; L1: `stack-exercises-google.xml`,
under the approved OpenCode temporary directory. They are local artifacts, not
hosted CI results.

## 2. Architecture Strengths

- Canonical six stages with strict node wrapping are explicit:
  `src/core/orchestration/graph/builder.py:28–64`,
  `runner.py:120–132,219–270`, `graph/canonical_routing.py:20–70`.
  Tiers scale budgets, not independent loops.
- Model tool execution is centralized in
  `src/core/orchestration/tool_execution_pipeline.py:82–150`, including alias
  normalization before permissions. Mutations do not gain a separate TUI
  backend path.
- CLI and TUI share orchestration; presentation imports are constrained by
  bridge guard tests. Pilot tests exercise actual message registration,
  focus, keystrokes, clicks and resizing, not just direct handler calls.
- The new exercise catalog makes interface comparison possible: one request,
  source fixture and verifier set in `tests/exercises/catalog.py`; independent
  grading in `tests/exercises/harness.py`. Completion claims alone cannot pass.

## 3. Critical Architectural Flaws

**No new Critical defect is established by this review.** This is not a proof
that none exists.

December 10 C1/C2 should not be carried forward as unchanged:
`inference_loop_responses.py:401–475` now performs exceptional settlement
without another provider call; `pipeline/preflight.py:381–394` blocks writes
when preimage capture fails. F1 passes
`tests/integration/test_audit_2026_12_10_remediation.py::
test_verifier_exception_settles_without_reentering_runner[False/True]` and
`::test_preimage_fault_denies_write_and_preserves_existing_journal`.
This closes those tested failure contracts, not arbitrary shell/remote side
effect rollback or crash-durable recovery for every tool.

## 4. High-Risk Safety Issues

### H1 — Platform enforcement parity remains blocked

**FAIL — blocked; High assurance gap, not a new exploit demonstration.**
`src/tools/sandbox.py:762–804` still bases WSL filesystem/network enforcement
on the opt-in availability helper, while
`src/tools/_sandbox_windows.py:375–395` probes `bwrap --version`.
The Windows/WSL2 parity lane remains deferred (B1). macOS/local acceptance
results do not prove Windows policy parity or native Windows filesystem
confinement. Do not remove fail-closed defaults to make skipped cases run.

### Security controls rechecked, with bounded claims

**PASS for covered paths:** fail-closed privacy/fallback tests in
`tests/integration/test_audit_b1_hardening.py::
test_privacy_admission_preserves_primary_error_without_trying_fallbacks`;
`provider_fallback.py:70–72` requires explicit cross-provider opt-in.
`static_scanner.py:671–737` now distinguishes exclusions from unverified files.
`src/core/mcp/_pinned_transport.py:33–115` pins validated addresses, disables
environment proxies and refuses an unavailable pinning implementation.
Nonce fencing is explicit in
`src/core/security/untrusted_envelopes.py:1–26,84–100`.
F1 covers local fixtures; external hostile MCP/web deployment and universal
prompt-injection resistance remain **FAIL — unverified**.

## 5. Major Missing Capabilities

### M1 — Durable revision/evidence-bound task recovery is incomplete

**FAIL — unverified; Medium.** Checkpoints and saved plans are real:
`runner.py:184–217`, `sqlite_session_store.py:406–460`. They do not establish a
single durable record joining pending action, exact edited revision, evidence,
snapshot and residual disposition across all crash boundaries. Keep SQLite as
authority; do not add another plan database.

The new exercises do not cover framework builds, migrations, deployment,
multi-turn specification changes, cancellation/recovery in every stack, or
held-out equal-context comparisons. These remain capability/evidence backlog,
not reasons to add agents or replace Python.

### M7 — Standalone Node verification is not first-class

**FAIL — defect in stack coverage; Medium static finding.**
`graph/nodes/verification_node.py:31–33` recognizes JS/TS only through
`package.json`; standalone `.cjs` exercises therefore reach a different
verification branch despite having executable Node checks.
`src/tools/_verification_formatters.py:28–92` recognizes
jest/vitest/mocha/jasmine, not `node test.cjs` or a generic package test script.
An independent Node grader is not proof the agent's built-in verifier ran that
same check. Add explicit standalone-Node/project-command receipt support and
mixed-stack planning; do not install a framework merely to make simple checks
discoverable.

## 6. Workflow Reliability Issues

### M2 — Closed orchestrators retain config-reload callbacks

**FAIL — defect; Medium, reproduced.**
`orchestrator_config_reload.py:35–49` removes the callback only after the weak
reference becomes dead, not when the still-referenced orchestrator closes.
`orchestrator.py:523–588` has no deregistration handle or closed-state guard.
The callback can rebuild tools/reload providers at
`orchestrator_config_reload.py:85–179` after bridge teardown.

F3 retains one callback after `close()`. The stub reloader proves missing
deregistration, not a live request; real F1/TUI runs separately emitted
post-shutdown publishes and provider metadata events. A weak reference avoids
one memory leak but is not lifecycle ownership. Unregister and suppress
in-flight callbacks before bus shutdown.

### M3 — One bridge cleanup cancels other sessions' pending gates

**FAIL — defect; Medium, reproduced; denial/interference, not authorization
bypass.** `_bridge_subscriptions.py:208–250` calls process-global
`cancel_all_pending_gates()`. `approval_gate.py:165–198` denies every pending
gate irrespective of session. F3 registers sessions A/B and demonstrates that
cleanup of A denies B. Bind cleanup to the owning session/run while retaining
fail-closed denial for that owner's outstanding work.

### M4 — TUI teardown is not proven bounded

**FAIL — unverified; Medium.**
`_bridge_subscriptions.py:223–243` shuts its pool without waiting but then tries
`close(wait=False)` and falls back to `close()` after TypeError.
`orchestrator.py:523–554` has no wait argument and joins graph/tool executors.
This can block a UI-loop teardown while active work is slow. Existing
`SessionLifecycleManager` timeout tests exercise a different component;
require a slow-worker real-app shutdown test before claiming the path bounded.

### M6 — Production startup errors can silently enter dev fallback

**FAIL — defect in error transparency; Medium static finding, not an
authorization bypass.** `core_bridge.py:67–84,95–124` catches broad bus/backend
construction errors and returns a mock bus or `None` orchestrator, without an
explicit dev-mode opt-in. The UI can therefore exist without a functional
backend. Distinguish an intentional mock client from a failed production
startup; report the latter visibly and disable submission. Add failure-injection
tests around construction, rather than weakening import/permission checks.

## 7. Tool System Weaknesses

- **PASS, sampled contracts:** input shape, read-before-write, confinement,
  snapshots and postprocessing remain centralized; F1 includes
  `tests/unit/test_shell_and_failclosed_pipeline.py` and
  `tests/unit/test_guarded_registry_and_transactions.py`.
- Prior schema-budget criticism is partially superseded:
  `graph/runtime_policy.py:769–792` now applies whole-schema budget selection
  and returns an empty list after real-registry policy errors;
  `graph/tool_budget.py:157–169` bounds estimated JSON size.
  Four-characters-per-token remains an estimate, not model tokenizer proof.
- Backend internal retrieval still calls selected read helpers directly
  (`graph/nodes/repo_context.py:241–259`); this is not permission to build new
  model-controlled integrations around raw registered functions.
- Rollback coverage remains declared preimages/supported file mutations, not
  arbitrary shell commands or outbound service effects.

## 8. Repository Awareness Gaps

**PASS for integration; FAIL — unverified for quality/scale.**
`graph/nodes/repo_context.py:210–263` extracts task symbols and retrieves
initial context; mutation refresh is present at `:175–207`. The source uses
symbol/lexical/LSP retrieval, not a live vector subsystem.
`tests/unit/test_repository_awareness.py` in F1 checks freshness with fixture
peers; it does not establish multi-language recall, monorepo P95 or an external
LSP vendor matrix. Initial prompt snippets and latest file reads have different
freshness guarantees.

## 9. Memory System Evaluation

SQLite remains the canonical session store. `session_store.py:45–104` selects
an ephemeral store for private runs; `sqlite_session_store.py:406–460`
persists redacted plans/current step. Nonce envelopes explicitly cover
compaction summaries (`security/untrusted_envelopes.py:18–26`).
F1 temporary SQLite and compaction tests prove their selected contracts, not
production disk-full behavior, multiprocess contention or all sensitive input.

**Medium backlog:** consolidate durable task/evidence recovery (M1), rather
than treating a model summary or saved numeric plan step as authoritative
verification.

## 10. Evaluation and Testing Gaps

### Skip/failure classification

F1 has **zero failed tests**. Its seven skips are:

| Skip | Verdict / interpretation | Evidence (T; executed test) |
| --- | --- | --- |
| Lock diagnostic disabled | PASS on separate explicit opt-in recheck F4 | `tests/unit/test_lock_diag_runner.py:9`; default skip is intentional, not a product test failure |
| Windows JobObject | FAIL — blocked on this macOS host | `tests/unit/test_sandbox_windows.py:50` |
| Three Linux bwrap acceptance cases | FAIL — blocked on this macOS host | `tests/acceptance/test_real_linux_bwrap_sandbox.py:48,85,113` |
| TypeScript reference fixture | FAIL — blocked, `tsc` unavailable | `tests/unit/test_shared_exercises.py::test_exercise_starts_broken_and_reference_solution_passes[typescript-total]` |
| Go reference fixture | FAIL — blocked, `go` unavailable | same node `[go-normalize]` |

The 28 marker deselections are **excluded**, not passed or failed. No missing
toolchain was silently installed. A live TypeScript/Go interface pair can be
skipped for the same prerequisite; do not count it as model competence.

### M5 — Eval coverage and diagnostics remain incomplete

**FAIL — unverified; Medium.** Six small polyglot cases are not a framework
benchmark. The independent grader checks protected original files and actual
execution, but the tasks/checks are public and are not an adversarial hidden-test
suite. CLI/TUI comparison needs both completion and executable verification.
Raw output is intentionally not dumped on failure; add bounded, redacted
failure classification rather than reporting only a nonzero process code.

**Live result:** Python greeting and invoice passed headlessly. Both Node
headless cases exited 1; all four TUI cases timed out without the required
terminal receipt. TypeScript/Go interface pairs skipped for missing tools.
The TUI driver does not answer arbitrary approvals; logs show denied/cancelled
bash work and rollback after UI teardown, so do not equate every timeout with
provider failure. Final failed workspaces had original source/protected files,
but timely settlement at the timeout is not established.
The [per-case analysis](../measurements/2026-12-12-google-cli-tui-exercises.md)
records endpoint, times, mutation observations and attribution limits.

**Historical-only:** the earlier standalone Google greeting TUI run passed in
128.04 seconds. That does not validate the current refactored matrix.

## 11. Usability Problems

- **Corrected in T:** `@on(BashApprovalEvent)` was accidentally removed during
  helper extraction in `f02f3e3`. DOM-ID generation also regressed on numeric IDs.
  Source restoration and passing Pilot tests in
  `tests/e2e/test_tui_approval_dispatch_e2e.py` cover punctuation/numeric IDs,
  clicks and keyboard decisions, preserving correlation/session/digests.
- **Corrected claim:** a `TYPE_CHECKING` OAuth import was never eager runtime
  work. Precise typing is restored; no startup benefit is claimed.
- `/revert` now lists snapshots and uses `asyncio.to_thread` for restore
  (`_app_slash_commands_mixin.py:376–459`); prior “synchronous restore” criticism
  is stale. **Medium unverified:** revision-aware post-commit undo semantics,
  conflict preview and discoverability across every normal edit.
- **Medium maintainability debt:** presentation handlers still inspect bridge
  orchestrator internals (e.g. `_slash_session_commands_mixin.py:277–299,321–328`).
  Import guards alone do not prove a narrow service interface.
- Physical terminal/IME/paste, accessibility and onboarding studies remain
  unverified. Pilot is a real headless Textual app, not a human terminal study.

## 12. Performance Bottlenecks

**FAIL — unverified for improvement claims; Medium measurement gap.**
The TUI still has roughly 14.8K Python lines. Large app/tool/settings/session
mixins remain. Registry lookup now binds only one requested command, but no
RSS, cold/warm mount, stream-layout or long-session P95 measurement demonstrates
a meaningful runtime improvement.

Potential hotspots to measure, not asserted timings:
`components/stream_view.py:69–96` incremental writes/fallback rendering;
`_slash_session_commands_mixin.py:301–303` thread-offloaded Git diff;
`orchestrator.py:547–553` executor joins;
`execution_trace.py:121–158` bounded JSON-array rewrite rather than append-only
streaming. Budgeting and cache-shape tests do not establish live KV-cache hits.

## 13. Over-Engineered Components

**Low maintainability findings:** overlapping mixin/protocol state surfaces,
compatibility “compile graph” APIs over a native runner, and multiple small
formatting/dispatch modules need cohesive responsibility boundaries rather
than line-count goals. Do not replace Textual merely because files are large.

Extensibility should preserve `Orchestrator.execute_tool()` and the shared
pipeline, typed events, runtime schemas, cancellation and settlement.
Multi-agent/hub-and-spoke execution is intentionally absent from the live
single-agent design; no new multi-agent subsystem is needed to fix M1–M5.

## 14. Prioritized Fix List

Severity summary: no newly demonstrated Critical finding; **High:** H1
platform-assurance gap; **Medium:** M1 durable recovery, M2 callback ownership,
M3 cancellation scope, M4 shutdown bounds, M5 evaluation/diagnostics, M6 startup
error transparency, M7 standalone-Node verification, and the
specified retrieval/UX/performance evidence gaps; **Low:** structural cleanup.
`blocked` and `unverified` findings are not presented as proven exploits.

| Phase / task | Description and locations | Prerequisites | Complexity / impact |
| --- | --- | --- | --- |
| 1 — stability | Deregister/guard reload callbacks in `orchestrator_config_reload.py`, `orchestrator.py`; suppress reloads after close | Per-owner lifecycle handle; F3 regression | Medium / stops stale reload/probe work |
| 1 — stability | Session-scoped approval cancellation in `approval_gate.py`, `_bridge_subscriptions.py` | Two-session cancellation tests | Medium / prevents cross-session denial |
| 1 — stability | Explicit bounded async bridge shutdown; do not silently fall back to blocking `close()` | Correct callback and gate ownership first | Medium / responsive teardown and cancellation |
| 1 — stability | Explicit dev-mode fallback and visible production initialization failure in `core_bridge.py` / `app.py` | Constructor fault-injection tests | Medium / avoids an apparently ready but unusable UI |
| 2 — robustness | Durable action/revision/evidence/snapshot disposition in SQLite | Existing settlement guarantees; crash fault injection | High / trustworthy resume |
| 2 — robustness | Finish live failure classification and install toolchains only in an explicitly prepared environment | Matrix outcomes; no blanket approvals | Medium / interpretable polyglot comparisons |
| 2 — assurance (deferred B1) | Real Windows/WSL2/Linux enforcement/policy parity lanes | Authorized OS/hardware and enforcing backends | High / platform evidence, not available on this host |
| 3 — capabilities | Mixed-stack verification plan and held-out repo/test-selection measurements | Installed toolchains, stable graders | Medium / broader completion confidence |
| 3 — capabilities | First-class standalone Node checks and authoritative command receipts in `verification_node.py` / `_verification_formatters.py` | Explicit no-install runner contract and revision-bound evidence | Medium / avoids Python-only fallthrough or silent JS skips |
| 3 — capabilities | Cohesive approval/settings controllers through bridge services | Event-posting/Pilot regression preservation | Medium / fewer dispatch regressions |
| 3 — capabilities | Revision-aware revert preview and conflict UX | Durable recovery identity | Medium / safer recovery |
| 4 — advanced | Optimize measured startup/RSS/stream costs; paired evaluations and human onboarding | Baselines, representative workloads | Medium / evidenced speed and usability |

### Mock limitations, changed versus documented-only

F1 includes scripted adapters, permission mocks, temporary storage and local
transport peers. They prove their exercised plumbing/contracts, not real model
competence, all OS sandbox policies, production concurrency or external
network safety. F3 uses real gate registries and a stub config reloader; it
does not launch a live provider. Recorded live Google results apply only
to their exact provider/model/tasks/interface; edits are confined to disposable
exercise repositories, not product source.

Implemented locally: TUI event/ID corrections, command dispatch simplification,
test timing fix, shared exercises and tests, documentation/plan updates.
M1–M7 and H1 are findings/roadmap items, **not fixed by this audit**.
Hosted CI for the consolidation commit is recorded in CI1; no framework
rewrite, toolchain installation, platform certification or live-provider pass
is claimed.
