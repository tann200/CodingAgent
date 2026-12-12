# Historical plan: Make the first local repair understandable and repeatable

**Proposed milestone:** A developer with Ollama and a downloaded model can open
CodingAgent, confirm where their code will go, complete a verified edit and
explain the outcome without opening a log or editing JSON. Target the M1 Pro /
9B setup from the [invoice pilot](../measurements/2026-11-30-local-peer-pilot.md)
first. Gemini is an explicitly selected hosted reference, not a fallback for
a slow local model. [Provider timing evidence](../measurements/2026-12-01-provider-speed.md).

## What is actually wrong?

* **A save can look successful when it failed.** In a disposable directory,
  create a *file* `blocked`, set `CODINGAGENT_PREFS` to `blocked/prefs.json`,
  then dispatch `AgentApp.handle_save_credentials` for Ollama with a loopback
  URL and an empty key. With the actual bridge save method and notification
  and activation observers, the destination did not exist, the handler notified
  “Credentials for ollama saved”, and it called activation. This is a handler
  reproduction, not a screen test. See [`UserPrefs.save`](../../src/core/user_prefs.py),
  [`save_provider_credentials`](../../tui/tui_src/ui/_bridge_ui_services.py)
  and [`handle_save_credentials`](../../tui/tui_src/ui/app.py).
* **Configured and connected are different.** On startup
  [`_publish_active_provider_status`](../../tui/tui_src/ui/_bridge_provider.py)
  reads a bundled active entry and can publish `connected` for an entry
  with a base URL before reachability is known. A later event may correct
  it. A saved endpoint is evidence of configuration, not a successful call.
* **A correct edit can look like a hang.** The November pilot found correct
  local files after termination, not a verified terminal result. It did not
  establish which phase was slow. A spinner cannot answer “should I wait,
  approve something, cancel, or recover files?”
* **Build on what works.** The six-layer workspace precedence resolver, live
  context-window detection, Textual settings, `/doctor`, typed events, and
  revision-bound verification already exist. See [TASK-46 and REM-17](../TASKLIST.md)
  and the [system invariants](../SPEC.md). Extend these paths; a parallel
  settings store or a TUI-only execution path would recreate disagreement.

## Ordered delivery

| Order | Deliverable | Acceptance gate |
|---|---|---|
| 1 · Make settings truthful | Core preferences return an explicit write failure (safe code, no key or raw exception). Bridge passes it through. Save and activation have separate outcomes. Leave the last working selection active on failure; keep the draft available for retry. Startup shows `configured / checking / reachable / model ready` from the effective route and actual probes. | Textual Pilot: a failed save never produces a success toast or switches provider; fix the destination, retry, restart and see the same saved selection in CLI and TUI. A stopped local server with a valid URL never shows ready. Successful credential writes keep restricted permissions and leave the bundled catalog untouched. |
| 2 · Explain the active configuration | Add a shared, read-only projection of provider, model, local/remote destination, requested vs served context, effective tool/verification budget, trust and permission mode. Each field includes its winning source, ignored override/reason, and whether a change applies now, next run, or after restart. CLI status/doctor and TUI Settings consume the same projection. Keep credentials represented only by presence/source. | Given conflicting user, workspace and invocation settings, the actual request goes to the same route both surfaces display. Untrusted workspace endpoint/permission overrides are visibly ignored. Change a setting for one run and prove the user's next run is unchanged. Corrupt config produces a useful error without destroying the original. |
| 3 · Guide first local setup | Use that projection for a keyboard-only first-run path: discover loopback runtimes → select an installed model → inspect real capacity → test a minimal tool exchange → run a disposable sample. Make setup optional for existing users. Show one remedy for server stopped, missing model, insufficient context, or missing hosted credential. Test hosted connectivity only when selected. | From a fresh HOME, a user with Ollama already running and a model installed completes setup and starts the sample in ≤2 minutes, excluding download/load time. Wrong-port and too-small-context cases identify the failing step; retry preserves the prior working route. No external request from the local-only path. |
| 4 · Show the task lifecycle; fix the measured wait | Instrument monotonic start/end of model calls, last edit, verification, settlement, result flush and shutdown. Surface one status line (phase, elapsed, last progress, action), an expandable evidence view and one terminal receipt (files, exact checks on final revision, tests not run, settlement). Optimize whichever interval dominates: verification retry, extra model turn, or cleanup. | Scripted CLI and Textual runs agree on success, blocked, cancelled and recovery-required. A fake stalled provider remains cancellable by keyboard. A late event from the previous task cannot overwrite the receipt. Stale tests, missing checks and rollback failure never show success. For a satisfied, settled contract, target ≤2 s to flushed result/clean exit in the scripted run without a summary-only model turn. |
| 5 · Validate with people and broader tasks | Five first-time users try the local setup, interrupt a slow repair and explain a failed verification. Test at 80×24 and 120×40, keyboard only, without relying on color; include terminal resize and streaming while a dialog holds focus. Use feedback before expanding settings or rearranging the whole TUI. | At least 4/5 complete setup and correctly identify destination, current blocker and resulting file state unaided. Record failures by step, not just a satisfaction score. Publish time-to-first-verified-edit, not just time-to-first-token. |

**First PR:** reproduce the failed-save case through Textual message dispatch,
fix propagation from `UserPrefs` through the bridge, and test the successful
retry. **Second PR:** introduce the effective-route projection and replace the
optimistic startup badge. In parallel with product design, collect phase clocks
under the original private benchmark supervisor; private runs must not start
writing traces. Update README/architecture when behavior ships.

## Status

**2026-12-01, deliverable 1 — shipped.** All items in the gate are now closed:

* `UserPrefs.save()` raises `OSError("preferences_write_failed")`; private
  atomic writes never fall back to truncating the destination. Strict loads
  raise `preferences_read_failed` instead of treating corrupt JSON as empty.
* Settings-screen provider edits are written in one batch. A failed write keeps
  the dialog and draft, shows an error, and posts no role/model changes. The
  single-provider dialog re-enables its save button after failure.
* Saving credentials no longer notifies "connected" or implies a probe.
  Activation requires a live adapter and orchestrator; a failed switch leaves
  the previous selection and adapter active and warns that the live switch did
  not succeed.
* Startup publishes `checking` for a configured-but-unprobed route (and
  `disconnected` when a cloud credential is missing), so a saved URL is not
  reported as reachable. The display-settings store also returns failure
  instead of silently dropping the save.
* A successful save copies the stored key/endpoint into any already-loaded
  adapter and schedules one coalesced background probe over freshly merged
  preferences. The new settings apply without a restart, and `checking…`
  resolves to connected or not connected instead of waiting for the next
  launch.
* Regression coverage: `tests/unit/test_provider_settings_retry.py` (write
  preservation, corrupt-read preservation, Textual retry with and without an
  adapter, status helper, display-settings failure).

* Provider status now supports the full truthful progression: `configured`
  (before any probe starts, via `startup_provider_status(..., probe_scheduled=False)`),
  `checking`, `reachable` (server up, selected model missing), and
  `model_ready` (`model ready` once the live model probe confirms the selected
  model is available), alongside CLI/TUI restart parity via `effective_route.py`.

**2026-12-01, deliverable 2 — shipped.**

* Added the shared read-only projection in `src/core/inference/effective_route.py`
  (`build_effective_route`) covering provider, model, endpoint, `local`/`remote`
  destination (host-first), requested vs. served context, runtime policy budget,
  trust and permission mode, credential presence/source (never raw secret values),
  ignored overrides with reasons, `applies` timing, and non-destructive config
  error reporting.
* Wired `codingagent status`, `codingagent doctor` (CLI + TUI markup), TUI
  startup banner (`_publish_active_provider_status`), TUI `/status`, and
  `SettingsScreen` (`#active_route_summary`) to the same projection and layered
  `UserPrefs` view.
* Made headless `--provider` / `--model` invocation overrides run-scoped via
  `ModelRouting(..., persist=False)` and restored in-process `ProviderManager`
  state on exit so one-run overrides never mutate saved user defaults.
* Regression coverage: `tests/unit/test_effective_route.py` (conflicting user,
  workspace, and invocation settings; untrusted vs. trusted workspace overrides;
  one-run non-persistence; corrupt prefs/workspace preservation; credential
  non-leakage and host-based destination; CLI/TUI restart parity and Textual
  `SettingsScreen` summary).

**2026-12-02, deliverable 3 — shipped.**

* Added the guided loopback-first setup engine in `src/core/inference/local_setup.py`:
  discovers loopback runtimes only (`is_loopback_url`), selects an installed
  model, inspects served/hardware context capacity against the 8,192-token
  coding floor, verifies a minimal native tool exchange, persists atomically
  only after verification succeeds (preserving the prior working route on any
  failure), and creates a disposable Python repair sample outside the user's
  repo.
* Provides one clear remedy for `server_stopped`, `missing_model`,
  `insufficient_context`, `missing_hosted_credential`, and `tool_exchange_failed`.
  Hosted connectivity is tested only when a hosted provider is explicitly
  selected with credentials present; the local-only path makes zero external
  requests. Setup is optional for existing users (`needs_first_run_setup` /
  `--skip`).
* Wired CLI `codingagent setup` (`src/cli/setup_cmd.py`) and keyboard-only TUI
  `SetupScreen` (`/setup`, command palette, `tui/tui_src/ui/features/setup/screen.py`
  via `BridgeUiServicesMixin`).
* Regression coverage: `tests/unit/test_local_setup.py` (fresh-HOME Ollama flow
  + disposable sample, wrong-port/missing-model/too-small-context failure &
  prior-route preservation, zero external requests on local path, opt-in hosted
  check, optionality for existing users, and Textual Pilot flows at 80×24 and
  120×40).

**2026-12-02, deliverable 4 — shipped.**

* Added in-memory monotonic phase clocks (`TaskLifecycleClock`) and the shared
  fail-closed terminal receipt engine (`classify_terminal_outcome`,
  `build_task_receipt`, `format_lifecycle_status_line`) in
  `src/core/orchestration/task_receipt.py`. Clocks instrument model calls,
  last edit, verification, settlement, result flush, and shutdown without
  writing trace files (safe for `--private` runs).
* Eliminated the two dominant measured waits:
  - `run_timed_model_call` / `await_with_cancel` races in-flight LLM calls
    against `cancel_event`, so a stalled provider is immediately cancellable
    from keyboard interrupt instead of waiting out the local timeout.
  - `can_fast_exit_after_verified_pass` exits `frontier_loop_node` immediately
    after a passing final-revision verification tool call when the completion
    contract is satisfied and validation debt is clear, avoiding an extra
    summary-only model turn.
* Unified CLI (`headless_runner.py` / `headless_stream.py`) and TUI
  (`_bridge_agent.py` / `_app_status_handlers_mixin.py` / `TaskReceiptCard`)
  on the same 4-state outcome (`success`, `blocked`, `cancelled`,
  `recovery-required`), single plain-text lifecycle status line, expandable
  `Collapsible` evidence & timings view, and monotonic `run_seq` guard so late
  events from a previous task cannot overwrite the current receipt.
* Regression coverage: `tests/unit/test_task_lifecycle_receipt.py` (CLI/TUI
  4-outcome parity; stale tests, missing checks, and rollback failure never
  reporting success; stalled provider cancellation in <1 s; verified fast exit
  without a summary-only model turn in <2 s; stale `run_seq` late-event guard
  and expandable evidence in Textual Pilot).

**2026-12-02, deliverable 5 — automated matrix & study protocol ready; human sessions pending.**

* Automated regression coverage in `tests/unit/test_tui_usability_matrix.py`
  verifies the `configured → checking → reachable → model ready` progression,
  keyboard-only operation at `80×24` and `120×40` without relying on color,
  live terminal resize across `80×24 ↔ 120×40`, and streaming + lifecycle +
  receipt delivery while a modal (`SettingsScreen`) holds focus.
* Published the 5-user validation facilitation script, per-step failure log,
  and `time-to-first-verified-edit` score sheet in
  `docs/measurements/2026-12-02-local-usability-study-protocol.md`.
* Completed the offline 7-class fault matrix and held-out local evaluation
  tasks (repository navigation, stale edits, cross-file regressions, and
  interruption/recovery) validated via `protocol-check` in
  `tests/unit/test_held_out_local_eval.py` (`zero_false_success: true`,
  `speed_eligible: true`).
* Published the paired local Ollama `qwen3.5:9b` invoice benchmark against
  baseline `7d77092c` and OpenCode `v2.4.1` in
  `docs/measurements/2026-12-02-local-paired-benchmark.md`
  (`CodingAgent f64a6158`: 2/3 timed 5/5 successes in 71.1 s and 82.3 s,
  0 timeouts, 0 false successes vs. 0/3 on `7d77092c` and 0/3 on OpenCode
  `v2.4.1`).
* Still open: running the 5 live human participant sessions and recording their results.

## How to decide whether local CodingAgent improved

Start with the exact five invoice checks; then add held-out tasks for repository
navigation, stale edits, cross-file regressions, and interruption/recovery.
Pair current and candidate CodingAgent on the same local model digest, served
context, warm/cold state, tool permissions, task and hardware. Keep a minimal
same-model harness as a control for orchestration overhead. Track:

1. correct final tree **and** truthful terminal completion **and** clean exit
   within budget, divided by all launches;
2. false successes, unnecessary model turns after verification, residual edits,
   setup failures and timeouts with correct files, separately;
3. launch-to-first-visible-progress, last-edit-to-result and launch-to-exit
   times. Show successful sample count with latency; don't count a timeout as a
   completed 180-second repair. Use percentiles only with adequate samples.

Require zero false successes in the offline fault matrix before making a speed
claim. Keep hosted adapter smoke, live task performance, and headless Textual
tests separate. A faster hosted model is useful for diagnosing which waits are
common to both routes; it doesn't demonstrate a faster local harness.
