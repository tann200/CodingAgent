# Consolidated development plan — December 12, 2026

## Authority and completion rule

This is the active implementation backlog. It supersedes the older pruning,
Python/MCP, onboarding, December 10 remediation and TUI micro-refactor plans as
work queues. Dated audits/measurements remain evidence, not current product
specifications. `docs/SPEC.md` and live code/tests remain authoritative.

Inputs: every dated report under [`docs/audit`](../audit/), especially the
[December 12 audit](../audit/2026-12-12-full-stack-and-tui-audit.md),
[December 10 audit](../audit/2026-12-10-full-engineering-audit.md),
December 2 and November 29 full audits, November 30 delta, December 7 review,
and the earlier October/November audit and remediation-roadmap families indexed
in [docs](../README.md).

**No inherited finding is silently closed.** “Covered” below means the named
regressions passed, not proof against every input. An old item without a
specific current disposition is **open for revalidation under DP-10**.
“Removed” applies to an intentionally retired subsystem, not an equivalent
replacement capability. Each delivered task needs current source, boundary
tests, documentation, a green offline gate and hosted CI evidence.

## Ordered implementation tasks

| ID / priority / state | Scope, prerequisites and locations | Acceptance tests and evidence | Complexity / impact |
| --- | --- | --- | --- |
| DP-0 / P0 / complete | Truthful docs, test freshness, auditable commit and CI. README, ARCHITECTURE, TASKLIST, docs index/archive, tests, CI. No product behavior rewrite. | Link/manifest/marker checks; preserve safety regressions; full suite, Ruff/F821/mypy; pushed SHA and every required CI job checked | Medium / establishes trustworthy baseline |
| DP-1 / P0 / complete | Own/unregister config-reload callbacks; reject callbacks after close. `orchestrator_config_reload.py`, `orchestrator.py`, config reloader. | Close a still-referenced real orchestrator, trigger config change: no provider reload, registry rebuild or publish; multiple owners remain independent | Medium / stops stale background work |
| DP-2 / P0 / complete | Session/run-scoped gate cancellation. `approval_gate.py`, `_bridge_subscriptions.py`. Depends on owner identity, not a process-global cleanup. | Two live app sessions, pending gates in both; close one: only its gates denied, the other's exact session/digest-bound approval still works | Medium / prevents cross-session interference |
| DP-3 / P0 / complete | Bounded async shutdown. Bridge, app unmount and orchestrator executor lifecycle. After DP-1/2. | Pilot closes during slow model/tool/verification; bounded UI return, no post-close writes or publishes, no orphan process; honest recovery disposition | High / reliable cancel/exit |
| DP-4 / P1 / complete | Distinguish explicit mock/dev backend from production initialization failure. `core_bridge.py`, `app.py`. | Constructor/import/bus faults show a visible failure and disable submission; intentional mock tests still work; no permission/sandbox fallback | Medium / truthful startup |
| DP-5 / P1 / open | Polyglot verifier/driver alignment and bounded redacted diagnostics. `verification_node.py`, `_verification_formatters.py`, validation authority, `tests/exercises`. | Same final revision verified via CLI and TUI; standalone Node tests, TS compile, Go tests; completion plus independent checks; failure/timeout/approval/toolchain categories; no installs or broad auto-approval | High / meaningful cross-stack completion |
| DP-6 / P1 / open | Durable action/step/revision/evidence/snapshot disposition in canonical SQLite. After settlement and lifecycle stability. | Crash before/after edit, check, commit and rollback; restart does not reuse stale receipts or lose residual state; private mode remains in memory | High / trustworthy resume |
| DP-7 / P1 / open | Revision-aware revert and mutation journaling scope. Rollback manager, bridge services, `/revert`. After DP-6. | Discover normal edit recovery identities; bounded preview, changed-target conflict refusal, nonblocking disk work; supported preimages explicit; no promise for arbitrary shell/remote effects | High / safer recovery |
| DP-8 / P2 / open | Retrieval freshness/quality and valid cold/warm measurements. Repo index, LSP, `repo_context.py`, `measure_context_overhead.py`. | Stale prompt snippets cannot authorize edits; mixed-language fixtures; success-checked recall/test-selection and P95, not timing error results | Medium / repo-aware reliability |
| DP-9 / P2 / open | Cohesive TUI approval/settings controllers and runtime profiling. Keep Textual/AgentBridge, no line-count rewrite. | Preserve message decorators, receipt identity, deny feedback, always restrictions, save failure/retry, focus/resize; before/after mount/RSS/chunk/long-chat measurements | Medium / lower regression risk and measured weight |
| DP-10 / P1 / open | Revalidate inherited findings not covered by a current named receipt, including trace/receipt classifier consolidation and test/global-state isolation | Maintain the crosswalk below; fault tests for scenario autonomy restoration, streaming usage, bounded recovery counters, redaction sinks, shell aliases and session state. No “DONE” from an old addendum alone | High / prevents lost audit debt |
| DP-11 / P2 / blocked, B1 deferred | Real Windows/WSL2 policy+capability parity and process-tree cleanup; native Windows confinement decision. Linux/macOS lanes on appropriate hosts. | Actual filesystem/network/process denials; WSL version probe is insufficient; OS evidence recorded separately; never relax sandbox to turn skips green | High / platform assurance |
| DP-12 / P2 / blocked on prerequisites | Broader authorized provider/transport runs, current NVIDIA comparable-model run, held-out equal-context peer evaluation and five-user onboarding study | Exact artifacts/models/settings, verification and residual disk state; external MCP/web authorization; no readiness/cache-speed inference from one smoke | High / external validity |

**DP-0 evidence:** consolidation commit
`5552360a4ebf6136c1e677fe71ee0e9176d2d261` passed the final local offline gate
(**4,999 passed, 7 skipped, 28 deselected, 3 subtests passed**), Ruff/F821,
mypy, installed-wheel smoke and hosted CI
[run 49000143408](https://github.com/tann200/CodingAgent/actions/runs/49000143408).
Every required hosted job succeeded; the optional live-provider job was skipped
by workflow condition. The recorded Google matrix below remains separate.

The first Google matrix is now recorded: **2 passed, 6 failed, 4 skipped**.
Only Python headless cases passed; all TUI cases timed out and Node headless
cases exited 1. [Analysis](../measurements/2026-12-12-google-cli-tui-exercises.md).
DP-5/10 must improve diagnostics and explicit test-command approval before
meaningful parity claims; these failures remain open, not hidden by CI markers.

**DP-1 evidence:** commit `0530f25e0c7c98c83f483617d84a0e382eb26c12` added
`unregister_config_reload_handlers()` so `Orchestrator.close()` removes its
config reload callback from the shared ConfigReloader singleton. Closed
orchestrators reject reload work (no provider reload, registry rebuild, or
publish). Callbacks use weakrefs so the ConfigReloader does not prevent GC of
closed orchestrators. Local unit tests pass (4,816 passed); Ruff/F821/mypy and
`git diff --check` exit 0.

**DP-2 evidence:** commit `0530f25e0c7c98c83f483617d84a0e382eb26c12` added
`deny_all_for_session()` to `_GateRegistry` and `cancel_pending_gates_for_session()`
as the public API. `Orchestrator.close()` cancels only its own session's pending
gates, leaving other live sessions' approvals untouched. Local unit tests pass;
new session-scoped cancellation tests cover same-session denial, cross-session
isolation, unknown session no-op, and unbound-session matching.

**DP-1/DP-2 hosted CI:** [run 49011849558](https://github.com/tann200/CodingAgent/actions/runs/49011849558)
passed every required job for commit `0530f25`. The optional live-provider job
was skipped by workflow condition.

**DP-3 evidence:** commit `e631738321d6737cfd5fe554bd93fee900ed0f57` implemented bounded
async shutdown:

- `Orchestrator.close(timeout=5.0)` accepts a bounded timeout parameter and
  marks `_closed = True` before any slow shutdown step, so in-flight callbacks
  reject work immediately (DP-1/3).
- Executor shutdown runs on a daemon thread with a bounded join timeout, so a
  stuck worker thread cannot block `close()` indefinitely (SCAN-10:
  `shutdown(wait=True)` preserved).
- `Bridge.cleanup()` uses session-scoped `cancel_pending_gates_for_session()`
  instead of process-global `cancel_all_pending_gates()`, leaving other live
  sessions' approvals untouched (DP-2/3).
- Bridge `publish()` and `publish_typed()` return early when `_closed` is True,
  preventing post-close writes/publishes (DP-3).
- Thread pool shutdown uses a bounded 3s wait; orchestrator close uses a
  bounded timeout for executor, deferred loop, and title thread joins.
- 8 new unit tests cover close timeout, SCAN-10, `_closed` flag, session-scoped
  gate cancellation, publish guards, and bridge cleanup scoping.
- Local unit tests: 4,824 passed, 4 skipped; Ruff/F821/mypy and
  `git diff --check` exit 0.

**DP-3 hosted CI:** passed for commit `e631738` under [run 49013073613](https://github.com/tann200/CodingAgent/actions/runs/49013073613).
Hosted CI for commit `6a1597b` ([run 49045604182](https://github.com/tann200/CodingAgent/actions/runs/49045604182))
failed on the quality lint step (W292 trailing newline in a new test file), which
was fixed in commit `d0bd771`; CI for `d0bd771` is [run 49045999975](https://github.com/tann200/CodingAgent/actions/runs/49045999975).

**DP-4 evidence:** commit `d0bd771` implemented DP-4 (truthful startup):

- `_make_orchestrator()` now returns `(orchestrator, error)` instead of
  `(orchestrator, None)`, distinguishing `ImportError` (mock/dev mode,
  error `"mock"`) from production initialization failures (error string).
- `AgentBridge.__init__()` sets `_init_failed = True` and `_init_error`
  when production init fails, and calls `_publish_init_failure()` to surface
  a visible SessionHealthEvent and NotificationEvent.
- `Bridge.send_prompt()` returns `False` when `_init_failed` is True,
  disabling submission into a non-functional backend.
- Intentional mock tests still work: when `src.core` is unavailable,
  `_make_orchestrator` returns `(None, "mock")` and `_init_failed` stays False.
- 6 new unit tests cover mock vs. production failure detection,
  send_prompt rejection/gating, and init failure event publishing.
- Local unit tests: 4,830 passed, 4 skipped; Ruff/F821/mypy and
  `git diff --check` exit 0.

**DP-4 hosted CI:** pending for commit `d0bd771` ([run 49045999975](https://github.com/tann200/CodingAgent/actions/runs/49045999975)).

### Dependency order

DP-0 → DP-1/2 → DP-3; DP-4 may proceed alongside ownership fixes.
DP-5/10 protect completion before DP-6 → DP-7. DP-8/9 require measurements and
boundary tests, not a new framework. DP-11 remains deferred as previously
requested; it is retained, not marked fixed. DP-12 requires stable fault lanes,
appropriate hardware/toolchains, and explicit live-provider authorization.

## Prior finding reconciliation

### December 10 IDs and remediation buckets

| Original IDs | Current disposition / retained task |
| --- | --- |
| C1, C2; M3; A1/A2 | Covered for verifier exceptions, worker propagation, preimage/journal fault denial by `tests/integration/test_audit_2026_12_10_remediation.py`; preserve these regressions. General crash durability and undeclared mutations remain DP-6/7 |
| H3; A3 | Covered for required-preview bytes/responder/scoped request paths by `test_phase_a_preview_and_ask_user.py` and audit hardening tests; post-review race freedom is not claimed. Extend support under DP-7 |
| H5, M6; A4 | Broad normal/fresh-HOME offline suites passed; corrected CI collection paths exist. Hosted CI for the consolidation SHA is green under DP-0 |
| M7; A5 | Canonical Copilot auth import in bridge; preserve canonical-module and package smoke coverage. Installed artifact smoke remains part of DP-0 release verification |
| H1, H4, M4, L1; B1 software subset | Covered privacy-fault, incomplete-scan, bounded schema and registered-tool guidance cases. DP-10 retains adversarial/error-path regression review |
| H2; B1 platform remainder | DP-11, deferred/blocked. No availability-to-certification upgrade |
| M9; B2 packaging | `mcp` extra exists; base/extra clean-wheel evidence is dated December 11. Recheck on dependency changes under DP-0/10 |
| L2; B2 remainder | DP-10: internal outcome classifier/receipt/trace consolidation remains open. Actual trace is a bounded JSON array, not append-only JSONL |
| M1; C | DP-6 durable step/revision/evidence authority |
| M2, M5; C | DP-7/8: revision-aware edits/retrieval, debugging taxonomy and valid measurements remain open |
| M8; C | Listing and thread-offloaded existing-snapshot restore implemented; post-commit undo/conflict semantics remain DP-7 |
| D | DP-12 external comparisons, transports, onboarding and broader provider confidence |

### December 12 IDs

H1 → DP-11; M1 → DP-6; M2 → DP-1; M3 → DP-2; M4 → DP-3;
M5 → DP-5/10/12; M6 → DP-4; M7 → DP-5.
TUI startup/stream/performance and service-boundary observations → DP-9;
retrieval quality and authoritative memory gaps → DP-8/6.

### October/November audit families

These reports predate the current single-agent architecture and use IDs that
must be read with their full date. Their historical `DONE` language is not
closure evidence.

| Source family | Reconciliation and retained task |
| --- | --- |
| Oct 9 `SPEC-01`–`SPEC-20` | Item-by-item current disposition remains required under DP-10. Preserve the current sandbox, permission, redaction, provider, TUI and session regressions that overlap the specifications; retired server/scheduler behavior is removed rather than reimplemented. |
| Nov 3 tools/TUI audits and remediation roadmap (`SPEC-P1.*`–`SPEC-P4.*`) | Any item without a current named test or source receipt remains open under DP-10. The multi-file transaction/Pilot/command-dispatch goals remain DP-6/7/9; do not infer closure from the roadmap's historical phase labels. |
| Nov 9 tools/TUI audits and remediation roadmap (`TOOL-*`, `TUI-*`, `SPEC-P1.*`–`SPEC-P4.*`) | Current file-I/O, registry, event-loop, markup, session and rollback behavior must be revalidated under DP-10, with any residual scoped to DP-5/7/9. |
| Nov 16 and Nov 28 full audits plus Nov 28 follow-up (`CRIT-*`, `HIGH-*`, remaining medium/low findings) | Server/scheduler items are retired with their subsystems. Every other unmatched finding remains open under DP-10; live server, Windows/WSL2, TUI and evaluation gaps also remain DP-11/12 where applicable. |

### November 29 / December 2 and earlier history

Use the full date with every ID: the same shorthand means different findings
in different reports. These are grouped for traceability, not blanket closure.

| Historical IDs / subject | Disposition and current coverage / task |
| --- | --- |
| Nov29 C-1, H-5/H-7/H-14, M-2/M-8; server/inbound MCP/scheduler/OTel | Removed subsystem; no server or tenant-isolation capability is claimed. DP-10 checks no surviving live hooks |
| Nov29 C-2, H-10/H-11/H-12/H-13/H-15, M-1/M-3/M-4/M-10/M-11/M-12/M-13/M-14; Dec2 N-1/N-2/N-4 | Covered subsets in `test_audit_2026_12_02_remediation.py`, shell/permission/redaction/MCP/TUI guards and real local acceptance; preserve tests. Platform H-11/WSL evidence DP-11; unsampled boundaries DP-10/12 |
| Nov29 H-1/H-2/H-3/H-4/H-6/H-8/H-9, M-5/M-6/M-9; Nov30 P1–P5; Dec2 N-5/N-6 | Covered subsets in `test_h2_h3_h4_remediations.py`, settlement/validation/streaming/escalation/adapter/SWE-bench tests. Keep current invariant tests; usage/recovery/other paths not independently revalidated remain DP-10 |
| Nov29 M-7 global scenario autonomy | Revalidation required DP-10; dated “fixed” status alone is not closure |
| Nov29 M-15/M-16, L-1/L-4/L-5 | DP-0/10: honest size rules, scenario-specific anti-gaming, dead guards, transport wiring and fallback readiness checks |
| Nov29 L-2/L-3 | pytest-timeout declared, CI has marker exclusions, pinned actions/least-privilege/timeouts; preserve CI-contract tests and recheck pushed workflow DP-0 |
| Nov29 L-6/L-7/L-8/L-9/L-10 | DP-0/10: correct escalation/provider persistence wording, archive stale plan claims, report actual transports/tool budgets |
| Dec2 N-3/N-7/N-8/N-9/N-10 | Current docs/tests and SQLite/private/index/LSP checks preserve covered behavior. Trace/log consolidation and global isolation remain DP-10; no append-only JSONL claim |
| Dec2 Phase 4; Dec1 onboarding deliverable 5; Nov30 comparison | DP-12: target-hardware benchmark, equal-context peer trials and human usability remain open |
| Dec7 R-C1/R-C2, V-C1/V-C3/V-C4, O-C1; T-C1/T-H2, P-C1/P-C3, T-M1/O-H1 | December 10 reassessment covers specific trust/snapshot/verification/schema/tier tests; preserve them, no imported quantitative speedups. Residuals DP-5/8/10/12 |
| All other Dec7 `O-*`, `T-*`, `P-*`, `V-*`, `R-*`, `M-*`, `S-*` IDs, including Critical/High IDs not in the sampled row | **Open for explicit item-by-item revalidation DP-10**, preserve `test_audit_phase0_security.py` / `test_audit_phase1_residual.py` / `test_audit_phase3_optimizations.py`. Old remediation logs are not current closure evidence |
| Any other Oct/Nov/Dec7 finding not explicitly matched above | **Open for inventory/revalidation DP-10**, not silently dropped or considered fixed by this consolidation |

## Test freshness and document retirement

- The pre-cleanup full offline gate was 4,981 passing tests. After the
  documentation/test consolidation, the final local gate is **4,999 passed, 7
  skipped, 28 deselected, 3 subtests passed** in 127.71 seconds. It is coverage
  of selected contracts, not review of every assertion by inspection.
- Retain all security/permission/sandbox/settlement/receipt and real-boundary
  regressions. Historical filenames are not proof tests are dead.
- Rename two misleading LangGraph test modules to native-runtime names.
  Remove the redundant not-None compile smoke (superseded by typed
  `test_agent_runner.py`) and fold message-manager initialization into the
  real orchestrator turn test so the extra unclosed instance disappears.
- Maintain the original Google smoke as an explicit compatibility entrypoint,
  not a second paid matrix job. Toolchain/OS/opt-in skips remain explicit.
- Add active-document link and capability-drift checks and CI/live-marker
  contract checks. Review future stale tests against production callers before
  removal; record each removal and replacement evidence here.
- Archive the three obsolete November/December proposals and the old long
  TASKLIST implementation diary. Preserve original body/line evidence and
  original-path redirect pages; do not destroy frozen audit/measurement data.

## Release and validation gate

Run focused tests, then all unit/integration/integration_real/acceptance/e2e/
benchmark tests excluding `real_llm`, `lmstudio`, `ollama`, plus Ruff, isolated
F821 and mypy. Preserve fresh-HOME verification. Live matrix results must name
each interface and exercise separately; skipped/blocked cases are not passes.
Push only reviewed changes; use `gh run watch` for the resulting SHA and fix
actual failing jobs. Record the CI URL and final status; do not equate local
green with hosted CI green or a live-provider certificate.
