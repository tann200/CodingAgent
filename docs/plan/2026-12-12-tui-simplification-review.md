# TUI simplification review and execution plan — 2026-12-12

**Review record:** the active queue is now the
[consolidated development plan](2026-12-12-consolidated-development-plan.md).
The findings and validation history below are retained as evidence.

## Decision and scope

Keep Textual and the AgentBridge boundary. Separate maintainability work from
runtime performance work: extracting helpers reduces coupling, not necessarily
startup time, memory, or rendering cost. No framework rewrite is justified by
the evidence gathered so far. The December 10 audit baseline remains unchanged.

Current source inventory: **61 Python files / 14,761 lines** under
`tui/tui_src/ui` (cache files excluded). Largest modules remain `app.py` (790),
settings screen (718), tool handlers (688), session commands (673), chat mixin
(664), and bridge UI services (605). The earlier “48 files” count was inaccurate;
the helper extractions have not materially reduced total TUI size.

## Review of work performed

- **Done:** initialized picker scan state; corrected stale bridge comments;
  extracted tool formatting and approval-ID parsing; table-driven simple slash
  commands, including session commands and aliases. Lookup now binds only the
  requested handler instead of constructing all bound handlers.
- **Done, regression corrected:** the DOM-ID extraction in `f02f3e3` accidentally
  removed `@on(BashApprovalEvent)`. Restored registration; new event-posting tests
  exercise inline allow/deny and Alt+Y/Alt+N, preserving raw tool ID, session ID,
  and action digest. Existing full-stack tests also exercise real gated tools.
- **Done, regression corrected:** the same extraction changed valid-ID stability
  and dropped protection for numeric-leading IDs. Restored the original
  sanitizer algorithm; tests cover stable valid IDs, numeric/empty IDs, and
  distinct punctuation IDs.
- **Corrected claim:** removing the OAuth `TYPE_CHECKING` import provided no
  runtime lazy-loading benefit. Restored the precise screen annotation.
  Settings/OAuth/session imports are already mostly local; do not claim new
  startup improvements from them.
- **Done:** Pilot coverage for typing/submitting `/help`, two viewport sizes,
  resize and continued typing, command aliases, exactly-once handler dispatch,
  no accidental model fallback for registered commands, and unknown-command
  prompt fallback. Handler-spy tests verify dispatch, not command functionality.
- **Done:** `/undo` test waits for a laid-out, on-screen confirmation button,
  rather than equating mounting with clickability.
- **Not done:** substantive approval-domain/controller extraction, settings
  decomposition, startup/stream profiling, bridge exception cleanup, and a
  measured runtime reduction. Earlier progress reports overstated lazy loading
  and the completeness of the whole-TUI review.

## Updated tasks, in order

| ID | Priority / state | Work | Acceptance evidence |
| --- | --- | --- | --- |
| TUI-1 | P0 / implemented locally | Correct event registration and DOM-ID regressions | Event-posting and Pilot allow/deny tests; numeric-ID compatibility tests; full-stack gated-tool tests |
| TUI-2 | P1 / implemented locally | Consolidate command lookup and expand behavioral tests | All registered aliases dispatch exactly once; unknown-command fallback; no provider required |
| TUI-3 | P1 / live smoke passed | Opt-in Google full-stack TUI edit test | `gemini-3.5-flash-lite`: 1 passed in 128.04s; keyboard submission, real tools, rendered response/history, independent pytest verification; no provider/model fallback |
| TUI-9 | P1 / observed, open | Audit shutdown/reloader ownership and test isolation | No callbacks or provider probes after bridge shutdown; no host-home/config access from isolated tests |
| TUI-10 | P1 / matrix run, noncompletion unresolved | Shared polyglot exercises for CLI/TUI | Google: 2 passed, 6 failed, 4 skipped; see the dated measurement and consolidated DP-5/10 |
| TUI-4 | P1 / open | Establish runtime baseline | Reproducible cold/warm mount time, peak RSS, chunk-update count/latency, and long-chat bounds at fixed sizes; distinguish UI from backend cost |
| TUI-5 | P1 / open | Extract cohesive approval controller/widget responsibilities | Preserve Textual registrations, correlation/digests, deny feedback, always-allow restrictions, cancellation; tests post messages and click/press keys |
| TUI-6 | P2 / open | Split settings and remaining command presentation by feature | Preserve save failures, provider refresh, credential redaction and bridge-only imports; test real screen transitions |
| TUI-7 | P2 / open | Optimize only measured streaming/startup bottlenecks | Before/after results under same workload; no dropped chunks, stale final text, scroll regressions, or unbounded widget growth |
| TUI-8 | P2 / open | Narrow bridge fallback exceptions individually | Explicit mock-vs-production behavior; fail-closed safety dependencies; no raw sensitive logging |

## Validation and limitations

The pre-review focused offline run passed 65 tests with one live test deselected.
The broader review run (`tests/unit tests/e2e -k tui`, excluding live markers)
passed **265 tests**, with 4,564 deselected. Teardown nevertheless emitted config
reloader callbacks, host local-provider probes, and rejected publishes after
MessageBus shutdown. Passing assertions do not close this lifecycle/isolation
gap (TUI-9). Ruff passed for the TUI and changed tests.
Mypy for `tui/tui_src` passed (informational untyped-body notes only).
An additional targeted run passed 13 tests and skipped the explicitly gated
Google test when opt-in was absent, including numeric-ID Pilot checks.

The first Google test attempt stopped before any coding request because the
provider manager had not been initialized before constructing the app. The
harness now explicitly initializes the real manager with probes disabled.
The subsequent Google run **passed: 1 test in 128.04 seconds**, using
`gemini-3.5-flash-lite`. The real Textual app accepted keyboard submission,
the backend edited the disposable `greeter.py`, the UI/history received an
assistant response, and an independent pytest subprocess verified the result.
Command:

```bash
CODINGAGENT_RUN_GOOGLE_TUI=1 python -m pytest tests/e2e/test_tui_google_live.py \
  -p no:logging --timeout=240 -o addopts='' -q --tb=short
```

The completed run predates the subsequent strengthening of the assertion that
the entire test source remains unchanged; that stronger assertion has not yet
been exercised live. This is one live smoke case, not a benchmark or readiness
verdict.

The Google greeting entrypoint has since been refactored to use the shared
exercise driver with stricter terminal-receipt and sandboxed grading checks.
The historical 128.04-second pass applies to the earlier standalone test, not
the new six-exercise/two-interface matrix. The matrix subsequently produced
**2 passed, 6 failed, 4 skipped**; only Python headless cases completed.
See [analysis](../measurements/2026-12-12-google-cli-tui-exercises.md).

Shared exercise validation plus related TUI regressions: **44 passed, 15
skipped**. Skips comprise two unavailable toolchains (`tsc`, `go`) and 13
non-opted-in live cases (12 matrix cases plus the compatibility smoke).
Python/Node broken fixtures fail and reference repairs pass; TypeScript/Go
reference execution remains unverified on this host. Ruff and mypy for the
shared exercise support code pass. This offline checkpoint preceded the
separately recorded paid matrix run above.
Live Google testing uses a disposable repository and separate
preferences/history/session paths; credentials stay in memory/environment, not
copied into test preferences. Background provider probes and both model and
cross-provider fallback are disabled.

Headless Pilot exercises the real Textual app and message loop, not a physical
terminal emulator. It does not certify terminal-specific rendering, IME/paste,
platform sandbox enforcement, all providers, or production readiness. CI for
the current uncommitted changes has not been verified.
