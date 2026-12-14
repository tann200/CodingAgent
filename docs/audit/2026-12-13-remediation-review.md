# December 13 remediation review

## Decision and scope

At `c104e7f` plus local edits: **2 complete, 3 reopened, 6 open, 2 blocked**.
These are counts of the 13 plan items, not effort estimates. Keep the
[December 12 deployment limits](2026-12-12-full-stack-and-tui-audit.md#deployment-decisions).
Supervised trusted local use remains conditional; concurrent session isolation,
unattended edits and cross-platform enforcement have not been established.

This is a scoped follow-up, not a new full-stack audit. The
[implementation cards](../TASKLIST.md#implementation-cards)
are the work instructions. IDs M/H below refer to December 12; R1–R4 to
the December 13 progress review. “Reopened” includes missing acceptance
evidence even where the original failure no longer reproduces.

## Findings and disposition

| Finding | Severity / state | Evidence and next card |
| --- | --- | --- |
| Baseline and packaging | Complete for DP-0 | `5552360` recorded 4,999 offline passes and wheel smoke. Preserve the release gate; this is not a test count for the current tree. |
| M2 callback retained | Medium / resolved, DP-1 | `0530f25` unregisters on close. Original lifecycle probe went from one retained callback to zero with a stub reloader. |
| M2 concurrent callback | Medium / open risk | `orchestrator_config_reload.py:_callback` checks `_closed` before `_on_config_reloaded`; closing after that check is untested. DP-3a. |
| M3 one session denies another | Medium / partial | At `e631738` A cleanup cleared B's pending Bash gate despite passing registry tests. `6a1597b` switched bridge cleanup to scoped denial. The local fake-bridge test has no orchestrator, no digest and no successful B resolution. DP-2a. |
| M4/R1 duplicate shutdown body | High / resolved in source | Earlier working copy had 15 F821 errors (`self`, `_eb` in a static helper). That body is gone; isolated F821 passed. Preserve the check. |
| M4/R2 cumulative waits | High / open | `_bridge_subscriptions.py:cleanup` uses separate 3s waits; `Orchestrator.close` repeats executor timeouts and joins; `src/core/mcp/manager.py:stop_sync` has a separate 5s future wait. DP-3b. |
| M4/R3 worker survival | High / open risk | A timed daemon join does not stop running jobs. `send_prompt` can clear cancellation and recreate a pool. Bridge publish guards alone do not cover worker writes, core events or child processes. DP-3c. |
| M4/R4 blocking and repeated teardown | Medium–high / open | `app.py:action_quit_app` and `on_unmount` both call synchronous cleanup. The unmount guard does not cover the quit call. Worktree removal also runs synchronously. DP-3d. |
| M6 silent fallback | Medium / partial | Local constructor failure handling exists. `_make_scoped_buses` still catches broad faults; `_make_orchestrator` treats import failure as mock selection. No explicit opt-in or live failure-screen proof. DP-4a. |
| M5/M7 live completion and verifier gaps | Medium / open | [Google matrix](../measurements/2026-12-12-google-cli-tui-exercises.md): 2 Python headless passes, 6 failures including TUI timeouts and Node headless exits, 4 skips. No isolated model attribution. DP-5a/b, DP-10a, DP-12. |
| M1 recovery and revert | Medium / open | Existing snapshot restore and rollback-error records do not establish restart-safe work or conflict-safe undo. DP-6a then DP-7a. |
| Retrieval, UI and inherited findings | Open | DP-8a, DP-9a, DP-10a. Preserve the [dated crosswalk](../TASKLIST.md#prior-finding-reconciliation); sampled passes do not close unmatched IDs. |
| H1 and external evaluation | High platform risk / blocked | DP-11 requires suitable hosts; DP-12 requires stable prerequisites and authorization. |

## Validation and attribution

The local run included changes to `tests/unit/test_dp3_bounded_shutdown.py`
and `tui/tui_src/ui/{_bridge_agent,_bridge_protocol,core_bridge}.py`.
**72 passed** across the following five files; isolated F821 passed. The
earlier 58 tests are included, not additional. No fresh full offline or live
matrix run is claimed.

```bash
python -m pytest tests/unit/test_approval_gate.py \
  tests/unit/test_orchestrator_config_reload_hooks.py \
  tests/unit/test_dp3_bounded_shutdown.py tests/unit/test_dp4_init_failure.py \
  tests/integration/test_audit_2026_12_10_remediation.py \
  -p no:logging -o addopts='' -q --tb=short --timeout=60
python -m ruff check src tests tui --isolated --select=F821 --no-cache
```

| Run | Actual SHA / observed result | What it covers |
| --- | --- | --- |
| [49011849558](https://github.com/tann200/CodingAgent/actions/runs/49011849558) | `0530f25` success | DP-1 and lower-level DP-2 work |
| [49013073613](https://github.com/tann200/CodingAgent/actions/runs/49013073613) | `e631738` success | Documentation before DP-3 |
| [49045604182](https://github.com/tann200/CodingAgent/actions/runs/49045604182) | `6a1597b` failure | Bridge and executor implementation; quality job failed |
| [49045999975](https://github.com/tann200/CodingAgent/actions/runs/49045999975) | `d0bd771` cancelled | Added DP-4 test file, no corresponding runtime change in that commit |
| [49046084146](https://github.com/tann200/CodingAgent/actions/runs/49046084146) | `c104e7f` queued at review | Documentation; local edits excluded |

Before closing an item compare `git show --stat <sha>` with
`gh run view <run-id> --json headSha,conclusion,jobs,url`. An earlier green
ancestor, cancelled run or local-only patch cannot validate a later change.

## Implementation follow-up

Working tree after `2d59053`. The table above describes the earlier review.
See [current task status and named tests](../TASKLIST.md#lifecycle-implementation-evidence).

- **M3:** `approval_gate.py:gate_scope` binds an owner to Bash and tool gates
  independently of task changes. The two-app Pilot tests use a controlled
  dispatch seam, real gate registries, separate buses and live keyboard decisions.
  DP-13f adds `tests/e2e/test_tui_settlement_journeys.py` through the real
  dispatch pipeline. Both mounted apps request permission. Interrupt or quit
  in A leaves B pending until a keyboard grant writes exactly once. The
  owner-scoped drain and late-registration check in `approval_gate.py` are
  also exercised by `test_cancel_owner_fences_late_worker_without_closing_next_turn`.
- **M2:** `orchestrator_config_reload.py` coordinates registry swap and close;
  in-flight provider I/O may finish but must not publish the reload afterward.
- **M4/R2:** `src/core/shutdown.py` and `Orchestrator.close` replace cumulative
  resource waits. `McpServerManager.stop_sync` and `MessageBus.shutdown` split
  remaining time between their own waits.
- **M4/R3:** `send_prompt`, tool dispatch, graph cancellation checks and
  settlement reject late work. The registered child test covers POSIX only.
  Cooperative cancellation cannot forcibly stop arbitrary Python code or
  reverse remote side effects. An incomplete wait does not certify worker exit.
- **M4/R4:** `AgentApp._begin_shutdown` owns one UI deadline and completion;
  `BridgeSubscriptionsMixin.finish_shutdown` moves blocking work off-loop.
  Persistence is best effort if the deadline expires. No claim of platform
  parity or live-provider reliability follows from these local regressions.

**Local validation after fixes:** the [offline gate](../TASKLIST.md#release-and-validation-gate)
passed normally (136.28 s) and with fresh HOME/TMPDIR and an allowlisted
environment (130.30 s). Each run reported 5,037 passes, 7 skips, 28
deselections and 3 passing subtests. The full runs caught session context
leakage and a deferred chat mount during teardown; the final runs include
the context reset and detached-container guard. Ruff, F821, mypy and
whitespace checks passed. No matching hosted CI or live model run is claimed.

### M6 startup follow-up

`AgentBridge.__init__` selects mock mode only by explicit constructor
injection. `MessageBus._run_loop` closes partially initialized loops;
`Orchestrator.__init__` closes resources on bootstrap failure. The bridge
discards exception text and retains a fixed stage message. `AgentApp.compose`
renders it without markup, and `on_mount` disables input before starting
session services. `tests/unit/test_dp4_init_failure.py` covers direct and
nested imports, both bus constructors, worker initialization, orchestrator
construction and partial bootstrap, plus normal and explicit mock controls.

### DP-10a inherited-finding revalidation

Seven dated findings were traced to current callers and given named fault
tests; no old addendum “DONE” was treated as closure. Details, commits and
residuals are in the [tasklist evidence](../TASKLIST.md), in the DP-10a
revalidation block.

- Nov29 M-7: `src/core/evaluation/scenario_evaluator.py` already restored
  autonomous approval after agent/factory/setup faults;
  `tests/unit/test_scenario_evaluator.py` (39 passed, `5a9cd40`).
- Nov29 M-9: `src/core/inference/runtime_call.py` preserves streamed
  cache/prompt/completion/total usage on errors and nested `usage` on success;
  `tests/unit/test_streaming_telemetry_and_sandbox_python.py` (7 passed,
  `cd62bd3`).
- Nov29 M-6 / Dec10 A4: `src/core/orchestration/graph/canonical_routing.py`
  uses one incremented-count recovery boundary in both routes;
  `tests/unit/test_canonical_graph.py` (44 passed with adjacent suites,
  `7832f15`).
- Nov29 M-3/M-4: `src/cli/headless_runner.py` and `headless_stream.py` sinks
  were probed with a split synthetic secret across five formats;
  `tests/unit/test_dp10_headless_redaction_sinks.py` (8 passed, `d91d583`).
- Nov28 H-1: alias/case normalization happens before preflight, dry-run and
  path confinement; `tests/unit/test_dp10_shell_alias_preflight.py` (6 passed,
  `ab6fe1a`).
- Nov30 §9 / Dec2 N-3/N-7–N-10: `src/core/memory/sqlite_session_store.py`
  now fails closed on a tampered `session_states` row and redacts on read;
  `tests/unit/test_dp10_session_state_persistence.py` (4 passed, `de3f2a4`).
- Dec10 L2: `tests/unit/test_dp10_outcome_classifier_parity.py` compares
  envelope, receipt and tool-level trace layers in both orders (2 passed,
  `a78183d`). Trace `result_ok` stays tool-scoped; no classifier consolidation
  was justified.

Paired-order and fresh-state isolation were used where ordering/global state
mattered. Residuals (defensive restore exception swallowing, provider-specific
telemetry sinks, crash durability, redaction pattern coverage and tool-level
trace scope) remain explicit. At final code SHA `a78183d` the local offline
gate passed (5,333 passed, 13 skipped, 29 deselected, 3 subtests) and the
scheduled [CI rerun 49335899603](https://github.com/tann200/CodingAgent/actions/runs/49335899603)
passed all required jobs; the earlier push run's two Select option failures
passed on local rerun and on that rerun. DP-10a items are complete; broader
DP-10 revalidation remains open.

### M5/M7 verifier and exercise follow-up

The previous Pilot driver expected `complete`, while `build_task_receipt`
emits `success`. The driver now checks the actual outcome and records a
separate grade even when a turn fails. `standalone_js.py` stages flat sources
for sandboxed TypeScript compilation and Node execution. Go checks and
standalone checks require enforced, successful execution. `verification_node`
rejects changed revisions before paying debt. See [DP-5 local evidence](../TASKLIST.md#dp-5a-and-dp-5b--make-live-failures-interpretable-m5m7-p1).
Both Node exercises passed offline with scripted responses through both
interfaces. This does not establish why the earlier live requests failed.

Hosted CI then exposed a pre-write check defect: candidate JS/TS files were
staged in the host temp directory while the Linux sandbox mounts a private
tmpfs on `/tmp`, so `node --check` reported `Cannot find module` and the
preflight misclassified that loader error as a syntax error, blocking valid
edits. Candidates are now staged inside the workspace with their original
suffix, and only genuine `SyntaxError` output rejects a JS edit; post-write
verification remains authoritative. `test_baseline_failure_remediation.py`
asserts workspace-local staging, suffix preservation and that loader errors
do not reject an edit.
