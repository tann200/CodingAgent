# CodingAgent tasklist

This is the only backlog. Update status in the [task table](#ordered-implementation-tasks)
and keep implementation instructions and closure evidence here.
**Fix first (2026-12-26):** the [FA26 faceoff audit fixes](#faceoff-audit-fixes-fa26--2026-12-26-assigned-to-qwen), assigned to qwen.
Then follow the [small-model goal](#small-model-goal-sm--2026-12-26-assigned-to-qwen); its "Working order" list is the order for both.
**Next:** DP-6 complete (durable SQLite step/revision/evidence authority plus
true cross-process crash durability: real OS-process kills at six boundaries with
WAL-replay recovery, stale-evidence rejection, retained redacted residual state
and zero-disk private mode — `tests/integration/test_dp6_cross_process_crash.py`,
`tests/integration/dp6_crash_child.py`). DP-7 complete (revision-aware rollback
preview/conflict refusal, committed `9e00d1a`; residuals closed:
mutation-journaling review, post-commit undo delegated to git — boundary test +
docs, Pilot conflict-preview journey). DP-6a done (`2d36c9e`); DP-13i PTY done. DP-5 real toolchain runs pass for Node/TS; Go vet
caveat documented. DP-8 complete (LSP pull queries re-sync externally edited
open documents and close externally deleted ones; deterministic single-`stat`
workspace revision hash; real-workspace overhead re-measured 2026-12-17 with no
retrieval regression — `tests/unit/test_dp8_lsp_freshness.py`). DP-10b done
(platform-honest Windows test guards: sandbox-enforcement skip predicates and
`os.pathsep` PATH assertions, `strata` excluded from the offline gate filter,
and `CircuitBreaker` interval timing switched from `time.monotonic()` to
`time.perf_counter()` — Windows `monotonic` has ~15.6 ms `GetTickCount64`
resolution and broke the 1 ms recovery-timeout unit tests under host load;
verified 30/30 across 5 consecutive circuit-breaker runs). Windows gate 82
failed / 5,262 passed / 41 deselected vs DP-10's 84/5,272/29: the +12
deselected are the strata live tests, and the failure set is a strict subset of
the baseline (the 3 circuit-breaker timing tests are fixed; 2 baseline flakes
passed this run). TUI e2e timing flake recorded, not weakened). DP-10c done
(four classifier layers mapped with source callers; cause vs terminal
disposition parity pinned in `tests/unit/test_dp10_classifier_dispositions.py`
— consolidation decided against: disjoint value spaces, receipt is the single
disposition source; residuals: tool-layer `cancelled` lexical collision, dead
`last_error_code` state field). DP-10d done (Nov 28 `CRIT-01`–`CRIT-09`
revalidated item-by-item against current code — all nine mechanisms fixed and
pinned by named tests; focused gate 146 passed across the 11 pinning files;
residuals recorded: streaming usage not requested, turn-level thinking dropped
on plan-mode suspension, no close-time background-proc reaping, no async
serialization in StreamView, silent history-persistence failures). One test
file touched (bounded wait hardened in the copilot e2e flake); no product
code. DP-10e done (Nov 28 `SEC-01`–`SEC-16` revalidated item-by-item —
twelve mechanisms fixed and named-test pinned, two stale with their
subsystems deleted; `SEC-03` caller-level fail-open and `SEC-16` LSP
injection/Unicode-tag gaps fixed in-slice with new named tests; focused
gates 12 + 92 passed across the pinning files, targeted regression 94
passed / 2 skipped, full offline gate green (5,614 passed / 68 skipped /
41 deselected, 0 failed); per-item mechanism → pinning test → residual in
the DP-10e evidence block). DP-10f done (Nov 28 follow-up `CRIT-1/2` +
`HIGH-1`–`HIGH-6` + `MED-1`–`MED-5` + `LOW-1/2` revalidated item-by-item —
eleven mechanisms fixed or stale and named-test pinned, no code change
required; focused gates 35 passed / 4 skipped; residuals recorded: live
certification DP-12/DP-13j, interactive Windows pilot DP-11, retrieval
policy decision docs-level, general perf ratios DP-12). Docs-only slice.
DP-10g done (Nov 28 full audit §5–13 inline findings ~40 items revalidated
item-by-item — eight real residuals fixed in-slice and named-test pinned
(SQLite ORDER BY tiebreaks, auto-compactor first-compaction cap +
redaction, MessageManager restructure, eval-CLI aggregate + isolated
workdir, distiller return-path redaction, `validate_args` bool/enum, grep
fallback caps); scoped residuals (§6.5, §7.1, §7.5, §7.6, §9.3, §12.6),
policy residuals and carried-forward clauses recorded in the DP-10g
evidence block).
DP-10h done (Nov 16 full audit `ARCH-C1`–`C13` + `SEC-H1`–`H16` family, 29
items revalidated item-by-item against current source — 26 fixed and
named-test pinned, 3 stale-retired with subsystems deleted (`37ddf9c`,
`3207028`), two test-only gaps fixed in-slice with new named tests
(SEC-H13 allowlist dot-suffix strictness, ARCH-C4 positive `list_dir`
items); addendum commit attributions proven unreliable so nothing was
accepted from the addendum alone; no production code change).
DP-10i done (Oct 9 full audit `SPEC-01`–`SPEC-20` family, 20 items
revalidated item-by-item against current source and tests — 13 fixed and
named-test pinned, 4 fixed with current source receipts (October-era tests
replaced or subsystems restructured), 3 stale-retired with their subsystems
(`4072c98e` batch/subagent, `3207028` server), two vector_store sub-items
stale-retired; residuals: SPEC-02 `(allow default)` base (DP-10h, DP-11
scope) and the SPEC-18 end-to-end role-wiring named test; no production
code change; focused gate 364 passed / 7 skipped across 35 files).
DP-10j done (Nov 3 + Nov 9 tools/TUI audits and consolidated remediation
roadmaps, 6 audit files / ~43 item identities revalidated item-by-item
against current source and tests — 31 mechanisms pinned by current named
tests (the Nov 3 audits' cited test names were proposed names replaced by
the implementations; 3 test-only gaps fixed in-slice with new named tests:
SPEC-P2.4 denial-feedback routing, dispatch running-loop protection,
TOOL-H1 bwrap mount isolation), 4 fixed with current source receipts and
recorded as residuals (worktree rebind, role-tool fallback, undo surface
superseded, revert safety partial — TUI window), 2 scoped residuals (TS
end-to-end suite → DP-5, revert safety-branch → DP-9); the Nov 9 roadmap's
"Implemented & Verified in CI" status line not accepted as closure
evidence; no production code change; focused gate 245 passed / 7 skipped
across 38 files).
DP-14 slice 1 done (2026-12-23 ten-item quality-gate gap analysis, quick
wins items 1–4 implemented): the gates' own constants — module-size ratchet
ceilings, `_MAX_XFAIL`/`_MAX_SKIP` budgets, coverage floor — are now pinned
by exact value in `tests/unit/test_quality_gate_pins.py`; shared
`scripts/check_test_budget.py` enforces the xfail and skip budgets with a
fail-closed summary parse; `fail_under = 75` coverage floor in
`pyproject.toml` (measured Windows baseline 76.96%); every CI pytest step
carries `--timeout=120` with a pinned exception set. DP-14 slice 2 done
(items 5–6, same date): mypy is now an exit-code gate — the repo-wide
command dropped `--no-error-summary` (no error-count ratchet; zero errors
under the existing flag set is the whole contract) and a new strict-island
gate covers the typed core (`src/core/messaging`,
`src/core/orchestration/pipeline`, `src/core/security/redaction.py`) with
untyped-defs, strict-equality, warn-return-any, no-implicit-reexport and
warn-unused-ignores; all 19 island errors fixed in-slice. A scoped
`ruff check src tui --select=B,ASYNC,S` exit-code gate was added: every
B/ASYNC violation resolved (74 ruff auto-fixes + 30 manual fixes), 44
cheap-S sites dispositioned per-site (3 real fixes — S324
`usedforsecurity=False`, S608 snapshot-table allowlist ×2 — and 41
justified `# noqa`s), and the deferred legacy inventory frozen in
`pyproject.toml` per-file-ignores (S110/S112: 770 sites/176 files by glob;
S603/S607: 56 sites/23 files enumerated per file) with pin tests freezing
the command and the inventory. DP-14 slice 3 done (item 7, same date):
the known Windows timing flake `test_restart_search_fork_resume_and_delete`
is quarantined behind an expiry gate instead of being weakened or
lengthened — `pytest.ini` registers the `quarantine` marker, every marker
must carry a non-empty `expires=`/`reason=` pair, and a `tests/conftest.py`
hook fails every pytest run (even runs that deselect the marker) on a
missing, malformed, expired or over-long-window (120-day cap) marker; the
four CI `-m`-filtered pytest steps and the AGENTS.md/README/TASKLIST gate
commands exclude quarantine explicitly. Six named pins freeze the
registry, window cap, frozen inventory, helper behavior and the
CI/doc filter rule. A second documented load flake (`test_copilot_cancel_and_disconnect_retry`) joined the same inventory through the pin's designed two-file update path after failing under load during attribution runs. DP-14 slice 4 done
(item 9, 2026-12-24): CI secret scanning landed — a `secret-scan` job
scans the full git history with gitleaks v8.30.1 (version-pinned,
sha256-verified release artifact; `fetch-depth: 0`; git mode; `--redact`;
explicit `--exit-code 1`); `.gitleaks.toml` extends the default ruleset
and carries 30 path-AND-shape-scoped allowlist entries (`condition =
"and"`) derived from a triaged full-history (685 commits, 61 findings)
and clean-tree scan — synthetic test fixtures, redaction detection code,
indexer digests, a doc example token; the config-verified history scan
reports zero leaks. Five named pins freeze the config shape (non-vacuous,
no blanket suppression), the frozen path inventory, per-path honesty
(live entries exist in the checkout; a frozen historical set keeps the
renamed/deleted-file and gitignored-runtime entries the history scan
still needs), the CI job wiring (pinned version + sha256, git mode,
redaction, exit code) and the README/AGENTS.md mentions. DP-14 slice 5
done (item 8, 2026-12-24): `.pre-commit-config.yaml` pins
ruff-pre-commit v0.12.0 (three hooks mirroring the CI quality-job ruff
gates; the rev-equality with the dev-dependency ruff is pin-enforced)
and pre-commit-hooks v6.0.0 hygiene (trailing whitespace preserving
Markdown hard breaks, end-of-file fixer, YAML/TOML validity);
`pre-commit>=4.0,<5.0` joins the dev extra; two named pins freeze the
repo/rev/hook-arg contracts and the dev-dep + doc mentions; the first
`--all-files` run intentionally normalized EOF whitespace across 68
files (verified whitespace-only against HEAD). DP-14 slice 6 done
(item 10, 2026-12-24): `scripts/gates.py` is now the single gate entry
point — canonical command table (3 ruff + 2 mypy + pytest over the five
offline suites with the CI unit-job marker filter), frozen by three new
pins; the CI quality job calls it for lint/type steps; AGENTS.md/README/
TASKLIST point at it; five doc-command pins retargeted to the table;
the recorded command drift is resolved. DP-14 complete — all ten
items closed.
DE26 Phase-1 complete (2026-12-24, the first three prioritized fixes from
the 2026-12-24 deep audit §14 — `audit/2026-12-24-full-engineering-audit.md`,
committed with this remediation per the FU23/SEC23 precedent; each fix has a
named regression test): DE26-6 (High) — `write_file` now writes content
verbatim (`newline=""`) instead of translating through `os.linesep` whenever
the preview gate is off (the default): CRLF content can no longer corrupt
into `"\r\r\n"` on Windows, and disk == pre-write diff receipt == model
input on every platform (pin:
`test_write_file_preserves_crlf_content_verbatim`; `os.linesep` patched so
the regression is caught on any host). DE26-7 (Medium) — `INVALIDATING_TOOLS`
is derived from `MODIFYING_TOOLS` + shell/run_tests names with a documented
`manage_todo` exemption, so `lsp_rename` — the only registered mutating tool
that was missing — and any future mutating tool can no longer skip dedup
invalidation, `debt.record_mutation()`, `persist_step_mutation()` and
rollback post-state; the `ReadDedupCache` docstring over-promise is
corrected (pins:
`test_lsp_rename_invalidates_dedup_cache_and_bumps_validation_debt`,
`test_every_registered_mutating_tool_invalidates_read_cache` — a registry
drift guard for the FU23-M13 ghost-name class). DE26-10 (Medium) — the TUI
`_RedactingFilter` now renders `getMessage()` eagerly and redacts the whole
rendered string (non-string args such as exception objects included) and
pre-renders `record.exc_text` from any `exc_info` form, so
`logger.exception()` tracebacks are redacted before the Formatter appends
them; fail-closed suppresses tracebacks too; the stdlib→GUILogger bridge
was checked and is unaffected (pins:
`test_redacting_filter_redacts_exc_info_traceback`,
`test_redacting_filter_redacts_msg_and_args_forms`,
`test_agent_tui_log_file_and_memory_redact_secrets` end-to-end
`logger.exception()` case). Full canonical gate (`scripts/gates.py`) on the
remediated tree: all six gates passed; pytest **5,672 passed / 68 skipped /
55 deselected / 3 subtests** (baseline 5,668/68/55/3 + the 4 new pins; two
consecutive clean runs, 696.35 s / 675.98 s). One timing `F` at ~99% of the
first (timeout-aborted) gate run did not reproduce in either clean run —
recorded per the DP-10b convention, not weakened. DE26 Phase 2+ items remain
open (audit §14); the macOS platform-smoke CI timeout fix remains deferred.
DP-13j remains blocked pending live-provider authorization.
DE26/FU23 Phase-2 complete (2026-12-24–25, audit §14 items 4–12 — the
robustness phase, FU23 carry-overs first; each fix has a named
regression test): FU23-H3 — a single per-process session-id resolver
(`src/core/memory/session_ids.py`) unifies the three divergent fallback
vocabularies; id-less contexts get a random `session-<12 hex>` id with
one WARNING per context instead of shared `"default"`/`session-0`
buckets (commit `ad329cb`). FU23-H4 — session-boundary frozen-memory
refresh (`refresh_frozen_memory()`, fail-safe) plus `_render_snapshot`
truncation to the declared 2,200-char limit (commit `90bb52d`).
FU23-H5 — per-block prompt-token ceilings via the shared
`truncate_text_to_max_tokens`, a 1,024-token conversation-quota floor,
and a loud quota-zero drop WARNING (commit `4450518`). DE26-4 +
FU23-M3 (system-drop half) — `token_budget._estimate_tokens` delegates
to the shared `estimate_message_tokens` (tool_calls counted,
None-content safe); the system message is never droppable in
`_plan_truncation` (warn + break; overflow reaches the provider loudly)
(commit `5b1fce7`; test-only companion `7ea628f` stabilized two
click→focus assertions in `test_tui_menu_focus.py` — a Textual load
flake, not an audit item). DE26-2 — the selective-rollback journal
prune honors its persistence receipt (False → in-memory journal
reverts to the full set + WARNING), and the adjacent unlink-swallow
branch restores the popped entry on failure (commit `a0dd223`).
FU23-M5 — provider error taxonomy at the orchestration boundary:
permanent config/auth/billing failures ({400, 401, 402, 403, 422} +
`no_model_configured`; 404 and 429 deliberately transient) leave
circuit breakers untouched with a WARNING and abort the same-provider
model fallback; the cross-provider chain still tries candidates but no
longer poisons their breakers (commit `165ebcb`). DE26-9 — stdio MCP
redaction parity with the HTTP/SSE/WS siblings at all four sites
(call_tool error, JSON-RPC error redacted at source, non-JSON stdout
debug log redact-then-truncate, stderr log) (commit `86a6c71`).
FU23-M12 + FU23-M11 + DE26-11 — provider-config boundary trio:
`adapters/openai_adapter.py` aliases the OpenAI-compatible adapter so
the bundled `"type": "openai"` entry resolves and instantiates
end-to-end; `tui _provider_payload` routes through `load_providers_file`
(documented empty-list contract); the integration conftest parses via
the canonical schema boundary with a testable `_apply_provider_env`.
Gate verification additionally exposed a cross-suite leak in the same
conftest: the session-scoped autouse fixture patched the process-wide
ProviderManager with restore only at session end (leaking the temp
config into the acceptance/e2e phases) and the now-live sessionstart
env population persisted session-wide; fixed with a function-scoped
fixture plus env record/restore at sessionfinish (commit `30558bb`).
DE26-3 — checkpoint saver routes writes through the shared
`atomic_write_text` (mkstemp + fsync + bounded-retry replace,
single-line format preserved) and corrupt/stateless checkpoints
WARNING instead of silently degrading to "no checkpoint" (commit
`ba8e9f4`). Test-only companion `787f310` hardened the git-revert e2e
fixture (gitignore `.codingAgent/` so `git stash --include-untracked`
cannot hit the locked SQLite session.db on Windows; is_file() guard on
the revert wait predicate) after two consecutive gate runs failed on
different e2e tests that both passed isolated reruns — timing/lock
flakes, not regressions. Full canonical gate (`scripts/gates.py`)
green on every remediated tree; pytest baselines progressed
5,672 → 5,683 → 5,688 → 5,694 → 5,699 → 5,713 → 5,725 → 5,728
(constant 68/55/3 skips/deselections). CI verified per push via the
GitHub API — all jobs green including macOS platform-smoke (the
runner-capacity cancellation of earlier runs did not reproduce); the
macOS CI timeout fix itself remains deferred. Evidence: the
audit-report addendum ("Remediation addendum — DE26/FU23 Phase 2" in
`audit/2026-12-24-full-engineering-audit.md`). DE26 Phase 3+ items
remain open (audit §14).

Local-engine consolidation complete (2026-12-25, user-directed removal;
not an audit §14 item, but it resolves two of them — DE26-1 and
FU23-L15): ollama and lm_studio are fully removed — 9 adapter modules
(2,328 LOC incl. the `_ollama_format`/`_ollama_discovery` helpers),
bundled catalog entries, 14 files under `tests/` (~2.0k LOC: dedicated
adapter tests, the live-ollama acceptance trio, `test_crud_lm_studio.py`
e2e, the integration http_retry helper, the models-probe script) plus
`scripts/lmstudio_diagnostic.py`, the doctor/local-setup/autotune/TUI/
env plumbing, and the `lmstudio`/`ollama` pytest markers — and the
remaining local engines (basalt, strata, mlx_lm, llama_server, LiteLLM)
are consolidated onto the single generic OpenAI-compatible adapter:
adapter modules deleted, bundled entries retyped to `openai_compat`
(names, base URLs, models, flags survive; basalt stays the active
default), `BASALT_*`/`STRATA_*`/... env loading absorbed generically
(`apply_local_env_overrides`: entry field wins, env fills absent
fields, keyed on the canonical name), `discover_*` helpers retired
with their test-only consumers (production probing lives in
`local_runtime_autotune` + `local_setup` generic `/v1/models`). One
atomic commit: intermediate states fail the gates, and the gates.py
filter pins must share the commit with the filter change (`not
real_llm and not strata and not basalt and not quarantine`). TUI
provider identity is keyed name-first (matching the backend
`canonical_provider(name or type)`) so the five retyped entries keep
distinct ids instead of collapsing onto `openai_compat` (pin:
`test_settings_store_provider_id_is_name_first_for_consolidated_engines`).
Consolidation pins: `tests/unit/test_local_engine_consolidation_pins.py`
(6 groups: bundled-catalog shape, retyped-entry resolution +
instantiation, deleted modules stay deleted, family preservation via
both lookup paths, generic env absorption, removed-alias canonical-name
fall-through). Documented losses: engine-native payload hints (ollama
`options.num_ctx`, mlx `kv_bits`/`max_kv_size`, llama_server
`cache_prompt`/`id_slot` + `/props` n_ctx probe), lm_studio `/api/v0`
TTL context probe + short-name resolution, litellm `model_tier`
property (no production reader) + UserPrefs key load (generic
`LITELLM_API_KEY` absorption covers it), ollama native-stream usage
counters, `MLX_BASE_URL`/`MLX_MODEL` env variants (entry name is
`mlx_lm` → `MLX_LM_*` only), llama-server/mlx default loopback API
keys. Bench scripts untouched (self-contained dev tools, zero adapter
imports). Doc surface updated in the same commit: SPEC:189 now cites
the canonical four-exclusion filter — resolving DE26-1 and reversing
the `fd38a62` leave-alone decision (the `lmstudio`/`ollama` markers it
enumerated no longer exist); the README adapter list names
Basalt/Strata/LiteLLM — resolving FU23-L15 (worsened); AGENTS/
pyproject/TASKLIST filter + description strings updated in lockstep.
The first full-gate run caught two retarget corrections folded into
this commit: the orchestrator-telemetry test no longer
`importlib.reload`s the shared `openai_compat_adapter` module (the
reload orphans the `openai_adapter` re-exported aliases and breaks
class-identity comparisons in later tests of the same process; plain
import + monkeypatch suffices), and the runtime-interruption
generator case re-triggers with an error chunk — the generic contract
treats clean generator exhaustion as success (pinned), the `done:true`
terminal died with the native-ollama branch. Full canonical gate
(`scripts/gates.py`) green on the consolidated tree: pytest **5,660
passed / 68 skipped / 44 deselected** (baseline 5,728/68/55; the
−68 passed / −11 deselected shift is the deleted ollama/lm_studio/
local-engine test files and D-blocks minus the new consolidation
pins). Evidence: audit addendum ("Remediation addendum — local-engine
consolidation" in `audit/2026-12-24-full-engineering-audit.md`).

Wire-visible session attribution complete (2026-12-25, user-directed
feature — not an audit item; schema inspected from the shipped OpenCode
CLI bundle on this machine: `ses_`-prefixed minting, prefix/length/
no-whitespace validation, `X-Session-Id`/`x-session-affinity` headers).
CodingAgent sessions now carry a wire-visible id so multiple concurrent
instances are attributable in provider logs: new
`src/core/inference/wire_session.py` (`cas_`-prefixed sanitized token,
64-char cap, whitespace rejected, charset-stripped); `call_model`
derives the token from the per-call `session_id` (already threaded from
`orch._current_task_id` by the frontier helper every turn) and injects
it into the dispatched kwargs so it survives fallback re-dispatch; the
generic adapter sends an `X-Session-Id` header whenever a token is
present and a top-level `session_id` payload field only for entries
that opt in (`wireSessionId` option ↔ internal `wire_session_id`,
schema map + `instantiate_adapter` conditional kwarg; fail-closed
strip otherwise; strict-signature adapters unaffected when unset).
Basalt is the only bundled opt-in — its monitor retains request bodies
but not headers, and extra top-level field retention was verified live
(probe: HTTP 200, `"session_id"` retained verbatim in the monitor
input). Pins: `tests/unit/test_wire_session_id.py` (token schema,
adapter gate fail-closed + header channel, call_model injection incl.
fallback survival + stickiness/isolation, frontier per-turn source,
config/schema/factory wiring).

[Implementation cards](#implementation-cards) ·
[Audit crosswalk](#prior-finding-reconciliation) ·
[Validation commands](#release-and-validation-gate)

## Authority and completion rule

[SPEC](SPEC.md) and live code/tests remain authoritative. The
[December 13 review](audit/2026-12-13-remediation-review.md) reassesses the
[December 12 audit](audit/2026-12-12-full-stack-and-tui-audit.md).
[Earlier audits and measurements](README.md) are dated evidence.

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
| DP-2 / P0 / complete | Owner-scoped gate cancellation. `approval_gate.py`, `_bridge_subscriptions.py`. | Two mounted apps, task transition, Bash/tool gates, exact session/digest approval and denial; CI `af1c16f` | Medium / prevents cross-session interference |
| DP-3 / P0 / complete | Shared shutdown deadline and cooperative cancellation. Bridge, app unmount and orchestrator lifecycle. | Pilot closes during slow model/tool/verification; settlement, single cleanup and POSIX child exit; CI `af1c16f` | High / reliable cancel/exit |
| DP-4 / P1 / complete | Explicit mock/dev selection and unavailable production state implemented in `core_bridge.py`, `app.py`. | Mounted tests cover import, bus, loop and bootstrap failures, normal startup and explicit mock. [CI 49052429634](https://github.com/tann200/CodingAgent/actions/runs/49052429634) passed on `55fbc8a`; 5,040 local passes, 5,038 clean-checkout passes. | Medium / truthful startup |
| DP-5 / P1 / partial | Polyglot verifier/driver alignment and bounded diagnostics. `verification_node.py`, `_verification_formatters.py`, validation authority, `tests/exercises`. | Scripted CLI and Pilot Node cases pass; real TS/Go toolchains and matching hosted evidence outstanding. No paid rerun. | High / meaningful cross-stack completion |
| DP-13 / P1 / partial | [TUI functional completeness and reliability](#dp-13--tui-functional-completeness-and-reliability). Python/Textual, scheduled before DP-6. 13a–d passed CI; 13e–g locally verified. | Inventory every advertised interaction; verify rendered results, backend state, persistence and recovery. Offline gate 13a–h; terminal and authorized provider evidence 13i–j. | High / confidence in everyday workflows |
| DP-6 / P1 / complete | Durable action/step/revision/evidence/snapshot disposition in canonical SQLite. Requires DP-13 offline gate and settlement stability. | Crash before/after edit, check, commit and rollback; restart does not reuse stale receipts or lose residual state; private mode remains in memory. **Done**: schema v5 + `DurableStateManager`/`InMemoryDurableState` wired into dispatch/verification/finalize (`2d36c9e`, in-process crash tests); cross-process durability closed with real OS-process kills (`os._exit(137)`) at six boundaries — `tests/integration/test_dp6_cross_process_crash.py` (7 tests: open disposition after pre-edit kill; revision recorded + stale evidence rejected after post-edit kill; evidence invalidated by disk change; committed settlement survives; rolled-back file restored; `rollback_failed` retains redacted residual; private mode leaves no `*.db`/WAL/snapshot). Durable writes commit per call, so process death recovers via SQLite WAL replay. Declared residual: a kill between the snapshot journal delete and the SQLite settlement leaves the step unsettled with a missing preimage, which fails closed as `rollback_failed` (not fixed). | High / trustworthy resume |
| DP-7 / P1 / complete | Revision-aware revert and mutation journaling scope. Rollback manager, bridge services, `/revert`. After DP-6. | Residuals closed: patch/rename/delete mutation journaling covered by preview-confirmation accepts (`test_phase_a_preview_and_ask_user.py`); post-commit undo delegated to git — `git_commit` captures no preimage (boundary test `test_git_commit_creates_no_rollback_preimage`; ARCHITECTURE/README updated); full Pilot conflict-preview journey (`test_tui_pilot_slash_revert_conflict_preview_journey`: refusal leaves changed target, `--force` restores). Durable SQLite disposition closed under DP-6 (complete). | High / safer recovery |
| DP-8 / P2 / complete | Retrieval freshness/quality and valid cold/warm measurements. Repo index, LSP, `repo_context.py`, `measure_context_overhead.py`. | DP-8a first slice done (deterministic mixed-language measurement + rename/delete/read-before-write regression coverage). DP-8 freshness slice done: every LSP pull query re-syncs an externally edited open document and closes one deleted externally (`tests/unit/test_dp8_lsp_freshness.py`, 7 tests incl. cross-directory rename pruning and external rename/delete reaching repo context); `_compute_workspace_revision` single-stats and hashes deterministically; real-workspace overhead re-measured 2026-12-17, recall 1.0, p95 comparable to the DP-8a run ([measurement](measurements/2026-12-17-context-overhead-real-workspace-dp8.md)). Declared residuals: sync cache read can lag an external edit until the next pull query; mtime-granularity blind spot (same-tick same-size edit); no file watcher | Medium / repo-aware reliability |
| DP-9 / P2 / open | Cohesive TUI approval/settings controllers and runtime profiling. Keep Textual/AgentBridge, no line-count rewrite. | Preserve message decorators, receipt identity, deny feedback, always restrictions, save failure/retry, focus/resize; before/after mount/RSS/chunk/long-chat measurements | Medium / lower regression risk and measured weight |
| DP-10 / P1 / open | Revalidate inherited findings not covered by a current named receipt, including trace/receipt classifier consolidation and test/global-state isolation | Maintain the crosswalk below; fault tests for scenario autonomy restoration, streaming usage, bounded recovery counters, redaction sinks, shell aliases and session state. No “DONE” from an old addendum alone. DP-10a revalidated seven items (`5a9cd40`…`a78183d`); DP-10b platform-honest Windows test guards done; DP-10c mapped the four classifier layers and pinned cause/disposition parity (`tests/unit/test_dp10_classifier_dispositions.py`) — consolidation decided against (disjoint value spaces, receipt is the single disposition source); DP-10d revalidated the Nov 28 `CRIT-01`–`CRIT-09` family item-by-item — all nine fixed and named-test pinned with residuals recorded; DP-10e revalidated the Nov 28 `SEC-01`–`SEC-16` family — twelve fixed and pinned, two stale, `SEC-03`/`SEC-16` residuals fixed in-slice with new named tests; DP-10f revalidated the Nov 28 follow-up `CRIT-1/2` + `HIGH-1`–`HIGH-6` + `MED-1`–`MED-5` + `LOW-1/2` family — eleven fixed or stale and pinned, residuals scoped to DP-8/11/12 (docs-only slice); DP-10g revalidated the Nov 28 full audit §5–13 inline findings — eight real residuals fixed in-slice with named pins (ORDER BY tiebreaks, compactor cap + redaction, MessageManager, eval CLI, distiller, `validate_args`, grep fallback), scoped/policy residuals and carried-forward clauses recorded in the DP-10g evidence block; DP-10h revalidated the Nov 16 `ARCH-C1`–`C13` + `SEC-H1`–`H16` family — 26 fixed and named-test pinned, 3 stale-retired with subsystems deleted, two test-only gaps fixed in-slice (SEC-H13 allowlist strictness, ARCH-C4 `list_dir` items), no production code change; DP-10i revalidated the Oct 9 `SPEC-01`–`SPEC-20` family item-by-item — 13 fixed and pinned by current named tests, 4 fixed with current source receipts (October-era tests replaced or subsystems restructured: SPEC-02/13/17/18), 3 stale-retired with their subsystems (SPEC-11 batch/subagent `4072c98e`; SPEC-15/16 server `3207028`), two vector_store sub-items stale-retired; residuals: SPEC-02 `(allow default)` base (DP-10h, DP-11 scope) and the SPEC-18 end-to-end role-wiring named test (source receipts cited); focused gate 364 passed / 7 skipped across 35 files; DP-10j revalidated the Nov 3 + Nov 9 tools/TUI audits and remediation roadmaps item-by-item — 31 mechanisms pinned by current named tests (three test-only gaps fixed in-slice with new named tests: SPEC-P2.4 denial-feedback routing, dispatch running-loop protection, TOOL-H1 bwrap mount isolation), 4 fixed with current source receipts and recorded as residuals (worktree rebind, role-tool fallback, undo surface superseded, revert safety partial — TUI window), 2 scoped residuals (TS end-to-end suite → DP-5, revert safety-branch → DP-9); focused gate 245 passed / 7 skipped across 38 files; no production code change; DP-10k revalidated the Nov 16 full-audit prose observations (§5–§13, 47 items) — 26 fixed (2 new named pins), 10 stale-retired with deletion receipts, 5 superseded, 6 partially fixed with recorded residuals, 6 TUI-window halves, per-item detail in the DP-10k evidence block; DP-10l revalidated the Dec 7 audit's ID-tagged critical findings (28 IDs, frozen on `df79080`) — 26 fixed with per-family pin-sweep coverage, 2 (P-C2/P-C3) partially fixed with recorded residuals, per-ID detail in the DP-10l evidence block; DP-10m revalidated the Dec 7 audit's §4–§13 deep red-team and prose findings (71 IDs + 7 cross-references) — 44 fixed, 15 partially fixed with recorded residuals, 8 left open under DP-10, per-ID detail in the DP-10m evidence block; remaining unmatched dated findings stay open | High / prevents lost audit debt |
| DP-11 / P2 / blocked, B1 deferred | Real Windows/WSL2 policy+capability parity and process-tree cleanup; native Windows confinement decision. Linux/macOS lanes on appropriate hosts. | Actual filesystem/network/process denials; WSL version probe is insufficient; OS evidence recorded separately; never relax sandbox to turn skips green | High / platform assurance |
| DP-12 / P2 / blocked on prerequisites | Broader authorized provider/transport runs, current NVIDIA comparable-model run, held-out equal-context peer evaluation and five-user onboarding study | Exact artifacts/models/settings, verification and residual disk state; external MCP/web authorization; no readiness/cache-speed inference from one smoke | High / external validity |
| DP-14 / P2 / complete | Quality-gate hardening from the 2026-12-23 ten-item gap analysis: the gates' own constants were loose (raising a ratchet ceiling, the xfail budget or adding skips was a one-line edit no test noticed). Pin the constants, add a skip budget beside the xfail gate, set a coverage floor, enforce pytest-timeout in CI. `.github/workflows/ci.yml`, `scripts/check_test_budget.py`, `tests/unit/test_quality_gate_pins.py`, `pyproject.toml`, `pytest.ini`, `tests/conftest.py`, `.gitleaks.toml`, `.pre-commit-config.yaml`, `scripts/gates.py`. Slice 1 = quick wins (items 1–4), done; slice 2 = items 5–6 (mypy strict island + exit-code gate, scoped ruff B/ASYNC/S gate), done; slice 3 = item 7 (flake quarantine with expiry gate), done; slice 4 = item 9 (CI secret scanning: version-pinned gitleaks full-history scan + path-AND-shape-scoped `.gitleaks.toml`), done; slice 5 = item 8 (pre-commit config: pinned ruff gate hooks + hygiene hooks), done; slice 6 = item 10 (single `scripts/gates.py` gate entry point), done. | `tests/unit/test_quality_gate_pins.py` (33 pins) covers the ceilings dict, default limits, `_MAX_XFAIL=10`/`_MAX_SKIP=56`, coverage floor 75, per-step `--timeout` structure with a pinned exception set, budget parser/gate behavior, the mypy island flag set + island-path coverage, the scoped ruff command + frozen S-rule deferral inventory, and the quarantine marker registry/window cap/inventory, expiry-helper boundary behavior and the CI/doc filter rule, the gitleaks config shape (non-vacuous, every allowlist path-AND-shape scoped), frozen allowlist path inventory, per-path honesty (live vs frozen historical), the secret-scan CI job wiring and the doc mentions, the pre-commit repo/rev/hook contracts and dev-dep/docs, the gates.py command table + CI quality-job wiring + doc pointers; budget CLI verified both directions; full offline gate + ruff/mypy per slice. All ten items done — slice 6 closed item 10 (single `scripts/gates.py` gate entry point; the recorded command drift resolved). | Medium / gate constants become enforced ratchets |

**DP-0 evidence:** consolidation commit
`5552360a4ebf6136c1e677fe71ee0e9176d2d261` passed the final local offline gate
(**4,999 passed, 7 skipped, 28 deselected, 3 subtests passed**), Ruff/F821,
mypy, installed-wheel smoke and hosted CI
[run 49000143408](https://github.com/tann200/CodingAgent/actions/runs/49000143408).
Every required hosted job succeeded; the optional live-provider job was skipped
by workflow condition. The recorded Google matrix below remains separate.

The first Google matrix is now recorded: **2 passed, 6 failed, 4 skipped**.
Only Python headless cases passed; all TUI cases timed out and Node headless
cases exited 1. [Analysis](measurements/2026-12-12-google-cli-tui-exercises.md).
DP-5/10 must improve diagnostics and explicit test-command approval before
meaningful parity claims; these failures remain open, not hidden by CI markers.

**DP-1 evidence:** commit `0530f25e0c7c98c83f483617d84a0e382eb26c12` added
`unregister_config_reload_handlers()` so `Orchestrator.close()` removes its
config reload callback from the shared ConfigReloader singleton. Callbacks
entering after close reject work; see DP-3a for already-running callbacks.
Callbacks use weakrefs so the ConfigReloader does not prevent GC of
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

**December 13 correction:** `0530f25` covered the registry and orchestrator,
but bridge cleanup still cancelled all gates. `6a1597b` added scoped bridge
cleanup, bridge publish guards and per-resource waits. `d0bd771` added
startup tests only. See the [review ledger](audit/2026-12-13-remediation-review.md)
for source and CI attribution. `2d59053` subsequently committed the local
bridge startup changes and shutdown test edits. The following local changes
supersede the session-only cleanup approach.

### Lifecycle implementation evidence

Commit `af1c16f` passed all 11 required jobs in
[CI 49051588782](https://github.com/tann200/CodingAgent/actions/runs/49051588782).
The optional live-provider job was skipped.
Normal and fresh-HOME offline suites each finished with **5,037 passed,
7 skipped, 28 deselected, 3 subtests passed**. Ruff, isolated F821, mypy
and `git diff --check` passed.
The [review addendum](audit/2026-12-13-remediation-review.md#implementation-follow-up)
records scope and remaining limitations.

| Card | Local regression evidence | Result |
| --- | --- | --- |
| DP-2a | `test_tui_approval_dispatch_e2e.py::test_approval_ownership_scoped_to_session` | Both apps mounted; A quit after task change, B resolved once via keyboard. |
| DP-3a | `test_orchestrator_config_reload_hooks.py::test_close_during_staging_and_provider_io` | Closed owner cannot swap staged registry or publish after provider return; B reloads. |
| DP-3b | `test_dp3_bounded_shutdown.py::test_shared_deadline_continues_after_failure` and `test_close_marks_closed_before_slow_steps` | Zero and short budgets, two blocked executors, failing stop and diminishing remaining waits. |
| DP-3c | `test_tui_shutdown_e2e.py::test_quit_during_turn` and `test_shutdown_reaps_registered_process` | Scripted model, delayed edit dispatch, blocked verifier, rollback failure and real POSIX process exit. |
| DP-3d | `test_tui_shutdown_e2e.py::test_single_responsive_shutdown` and `test_expired_ui_deadline_does_not_restart_cleanup` | Heartbeat during blocked cleanup, repeated quit, direct unmount, persistence and deadline cases. |

### Dependency order

DP-0 → DP-1/2 → DP-3; DP-4 may proceed alongside ownership fixes.
DP-5, DP-10a and DP-13a–h precede DP-6 → DP-7. DP-13 establishes the
functional baseline for DP-9 controller changes. DP-8/9 require measurements and
boundary tests, not a new framework. DP-11 remains deferred as previously
requested; it is retained, not marked fixed. DP-12 requires stable fault lanes,
appropriate hardware/toolchains, and explicit live-provider authorization.

## Autonomy enforcement tasks (AU)

Design: [autonomy-plugin-architecture](analysis/2026-12-23-autonomy-plugin-architecture.md).
Project-agnostic, quality-first unattended execution. Time and token cost are
secondary on local hardware; quality and delivery are the only success criteria.
Ticket mechanism is an opt-in plugin; core keeps plain TODO tracking.

| ID / priority / state | Scope | Acceptance | Depends on |
| --- | --- | --- | --- |
| AU-1 / P1 / done | Plugin skeleton: `src/plugins/ticketing/` package, entry point, config manifest, permission registration at load. | **Done** (night of 2027-01-01): `src/plugins/` package + `src/plugins/ticketing/` — entry point re-exports `PLUGIN_MANIFEST` and `ticket_status`; `manifest.py` is the config manifest (name/config_key/entry/version/permissions); `tools.py` carries the read-only `ticket_status` ledger tool declaring `PermissionKind.READ_FILE` at definition time (permission registration at load via `discover_module_name(origin="plugin")`). `plugin_tools` config loads the plugin; the tool appears with origin `"plugin"`; without config the ticketing surface is rejected with a clear error (`KeyError: Tool not found`). `PermissionKind` re-exported from `src.tools` (public surface — plugins never import underscore modules; the AU-4 boundary rule). The `manage_todo` seam gate (ticket dicts vs plain strings) stays with AU-3. Named tests: `tests/unit/test_plugins_ticketing_skeleton.py` (5); changed-area nets 89 passed; lint/types/four-invariant-suites green. | — |
| AU-2 / P1 / done | Schema + repair migration: move ticket schema/normalization/lenient-parse from `_todo_tickets.py` to plugin `schema.py` / `repair.py`; keep shim. | **Done** (night of 2027-01-02): schema/normalization moved to `src/plugins/ticketing/schema.py` (`normalize_ticket_step`, `assign_ticket_ids`, `validate_ticket_schema`, `TICKET_LIST_FIELDS`, `VALID_RESEARCH_MODES`); lenient parse/repair moved to `src/plugins/ticketing/repair.py` (`parse_lenient_ticket_json`, `repair_corrupted_ticket`); both self-contained at import time (the one core dependency stays a function-level lazy import). `_todo_tickets.py` keeps a PEP 562 deprecation shim (`__getattr__` + `_SHIMMED`) resolving every moved name to the plugin function — identity, not a copy — with a DeprecationWarning, plus a `TYPE_CHECKING` re-export block giving mypy the real signatures (the `__getattr__` fallback types them as bare Any and degrades at call sites). All existing tests pass via the shim unchanged; the four `src.plugins*` `_KNOWN_DEAD` entries removed — the shim's static import makes them reachable (ratchet: entries that became live must go). Named tests: `tests/unit/test_plugins_ticketing_schema.py` (6, red first); changed-area nets 127 passed; lint/types/four-invariant-suites green. | — |
| AU-3 / P1 / done | Optional import seam: `todo_tools.py` tries plugin schema import; falls back to plain-string-only mode. **Done** (2027-01-02, `feat/night-5`): the seam is a config-level `plugin_tools` check plus a function-level plugin import, living in `src/tools/_todo_tickets.py` (`ticket_schema_module` / `normalize_todo_step` / `assign_todo_ids`) because `todo_tools.py` sits at its 815-LOC ratchet cap — `todo_tools` swaps its two schema imports line-for-line (net-zero LOC). Without the plugin: plain strings work (a JSON-looking string stays verbatim — the plugin's repair vocabulary is what parses it), ticket dicts error with `plugin_tools` guidance; with the plugin: full schema including the lenient double-encoded parse. Fail-closed on an unreadable config; no circular imports (the plugin import is function-level, at call time). Unit tests both modes: `tests/unit/test_todo_tools_plugin_seam.py` (12 named tests, red-first). The six test files feeding ticket dicts to `manage_todo` (the driver world) got an autouse plugin fixture wrapping the real `config_loader.get` (other keys keep real values). The AU-2 shim stays for the CLI consumers until AU-4. | Without plugin: plain strings work, ticket dicts error. With plugin: full schema. No circular imports. Unit tests both modes. | AU-2 |
| AU-4 / P2 / done | Driver migration + CLI gate: move `ticket_loop.py` to plugin `driver.py`; `ticket-loop` subcommand gates on plugin loaded; public `read_todo(workdir)` replaces private import. **Done** (2027-01-02, `feat/night-5`): the driver moved to `src/plugins/ticketing/driver.py` (`_repo_root` parents index 2→3 — the move's classic trap, pinned); `src/cli/ticket_loop.py` is now the CLI boundary: it gates on `ticketing_plugin_enabled()` (the AU-3 config-level `plugin_tools` check — one config decides both) and re-exports the historical import paths, forwarding `spawn_fn` and other kwargs to the driver. Public read surface: `read_todo` (best-effort), `load_todo_json_strict`, `read_goal_sidecar`, the four `TODO_ARTIFACT_*` statuses and `manage_todo` are exported from `src.tools` (`__all__` included); the driver imports only that public surface. The private-import rule (AU-1's: a plugin never imports another subsystem's underscore modules) is pinned by an AST walk in `tests/unit/test_ticket_loop_driver_migration.py` — no `src.*` import path with an underscore segment, no underscore name from a public module. The inherited S603/S607 scoped-ruff deferral moved with the file (deliberate two-file edit: pyproject + `_PINNED_S603_S607_FILE_IGNORES`). ARCHITECTURE.md updated. 241 changed-area + invariant tests green; lint + both mypy gates green. | Without plugin: guidance + exit 1. With plugin: runs as before. No private cross-boundary imports. | AU-3 |
| AU-5 / P1 / done | Encoding + spawn fix: `PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1` in child env; UTF-8 reconfigure on driver stdout/stderr; spawn-env tests. | Child does not crash on cp1257 Windows. Unit test asserts env. Unblocks E2E re-run. | — |
| AU-6 / P2 / done | Evidence-driven closure: plugin `evidence.py`; driver rejects closure without artifact; per-ticket report template; summary report. **Done** (2027-01-02, `feat/night-5`): new `src/plugins/ticketing/evidence.py` (self-contained, offline) owns closure validation (`closure_error`), the per-ticket report (`render_ticket_report` → `docs/tickets/<ticket_id>-report.md`, re-rendered on every judged attempt so it always reflects the latest verdict) and the run-end summary (`render_summary_report` → `docs/tickets/summary.md`, rendered before the completion check so both outcomes carry it). Enforcement sits in the driver's decision function (`ticket_progress.judge_run`), which calls the plugin module: a ticket judged **done** while its declared `evidence` file is missing is rejected — `done=False` undoes the mark (the artifact write keeps "pending"), the failure lands in the retry prompt, and the loop re-runs the ticket under the existing attempt budget. The `evidence` field is a new optional scalar in the ticket schema (`normalize_ticket_step` preserves it; non-string errors); `_TICKET_SCHEMA` teaches it and the ticket prompt instructs writing the artifact before marking done. **Declared-only enforcement** (design decision, recorded in NIGHT-5): a ticket declaring no evidence closes as before — the planning-time norm that every ticket carries evidence is AU-7's intake slice; the report makes the status visible ("not declared") instead of silently passing. Zero churn to existing tests (their tickets declare no evidence). 247 changed-area + invariant tests green (6 named tests red-first); lint + both mypy gates green; driver at 798/800 LOC — zero headroom, the next addition splits. | Done-without-evidence rejected; evidence file must exist; report rendered. Unit tests. | AU-4 |
| AU-7 / P2 / done | Project-agnostic goal intake + planning: plugin `planning.py`; reads supplied docs; self-determines tools/additions/checks; no domain hardcoding; no mid-run questions. **Done** (2027-01-02, `feat/night-5`): new `src/plugins/ticketing/planning.py` owns the planning-prompt vocabulary — `TICKET_SCHEMA` (moved from the driver's `_TICKET_SCHEMA`, now public; the split prompt consumes it through the plugin), `PLANNING_PROMPT_RULES` (domain-agnostic rules carrying the phrases the driver/split tests pin plus the intake contract: read supplied materials — docs, specs, code — before decomposing; self-determine tools/additions/checks; quality-first criteria; no questions mid-run; block only on structural impossibility) and `build_planning_prompt` (moved from the driver, rejection-correction path preserved; the driver and the `ticket_loop` shim re-export it — identity pinned). Domain-agnosticism pinned by a forbidden-vocabulary walk (no pytest/npm/cargo/jest/pip install/game engine/typescript/webpack in the prompt). `ticket_plan.py` keeps its own split-vocabulary rules — re-splitting is a different prompt. Driver 798 → 755 LOC (headroom restored). Live half (QA-solution goal + docs, game goal + spec producing the right tickets on qwen4) is the owner-gated AU-8 run. | QA-solution goal + docs → quality tickets. Game goal + spec → engine/asset tickets. Schema-valid output. | AU-6 |
| AU-8 / P1 / open | E2E validation: full chain (goal → plan → tickets → execute → verify → evidence → done) with a project-agnostic goal; record results. | Completes without user input; all tickets have evidence; summary report; failures recorded with repair attempts. | AU-5, AU-7 |
| AU-9 / P2 / done | No-change completion classification (F-1, E2E 2026-12-23): a run whose acceptance criteria are already met by existing artifacts (`modified_file_count: 0`, verification `not_run`) must settle as `completed` with evidence, not `failed`/`rolled_back`; classify failure before status (C-1 pattern). Driver artifact-based judgment stays regardless. **Done** (2027-01-02, `feat/night-5`): the contract's O-C4 failure path now accepts the already-satisfied declaration when every named deliverable exists on disk (computed once via `_find_missing_deliverables`; a never-created file keeps the missing-hint rejection), the acceptance records `already_satisfied_by_existing_artifacts` on the verdict evidence and rides it out as `completion_evidence`, and the success receipt carries an `existing_artifacts` evidence item. Fail-closed intact: missing deliverable, unnamed task, no working dir, text-only answer, and unpaid debt all still reject (the acceptance falls through REM-02/SM-5/debt). 10 named tests; the live ticket-loop E2E (artifacts already exist → no retry consumed) stays owner-gated with the qwen4 provider. | `tests/unit/test_au9_no_change_completion.py` | — |
| AU-10 / P1 / done | Tier-differentiated grill + churn-away contract (OWNER DECISION 2026-12-25): get as much detail as the model needs, then churn away on the task. SMALL tier (9–15B): exhaustive front-load — interactive: CONTRA-filtered behavior-changing questions one at a time, each with a recommended answer (ask-when-present decision); unattended: every qualifying question pre-answered into documented assumptions — then churn silently through small focused tickets (no mid-run stalls; documented defaults; autonomy plan §1.5). MEDIUM tier: verbal clarification, leaner ceremony (leanness preserved). Goal: quality up via smaller tasks with bigger per-task success. Phase B (grill) lands first per owner ordering; feeds S1 (interactive initializer seeding per-requirement tickets) and TG-34 (completion audit over the ledger). Grounding: analysis/2026-12-25-harness-task-decomposition-comparison.md — no mainstream harness forces decomposition in default interactive mode; forcing lives in plan-mode gates, spec-driven products (Kiro), and initializer recipes (Anthropic — CA `ticket-loop` already implements it unattended, E2E-validated). **Done** (2027-01-02, `feat/night-5`): the `requirements_grill` skill ships the tier-differentiated contract (SMALL exhaustive front-load; MEDIUM leaner; unattended mode pre-answers every qualifying question into documented assumptions and churns away with no mid-run stalls — the AU-7 backbone); the small-tier deterministic trigger (TG-27 lesson: catalog-only under-fires on small tiers) detects multi-part task text (2+ list items or 2+ change verbs) and injects a compact self-contained grill contract on the trailing `<turn_state>` route (TG-9 — TG-23 ceilings green, turn-invariant for FA26-F4); `add_grill_decision` records the five-field grill schema REDACTION-PINNED at the sink (schema v6 `details_json` column + migration; the legacy `decision` column carries the chosen answer — backward-compatible projection; JSONL export/import round-trips the fields). 14 named tests; live unattended grill E2E stays owner-gated (AU-8 family). | `requirements_grill.md` skill (agent-brain) + `.codingAgent/decisions.json` (question/answer/rationale/assumed-defaults/open-risks; REDACTION-PINNED — session-store artifact, secrets never enter) + unattended pre-answer contract + small-tier deterministic trigger (TG-27 lesson: catalog-only under-fires on small tiers; trigger rides the trailing `<turn_state>` route, TG-9/TG-23 ceilings stay green). Named tests: decisions schema + redaction; unattended grill never asks; trigger fires on multi-part prompts and no-ops on single-focus; tier ceilings green. `submit_plan_for_review` stays reserved — grill output lands in ticket `acceptance_criteria` + `verify`. | Phase B of analysis/2026-12-22-long-horizon-autonomy-plan.md; interacts TG-27, TG-34, AU-6, AU-7 |
| AU-11 / P2 / done | Shim-consumer migration (AU-2 follow-up): the last production consumer of the `_todo_tickets` PEP 562 shim — `src/cli/ticket_plan.py`'s `validate_ticket_schema` import — moves to the plugin surface (`src.plugins.ticketing.schema`), closing the AU-2 deferral note ("the shim stays for CLI consumers until AU-4"; AU-4 closed). **Done** (2027-01-02, `feat/night-5`): identity-preserving swap (the shim resolves to the same plugin function — behavior unchanged); the incidental shim import in `test_ticket_loop_driver.py` migrates with it; the shim itself stays for external/test consumers, pinned by AU-2's `pytest.warns` identity/deprecation tests. `ticket_loop.py`/`ticket_progress.py` import native names only (the deferral note's ticket_loop mention was stale). Named tests: warning-capture reload pin + repo-wide AST scan (no src/tui module imports a moved name). | `tests/unit/test_au11_shim_consumer_migration.py` | AU-2, AU-4 |

Dependency order: AU-5 done (2026-12-23; E2E-validated). AU-1→2→3→4 is the
plugin chain. AU-6→7→8 is quality enforcement. AU-9 is independent (engine
status classification; surfaced by the 2026-12-23 E2E run). AU-10 is the
owner's tier-differentiated grill contract (2026-12-25); per owner ordering
the Phase B grill lands before the plugin chain continues, and AU-6/AU-7's
evidence-driven closure and no-mid-run-questions contracts are its
unattended-mode enforcement backbone.

## Control plane tasks (CP) — side goal

Design: [control-plane-feasibility](analysis/2026-12-23-control-plane-feasibility.md).
Chat + ticket-driven local taskboard (Bolt-style, localhost, single-user).
Side goal: never blocks the AU/E2E primary sequence. The security checklist in
the design doc §7 is non-negotiable for every CP task; each item needs a
focused test. Owner scope (2026-12-23): local-only (loopback, no external
networking); web preview pane and Docker packaging deferred post-MVP;
whole-system security review/hardening scheduled with CP-4/CP-5 — engine E2E
runs first. Owner context (2026-12-23): do not reintroduce multi-tier memory
systems — the vector-store tier was dropped in `3207028` after documented
failures (no-op search, dimension corruption); CP persistence stays the
minimal file-based artifacts (tickets, sidecar, ledger).

| ID / priority / state | Scope | Acceptance | Depends on |
| --- | --- | --- | --- |
| CP-1 / P2 / open | Sidecar spike under `tools/control_plane/` (outside `src/`): loopback HTTP server with token auth driving headless CLI subprocesses; `POST /goal`, `GET /board` read-model over `.codingAgent/` artifacts; throwaway workspaces only; zero `src/` changes. | Demo: goal → run → board shows tickets/status; binds 127.0.0.1 only; every endpoint requires token; no engine files touched. | — |
| CP-2 / P2 / open | Approval bridge: pending permission requests surfaced (`GET /approvals`) and replied (`POST /approvals/{id}`), bound to a non-empty session id + request digest (checklist §7.3). | TUI-only approval no longer blocks board-driven runs; empty/unknown session reply rejected fail-closed; focused test. | CP-1 |
| CP-3 / P2 / open | Board read-model + event stream: aggregate todo/ledger/trace/artifacts into `GET /board`; SSE with resync-after-drop; single-writer lock per board (§7.6). | Concurrent UI + driver never corrupt `todo.json`; event stream updates without polling; snapshot reads race-free; lock test. | CP-1 |
| CP-4 / P2 / open | SPEC.md revision + native-server decision gate: draft the SPEC change for a minimal in-repo server; remediation plan mapping each checklist §7 item to a test; schedule audit re-review. | SPEC revision drafted with security mapping; owner approval recorded; re-review scheduled before any CP-5 merge. | CP-1, CP-2, CP-3 |
| CP-5 / P3 / open | Native minimal server (Path A) on the typed bus: loopback-first, token auth, board + chat + approvals; every §7 checklist item covered by a focused test. | All §7 tests green; ruff/mypy clean; in-repo demo: chat → ticket → run → artifact. | CP-4 |
| CP-6 / P3 / open | UI polish: static HTML page (no in-repo build toolchain) — chat pane, board pane, diff/artifact view; CSP; untrusted-output rendering (§7.9). | Page covers the full MVP flow; XSS-safe rendering test; engine output rendered as text only. | CP-3 |

Dependency order: CP-1 → CP-2/CP-3 → CP-4 → CP-5; CP-6 after CP-3. CP runs
alongside, never ahead of, the primary AU/E2E sequence.

### App, chat first (proposed 2026-12-26)

Specification: [app-spec](analysis/2026-12-26-app-spec.md). **Draft: do not start.** If the owner approves
it, APP-0 to APP-8 there replace CP-1 to CP-6. The security checklist stays binding. APP-1 needs FA26-21.
If the headless plan below is approved, HL-4 replaces APP-1 and HL-5 replaces APP-2.

## Pack tasks (PK)

Plan, rules and tickets: [packs plan](plans/packs/PLAN.md). Not while a benchmark runs.

| ID / priority / state | Scope | Test | Depends on |
| --- | --- | --- | --- |
| PK-1 / P0 / done | Stage A: Go and Rust checks work on Windows. — DELIVERED on `feat/picture-files-and-checks`: user setting `"sandbox": "optional"` (replaces the planned `checks_without_sandbox`), read only from the user file; the failure now carries the output. Rust already worked; standalone Node and TypeScript checks profit as well. See FA26-57. | `tests/unit/test_checks_without_sandbox.py` | — |
| PK-2 / P1 / done | Stage A: The pack file and its loader. — DELIVERED on `feat/packs`, reviewed on `feat/fewer-turns`: hard links (uv) and a linked home folder are read; only name, description and patterns are required. | `tests/unit/test_pack_file.py` | — |
| PK-3 / P1 / done | Stage A: Find the packs of a project. — DELIVERED on `feat/packs`, reviewed on `feat/fewer-turns`: files managed by OneDrive and a workspace behind a link count. | `tests/unit/test_pack_detect.py` | PK-2 |
| PK-4 / P1 / done | Stage A: Run the checks of a pack. Review before the merge. — DELIVERED on `feat/packs`, reviewed. | `tests/unit/test_pack_checks.py` | PK-1, PK-3 |
| PK-5 / P1 / done | Stage A: The final check uses packs; Go and Rust become packs. Review before the merge. — DELIVERED on `feat/packs`, reviewed: a pack runs only when one of its own files changed. | `tests/unit/test_packs_in_final_check.py` | PK-4 |
| PK-6 / P1 / done | Stage A: Pack: .NET. — DELIVERED on `feat/packs`, reviewed: the project file is named (`{project_file}`), a missing network is no failure, folders such as `Tests/` count as tests again. Open: tests in a project of their own beside the changed one are not run (PK-22). | `tests/unit/test_pack_dotnet.py` | PK-5 |
| PK-7 / P1 / done | Stage A: Pack: Godot, without pictures. — DELIVERED, reviewed with the real Godot 4.4.1: the changed files are loaded on their own, because a second import says nothing about a broken script; a `push_error` or a printed "ERROR:" fails nothing; exit code 77 means "not checked". Open: script errors that were there before the change also fail it (PK-23). | `tests/unit/test_pack_godot.py` | PK-6 |
| PK-8 / P0 / done | Stage B: A picture from a tool no longer floods the context. — DELIVERED on `feat/pk-8-pictures`: `mcp_content.py` splits text and pictures for all four transports; the tool pipeline stores pictures under `.codingAgent/images/` (200 files, 200 MB) and returns `images` with path, type and size. | `tests/unit/test_mcp_pictures.py` | — |
| PK-9 / P1 / done | Stage B: Know whether a model can see. — DELIVERED on `feat/pictures-for-the-model`: asked once per run with three colored stripes, no configuration needed; `imageModels` decides without asking; `doctor --images`. | `tests/unit/test_image_support.py` | — |
| PK-10 / P1 / done, try with a real picture | Stage B: Send pictures with a request. — DELIVERED on `feat/pictures-for-the-model`: `image_messages.py`; the history keeps the line of text, the request gets the picture after the tool result; three to five newest pictures. Review before the merge. | `tests/unit/test_image_messages.py` | PK-8, PK-9 |
| PK-11 / P1 / done | Stage B: Look at a picture file. — DELIVERED on `feat/picture-files-and-checks`: `read_file` shows pictures instead of a new tool `view_image`, so no model pays tokens for one more tool; `--image FILE`. | `tests/unit/test_picture_files.py` | PK-10 |
| PK-12 / P1 / open | Stage B: Visual work is looked at before it is finished. Review before the merge. | `tests/unit/test_visual_quality_step.py` | PK-5, PK-10 |
| PK-13 / P2 / done | Stage C: Tools of a pack on demand. Review before the merge. — DELIVERED, reviewed: items 1 to 3. Open: item 4, `load_tool_group` for 9B and 12B; until then these models do not see the tools of a server that a pack groups. | `tests/unit/test_pack_tool_groups.py` | PK-2 |
| PK-14 / P2 / done, reviewed 2026-12-29 | Stage C: Pack: web design. | `tests/unit/test_pack_web.py` | PK-5, PK-11 |
| PK-15 / P2 / open | Stage C: Pack: Godot, with pictures. | `tests/unit/test_pack_godot_pictures.py` | PK-7, PK-12 |
| PK-16 / P2 / open | Stage C: Pack: Blender. | `tests/unit/test_pack_blender.py` | PK-12, PK-13 |
| PK-17 / P2 / open | Stage C: Pack: CAD with SolidCraft. Review before the merge. | `tests/unit/test_pack_cad.py` | PK-13 |
| PK-18 / P2 / open | Stage C: Make your own pack. | `tests/unit/test_pack_cmd.py` | PK-5 |
| PK-22 / P1 / done | Stage A, after the review of PK-6: (1) `skills/` of a pack that fits the project appear in the skill list; today nothing reads them. (2) A .NET change also runs the test project that refers to the changed project. | `tests/unit/test_pack_skills.py` | PK-6 |
| PK-23 / P2 / open | Stage A: errors of a Godot project that were there before the run do not count against the change. Needs a copy or the older files. | `tests/unit/test_pack_godot.py` | PK-7 |
| PK-21 / P1 / open | Stage C: Good practice for the kind of work, such as validation of a new field (owner, 2026-12-28). Review before the merge. | `tests/unit/test_pack_practices.py` | PK-5 |
| PK-19 / P2 / done | Stage D: Benchmark for all stacks. — DELIVERED on `feat/fair-benchmark`: `scripts/bench_packs.py`; solved tasks and checks first, then turns and tokens (owner, 2026-12-28), seconds only noted; round by round, `--resume`. | `tests/unit/test_bench_packs.py` | PK-5 |
| PK-20 / P2 / in progress | Stage D: The first twelve tasks. — Eight DELIVERED on `feat/fair-benchmark`: Python, JavaScript, C#, web page, game rules. Open: Godot, Blender, tasks from the owner's own projects. | `tests/unit/test_bench_packs_tasks.py` | PK-19 |
| CI-1 / P1 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Read Allure and JUnit files: folder, file or zip. | `tests/unit/test_ci_report_files.py` | — |
| CI-2 / P1 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Group failures by cause. | `tests/unit/test_ci_failure_groups.py` | CI-1 |
| CI-3 / P1 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Tool `test_report` and the skill. Review before the merge. | `tests/unit/test_ci_tool.py` | CI-1, CI-2 |
| CI-4 / P1 / done, to be confirmed on the Jenkins of the owner | [CI plan](plans/ci/PLAN.md): Read one Jenkins build, read only. Review before the merge. | `tests/unit/test_ci_jenkins_reader.py` | CI-1, TUI-8 |
| CI-5 / P1 / done, to be confirmed on the Jenkins of the owner | [CI plan](plans/ci/PLAN.md): The master job and its teams. Review before the merge. | `tests/unit/test_ci_jenkins_tree.py` | CI-4 |
| CI-6 / P2 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Compare with earlier builds. | `tests/unit/test_ci_history.py` | CI-5 |
| CI-7 / P2 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Pictures and logs of a failed test. | `tests/unit/test_ci_attachments.py` | CI-3, CI-4 |
| CI-8 / P1 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Playwright and Selenide, run one failed test again here. Review before the merge. | `tests/unit/test_pack_playwright.py` | CI-1 |
| CI-9 / P2 / open | [CI plan](plans/ci/PLAN.md): Jenkins through an MCP server that the user added; nothing is bundled. Review before the merge. | `tests/unit/test_ci_with_mcp_server.py` | CI-3, MCP-3, MCP-4 |
| CI-10 / P2 / open | [CI plan](plans/ci/PLAN.md): Benchmark tasks with invented reports. Review before the merge. | `tests/unit/test_bench_packs.py` | CI-3 |
| CI-11 / P1 / done, reviewed 2026-12-29 | [CI plan](plans/ci/PLAN.md): Repair and write tests as a quality engineer does; the reviewer finds weakened tests. Review before the merge. | `tests/unit/test_review_of_changed_tests.py` | CI-8, PK-22 |
| MCP-1 / P1 / done, reviewed 2026-12-29 | [MCP plan](plans/mcp/PLAN.md): Add, test, turn off and remove a server in the TUI; suggestions are checked and stay off. | `tests/e2e/test_tui_mcp.py` | TUI-7 |
| MCP-2 / P2 / done, reviewed 2026-12-29 | [MCP plan](plans/mcp/PLAN.md): Paste or import a configuration. Review before the merge. | `tests/unit/test_mcp_import.py` | MCP-1 |
| MCP-3 / P1 / partly done: OAuth is open | [MCP plan](plans/mcp/PLAN.md): Sign-in: key, Basic, OAuth. Review before the merge. | `tests/unit/test_mcp_sign_in.py` | TUI-8 |
| MCP-4 / P1 / done, reviewed 2026-12-29 | [MCP plan](plans/mcp/PLAN.md): Choose tools; many servers do not make a small model slow. Review before the merge. | `tests/unit/test_mcp_tool_choice.py` | PK-13 |
| MCP-5 / P2 / done (`a342f982`) | [MCP plan](plans/mcp/PLAN.md): Search the official registry. Review before the merge. Delivered: `codingagent mcp search NAME [--json]` — `src/core/mcp/registry_search.py` reads `GET /v0.1/servers?search=NAME&version=latest`, follows the cursor with the same filters, and each result fills the MCP-1 form with the maker, the source, the command (npx/uvx/address), the required env names and the `mcp add` line; a short query (<3 chars) is answered without a connection, no connection is an ordinary message, the final address must stay HTTPS. The `/mcp` screen wiring is Q10(2), the other agent's window. | `tests/unit/test_mcp_registry_search.py` | MCP-1 |
| MCP-6 / P2 / open, **Playwright slice done (2027-01-02)** | [MCP plan](plans/mcp/PLAN.md): Tried with the servers people use. Playwright slice delivered on `feat/night-5`: browser preset + web_search survival + add/remove pinned offline (`tests/unit/test_mcp_browser_support.py`, 6 named tests); MCP-6's named integration file live (`tests/integration/test_mcp_servers_people_use.py`, integration+network marked, skip-guarded) — real `npx -y @playwright/mcp` handshake through the production client, 25 tools, passes in 5.3 s; catalog health ok (`@playwright/mcp` 0.0.88, checked 2027-01-02). Production bug found and fixed in the same commit: the MCP spawn-env scrub missed the Windows node toolchain base (`${APPDATA}` unexpanded → enoent before initialize); `_SAFE_ENV_KEYS` lifted to module level + APPDATA/LOCALAPPDATA/USERPROFILE/PROGRAMDATA/ALLUSERSPROFILE/PUBLIC/COMSPEC/PATHEXT (paths/metadata only — SPEC-03 intact), pinned by `TestSafeEnvWhitelist` (red first). Owner constraint met at the mechanism: the registry rejects MCP shadowing of builtin names, so `web_search` cannot be displaced (collision test + the unchanged permission pin). Remaining: the other servers and the per-server one-real-task-on-qwen4 run (owner-gated). | `tests/integration/test_mcp_servers_people_use.py` | MCP-1, MCP-2, MCP-3, MCP-4 |

## Headless tasks (HL) — proposed 2026-12-26

Plan and evidence: [headless-plan](analysis/2026-12-26-headless-plan.md). **Start only after the owner has approved
the plan and the baseline benchmark has finished.** Never change prompts, settlement, rollback or approval rules.
One task per commit, with the named test failing first.

| ID / priority / state | Scope | Test | Depends on |
| --- | --- | --- | --- |
| HL-1 / P0 / done | BUG: a stopped headless run leaves unverified changes. — DELIVERED (commit `061538d`): `run_headless` installs a two-stage stop (first SIGINT/SIGTERM/SIGBREAK: cancel event + the engine's stop bridge → unwind, settle unverified edits, print the envelope, rc 130; second: hard exit); once the stop handler has fired the runner flushes and exits instead of returning to interpreter shutdown, where a cancelled mid-flight model call's executor worker (blocked in `requests.post`, adapter retries) would be joined for minutes. The json envelope speaks the documented CLI vocabulary (`complete|failed|aborted`), so a stopped run says `aborted` on its last line. Ticket loop: asks a timed-out run to stop (Windows: targeted `CTRL_BREAK_EVENT` to the child's own process group; POSIX: `SIGINT` to the pid) with a 30 s grace before the tree kill; after a hard kill, leftover `step_*` journals are restored with the engine's own rollback code before the next attempt — on restore failure the loop stops and names the files. | `tests/integration/test_headless_stop.py` (named card test: scripted model edits then stalls; stop ends the child ≤10 s, rc 130, `aborted` envelope, file restored — also during a shell command; plus ticket-loop contract tests) | baseline benchmark |
| HL-2 / P1 / done | BUG: a headless run waits for an answer that cannot come, then says "denied by the user". — DELIVERED (commit `0506e1f`): the caller declares whether answers are possible (`Orchestrator(answers_possible=True)` default; `--task` headless declares `False`; the TUI bridge declares `True`). With a gate still needed after the policy/autonomous rules and nobody declared able to answer, the gate refuses at once (<2 s) with the true reason — who was missing and which option would allow it (`--autonomous-approve-bash` for shell, `--autonomous-approve <tool>` otherwise) — and never allows. `ask_user` replaces the event-bus subscriber guess with the same declaration read via `_ACTIVE_ORCHESTRATOR_VAR`; an undeclared context keeps the legacy wait. "Denied by the user" stays reserved for a real denial: a timed-out wait says "not approved: nobody answered within the approval time limit", an unavailable gate says so separately. Tool-schema visibility in `runtime_policy` is untouched (changing it would change the prompt). | `tests/unit/test_headless_without_listener.py` (named card test: 11 tests — red first 6/11 against pre-fix code; bash/tool/ask_user refuse <2 s with the true reason; TUI-declared run still waits and honours the answer; real-denial wording, timeout wording, autonomous allowlist, Allow rule and undeclared-default pins) | baseline benchmark |
| HL-3 / P0 / done | BUG: the ticket loop accepts a ticket because the model ticked it off. — DELIVERED on `feat/split-big-tasks`: the loop runs the `verify` commands itself through `execute_tool`, with only these commands approved (`src/cli/ticket_checks.py`); a check that passed before the work proves nothing; a run cannot change the plan or its checks. | `tests/unit/test_ticket_loop_checks_work.py` | baseline benchmark |
| HL-4 / P1 / open | REFACTOR: one `AgentSession` for headless mode and TUI. | `tests/integration/test_agent_session_parity.py` | HL-1, HL-2, FA26-21 |
| HL-5 / P1 / open | FEATURE: `codingagent worker`, two-way JSON lines. | `tests/integration/test_worker_protocol.py` | HL-4 |
| HL-6 / P2 / open | FEATURE: story cards from the command line, each in its own copy, with review. | `tests/integration/test_cards.py` | HL-3, HL-5 |
| HL-7 / P1 / open | GAP: undone work is saved, but nobody is told and nothing can bring it back. | `tests/integration/test_undone_work.py` | baseline benchmark |
| HL-8 / P0 / done, verify with a real model | FEATURE: a big task becomes small ones that build on each other. — DELIVERED on `feat/split-big-tasks`: the planner reads the project first; each run gets the notes of earlier runs; a ticket that is too big is split once and keeps its checks; all checks run again at the end. BUG fixed: every file named in the goal counted as a deliverable of every run, so correct work was rolled back while the loop said "all tickets completed" (reproduced on 4bafc64 with a scripted model). Normal sessions do not split yet: that waits for a comparison on larger tasks. | `tests/unit/test_ticket_loop_splits_work.py` | HL-3 |
| HL-9 / P1 / done | GAP: `--output stream-json` says nothing about a refused call. A person or a program that watches cannot see why the agent does not get on (first real headless run, 2026-12-31: three refused calls, none in the stream). Emit `tool_end` with `ok: false` and `reason: "refused"`, without the command itself. | `tests/unit/test_first_headless_run.py` | — |
| HL-10 / P1 / done | BUG: the agent's own files count as its change. `.codingAgent/TODO.md` and a git-ignored log in `output/` stood in the receipt, and the reviewer reported `TODO.md` as a broken rule of the task ("no other file is changed"); the model lost turns on it. Files of `.codingAgent/` are not in the change that the reviewer, the receipt and the note about unfinished work see. Decided otherwise: a file that git ignores stays in the receipt, it can be what the user asked for. | `tests/unit/test_first_headless_run.py` | — |
| HL-11 / P0 / done | BUG: a security question that does not fit cannot be answered, so finished work ends as "not finished". The reviewer wrote "the file has no sign-in code" and still had to answer `OPEN`: `questions.py` knows only answered and open. A third answer `NONE` with the quoted line, only for the sign-in row (it finds its place by a word); the harness checks the quote, and that no other line of the change has a word of this area. The word `median_tokens` alone is fixed. Fail-closed: without a valid quote it stays open. | `tests/unit/test_first_headless_run.py` | — |

### HL-1 — Stop cleanly — DELIVERED (commit `061538d`, 2026-12-26)

- **Fix, part A:** `run_headless` creates a `threading.Event` and passes it to `run_agent_once(cancel_event=...)`. The
  first SIGINT, SIGTERM or, on Windows, SIGBREAK sets it. A second one ends the process at once. Restore the old
  handlers afterwards. Install handlers only in the main thread.
- **Fix, part B:** at its time limit, the ticket loop first asks the run to stop and waits up to 30 s. Only then it
  calls `_kill_process_tree`. On Windows, start the run in a new process group and send `CTRL_BREAK_EVENT`.
- **Fix, part C:** after a hard kill, restore the run's files with the existing rollback code before the next
  attempt. If that fails, stop the loop and name the files.
- **Traps:** the exit code of a stopped run stays 130. Use the engine's stop; do not write a second cleanup. A stop
  during a shell command must also end that command. SIGINT today does not end the run while a model call is open.
- **Test:** a scripted model server changes a file and then does not answer. Stop the run. Within 10 s the process has
  ended, the file is as before and the last output line says `aborted`. Also during a shell command.

### HL-2 — Do not wait for nobody — DELIVERED (commit `0506e1f`, 2026-12-26)

- **Fix:** when nobody can answer, refuse the approval or question at once. The reason says that no one was there and
  which option would allow it, for example `--autonomous-approve-bash`. Let the caller say whether answers are
  possible: the TUI yes, `--task` no, the worker (HL-5) yes.
- **Traps:** still refuse, never allow. Do not guess from the event bus subscribers: `ask_user` does that today and
  still waited. "Denied by the user" stays only for a real denial.
- **Test:** a refused command and a question each return in under 2 s with the true reason. The TUI still waits.

### HL-3 — The ticket loop checks the work

- **Fix:** after a run, the loop itself runs the ticket's `verify` commands, through the same checks and the same
  exact allowlist as the agent. All pass: done. One fails: the ticket is open again, and the next attempt gets the
  command and the end of its output.
- **Without `verify` commands:** done only if the model ticked it off **and** the run exited with 0.
- **Trap:** a run may exit with an error although the work already existed before (AU-9). So with `verify` commands,
  their result decides, not the exit code. Record both.
- **Test:** ticked off, but the command fails: not done. Exit code 1, but all commands pass: done. No commands and exit
  code 1: not done.

### HL-4 — One session for all interfaces

- **Before:** write the parity test. Scripted tasks (edit, failed check with rollback, refused command, resumed
  session) store tool calls, final files and receipts of the current headless mode.
- **Commit 1:** `src/session/agent_session.py` with the run code of `headless_runner.py`. `--task` uses it.
- **Commit 2:** the TUI bridge uses it for send, stop, notes during a run, answers and approvals.
- **Commit 3:** sessions, undo, and provider and model choice.
- **Traps:** `src/session/` never imports `tui/` or `src/cli/`; add this to `test_tui_boundary_guard.py`. It gets no
  `app` object. Keep the TUI's locks and its order when closing. Autonomy settings must not become looser for
  anyone: today only the TUI reads them from the configuration. Ask the owner before headless mode does so too.

### HL-5 — Worker

- **Commands in:** `send`, `stop`, `answer`, `decide`, `set_model`, `close`. **Events out:** section 5 of the
  [app spec](analysis/2026-12-26-app-spec.md). Both as Pydantic models in `src/session/protocol.py`.
- **Traps:** only protocol lines on stdout; logs go to stderr. Closed stdin means: refuse open approvals, stop,
  clean up, exit. An approval is valid once, for its id and digest. Redact before writing. A bad line gives an
  error event and never ends the worker.
- **Test:** a script holds a full conversation: task, question, answer, approval, stop, second task.

### HL-6 — Story cards

- **Commit 1, commands:** `codingagent card add|list|show|start|stop|retry`, each with `--json`. `ticket-loop --watch`
  keeps running and takes new cards. Store: the existing `.codingAgent/todo.json` through `todo_tools`. No second store.
- **Commit 2, own copy:** every card runs in a git worktree on its own branch. Move the worktree code out of
  `ParallelWorktreeSession` and use it for both; `--parallel` keeps its behaviour. A retry starts from a fresh copy.
- **Commit 3, review:** when the checks pass, the card goes to Review. `card accept` merges the changes into the
  project without pushing, `card return --comment TEXT` starts another attempt with the comment, `card reject` removes
  the copy. `--no-review` accepts automatically, but never a card without `verify` commands.
- **Traps:**
  1. A card added during a run must not change the number of the running one.
  2. Two loops in one project: the second refuses to start.
  3. The card list stays in the project folder. A run inside a copy must not write to its own list.
  4. A copy has no `.venv`. Use the project's environment, but make sure that an editable install does not make the
     checks test the original folder. Prove this with a test.
  5. A copy starts from the last commit. If the project has uncommitted changes, stop and say so.
  6. After the merge, run the `verify` commands again in the project. If they fail or the merge conflicts, undo the merge
     and set the card to Needs you. Never touch changes that the owner made.
  7. Windows: a copy with open files cannot be deleted. Keep it, report it, and clean up at the next start.
  8. No git: run in the folder, one card at a time, and say so.
- **Test:** a failed card leaves the project unchanged; an accepted one arrives once. A dependent card waits for
  review. Add a second card while the first runs. Stop and restart the loop; it continues.

### HL-7 — Undone work is not lost

- **Seen:** rerun 2, pytest-15471: a correct fix was undone because of a wrong check. A rollback copies the undone files
  to `.codingAgent/snapshots/backups/<snapshot>/`, but nothing reads them. **New files that the agent created are deleted without a copy**
  (`rollback_manager.py`, "removed newly created file").
- **Fix, part A:** after a rollback, the final message names the undone files and the command to see them. JSON output gets
  a new field for it.
- **Fix, part B:** `codingagent undone list|show|apply`. `show` prints the difference. `apply` puts the changes back as
  ordinary, unchecked changes, and only if the files have not changed since.
- **Fix, part C:** the ticket loop gives the next attempt a short version of the undone change and the output of the failed
  check, so that it does not start from nothing or repeat the mistake.
- **Traps:** do not change when or what is undone. Undone work never counts as done. Copy a new file before it
  is deleted; if the copy fails, still undo, and say so. Record deletions too. Redact secrets in all output. `--private` keeps no copies.
  Keep the last 20 and delete older ones. Never put undone work into the prompt of a normal run, only of a loop retry.
- **Test:** a failed check undoes an edit, a new file and a deletion; `show` lists all three; `apply` restores them; a file
  changed in the meantime is refused.

## Tooling gap tasks (TG) — 2026-12-25 catalogue analysis

Basis: [CodingAgent tool catalog](analysis/2026-12-25-codingagent-tool-catalog.md),
[OpenCode tool catalog](analysis/2026-12-25-opencode-tool-catalog.md) and the
[strengths/gaps analysis](analysis/2026-12-25-tooling-strengths-gaps-analysis.md)
(gap IDs G1-G7 refer to that document, section 3). Owner decision (2026-12-25):
with medium-class models (e.g. qwen4-35b-a3b on Basalt) token conservation is no
longer the dominant constraint, but OpenCode strengths are adopted
token-conservingly — compact behavior contracts, dependency hiding, reuse of
existing analysis — not prose bloat.

| ID / priority / state | Scope | Acceptance | Depends on |
| --- | --- | --- | --- |
| TG-1 / P2 / done | G2 + eval F2: `git_commit(add_all=True)` stages internal `.codingAgent/` artifacts (`src/tools/git_tools.py:184-196`). Exclude the agent context dir (`tools_config.agent_context_path`) from add_all staging; keep the existing secret-path refusal; respect `.gitignore`. | Named test: repo with `.codingAgent/` artifacts + ordinary change → add_all stages only the ordinary change; secret refusal unchanged; F2 closed with evidence. | — |
| TG-2 / P2 / done | G3: permission-table drift — `security_scan` + `check_background_task` lack `TOOL_PERMISSIONS` entries and silently default to `workspace_write` (`src/tools/tools_config.py:44-45,118-132`). Add explicit read_only entries; contract test that every registered name + alias target has an entry. | Named pin: registry enumeration is a subset of TOOL_PERMISSIONS keys; both levels read_only; no gate behavior change. | — |
| TG-3 / P2 / open | G5 + OpenCode strength (behavior-rich descriptions): compact behavior-contract descriptions for exposed tools — one line each: return shape, failure/truncation semantics, one caveat. Token-conservative per the owner decision; measure with `scripts/measure_context_overhead.py`. | Schema snapshot pin (return-shape marker per exposed tool); recorded token delta (target <= +1.5k frontier tier); existing schema tests green. | — |
| TG-4 / P2 / open | OpenCode strength (explicit-action carve-out, `policy.ts:84-90` pattern) + unattended receipt clarity (`permission.ts:322-329` message pattern): high-impact tools (git_commit/git_stash/git_restore) must be named explicitly in the autonomous allowlist — blanket/wildcard entries must not grant them; denial receipts tell the model no approver is present. Trace current autonomous behavior for tool-group tools before changing. | Named tests: blanket entry does not auto-approve git_commit; explicit entry does; receipt-text assertion. | — |
| TG-5 / P3 / open | OpenCode strength (shell-parsed saved approvals, `shell/parse.ts:33-146,219-222`): approval-reuse granularity via the existing `bash_security.py` analysis (command-prefix patterns, `git push *` style); no new parser; opaque commands never save. Rationale: approval fatigue (Anthropic 93%-to-84%, secondary sourcing). | Named tests: an approved pattern covers safe variants only (`git push --force` stays danger-gated; other programs not covered). | TG-4 |
| TG-6 / P3 / open | G7 hygiene: dead `WORKDIR_SAFE_TOOLS` constant (`src/tools/constants.py:113-118`, test-only references); doc note on the `edit_file` alias duality (apply_patch delegates to legacy edit_file while the alias targets edit_file_atomic). | Test updates + ruff green; no behavior change. | — |
| TG-7 / P3 / monitor | G6: `web_search` relies on the deprecated `duckduckgo_search` path; the HTML fallback exists (`src/tools/web_tools.py:393-447`). No code change now. | Revisit if the fallback breaks; record the trigger. | — |
| TG-8 / P1 / done | Owner request (2026-12-25): long unattended runs must not be interrupted by unattended-deny messages. Explicit operator opt-in permissive policy: `--autonomous-permissive` / `CODINGAGENT_AUTONOMOUS_PERMISSIVE` / `configure(autonomous_permissive=True)` / TUI Settings → Autonomy switches (persisted atomically to user `config.json`, `[auto]`/`[permissive]` status-bar markers, ticket-loop forwarding, `ticket-loop --autonomous-permissive`). In autonomous mode it auto-approves every gated tool and every shell command at both approval gates (supersedes `--autonomous-approve` + the exact-command list). Safety layers unchanged: Gate 1/2, denylist, git-flag safety, sandbox, confinement, audit recording; workdir resolution stays fail-closed before the grant; untrusted workspaces cannot enable it (privileged key). Default off = HS-1 fail-closed behavior unchanged. SPEC §6.1 amended in the same change. | `tests/unit/test_autonomous_permissive.py` (state/env/toggle/configure/reset pins; predicate supersede + fail-closed workdir; pipeline gate + tier-3 suppression; arg-parser + ticket forwarding; trust filter; TUI persistence + bridge role precedence), `TestAutonomyVisibility` in `test_status_bar_mixin.py`, extended e2e persistence journey + inventory rows. | — |
| TG-9 / P1 / done | Owner request (2026-12-25), from the TG-8 side-by-side cost forensics (see `analysis/2026-12-25-token-cost-cache-stability-and-harness-comparison.md`): provider prefix/KV cache was the dominant compute/latency driver — ~81% of uncached prompt tokens were cache-invalidation waste because volatile state was rewritten into the prompt prefix every turn. Fix: (1) volatile dynamic blocks (`task_progress`, `session_summary`, `past_mistakes`) and the per-turn `<engineering_phase>` card move out of the system message into a trailing `<turn_state>` reminder appended AFTER the history (`context/turn_state_reminder.py`; blocks are already sanitized at fetch, so relocation is trust-neutral; `turn_state` registered in `_STRUCTURAL_PROMPT_TAGS`); (2) the active-plan anchor appends as a trailing user message instead of prepending to a possibly mid-history user message (`loop_guards.augment_turn_messages`); (3) completion log reports real `run.turns`/`run.tool_calls` (the legacy `rounds` key is never incremented; left untouched for the repo_context round-0 gate); (4) explicit `--provider`/`--model` headless runs skip the all-provider startup probe via the existing `CODINGAGENT_DISABLE_BACKGROUND_PROBES` mechanism (operator-set values never overwritten); (5) native `<output_format>` guidance encourages batched tool calls per response (mutations still execute sequentially by dispatch design). msg[0]/msg[1] are now byte-stable across turns. | `tests/unit/test_prompt_cache_stability.py` (byte-stability across todo advance; trailing anchor; bootstrap+anchor coexistence; structural envelope escaping; split/reminder helpers; completion-log counters; probe-skip env semantics; guidance pins), updated `test_quality_profiles.py` (card in trailing reminder), `test_engineering_lifecycle.py` (card placement + tiny-budget omission), `test_message_manager.py` (session_summary placement), `test_tool_chain_integration.py` (phase extraction from full prompt), e2e TUI journeys (task text in any user message). | — |
| TG-10 / P2 / open | Probe-scope refinement for explicit routing: TG-9's full probe skip means a small-tier model on a larger served window (e.g. 9B on a 64K llama-server) loses live window detection and falls back to the tier default 32,768 (`provider_context.py:131-137`) → ~19.7K prompt budget instead of ~39.3K unless `providers.json` carries `context_length`. Probe ONLY the explicitly selected provider (filter probe-cycle entries) so window detection survives at ~1/N the cost. | Named test: explicit-provider run probes only that provider; `get_context_budget` reflects the served window; no-override runs keep the full probe. | TG-9 |
| TG-11 / P2 / open | RBW-blocked attempt telemetry: read-before-write guard blocks (`pipeline/preflight.py:41-79`) intercept before `ToolExecuteStart`, so a blocked write leaves NO trace entry and NO cost record although it consumed a model turn and tool budget (the TG-8 run logged 4 guard messages vs 24 trace events). Record blocked attempts in the execution trace + cost tracker with a `blocked` outcome; consider returning the target file content WITH the guard error so recovery does not need a separate read turn (compare, verified at source: SmallCode `src/tools/read_tracker.js` refuses the FIRST untracked write to an existing file with actionable read-first instructions, allows a flagged second attempt by default, strict mode opt-in via `SMALLCODE_WRITE_GUARD_STRICT`; its sibling `governor/early_stop.js` escalates patch spirals — 4+ failures or 6+ attempts on one file — into a read→rewrite-from-scratch instruction instead of another blocked turn). | Named test: blocked write appears in `execution_trace.json` with ok=False + reason; turn/token accounting matches model calls. | — |
| TG-12 / P3 / done (FA26-F4, 62d7705) | Mid-history tool-output rewrites vs cache: `condense_stale_large_tool_outputs` + `prune_tool_outputs` (`frontier_turn_helpers.py:78-79`) rewrite already-sent history in place when triggered, dropping the cache from that point. OpenCode's pattern: hysteresis bands / held summaries so rewrites land only when due (`model-request.ts:430-432`, `compaction.ts:154-159`). Measure on a replay task first; document the decision even if keeping current behavior. | Measurement record + named test if changed. | TG-9 |
| TG-13 / P3 / open | Todo-gate friction WITHOUT weakening the quality gate (built-in quality engineering gates are a core principle): keep verify-before-start rejection, but (a) make the rejection actionable (next-action hint in the error), (b) let the new batching guidance fold todo updates into work responses, (c) revisit SMALL-tier `verification=False`/`replan=False` (`model_tiers.py:65`) — deterministic gate checks need no model calls; tiering them off deviates from the built-in-gates principle for 7–14B models. | Named test: rejection message carries next-action hint; tier-config decision documented in the audit report. | — |
| TG-14 / P3 / open | Dead `rounds` counter consolidation: TG-9 fixed the completion log only; `runner.py:207`, `session_lifecycle.py:247`, `token_budget.py:195`, `work_summary.py:39` still read the never-incremented `rounds` key. Either increment it at frontier exit or migrate consumers to `run.turns`. | Named test + consumer migration; `repo_context.py:225` round-0 gate semantics preserved. | TG-9 |
| TG-15 / P1 / done | Degenerate-behavior governor extension — DELIVERED (aspiration: force smaller models through steps; SmallCode `src/governor/early_stop.js` verified at source). Implementation: new `core/orchestration/degenerate_governor.py` — `PatchSpiralTracker` keyed to the orchestrator (4+ consecutive failures or 6+ total attempts per path → one-shot steering drained into history after dispatch + dispatch-level refusal `patch_spiral_forbidden` without execution; no-op `old==new` counted as failure; successful `write_file` is the rewrite-from-scratch escape hatch and resets the path); opener-anchored greeting regression mid-task swaps the generic incomplete-turn nudge for continue-where-you-left-off steering; existing repetition guard unchanged. Original scope: CA detects repetition (`loop_guards.detect_degenerate_repetition`) but lacks (a) per-file **patch-spiral escalation** — N+ consecutive patch failures or M+ total attempts on one file (SmallCode: 4/6) → forbid further patches on that file and inject read→rewrite-from-scratch instructions; count no-op patches (`old==new`) as failures; (b) **greeting regression** — greeting pattern mid-task while tool calls happened ("how can i help"…) → inject "continue where you left off" instead of restarting the conversation. Each converts a wasted turn into a one-shot course correction. | Named test per detector: synthetic per-file failure sequence triggers spiral injection + patch prohibition; no-op patch counted as failure; greeting mid-task with tool calls triggers continuation notice; existing repetition guard unchanged. | — |
| TG-16 / P1 / done | Economy telemetry — DELIVERED. Implementation: tracker accumulates `cache_read_tokens`/`cache_creation_tokens`/`llm_calls` + a dialect-honest gross prompt denominator (Anthropic adapter marks `prompt_tokens_exclude_cache` since `input_tokens` excludes cache reads/writes; OpenAI-style `prompt_tokens` includes them); `token_totals()` exposes the counters + clamped `cache_hit_rate`; `reset()` clears them; envelope usage (`inference_loop_responses._build_usage_payload`) and headless `_usage_summary` carry `cached_tokens`/`cache_creation_tokens`/`cache_hit_rate`/`llm_calls`/`turns`/`tool_calls`; completion log adds batch rate (calls/turn). Original scope — measure before mechanism; base for TG-19 and cost-regression detection: `_usage_summary` (`cli/headless_runner.py:482-485`) carries only input/output tokens. The adapter already reads `cached_tokens` (`adapters/openai_compat_adapter.py:882`) but nothing aggregates it. Add cached prompt tokens + hit rate, `run.turns`, `run.tool_calls`, and batch rate (tool calls per response) to the headless usage payload and completion log line. Without this, TG-9-class cache regressions are only discoverable via ring-buffer forensics. | Named test: usage envelope carries cached_tokens/hit_rate/turns/tool_calls with correct values on a scripted run; completion log includes batch rate; payload redaction unchanged. | — |
| TG-17 / P2 / open | Tool trust decay / schema demotion (SmallCode `src/tools/trust_decay.js` pattern, verified): track per-tool consecutive failures within the session; soft-demote (reorder within the schema list) at a warn threshold, hard-drop (remove from the schema list sent to the model) at a drop threshold, reset on success, env-disable. Saves schema tokens on every subsequent turn and breaks broken-tool loops; the SMALL-tier 15-tool cap is static and CA has no dynamic demotion (only `cap_consecutive_invalid_turns` for steering). | Named test: warn threshold reorders schema assembly; drop threshold removes the tool; success resets counters; env disable; tier tool-cap interaction preserved. | — |
| TG-18 / P2 / done | Class-aware LLM-call timeout consistency + retry resilience (phase 1) — DELIVERED: (a) the resolved per-attempt window rides in the model-call kwargs (`_call_kwargs["timeout"]` in `frontier_turn_helpers`) so the HTTP read window matches the budget instead of the 120s adapter default firing under a 600s local budget; (b) local class extended to the bundled engines/presets (`mlx`, `strata`, `basalt`, `litellm`, `ollama` — the pre-fix tuple `("", "llama_server", "mlx_lm")` missed every consolidated local provider); (c) turn-level deadline widened to `window*3+30`, covering the adapter's bounded retry chain + backoff headroom; (d) `_execute_with_retry` catches `requests.Timeout` (read/connect) like connection errors — ReadTimeout previously fell through to the error-dict → empty-response → nudge-burn path; (e) README + ARCHITECTURE document the policy. Field contrast verified at source: OpenCode (header/chunk idle layers, no total deadline by default, ≤3 timeout retries), pi (undici idle windows + retryable-text-pattern retries), oh-my-pi (iterator idle/first-event watchdogs, explicit anti-absolute-deadline), LocalHarness (per-chunk read + local floor; fail-fast dissent on local retries — zombie-cascade rationale), SmallCode (total-deadline outlier). Phase-2 remainder re-filed as TG-31. | `tests/unit/test_llm_timeout_policy.py` (24 named tests: window plumbing per class + env/settings override + unlimited, deadline widening incl. unlimited-None, ReadTimeout/ConnectTimeout/ConnectionError retry pins, non-network no-retry, explicit-vs-default HTTP window, streaming window). | TG-31 (phase-2 remainder) |
| TG-31 / P2 / open | Timeout idle-window semantics (phase 2; carries the TG-18 remainder): (a) loopback/private-address base_url class detection so generic-adapter-routed local engines (user-configured openai_compat → localhost) get the local window — provider-name tuples cannot see them; (b) iterator-level first-event (prefill silence) vs inter-chunk (generation stall) idle distinction — the oh-my-pi pattern (first-event budget floored at the idle budget; keepalive/no-op events must not reset the stall clock); (c) derive or adapt the window from the startup probe's measured `latency_ms` (`local_setup.py:236` — measured today, consumed by nothing); (d) report the effective window in debug logs. | Named tests: 127.0.0.1/localhost base_url selects the local class; remote selects hosted; first-event and chunk windows are independent; probe latency widens the local window; override respected; non-streaming paths unchanged. | TG-18 |
| TG-19 / P2 / open | Cache economics beyond the static block (OpenCode: up to 4 explicit `cache_control` breakpoints + affinity headers + warming plugin; pi ships `cache-warmer.ts`/`cache-stats.ts`; CA currently places ONE ephemeral breakpoint at the `__SYSTEM_PROMPT_DYNAMIC_BOUNDARY__` sentinel, `adapters/anthropic_adapter.py:192,450`): evaluate a second breakpoint at the tool-schema/history boundary and an optional warm call for long sessions (opt-in, cost-aware). Measure hit-rate delta on a replay task with TG-16 telemetry BEFORE landing the mechanism. | Measurement record from TG-16 telemetry; if landed: named breakpoint-placement pin + opt-in warm flag (default off). | TG-16 |
| TG-20 / P2 / open | Capability-profile wiring (complements TG-10; SmallCode `src/model/profiles.js` verified: endpoint detection → profile → 32,768 default, `tool_format` per family): `model_capability_profile.py` carries per-family `native_tool_format` (json/xml/gemma4/qwen3) + VRAM/KV data but feeds only `workflow_selector` (ThinkingMode). (a) `get_context_budget` consults profile context hints when live detection is unavailable (explicit routing after the TG-9 probe skip; unknown models) instead of falling to the bare tier default — precedence live > profile > tier default; (b) drive adapter tool-call serialization/parse tolerance from `native_tool_format`. | Named tests: budget math consults profile hints when probe skipped; precedence order pinned; per-family format pins; detection still wins when available. | TG-9, TG-10 |
| TG-21 / P3 / open | Secret-block list breadth audit (aspiration: secure; mechanism verified present — `_workspace_guard.py:111` `secret_file_protected`, sandbox denylist, `redaction.py` lists): audit CA's covered patterns against haze's broader set (shell history files, DB/CLI credential stores, browser profile dirs) and transcript-marking parity (haze marks attempts `blocked: protected secret file`). Audit first; close only gaps found — do not widen deny lists without false-positive review. | Audit record in the latest audit report; named test per newly blocked pattern (if any). | — |
| TG-22 / P3 / open | Exact GGUF tokenizer option for local runs: `cli/local_launch_cmd.py` already ships a bounded pure-stdlib GGUF reader for n_ctx sizing, but runtime budgeting uses approximate counts (`inference/tokenizer.py`). LocalHarness ships `agent/gguf_tokenizer.py` — exact tokenization against the served model. Add an opt-in exact path for local GGUF models (tokenizer metadata from the model file/dir) with the approximation as fallback; sharpens window budgeting (interacts with TG-10/TG-20). | Named test: GGUF fixture counts match a known tokenizer; fallback when metadata absent; opt-in default off. | — |
| TG-23 / P3 / done | SMALL-tier prompt-weight ceiling ratchet — DELIVERED: `("small", "qwen3-8b", 977)` added to `test_core_system_prompt_token_ceilings_after_deduplication` (measured 2026-12-25; one-way ratchet — lower only). Original scope: `tests/unit/test_prompt_token_optimization.py` pins compact (950) and frontier (1450) core system-prompt ceilings but not the small tier — "leaner for small models" can regress silently. | Test-only extension of the existing ceiling test; no production change. | TG-27 (interaction) |
| TG-24 / P1 / done | DELIVERED 2026-12-27 on `feat/skills-standard`: files over 256 KB are left out with a warning, descriptions stop at 1024 characters, the search has depth and folder limits. Original scope: Skill file-size bounds + bounded loading (owner aspiration: trust sandbox for external skills; verified gap: `agent_brain_loading.read_skill_content` reads the whole file with NO cap — a hostile multi-MB SKILL.md is fully read, redacted, and injected; field contrast: haze caps SKILL.md at 256 KB + per-reference 50 KB + aggregate 200 KB with loud failure (CI-04), OpenCode caps instruction files at 512 KiB, oh-my-pi caps managed skills at 64,000 B): add per-skill byte caps (recommend 256 KB SKILL.md + pi-style 1024-char description cap), reject-or-truncate with a load-time warning + catalog marker, and cap aggregate injected bytes across loaded skills. | Named tests: oversized skill rejected with warning and excluded from the catalog; cap boundary never reads beyond the limit; description cap pinned; existing discovery tests unchanged. | — |
| TG-25 / P2 / done | DELIVERED 2026-12-27 on `feat/skills-standard`: every skill that is not bundled is wrapped. Original scope: User-scope envelope parity (verified gap: `read_skill_content` wraps only `provenance == "project"`; `~/.codingagent` skills are redacted but unenveloped; haze's rule: third-party content stays third-party even when installed globally — plugin kits are labeled "untrusted repository content"): extend the nonce-fenced untrusted envelope to user-scope skills (or all non-bundled scopes), keeping the bundled trust boundary explicit. | Named tests: user-scope skill body envelope-wrapped with escaped forged closers; bundled stays unwrapped; catalog escaping unchanged. | — |
| TG-26 / P2 / done | DELIVERED 2026-12-27 on `feat/skills-standard`: `skills.disabled` (names and patterns), a shared room for added descriptions with the rest named only, a log line for a hidden skill. Original scope: Skill enable/disable + catalog bound + shadow notices (verified gap: every discovered skill always enters the catalog; haze: settings-based enable/disable with scope-keyed overrides, catalog ≤40 entries × 200 chars justified by per-request schema travel, visible project-shadows-global notice, disabling a shadowing project skill re-surfaces the global): add config/env per-skill disable (scope-aware), catalog entry cap with overflow count ("…and N more skills"), and a load-time collision notice. | Named tests: disabled skill absent from catalog AND `load_skill`; cap overflow reported; shadow notice shown; disable-re-surfaces semantics pinned. | TG-28 (depends) |
| TG-27 / P2 / open | OWNER DIRECTION 2026-12-27: short, atomic guidance that the harness brings in step by step, to save tokens and make up for small models; plan for a context of 100k as the smallest usable one. First step: a fixed bug-fix path (reproduce, cause, fix, check, clean up), one card per step, tested against the baseline. Original scope: Default enforcement of critical SE/QE skills (owner aspiration: best software engineering and quality engineering skills enforced by default; DECISION NEEDED): CA's SE/QE skills are catalog-only and small tiers collapse the bundled catalog to one line — 9B-class models under-use catalog tools, so the guidance never reaches the prompt without a model decision. Options: (a) widen the per-stage phase card with the 3–5 critical rules of write_tests/polyglot-verify/atomic-edit-rollback; (b) auto-load a pinned critical set into the (currently dead, sanitized) `active_skills` hook (`frontier_turn_helpers.py:97`, `static_prompt_parts.py:364-373`) for SMALL/MEDIUM tiers; (c) status quo + TG-13 forgiveness. Constraint: the TG-23 SMALL ceiling ratchet (977 tok) must stay green or be raised deliberately in the same change. | Decision record in the audit report + named tests for the chosen option; TG-13 interaction reviewed. | TG-13, TG-23 |
| TG-28 / P3 / open | Frontmatter trigger/keyword opt-in auto-injection (verified gap: the parser reads only name/description — bundled `triggers`/`roles` are silently ignored; field: SmallCode `trigger: auto|match` + keyword injection into "Active skills", oh-my-pi `autoloadSkills` with provenance-only template): parse trigger/keywords frontmatter; `auto` skills always inject, `match` injects when a keyword appears in the user message (deterministic, no embeddings); non-bundled skills require explicit enablement first (trust). | Named tests: auto injects; keyword match injects; external skills need enablement; injected bodies respect TG-24 caps. | TG-26 |
| TG-29 / P3 / open | PARTLY DELIVERED 2026-12-27 on `feat/skills-standard`: README section; standard folders of Claude Code, OpenCode and `.agents`, `skills.paths`, files of a skill via `load_skill(file=)`, multi-line descriptions. BUG fixed: with `--workdir` a project skill was listed, but its name was refused. Open: the create helper; parent folders up to the git root; running scripts of skills outside the project (see FA26-20). Original scope: Custom-skill ergonomics: authoring doc page (missing — conventions only implicit in bundled examples), a create-with-approval helper (LocalHarness `/skill-creator` one-approval-per-file; haze model-generated wizard with deterministic fallback), and the F4 fix (`skill_tools.py:37-48` active-orchestrator binding — without it workspace skills are silently invisible to `load_skill`, measured 2026-12-22). | Named tests: fallback workdir resolution finds project skills without an active binding; doc page referenced from README; helper validates name/description like the CLI. | — |
| TG-30 / P3 / open | Skill audit events + optional external allowlist (verified gap: `load_skill` rides only the generic tool-pipeline audit — no per-run provenance of what entered context; field: haze receipt-listed plugin ownership ("copying a collection into a directory does not enable it"), OpenCode managed-policy `skill.use` deny + version-pinned approvals for MCP skills): record `load_skill` invocations in the execution trace with provenance (name, scope, path); optional opt-in allowlist for external/non-project skill sources. | Named tests: trace entry carries provenance; allowlist default off; denied source excluded from catalog. | — |
| TG-32 / P2 / done | Per-call cache series telemetry — DELIVERED (schema-3 comparison gap G2: aggregate-only cache counters could not decompose the hit-rate gap vs OpenCode — CA 31–40% vs OC 83–89%). Implementation: `SessionCostTracker` accumulates a per-call `{prompt_tokens, cache_read_tokens}` series in call order (`per_call_cache_series()`, copy-on-read, cleared by `reset()`); the TG-16 usage payload and headless `_usage_summary` carry `per_call_cache` (tolerant of legacy/malformed trackers); the bench envelope parser passes it through. First cold entry = system+tools prefix cost; entries 2..n = steady-state discipline. | `tests/unit/test_economy_telemetry.py` (order accumulation, copy semantics, reset clearing, legacy-tracker + corrupt-series degradation, exact-payload pin updated), `tests/unit/test_bench_agent_faceoff.py` envelope round-trip pin. | TG-16 |
| TG-33 / P2 / done (FA26-F4, 62d7705) | Cache hit-rate root cause (verified gap: post-TG-9 aggregate hit rate still 31–40% multifile/faceoff vs OpenCode's ~100% per-call chain on the SAME local server; CA's per-call context is ~10× smaller, so equal absolute churn costs proportionally more). Using the TG-32 series: replay a faceoff task, locate calls where `cache_read_tokens` collapses against the growing prefix, and diff consecutive request payloads to identify the churn source (candidates: tool-result serialization drift, trailing `<turn_state>` reminder handling, mid-history rewrites by TG-12 condense/prune, server-side KV slot behavior). Target: ≥90% hit on calls 2+ for agentic runs. | Measurement record from a replay run + named pin for the identified churn source (or a recorded decision to keep current behavior if the server, not CA, owns the gap). | TG-32, TG-12 |
| TG-34 / P2 / open | Multi-part requirement completion audit (verified gap, schema-3 multifile task 6: a three-numbered-requirement prompt was completed 2/3 — the third file was never touched — and the run still produced a success-path completion with `Final state verified reads: []`; the visible test suite could not catch it because it covers only requirement 1). Options: (a) deterministic completion audit that extracts numbered/enumerated prompt requirements and checks each against final-state evidence before a success receipt is issued (no extra model calls); (b) phase-card wording emphasizing complete-every-numbered-item (mind the tier ceilings — TG-23 ratchet); (c) both, (a) as the enforcement layer. DECIDED 2026-12-25 (owner): (c) both, (a) as enforcement. Design scope: structural extraction only — numbered/enumerated items split deterministically; file surfaces via the existing `_FILENAME_TOKEN_RE` + `_KNOWN_FILE_EXTENSIONS` whitelist (O-C3 lesson: dotted identifiers never flagged); no enumerable structure → audit no-ops (documented limitation, existing contract still applies); unaddressed = an item's file surfaces ∩ `modified_files` = ∅ against an existing on-disk file (never-created case already covered by `missing_named_deliverable`) → block the success receipt with a new error code naming item + file (recoverable: failure_reason steers the agent loop; existing budgets apply); behavioral satisfaction stays with the verifier; symbol-only surfaces a recorded v2 follow-up; benchmark replay measures the false-positive rate (context-only mentions) before the hard block ships. | Named test: a run completing only part of a two-item spec does not yield a success receipt (evidence-gated); visible-test coverage gaps cannot mask a dropped requirement; tier ceilings stay green. | — |
| TG-35 / P3 / open | Output-token verbosity discipline (verified gap, schema-3: CA output tokens 5.7× OpenCode over 12 multifile tasks — 114.5K vs 20.0K — full-file write payloads and prose; output is the costliest token class; the anthropic template already says "keep tool arguments minimal and exact" — check what the default/basalt-routed tier receives). Levers: minimal-diff edit guidance for the active template, patch-mode preference for large writes, output-per-turn ratio in the completion log. Measure against the schema-3 baseline before landing guidance changes. | Measurement record (output tokens/task vs baseline) + named prompt/template pin if guidance changes; tier ceilings (TG-23 ratchet) stay green. | TG-16, TG-23 |
| TG-36 / P3 / open | Python runtime matrix modernization (owner question 2026-12-25; answer + evidence in `analysis/2026-12-25-schema4-gemma-faceoff-diagnosis.md` §5): CI unit matrix covers 3.11/3.12 while the local dev venv runs uv-managed CPython 3.13.11 — local runs ahead of the CI-tested range. The 2026-12-25 bash interpreter trap (fixed in 8a1544e) was distro/version-independent — every Windows venv re-execs the base image through a launcher, so CreateProcess app-dir precedence hijacks bare `python` — hence no upgrade is a prerequisite for that fix. Scope: add 3.13 to the CI unit matrix; evaluate 3.14 once dependency wheels publish; optionally rebase the dev venv onto an official CPython build. | CI matrix extension green across the dependency set; any 3.13/3.14-surfaced failure becomes a named regression fix. | — |

Cross-references (no duplicate cards): G1 (Windows isolation is
process-tree-only) is DP-11 (open/blocked on hosts + policy decision — the
catalogue analysis confirms the gap); G4 (session lineage affinity) is deferred
until a gateway/proxy exists — WS-1 (`722738e`) already delivers wire
attribution, and the adoption delta is one `x-session-affinity` line in
`wire_session.py` when needed.

Dependency order: TG-1/2/3/4/6 are independent small slices; TG-5 after TG-4;
TG-7 is monitoring-only; TG-8, TG-9, TG-15, TG-16, TG-18 and TG-23 are
delivered (see rows above). TG-10–TG-14 derive from the 2026-12-25 cost/cache forensics
(`analysis/2026-12-25-token-cost-cache-stability-and-harness-comparison.md`);
TG-15–TG-23 derive from the same analysis plus the owner aspiration (smaller
models through steps, secure, leaner; built-in quality gates) with
source-verified gaps in the comparison field — TG-16 precedes TG-19 (measure
before mechanism); TG-20 complements TG-10; the rest are independent.
TG-24–TG-30 derive from the 2026-12-25 skill-systems mapping
(`analysis/2026-12-25-skill-systems-comparison-and-codingagent-gaps.md`)
against the owner skill aspirations (SE/QE enforced by default, easy custom
skills, trust sandbox for external skills) — TG-26 precedes TG-28; TG-27
interacts with TG-13/TG-23; the rest are independent. TG-31 is the phase-2
remainder of the delivered TG-18 timeout policy. TG-32–TG-35 derive from the
2026-12-25 schema-3 harness comparison
(`analysis/2026-12-25-schema3-harness-comparison-faceoff-multifile.md`) —
TG-32 precedes TG-33 (measure before root-cause); TG-33 interacts with TG-12
and TG-19; TG-35 must respect the TG-23 ceiling ratchet; TG-34's option
decision is recorded in its row (2026-12-25: (c) both, (a) as enforcement).
TG-36 derives from the 2026-12-25 schema-4 faceoff diagnosis
(`analysis/2026-12-25-schema4-gemma-faceoff-diagnosis.md` §5).

## Faceoff audit fixes (FA26) — 2026-12-26, assigned to qwen

Basis: [FA26 audit](audit/2026-12-26-qwen4-faceoff-full-audit.md), which holds the
evidence. Assignee: the qwen4 OpenCode session. State values: `open`, `partial`, `done`.
**One task per commit, in the "Working order" of the [small-model goal](#small-model-goal-sm--2026-12-26-assigned-to-qwen).** Phase 1 (FA26-1 to FA26-5) is done.
The next benchmark run stays blocked until FA26-11, FA26-12 and FA26-13 are done **and** the owner confirms that no fixing is in flight. Both agents
must be run again: the first baseline (OpenCode 4/4, CodingAgent 1/4) is not valid, because
OpenCode downloaded the upstream fix in all four cells and CodingAgent did in one.

| ID / priority / state | Scope | Acceptance | Depends on |
| --- | --- | --- | --- |
| FA26-1 / P0 / done (b69c4ba) | BUG: on Windows `bash()` runs CodingAgent's own `.venv` when asked for `.venv/Scripts/python.exe`. | `tests/unit/test_bash_relative_executable_resolution.py` | — |
| FA26-F5 / P1 / done (0372b47) | BUG: `.venv\Scripts\python.exe` loses its backslashes and is denied. | `tests/unit/test_bash_windows_separator_normalization.py` | FA26-1 |
| FA26-2 / P0 / done (babd963) | BUG: verification runs project tests with CodingAgent's Python (all OSes). | `tests/unit/test_workspace_interpreter_resolution.py` | FA26-1 |
| FA26-3 / P0 / done (e460fa5) | BUG: model calls have no output cap (one call produced 200,919 tokens). | `tests/unit/test_model_call_output_cap.py` | — |
| FA26-4 / P0 / done (cbb4a71) | BUG: one oversized turn erases the whole conversation. | `tests/unit/test_oversized_turn_preserves_history.py` | — |
| FA26-5 / P0 / done (b9007c5) | BUG: deleting a scratch file makes autonomous verification fail for good. | `tests/unit/test_verification_after_scratch_cleanup.py` | — |
| FA26-11 / P0 / done (cd30f87) | BUG: a stale pytest "last failed" entry makes verification fail and rolls back good work. | `tests/unit/test_last_failed_verification_scope.py` | FA26-2 |
| FA26-12 / P0 / done (f80c430) | BENCH: both agents can download the upstream fix. Block internet access and flag leaks. | `tests/unit/test_bench_network_isolation.py` | — |
| FA26-13 / P1 / done (6625b69, live fix 380fdd6) | BUG: security verification blocks on code that was in the file before the agent touched it. | `tests/unit/test_security_baseline_findings.py`, `tests/unit/test_security_baseline_live_paths.py` | — |
| FA26-F4 / P1 / done (62d7705) | BUG: `<turn_state>` and rolling pruning break prompt-cache reuse. | `tests/unit/test_append_only_prompt.py` | FA26-4 |
| FA26-6 / P1 / done (39a54723) | BUG: the "review" phase card tells a fixing agent not to edit. The unconditional sentence is gone: the card scopes report-only guidance to review-only requests and tells an agent that just edited to keep fixing; a scratch-file edit no longer switches to review, decided workspace-relative so system `Temp`/`tmp` path segments do not count. | `tests/unit/test_review_phase_card_scope.py` | — |
| FA26-F3 / P1 / done (49979f97, b390f72a; on `feat/night-4`, unmerged — review of night 4, 2026-12-31) | GAP: lint-only failures are not repaired. For qwen4: D4 of the [work order](plans/night/NIGHT-4.md). | `tests/unit/test_lint_only_repair_gate.py` | FA26-2, FA26-5 |
| FA26-F2 / P1 / done (fe190ff4, 4502f598; on `feat/night-4`, unmerged — review of night 4, 2026-12-31) | BUG: read-before-write credits files that only a bash command changed; the exit reason hides budget exhaustion. For qwen4: D2 of the [work order](plans/night/NIGHT-4.md). | `tests/unit/test_authored_content_credit.py` | — |
| FA26-F6 / P2 / done, see FE30-7 | GAP: a killed run leaves no receipt. | `tests/integration/test_progress_receipt_survives_kill.py` | — |
| FA26-F7 / P2 / done (`050d0de0`) | OWNER DECISION 2026-12-26: score final disk state, keep timeouts in the total, add a second pre-rollback score. | `tests/unit/test_bench_real_issues.py` (new cases) | — |
| FA26-F1 / P2 / done | GAP: no nudge to finish as the turn budget runs out. | `tests/unit/test_turn_budget_convergence_nudge.py` | FA26-F4 |
| FA26-F8 / P3 / done (`3a151d91`) | BUG: the `write_file` diff shows the text before formatting. | `tests/unit/test_write_receipt_matches_disk.py` | — |
| FA26-10 / P3 / done, reviewed 2026-12-29 | BUG: `FileDeleted` is never published; the delete branch is unreachable. | `tests/unit/test_file_deleted_event.py` | FA26-5 |
| FA26-7 / P3 / done (`f92dfa1e`, left as it is by the ticket's rule) | BUG: failed tools return `ok: true` around `status: error`. The reader check found 69 bare reads across 41 files (>10): the shape stays and is pinned; readers that need the truth check `status` beside `ok`; changing it is a ticket of its own. | `tests/unit/test_tool_result_ok_consistency.py` | — |
| FA26-14 / P3 / done, reviewed 2026-12-29 | BUG: a deleted file stays marked as deleted after it is re-created (FA26-5 follow-up). | new case in `tests/unit/test_verification_after_scratch_cleanup.py` | FA26-5 |
| FA26-15 / P0 / done (455bf94) | BUG: tests that already failed before the edit make verification fail and roll back a good fix. | `tests/unit/test_preexisting_test_failures.py` | FA26-11 |
| FA26-16 / P2 / done (`f583c595`, part of FA26-21) | BENCH: a CodingAgent run that hits the time limit leaves no record of what it did. | new test in `tests/unit/test_bench_network_isolation.py` | FA26-12 |
| FA26-17 / P0 / done (de005d3; Windows fix: verify there) | BENCH: an agent can read the answers in another run's files. | `tests/unit/test_bench_run_isolation.py` | FA26-12 |
| FA26-18 / P1 / done (3f2b003) | BUG: the history limit counts reasoning that is never sent. | `tests/unit/test_quota_counts_sent_tokens.py` | FA26-4 |
| FA26-19 / P2 / done (109c11d), **off by default** | GAP: `&&`, `;`, `2>&1` and `\| tail` are refused on Windows. The owner decides whether to turn it on. | `tests/unit/test_bash_steps_without_shell.py` | — |
| FA26-20 / P2 / open, **after the next benchmark** | GAP: file tools refuse every path outside the project, even one the user names. | `tests/unit/test_user_named_folders.py` | FA26-17 |
| FA26-21 / P1 / done (`ec76aa59`, `fbe14b76`, `f583c595`) | GAP: a run cannot be traced step by step, and a stopped run leaves almost nothing. Includes FA26-16. | `tests/unit/test_run_journal.py` | FA26-17 |
| FA26-22 / P1 / done (verify on Windows) | BUG: the TUI hid answer options, had no way to copy text, and `Ctrl+M` acted as Enter. | `tests/unit/test_tui_answers_and_choices.py` | — |
| FA26-23 / P1 / done (verify on Windows) | BUG: `doctor`, `diff`, `skill validate` and `system-prompt` crashed when piped on a non-UTF-8 Windows; color codes in pipes; no `--version`; unclear error without a model server. | `tests/unit/test_cli_output_everywhere.py` | — |
| FA26-24 / P2 / done | TEST: three TUI e2e journey tests make bare assertions on UI state right after a state flip; under load the cleanup lags and the gate goes red (gates #3 and #4, 2026-12-26). Each test passes in isolation and in the runs the others failed. — DELIVERED on `feat/tui-night`: the same checks wait now. | the three named tests pass in repeated runs under load, with the same checks | — |
| FA26-25 / P0 / done (verify with a rerun of 4497 and 440) | BUG: 35B runs stopped at 48 turns with 12 of 15 minutes left. Now 120 turns; the hidden limit of 72 tool calls rises with it. Cloud models: 150, to stay above. 9B and 12B stay at 24 (SM-8). | `tests/unit/test_turn_limit_reaches_the_work.py` | FA26-F4 |
| FA26-26 / P1 / done | BUG: a run that hit its limit reported only `settlement_deferred` and printed old tool output as its answer. | `tests/unit/test_run_stop_reason.py` | — |
| FA26-27 / P2 / done | BUG: a run that ends without a final text prints tool output as its answer, also when it succeeded (click-3362, baseline 2026-12-26). It now says which files changed. | `tests/unit/test_unfinished_answers.py` | — |
| FA26-28 / P2 / done (`d9837862`, `91ebb22b`) | GAP: two ideas from OpenCode 1.19.5 (`session/processor.ts`, `session/prompt.ts`). (a) Three identical calls in a row are stopped even when they succeed; CA stops only failing ones. (b) When the turns run out, one last answer without tools says what was done and what is open. Never count it as success. Done 2026-12-31: (a) an identical-call streak in `progress.py` stops at three whatever the results (the old identical-result path is preempted for identical calls -- contract change recorded in the moved test); (b) `maybe_turns_out_summary` in `frontier_exit.py`, attached after every branch decision, so the summary can never change the settled status. | `tests/unit/test_identical_call_guard.py` | FA26-25 |
| FA26-29 / P0 / done, compare with the 2026-12-27 rerun | BUG: the thinking limit never reached Basalt, neither `thinkingBudgetTokens` nor `--reasoning`. In pytest-440 six answers of 11,000 to 12,000 tokens took half of the run. Now 4,096 tokens per answer for the 35B; only the limit is sent, so the prompt cache stays. | `tests/unit/test_basalt_thinking_limit.py` | — |
| FA26-30 / P2 / open, part of SM-8 | GAP: 9B and 12B are set to thinking off, but Basalt never receives it. Decide with a benchmark: really off, or on with a limit. | `tests/unit/test_basalt_thinking_limit.py` | SM-3 |
| FA26-31 / P0 / done, verify with a rerun of 440 | BUG: a 35B run could compact its history only twice; the third time, at turn 105 of 120, ended pytest-440 and undid its edits. Now 5 times, and the reason is named. | `tests/unit/test_long_runs_can_compact.py` | FA26-25 |
| FA26-32 / P1 / done, verify with a rerun of 4497 and 440 | GAP: the context size of a local server was never read; a 35B run used 65,536 of 300,000 tokens. Now the server is asked. Working limit: 128,000 for the 35B; 9B and 12B stay at 32,768 (SM-8). `modelContextLimits` in the provider entry changes it for one model; `doctor` shows both numbers. | `tests/unit/test_server_context_size.py` | FA26-31 |
| FA26-35 / P1 / done, verify with a rerun of 4497 and 440 | BUG: the model's thinking was removed from every earlier step before a request. Basalt's Qwen template then writes an empty thought for each step, so what the model had only thought was gone one turn later. OpenCode's client sends it back. Now the 35B on Basalt gets it back. Internet APIs, 9B and 12B are unchanged (SM-8, FA26-30). `keepThinking: false` in the provider entry turns it off. | `tests/unit/test_basalt_keeps_thinking.py` | FA26-32 rerun |
| FA26-34 / P1 / done, verify with a rerun of 4497 and 440 | BUG: making room in the history kept only the goal, the edited files and the tool names; everything found in the older turns was lost (pytest-4497: five times). Now the checkpoint keeps the files read, searches, commands with results, and notes by the model that build on the earlier ones. 9B and 12B get notes too, before 30 messages. One extra model call each time, without thinking, at most 2,500 tokens. | `tests/unit/test_compaction_keeps_findings.py` | FA26-35 rerun |
| FA26-36 / P1 / done, verify with a rerun of 4497 and 440 | GAP in FA26-32: with 128,000 tokens allowed, old tool results were still cleared at about 46,000 tokens of history, without notes. Rerun on 89eb455: no prompt above 64,000 tokens; five clearings in pytest-4497, seven in pytest-440; the history was never compacted, so FA26-34 alone would not have run. Now a 35B on a large local server keeps old results until compaction. Test together with FA26-34. Others are unchanged. | `tests/unit/test_old_outputs_stay_until_compaction.py` | FA26-34 |
| FA26-47 / P1 / done, verify with a real run | OWNER DECISION 2026-12-27: the context set on the local server is the limit. The fixed working limits (128,000 for the 35B, 32,768 for 9B and 12B) are gone; `modelContextLimits` can still set less. Compaction starts early enough to leave room for the answer, and clearing without notes stays above it for every model. The memory estimate (`kv_cache_governor`) no longer overrules a server that reports its size. Simulated 100,000-token server: before, results were cleared at 43,000 tokens three times; now none up to 69,000. Tests that pinned the old limits were changed for this. | `tests/unit/test_server_sets_the_context.py` | FA26-32, FA26-36 |
| FA26-48 / P1 / done, verify with the next runs | GAP: the model still ran the whole test suite, as its instructions allowed "once, at the end". In pytest-440 on 21a8c3e that took about 205 s per run on Windows, and both timeouts came while waiting for a last command. Now: only the related tests, unless the task asks for more. Benchmark facts (3 runs each): 4bafc64 0.4/0.4/0, da0ccf0 0.4/0/0 (both zeros: 120 turns reached, edits undone), 21a8c3e 0.4/0.4/0.4 with 88 to 91 model calls. All three fixes miss the same three hidden cases: next user skipped, setup error, errors during teardown. Do not add hints for these cases: that would tune CodingAgent to this one benchmark. | `tests/unit/test_command_time.py` | FA26-46 |
| FA26-49 / P1 / done, measure on fresh tasks | FEATURE (owner, 2026-12-27: the harness enforces the quality steps, for any model). Before an answer is accepted, the harness checks facts and asks for one missing step at a time: a passing check after the last edit, trying the conditions that the change added, tests for the change, changed lines a fresh coverage report never reached, new packages the change added, clear breaches of coding principles, scratch files. `quality_steps: false` turns it off for a comparison. Why: all three fixes of pytest-440 on 21a8c3e stopped at conditions that the model added and never tried. pytest-440 gave the idea, so it cannot prove the effect: use fresh tasks. Next: prove that a bug was reproduced before the edit, and that a new test fails without the change. | `tests/unit/test_quality_steps.py` | FA26-48 |
| FA26-50 / P1 / done, measure on fresh tasks | FEATURE (owner, 2026-12-27): a read-only reviewer instead of the self-check of new conditions. One model call with a clean context (task, change, list of new conditions), no tools, at most three problems with a concrete situation, one round. The main model reproduces a problem before it fixes it. `reviewer` in the user `config.json` sets `enabled`, `provider`, `model`, `timeout_s`; an untrusted workspace cannot set it. No usable answer: the old self-check. Compare: `quality_steps: false`, `reviewer: false`, default. Remove it if it does not score better. | `tests/unit/test_reviewer.py` | FA26-49 |
| FA26-51 / P1 / done, verify with the next runs | FEATURE (owner, 2026-12-27: no long test suites for small edits). In a project with more than 25 test files a whole-suite command is refused with the names of the related tests, unless the task asks for it or the operator approved the command. The check after a run follows the size of the change: small changes are checked in targeted mode for large models too, and Go and Rust test only changed packages. No extra time limit: `bash` already stops after 120 s. | `tests/unit/test_whole_suite.py` | FA26-48 |
| FA26-52 / P1 / done, verify with the next runs | FEATURE (owner, 2026-12-27: quality before time, do not choke larger models). `effort` in the user `config.json`: `fast` (the old limits), `normal` (default), `thorough`. Turns are a safety net (500, thorough 2000; was 24 for 9B/12B, 120 for 35B, 150 above). A run is stopped by `progress.py` when 15 turns in a row bring no new result, after a hint at 6; the attempts are limited by `recovery_limit` as before. Reviewer: 15 minutes and 24,000 tokens instead of 3 and 8,000, and a second look after a fix. `timeout_s`, `max_tokens` and `rounds` can be set by hand. Settlement is unchanged. Open: the size of a model is still guessed from its name. | `tests/unit/test_effort_and_progress.py`, `tests/unit/test_reviewer.py` | FA26-50 |
| FA26-53 / P0 / done, verify with the next runs | BUG (benchmark d4bf2ea, 2026-12-27: pytest-15471 1/1/1, pytest-440 0/0.4/0). Both zeros stopped at 120 turns after the final check had sent finished work back, and the edits were undone. Causes: (1) our own test run rewrote the cache of pytest, which counted as `workspace_changed`; (2) test files that need a package that is not installed cost a round; (3) "All tests should output the same" in the pasted report switched off the refusal of whole suites (about 200 s in each run); (4) the review and the request to delete scratch files were skipped in the last quarter of the turns, so a scratch test was checked as part of the change. New: tests named like the module are found in any folder, and `.codingAgent/run_log.jsonl` keeps the commands, answers, requests and reviews. | `tests/unit/test_final_check_is_fair.py`, `tests/unit/test_run_log.py` | FA26-49 to FA26-52 |
| FA26-54 / P0 / done, verify with the next runs | BUG (benchmark 6571734, 2026-12-27: pytest-440 0.6/0/0.4, pytest-15471 1/0/1; nothing was cut off or undone, leak check clean). (1) pytest-15471 run 2: the reviewer asked for the old behavior back, against the text of the report, and the model gave up a correct fix. The reviewer now quotes the task; a quotation that is not there is marked, and the model first says what the task asks for. (2) The edit guard blocked a file after six edits that worked. Now more than half have to fail. (3) The second look brought no fix in three of three runs and cost 2 to 4 minutes: `normal` has one round. The first look found a real mistake in each pytest-440 run. pytest-440 run 2 kept the output out of every report: consistent, as the report asks, but not what the hidden tests want. | `tests/unit/test_guards_do_no_harm.py` | FA26-50, FA26-52 |
| FA26-56 / P1 / done, measure with `scripts/eval_review.py` | FEATURE (owner, 2026-12-27: catch bugs without dropping good work; no extra command, the owner only gives tasks). Compared with OpenCode: its `/review` is a separate subagent that a person starts; it reads whole files, has to be certain, and only reports. Taken over: the reviewer sees the whole file when it fits, and must be certain. New, because runs here are unattended: the harness keeps the version before the review; a fresh call sees the task and the difference, and sends the model back only with words that really are in the task; a change made without trying the reported situation has to be shown. `eval_review.py` tries both on 12 cases in minutes, two of them from benchmark 6571734. Next: count helpful and harmful reviews per benchmark; switch the reviewer off if it does not help more than it harms. First eval with qwen4 (ff2e674, 5 repeats): good repairs kept 15/15, right code left alone 15/15, mistakes found 13/15, spoiled work noticed 6/15. Five of the nine misses were a bug here: a quoted sentence of four words did not count. Fixed: 11/15 on the same answers. The other four overlooked "only when none is given"; the prompt now goes through the task sentence by sentence, and a run asks up to three times. Second eval (a57095f): spoiled work noticed 24/25, good repairs kept 25/25, right code left alone 15/15, mistakes found 10/15. All five misses were `finalizer-loop`: one answer was right but not recognized, three guessed about helper functions that the case did not show. The case shows them now; the prompt asks about loops that fail in the middle and forbids guesses about code that is not visible. Third eval (a5f7cfb): 24/25, 25/25, 19/20, 17/20. Benchmark pytest-15471: 5 of 6; no review did harm. In run 2 the model itself misread "only build the default when none is given" and the reviewer missed it, so the reviewer now goes through the task sentence by sentence as well; five new cases, among them this one. Fourth eval (91252bb): 23/25, 25/25, 30/30, 29/35. Benchmark pytest-15471: 6 of 6, 47-76 s per run. qwen4-35b-a3b passed the eye test. Tuning ends here. | `tests/unit/test_second_opinion.py`, `tests/unit/test_eval_review.py` | FA26-50, FA26-54 |
| FA26-57 / P0 / done | A correct fix is undone when the model saw the test fail before the fix. (1) On Windows without WSL no result counts as "sandbox enforced", so the red-green debt can never be paid; every language. (2) Everywhere: pytest updates `.pytest_cache/v/cache/lastfailed` when a test turns green; `capture_workspace_file_state` counts that as a change of the code after the pass, so the pass is lost and the test must run once more. DELIVERED on `feat/picture-files-and-checks` after the owner said yes (2026-12-27): user setting `"sandbox"`: `required` (default), `optional` (results count without a sandbox where there is none) or `wsl`; a pytest run that changes only its own `lastfailed` is no change of the code. Found by simulation; `scripts/try_real_model.py` measures it with the real model. | `tests/unit/test_red_then_green_without_sandbox.py` | PK-1 |
| FA26-58 / P2 / done | GAP: the step "add tests" made the model change the test file although the task said "fix the code, not the tests", and although a test had just turned from red to green (real qwen4, `try_real_model.py`). A small change that turned a failing test green needs no further test; more ways to say "leave the tests" are understood. | `tests/unit/test_quality_steps.py` | none |
| FA26-59 / P0 / done | BUG: the output of a build counted as edits of the run. The security scan cannot read `bin/*.dll`, so it failed, and correct work was undone (both C# tasks of the first `bench_packs.py` run; the model had solved them and then fought the message for 60 turns). Output of .NET, CMake, web, Gradle, Godot and compiled files beside the source are left out now; files that git tracks always count. Media, documents and 3D files with the right first bytes count as assets. | `tests/unit/test_build_output.py` | none |
| FA26-60 / P1 / done, verify on Windows | BUG: on Windows `ls` ended with "The system cannot find the file specified", and `npm`, `npx`, `tsc` (`.cmd` files) could not start by their name. Now their whole path is used, never one from the current folder; tools of Git for Windows are found. Arguments with signs that `cmd.exe` would run are refused for `.cmd` files. | `tests/unit/test_windows_programs.py` | none |
| FA26-61 / P0 / done | BUG: ESLint ran in projects that do not use it, could not start, and correct work was undone (`js-template`). ESLint needs a configuration, `tsc` a `tsconfig.json`, and a test runner its own copy in `node_modules`. ESLint 9 is read as JSON; exit code 2 is a problem of ESLint, not of the code. | `tests/unit/test_js_checks_fit_the_project.py` | none |
| FA26-62 / P1 / done | BUG (same run): `template.js` counted as a scratch file because of "temp". The model was asked to delete the solution, and the reviewer did not see it. Whole words only, and never a file that the task names. "basic interpolation" in a comment counted as a password. The reviewer took a complaint in the task for a wish; one line in its prompt and one eval case. | `tests/unit/test_js_checks_fit_the_project.py` | none |
| FA26-63 / P0 / done (owner, 2026-12-28) | FEATURE: work that fails its checks stays, unless it is dangerous, and is noted in `.codingAgent/unfinished/N.md` as a complete follow-up task; `/unfinished`, `--unfinished`. A check that could not run is named and does not send the model off to repair it. `"on_failure": "undo"` is the old behavior; four tests of it now switch it on. A task that asks for passing tests accepts no old failures. | `tests/unit/test_unfinished_work.py`, `tests/e2e/test_tui_unfinished.py` | none |
| FA26-64 / P0 / done | BUG: the secrets filter replaced ordinary code by `[REDACTED]` in the history of a local model, and the model wrote the placeholder into files. A local model sees its own calls unchanged; the placeholder is refused in files. | `tests/unit/test_placeholders_stay_out_of_files.py` | — |
| FA26-65 / P0 / done | REVIEW: 25 findings of an outside review of FA26-59 to FA26-63, all repaired: the note of unfinished work (secrets, links, private mode, cancel, line endings, malformed notes), files that were never scanned, a missing tool, source beside a CMake cache, ESLint and JS runners, programs of the project folder on Windows. | `tests/unit/test_kept_work_review.py` | — |
| FA26-66 / P1 / done, measure | FEATURE: with `"sandbox": "optional"` command chains, `python -c` and `node -e` run without a shell; `dir`, `copy` and the like name the tool to use; "model " no longer counts as `del `. Refusals cost several turns per task in the benchmark of 2026-12-28. | `tests/unit/test_commands_without_sandbox.py` | — |
| FA26-67 / P0 / done, measure | BUG (benchmark of 2026-12-28, d0a6622): (1) the reviewer saw only code files, so it called finished changes of `index.html` and `style.css` missing. (2) A review without a usable answer started a second round of tests by the model, 15 turns; it is asked once more now, and CHECK lines alone count. (3) `write_file` lost the last line break and turned CRLF into LF. | `tests/unit/test_fewer_wasted_turns.py` | — |
| FA26-68 / P1 / done, try with Muse Glimmer | FEATURE (owner, 2026-12-28): a headless run asks the local server for its models: the only one is used, `--model` takes a part of a name, and what does not fit is said. Muse Glimmer counts as a model that thinks. The TUI does the same after its start and says so (TUI-3). | `tests/unit/test_served_model.py` | — |
| FA26-69 / P1 / done, measure | BUG (benchmark of 2026-12-28 on 18f57ca, `js-template` round 2: 52 turns): (1) `edit_file` said "similarity 100%" but not that one brace was missing; the first difference is named now. (2) After a review the model had to undo and redo a right change as proof, 21 calls, although all three second opinions said keep; asked now only when they do not. (3) A to-do list was made for finished work. (4) A refused `rm` or `find` names the tool to use. | `tests/unit/test_clear_edit_errors.py`, `tests/unit/test_second_opinion.py` | — |
| FA26-70 / P2 / done | FEATURE (TUI-1): the TUI says "Reviewing the change" while the reviewer thinks, and its result. | `tests/unit/test_review_is_announced.py`, `tests/e2e/test_tui_review_status.py` | — |
| FA26-71 / P1 / done | BUG HUNT by qwen4 (`fix/bug-hunt-bugs`, 2026-12-28), nine fixes, each proven on the old code: the question bar of the TUI never opened for a question of the model and never showed the answer; a deleted file was invisible to the reviewer; `/undo` also removed the answer before; the token budget showed 1% as 100% and never warned; a command chain ran past its time limit; a pack check that starts with `{python}` never ran; two checks of the same name lost a result; `~` in `CODINGAGENT_DATA_DIR`. Review: the warning comes once, not after every tool call. | the tests named in the commits | — |
| FA26-72 / P1 / done | BUG HUNT, second part: an error of a run could show a secret in the chat; the badges `[running]`, `[auto]` and `[permissive]` were never visible, first as markup, then for lack of room; the `@` picker broke Windows paths and lost its marker after eight files; the diff view hid removed lines such as `-- note`. `/queue` while nothing runs keeps the prompt on purpose and now says so. | `tests/e2e/test_tui_bug_hunt.py` | — |
| FA26-73 / P1 / done | CORE HUNT by GPT Luna (`hunt/core`, 2026-12-28), 28 defects in undo, file tools, checks, settlement, context and the model adapter, see [the handoff](audit/2026-12-28-claude-hunt-core-handoff.md). Review found one regression: a step that created a folder with files in it could not be undone any more; now its files go first, then the folder, and a file of the user stays. A tool call with empty arguments is kept. | `tests/unit/test_core_hunt.py`, `tests/unit/test_undo_of_new_folders.py` | — |
| FA26-74 / P1 / done | A changed file needs a new read only when a write could lose work: the same bytes stay known, an edit by exact text is checked against the file as it is, and a whole-file write after such an edit still needs a read. | `tests/unit/test_changed_files_and_long_tasks.py` | — |
| FA26-75 / P2 / done | A task too long for the context keeps its start and its end, with a note for the model and a warning in the log, instead of losing the end. | `tests/unit/test_changed_files_and_long_tasks.py` | — |
| FA26-76 / P1 / done | One changed line restyled the whole file with ruff, prettier and others, also in projects that do not use them, and left `.ruff_cache` folders. The formatter now runs only when the project uses it, and only on files that were already in its form. | `tests/unit/test_formatter_follows_project.py` | — |
| FA26-77 / P2 / done | `python - <<'EOF'` was refused, and the model wrote, ran and deleted a file instead; it now runs as `python -c`, under the same checks. The word "service" in a path or a text no longer blocks a command; the program `service` stays blocked. Evidence: py-logsum, 22 turns, benchmark of `ddb7c4e`. | `tests/unit/test_script_as_input.py` | — |
| FA26-78 / P2 / done | `\| grep -A 12`, `-B` and `-C` were refused (three turns in a row in game-snake); a refused `rm` now names the delete_file tool. Evidence: benchmark of `0e4a7f8`. | `tests/unit/test_detours_of_the_benchmark.py` | — |
| FA26-79 / P2 / done | A folder whose files the session wrote or read itself can be deleted without reading the folder first; a folder with any other file still needs it. | `tests/unit/test_detours_of_the_benchmark.py` | — |
| FA26-80 / P2 / done (`45270fda`), quiz numbers pending the owner's run | The reviewer missed a crash in `Sort()` with an empty slot in front (cs-inventory, benchmark of `0e4a7f8`), and spent its two remarks on cases the task does not name. Add it as a reviewer quiz case first, then improve the instructions against the quiz. Done 2026-12-31: the `sort-empty-slot` case (the original task text was not vendored with the benchmark; reconstructed in the established style, the source field says so) and the two instruction clauses -- each problem about a case the task names, and every first-element access checked for the first slot being empty. The owner runs `python scripts/eval_review.py --repeats 5` (the quiz uses the benchmark server: not while a benchmark runs; `--only sort-empty-slot` first if wanted). | `tests/unit/test_eval_review.py`, `tests/unit/test_reviewer.py` | — |
| FA26-81 / P1 / done | OpenCode left a file `nul` in game-snake, and the benchmark stopped, because Windows cannot copy it. Such names are left out and deleted; `--resume` goes on when only the benchmark script changed. | `tests/unit/test_bench_packs.py` | — |
| FA26-82 / P0 / done | A fresh TUI started in the old role Lead Architect, which is read-only: the model got no tools to edit files or run commands. The three old roles are gone; BUILD is the default, PLAN (Shift+Tab) reads only and may have its own model. | `tests/e2e/test_tui_shows_the_work.py` | — |
| FA26-83 / P1 / done | The chat shows the work: thoughts (`/thoughts` hides them), every tool call once and in words, the end of command output, one diff per change; the sidebar has the to-do list, changed files with line counts and a running clock. Each result was shown twice, the second time as raw data, and thoughts were never sent. | `tests/e2e/test_tui_shows_the_work.py` | — |
| FA26-84 / P2 / done | A model on this computer costs nothing; `/help` is grouped by purpose; `/tasks`, `/thoughts`, `/models`, `/exit`; `Ctrl+M` (Enter in many terminals) is gone, and reverting a session is `Ctrl+Z`, because `Ctrl+R` opens the list. | `tests/e2e/test_tui_shows_the_work.py` | — |
| TUI-7 / P1 / done | Settings: add a provider of your own (name, address, optional key), choose models in a searchable list instead of 64 lines in the chat, test the connection, a check of every option. | — | — |
| TUI-8 / P1 / done | API keys are in the user folder with owner-only rights, but as plain text. On Windows encrypt them for the user account; never in the project folder, logs or exports. | — | — |
| TUI-9 / P2 / done (`4c9315ff`) | Plan mode may write plan documents, and only those. Done 2026-12-31: the rule sits in `plan_mode.py` (a markdown file under a `plans` directory is not held back) and both gates take it from there -- the loop gate and the pipeline gate; bash, git and every other path stay blocked pending approval. 2027-01-01: the path is checked after links are followed (the card's trap) -- a link out of a `plans` directory cannot hide a file that is not a plan document; a path that cannot be resolved fails closed. The card's open points are recorded on the card itself. | `tests/unit/test_plan_mode_writes.py` | — |
| TUI-10 / P1 / done, reviewed 2026-12-29 | A TUI test suite that works as a user does, from the first start ([plan](plans/tui/PLAN.md)). | `tests/e2e/test_tui_first_day.py` | TUI-7 |
| TUI-11 / P1 / done | The project is chosen in the TUI: `--last-project` opens the project of the last time, the first start shows a list, `/project` opens another one in a process of its own, so trust and permissions do not go along (owner, 2026-12-29). | `tests/e2e/test_tui_projects.py` | — |
| TUI-12 / P1 / done | Work is visible as soon as a message is sent: a line above the input with seconds and what goes on. On the owner's PC the first answer took 34 s and only the sidebar moved. A question ends with one line instead of an empty receipt. | `tests/e2e/test_tui_projects.py` | — |
| TUI-13 / P1 / done, try on Windows | The classic Windows console showed `?` for round corners, ticks and arrows: they are translated on the way to the screen; `CODINGAGENT_PLAIN_CHARS` (1 or 0) decides otherwise. A new session showed 32,768 as context, whatever the server had. | `tests/e2e/test_tui_projects.py` | — |
| TUI-14 / P1 / done | The view before the first message is calm: name, message box, mode, model, project and branch in the middle, no sidebar (as OpenCode, owner 2026-12-29). The sidebar never showed the Git branch; it is read from the files of Git now. | `tests/e2e/test_tui_projects.py` | — |
| TUI-15 / P1 / done | A calmer conversation, "not too much going on but enough information" (owner, 2026-12-29): no frame around the answer; one line under it with mode, model, seconds and copy; mode, model, server and context under the message box; the sidebar has the name of the conversation, tasks, changed files, context, MCP servers and place, and leaves out what is empty; the end of a change says what was changed and checked, the rest is in "Details". The status of the reviewer stands in the working line. | `tests/e2e/test_tui_projects.py` | TUI-14 |
| TUI-16 / P1 / done, measure on the owner's PC | Time to the first answer. Ours, measured with a server that answers at once: 3.1 s before the first request, now 0.3 s. The index is made at the start in the background; a whole sentence is no longer looked for in every file; a message that was sent does not change later, so the server reads nothing twice. Answers of local servers appear while they are written; pieces of a streamed text could arrive in the wrong order and now cannot. | `tests/unit/test_speed_of_the_first_answer.py`, `tests/e2e/test_tui_projects.py` | — |
| TUI-18 / P1 / in progress | The TUI works the same on Windows, macOS and Linux and needs no special terminal, font or program: a workflow runs its tests on all three; `Ctrl+J` or a backslash for a new line, `Tab` then `Y`/`N` for approvals, plain characters for consoles with a small font. | `.github/workflows/tui-platforms.yml` | — |
| FA26-86 / P2 / done (`521b3339`), measurement pending the owner's Basalt | When a new task begins, the thoughts of the earlier one are left out of the request, and the server reads everything after the first of them again. Measure on Basalt whether keeping them helps: its template may drop them anyway. Look at the cached tokens it reports. Done 2026-12-31: the mechanism found -- the task-boundary sync wrote the final history back carrying only the structured tool fields, so the next task's request dropped the thoughts the earlier task's last request had included, and the prefix cache broke at the first dropped thought. Both sync branches now carry the thought fields (`_CARRIED_MESSAGE_FIELDS` in `inference_loop_responses.py`); adapters strip what a provider refuses at send time. The measurement is `python scripts/measure_task_boundary_cache.py --both` (two tasks in one process, keep vs drop arms, the cached tokens of task 2's first model call): the owner runs it with the Basalt server up, not while a benchmark runs. | `tests/unit/test_basalt_keeps_thinking.py` | TUI-16 |
| FA26-87 / P1 / open | FEATURE (owner direction 2026-12-27; ratified 2027-01-02 "Do it" — analysis §5 O1, decision (f)): short atomic guidance the harness brings in step by step — first step the fixed bug-fix path (reproduce, cause, fix, check, clean up), one card per step; tested against the baseline before it ships; 100k context the smallest usable plan. The adjacent SM-6 check (`07c1c5a7`, off by default) is the cheap F3 experiment: enabling it tests whether a root-cause check converts any F3 runs. TG-23 SMALL ceiling (977 tok) stays green or is raised deliberately in the same change. Measured on the SM-9 baseline, never against held-out. | named test: guidance card injection + tier-ceiling pin | SM-3, TG-23, SM-6 |
| FA26-88 / P1 / open | VERIFIER (analysis §4 V2, ticketed 2027-01-02 "Do it" — decision (h)): revert/mutation check on agent-authored tests — apply the agent's patch, run its tests, expect pass; revert, re-run, expect fail; a receipt that passes both ways proves nothing and is rejected. Catches the tautological-receipt variant of the 4497 F1 family; deterministic, cheap, in-run. Companion to SM-5 (V1, done log-only). | named test: `tests/unit/test_fa26_88_revert_check.py::test_mirror_test_receipt_fails_the_revert_check` — red-landed 2027-01-02 under the code freeze (xfail-strict pinned, removed in the code commit); code lands after SM-9 (b) | SM-5 |
| FA26-89 / P1 / open | VERIFIER (analysis §4 V3, ticketed 2027-01-02 "Do it" — decision (h)): shape-matched evidence for outcome-shape requirements — parse the expected outcome shape from the requirement text (exception type/message, output shape, error count) and have the verifier re-run the scenario and check the shape, not merely test pass/fail. V1+V3 together would have caught all three 4497 CA runs; V2 and V3 are complementary (V2 rejects receipts that prove nothing, V3 receipts that prove the wrong thing). | named test: `tests/unit/test_fa26_89_shape_evidence.py::test_4497_shape_is_checked_not_the_mirror_test` — red-landed 2027-01-02 under the code freeze (xfail-strict pinned, removed in the code commit); code lands after SM-9 (b) | SM-5, TG-34 |
| FA26-90 / P2 / open | VERIFY-STAGE (analysis §4 V4, ticketed 2027-01-02 "Do it" — decision (h)): run the repo's visible tests against the final patch at finalize; the repo suite is in the workspace at finalize. Catches p2p regressions and pollution effects and binds the completion claim to the repo's own yardstick. The 440 OC r3 re-grade (2027-01-02, NIGHT-5 decision (j)) shows the shape: the agent's fix broke `keeps_indirect_user_alive` and its own verification never ran it — F4/F6 re-attributed to the patch; V4 is the fix family. | named test: a finalize that breaks a visible repo test surfaces the regression | SM-5 |
| FA26-91 / P1 / open | FINALIZE (analysis §4 V5, ticketed 2027-01-02 "Do it" — decision (h)): bind the completion claim to the receipts via the debt tracker — a high-risk claim without a matching receipt surfaces as explicit debt in the completion message, not a success claim. Evidence both directions: 4497 claimed done on f2p 0/3 (overstated); markdown-it CA r2 self-reported failed while the grader says resolved (understated) — analysis §8.2. Honest partial credit instead of false success. | named test: `tests/unit/test_fa26_91_claim_debt_binding.py::test_4497_claim_downgrades_to_debt_not_success` — red-landed 2027-01-02 under the code freeze (xfail-strict pinned, removed in the code commit); behavioral red: the contract currently returns a bare MUTATING success; code lands after SM-9 (b) | SM-5 |
| FA26-92 / P2 / open | LOOP-POLICY (analysis §5 O2, ticketed 2027-01-02 "Do it" — decision (i)): progress-aware exploration budget — N tool calls with no diff toward the requirement forces convergence; the loop carries loop-limit behaviour, the missing piece is a progress signal (diff-toward-requirement). The 311-file `.hypothesis` delta (OC 4497 r3, F5) is the cost signal that should have tripped it. | named test: a no-diff exploration spiral trips the budget | SM-3 |
| FA26-93 / P2 / open | LOOP-POLICY (analysis §5 O3, ticketed 2027-01-02 "Do it" — decision (i)): time-budget awareness — the agent knows the remaining window and prioritises a minimal complete fix over exploration; converts cap time into graded credit on the 900/1200 s conditions too (the F2 timeout-burn family). | named test: remaining-window awareness steers convergence | SM-3 |
| FA26-94 / P2 / open | FINALIZE-HYGIENE (analysis §5 O4, ticketed 2027-01-02 "Do it" — decision (i)): scratch files added during the run (`scratch/`, `repro/`, `_review/`, `.hypothesis/`) are cleaned or flagged in the delta before finalize; Windows path validation for the `\uf03a` family (a path used as a filename — 440 OC r1). The 2027-01-02 re-grade killed the grading-collection mechanism (NIGHT-5 decision (j)) — the hygiene value is delta clarity and the V4 binding, not collection safety. | named test: a dirty delta is cleaned or flagged before finalize | SM-5 |
| TUI-17 / P2 / open | A browser view on the same engine as the TUI, after the TUI is usable: only on this computer, with a key in the address, the same approvals; starts from [headless](analysis/2026-12-26-headless-plan.md) events. No separate app until this is in use (question of the owner, 2026-12-29). | — | TUI-7, TUI-8, TUI-15 |
| TUI-19 / P1 / done, the first release is the owner's (tag `v0.1.0`) | Install like OpenCode, no `.exe` (owner, 2026-12-29): one line for PowerShell and one for a shell that install `uv` if it is missing and then CodingAgent from the repo or a release; a version tag runs the tests and publishes the package on GitHub; `codingagent upgrade`, and a short note in the TUI when a newer version exists. `uv tool install` from a copy of the repo works already, with the JSON files. [Work order](plans/tui/WORK-ORDERS.md). | `pyproject.toml`, `.github/workflows/`, `src/cli/` | TUI-7, TUI-8 |
| TUI-20 / P1 / done | The screen says what is true about this message: a server that stopped no longer shows the answer of the message before; a question after a change no longer says "Changed" and "Checked"; the clock says that it waits for Allow or Deny; the state of the server follows the messages. | `tests/e2e/test_tui_says_what_is_true.py` | — |
| TUI-21 / P1 / done | A question for permission stands once, above the message box, with the whole command (it was cut after 120 to 200 characters, so its end could not be read before allowing it). The conversation keeps one line: what was asked, allowed or denied. | `tests/e2e/test_tui_one_question.py` | — |
| TUI-22 / P1 / done | `/` shows the commands with an explanation; letters filter, arrows choose, `Tab` or `Enter` takes, `Esc` closes. Paths and unknown words are sent. What is not on the screen takes no keys. | `tests/e2e/test_tui_command_list.py` | — |
| TUI-23 / P2 / done | One size for the context (`context_in_use.py`) in the sidebar, settings, `/status`, `codingagent status` and `doctor`, with its source. A limit of the user now also holds when the server reports no size, and a model without a known size no longer keeps the size of the model before. | `tests/e2e/test_tui_one_context_number.py` | — |
| TUI-24 / P1 / done | Starting on Windows: `start-codingagent.cmd` stands in the main folder and in the README; a failed start keeps the window open and gives its exit code back (the `.bat` always said 0); the old PowerShell no longer stops at a warning of pip; uv brings Python when there is none. | `tests/unit/test_startup_scripts.py`, really run on Windows by GitHub | — |
| TUI-25 / P1 / done | From the first start of the owner on Windows (2026-12-30): a chosen server that does not answer is looked for on this computer at the ports in `src/config/local_servers.json` and used when it is the only one, else the user is told what runs; the answer of a server that is not in use no longer takes its place under the message box; a short conversation starts at the top of a big window. | `tests/e2e/test_tui_finds_the_server.py` | — |
| TUI-26 / P1 / done | Fewer questions (owner, 2026-12-30): a yes for the session covers a kind of command and says which; turbo (`Ctrl+T`, `/turbo`) asks nothing until it ends; a look into the project is not asked for; and after an Allow the command is no longer refused with "needs approval". Refusals, deny rules and the sandbox stay. | `tests/unit/test_session_approvals.py`, `tests/e2e/test_tui_trust_and_calm.py` | — |
| TUI-27 / P1 / done | The first real day of the owner (2026-12-30): long output opened itself, now three lines and a click; only the chosen server is asked at the start; a server on this computer wants no key, whatever its name is; a start in a folder of a project opens the project; a stop without a change does not say "changes undone" and offers no copy; "review" of documents no longer points to the review of a code change; all is drawn again when the window changes its size. | `tests/e2e/test_tui_trust_and_calm.py`, `tests/unit/test_only_the_chosen_server_is_asked.py` | — |
| TUI-28 / P1 / done | OpenCode and CodingAgent compared in a real terminal with the same scripted model (owner, 2026-12-30): [comparison](analysis/2026-12-30-tui-map-and-comparison.md). What is to do is in TUI-29 to TUI-37, in this order. | — | TUI-27 |
| TUI-29 / P0 / done | A message sent while the agent works is never lost; it was dropped when the run ends before the next call of the model, and the screen still said `INJECTING` ([plan](plans/tui/PLAN.md)). | `tui/tui_src/ui/_bridge_agent.py` | — |
| TUI-30 / P1 / done | One final answer: a try that a check sent back is not shown as the answer, one line says why the work goes on, and the end is short ([plan](plans/tui/PLAN.md)). [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/` | — |
| TUI-31 / P1 / done | On Linux a check whose program exists but is not visible in the sandbox is "not run", not "failed"; it cost 3 to 4 more calls of the model ([plan](plans/tui/PLAN.md)). | `src/tools/sandbox.py` | — |
| TUI-32 / P1 / done | `Ctrl+P` shows our commands in groups with their keys, and only models that are set up; `/` shows no second names ([plan](plans/tui/PLAN.md)). | `tui/tui_src/ui/palette_provider.py` | — |
| TUI-33 / P1 / done | Everything on the screen once: the question as `$ command`, thoughts in one line, failed calls in red, the change with line numbers, a quiet sidebar ([plan](plans/tui/PLAN.md)). | `tui/tui_src/ui/` | — |
| TUI-34 / P1 / done | `/undo` takes back the message and the files of that turn, `/redo` returns them ([plan](plans/tui/PLAN.md)). [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/` | — |
| TUI-35 / P2 / done | Message box: `@` works at once and leaves out caches, `!command` runs a command, long pasted text is one line ([plan](plans/tui/PLAN.md)). [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/components/` | — |
| TUI-36 / P2 / open | `/diff` opens a view with files and changes ([plan](plans/tui/PLAN.md)). [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/screens/` | — |
| TUI-37 / P2 / open | Keys can be changed, first and last message, own editor, a message of the system when the work is finished or a question waits ([plan](plans/tui/PLAN.md)). [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/` | TUI-32 |
| TUI-38 / P2 / open | `/rules`: the rules of a project with their kind, add one with its check shown before it counts, remove, an exception for one task, take over `AGENTS.md` with an own yes for each command ("What S9 needs from the window" in the [report](plans/quality/REPORT.md)). An exception holds for the task, not for the whole session. [Work order](plans/tui/WORK-ORDERS.md). | `tui/tui_src/ui/` | SEC-5 |
| TUI-39 / P2 / open | The TUI reflection of Q4: the receipt shows "Bug found" in its own colour and its own words (not "Not finished" or "failed"), and `/bugs` mirrors `codingagent --bugs` (list, go on with N, close, the report text). The receipt core is delivered (`503df00e`: `src/core/orchestration/task_receipt.py`, `src/acp_server/receipt.py`); the parity test `tests/unit/test_acp_receipt.py::test_the_receipt_words_are_the_terminal_s_own` pins the two wordings together. [plan](plans/quality/PLAN.md) Q4. | `tui/tui_src/ui/` | QA-2 |
| APP-1 / P2 / done, for qwen4 | CodingAgent speaks the open standard ACP, so that apps and editors that exist can be its window: `codingagent acp`, handshake, answers, stop, a question about trust ([plan](plans/app/PLAN.md), [work order](plans/night/NIGHT-3.md)). | `src/acp_server/` | — |
| APP-2 / P2 / done, for qwen4 | ACP: tools, changes and approvals; no answer is a no ([plan](plans/app/PLAN.md), [work order](plans/night/NIGHT-3.md)). | `src/acp_server/`, `src/core/orchestration/approval_gate.py` | APP-1 |
| APP-3 / P2 / open | ACP: the settings of a trusted project (`permissionMode`, `model`, `maxTurns`), which `codingagent acp` does not read yet; sessions shared with the terminal, models, context; one process for each project ([plan](plans/app/PLAN.md)). For qwen4: D5 of the [work order](plans/night/NIGHT-4.md). | `src/acp_server/` | APP-2 |
| APP-4 / P2 / done, for qwen4 | ACP: questions of the agent, receipt, unfinished work ([plan](plans/app/PLAN.md), [work order](plans/night/NIGHT-3.md)). | `src/acp_server/` | APP-2 |
| APP-5 / P2 / open | ACP: contract tests, guide for Panda, Zed and JetBrains, one task by hand; then the owner decides about an own app ([plan](plans/app/PLAN.md)). | `docs/GUIDE.md` | APP-4 |
| APP-6 / P3 / waits for the decision | `codingagent web`: the app in the browser of this computer, with a secret and a check of the origin ([plan](plans/app/PLAN.md)). | `src/acp_server/` | decision after APP-5 |
| APP-7 / P3 / waits for the decision | Our own app as a small copy of Panda (Apache-2.0) ([plan](plans/app/PLAN.md)). | own repository | APP-6 |
| APP-8 / P3 / waits for the decision | Desktop app with installers ([plan](plans/app/PLAN.md)). | own repository | APP-7, TUI-19 |
| APP-9 / P3 / open | CodingAgent in the ACP registry ([plan](plans/app/PLAN.md)). | — | APP-5, TUI-19 |
| FE30-3 / P0 / done | A multi-line edit keeps the line endings of the file; today the changed lines get `\n` in a file with `\r\n`. | `tests/unit/test_edits_keep_line_endings.py` | — |
| FE30-2 / P0 / done | Lint counts only what is new against the text before the run; an old warning no longer makes correct work "Not finished". | `tests/unit/test_only_new_findings_count.py` | — |
| FE30-1 / P0 / done | `.mcp.json` and the settings in `.codingAgent` are changed only after a question, and a new or changed server of a project starts only after a yes to exactly this command. | `tests/unit/test_project_approval.py` | — |
| FE30-4 / P0 / done | A script cannot delete `.git` or leave a hook; where the sandbox cannot stop it, the run looks after each command and says so. | `tests/unit/test_git_folder_stays.py` | — |
| FE30-5 / P1 / done | The same call again and again ends sooner, and the user reads words, not raw tool results. Belongs to FA26-28. | `tests/unit/test_effort_and_progress.py` | — |
| FE30-6 / P1 / done | The real error of the server is shown (status and text), in the window and on the command line. | `tests/unit/test_words_for_a_failed_call.py` | — |
| FE30-7 / P1 / done | After a killed run the next start says what it left, and offers to undo it. Replaces FA26-F6; see HL-7. | `tests/integration/test_runs_that_were_killed.py` | — |
| FE30-8 / P1 / done | Runs from the command line are in `session list`, and `--continue` finds them. | `tests/integration/test_runs_that_were_killed.py` | — |
| FE30-9 / P2 / done | Files in Latin-1 and UTF-16 can be read and changed, and keep their encoding. | `tests/unit/test_other_encodings.py` | — |
| FE30-10 to FE30-17 / P2 / done | Small points of the audit. Of the unused names, those that nothing touched are gone; the rest are small helpers that tests use. | [audit](audit/2026-12-30-full-engineering-audit.md) | — |
| FE30-18 / P0 / done | A question that the model answers with the help of a command (`ls`, `git status`, passing tests) ended as "failed", because the open snapshot was never checked. Found while repairing FE30-5. | `tests/unit/test_a_question_is_not_a_failure.py` | — |
| GIT-1 / P1 / waits for the owner | `main` changes only through a pull request with green checks, and cannot be rewritten or deleted (owner, 2026-12-29). Checks run on `review/**` too; `ready` sums them up; the rule is a file to import. Open: the owner imports it after the next merge. | `CONTRIBUTING.md`, `.github/rulesets/main.json`, `.github/workflows/` | — |
| GIT-2 / P1 / waits for the owner | The repository is set up like one that others can use (owner, 2026-12-29). Done: Apache 2.0 (owner, 2026-12-29), short README and a guide, security page, templates, monthly updates of dependencies, a release from a tag. Open, by the owner: old branches, description and topics on GitHub, private reports of security problems. | `README.md`, `docs/GUIDE.md`, `.github/` | — |
| QA-1 / P1 / done | Tests that existed before a run must not check less after it; every run, without a model, seven languages. | `tests/unit/test_corrections_of_the_day.py` | — |
| QA-2 / P1 / done | [Quality plan](plans/quality/PLAN.md): Q1 to Q4: a new test has to fail without the change; tests that prove little; stable tests; a bug report as a result. For qwen4: D3 of the [work order](plans/night/NIGHT-4.md). Q1 `src/core/quality/proof.py`, Q2 `weak_tests.py`, Q3 `stable.py` (D3: 20 random files, 0 alarms, REPORT-4); Q4 (`f1f22d10`, `503df00e`, `2f55fc89`): `bugs.py` + `bug_claim.py` — the receipt says "Bug found", the claim is accepted only on evidence (a test that existed before the run or follows from the task fails with the unchanged product), the repair trap is pinned, `--bugs`/`--jira` go on with a report. The TUI reflection is TUI-39. | `tests/unit/test_bug_reports.py`, `tests/unit/test_bug_found_result.py`, `tests/unit/test_bug_claim.py` | — |
| SEC-1 / P1 / S1 to S4 and S7 done and reviewed 2026-12-30; S9 done 2026-12-30, awaits review | [Quality plan](plans/quality/PLAN.md): S1 to S4 and S7 to S9: what a change touches (OWASP Top 10:2025), few questions with proof, scenarios, test notes, profiles and required points, setup by itself, rules of a project. Review before the merge. | — | — |
| SEC-3 / P0 / done | Found by the review of S4 to S8 before the merge: the proof started the Python of the project outside the sandbox and could write through a link into the real project; right after a change it could run old bytecode; a private run wrote test notes; saving the settings dropped what the setup had stored; a change of the settings could be lost or hold up the window. | `tests/unit/test_review_of_the_quality_branch.py` | SEC-1 |
| SEC-4 / P1 / done | On Windows a program given by its name is looked for in the current folder first, and that is the project: its `git.exe` or `node.exe` would run outside the sandbox. CodingAgent now starts such programs only from `PATH`; the commands of the shell keep the rule of Windows. A folder is linked without `cmd`. | `tests/unit/test_programs_of_the_project.py` | SEC-3 |
| SEC-5 / P1 / done | Found by the review of S9: an ordinary sentence of `AGENTS.md` without a path became a broken rule that refused every edit; old code counted as new; `echo npm test` counted as passed; `npm install` counted as a new package; a command from a file counted with the yes for all rules. | `tests/unit/test_review_of_the_project_rules.py` | SEC-1 |
| SEC-2 / P2 / done | [Quality plan](plans/quality/PLAN.md): S5 and S6: installed scanners, new packages. Review before the merge. For qwen4: D6 of the [work order](plans/night/NIGHT-4.md). Delivered: `src/core/quality/scanners.py`, `scanner_programs.py`, `scanner_answers.py`, `new_packages.py`; the night-4 review verified D6 (REPORT-4, "D6 — DONE", open: none). | `tests/unit/test_scanners.py`, `tests/unit/test_new_packages.py` | — |
| QA-3 / P2 / open, for qwen4 | [Quality plan](plans/quality/PLAN.md): Q5 to Q10: changed lines without a test, small mistakes on purpose, health of the tests, benchmark, skills, leftovers. Done: Q5 `coverage_files.py`, Q6 `mistakes.py` (D7), Q4 under QA-2, Q9 (`test_design.md`, `bug_report.md`, the replaced `security_review.md`, `_STEP_OF` updated), Q10(1) (the folder-deletion audit gap of D11), Q7 (`codingagent quality` — the one-page health report from the test files and the CI report with history, `4e751a55`, `b0c8c93a`, the CLI commit). Open: Q10(2) (`/mcp` screen; the other agent's window). Q8 needs the owner's benchmark. | `tests/unit/test_quality_skills.py`, `tests/unit/test_verification_after_scratch_cleanup.py`, `tests/unit/test_quality_health.py` | — |
| FA26-85 / P1 / done, reviewed 2026-12-29 | A file of 477 lines (26,000 characters) came back with its first 30 lines, and the model needed two more turns of 20 s each to read it, with room for 100,000 tokens. The limit should follow the free context. Measure with `bench_packs.py`. | new test | — |
| FA26-55 / P2 / done, reviewed 2026-12-29 | GAP (same runs): `delete_file` on a folder answers "you must read it first", eight times in three runs. Say that it is a folder, and remove a folder whose files were all made in this run. | new test | — |
| FA26-37 / P0 / done | BUG: the last secret filter ran over tool results that were already JSON text. A line break is `\\n` there, so `token = 0` lost the following lines, and search hits before `@` lost path and line number (25 places in the pytest-4497 run on 89eb455). JSON text is now filtered value by value. Real secrets are still removed. | `tests/unit/test_code_survives_redaction.py` | none |
| FA26-38 / P1 / done | GAP: search hits carried the full path on every line (40% of all tool output in that run) and were sent twice. The model now gets paths relative to the workspace, once. | `tests/unit/test_tool_results_for_the_model.py` | none |
| FA26-39 / P1 / done | BUG: every shell command, even a refused one, counted as an edit, so the model was told to review a diff that did not exist. Now only a successful edit of an existing file does that. | `tests/unit/test_tool_results_for_the_model.py` | none |
| FA26-40 / P1 / done, verify with a rerun of 4497 and 440 | GAP: the prompt did not say where the run is, which system it is, or that shell operators are refused, and had no guidance for fixing a bug. All added; two skills about CodingAgent's own code are listed only in this repository. The role text changes for the 35B only; the environment lines go to every tier. | `tests/unit/test_prompt_names_the_environment.py` | none |
| FA26-41 / P0 / done, verify with a rerun of 440 | BUG: a run ended when the model announced a step without a tool call ("Now run the repository's relevant test suites:"). pytest-440 ended that way on aa703cc (blocked) and df2527a (counted as success, tests not run). The model is now asked to make the call, at most twice in a row; an empty answer is asked for once. The reminder never fails a run. | `tests/unit/test_unfinished_answers.py` | none |
| FA26-42 / P2 / done | BUG: `python -m pytest -rs` was refused as inline code. After `-m pytest`, `-r` only selects report lines. | `tests/unit/test_unfinished_answers.py` | none |
| FA26-43 / P1 / done | GAP in the benchmark: two of four tasks cannot be solved from their report. pytest-4497: all three hidden tests need the text "got empty parameter set for ..., nothing to run", which the report does not contain. click-3362: the complete fix for the reported hyphen bug scores 0.2, because 8 of 10 hidden tests want long words kept whole too. Not to be run any more; `scripts/bench_packs.py` takes their place. The plan was: replace both with tasks whose reports state what is tested; check each by hand before use. | none | none |
| FA26-44 / P0 / done, verify with a rerun of 440 | BUG: a run ended the moment any test command passed, before the model saw the result: also its own script with "1 skipped" (pytest-4497), or one test file with cleanup still to do (pytest-440). This, not a missing tool call, is what ended the runs described in FA26-41 where the log can still show it (e5557ed run 2). Now only 9B and 12B may skip the last answer, and only after `run_tests`. | `tests/unit/test_no_exit_after_own_check.py` | none |
| FA26-45 / P0 / done, verify with a rerun of 440 | BUG: a thought that goes in circles was sent back whole (FA26-35), and the next thought did the same. e5557ed run 3: about 20 thoughts of 8,300 tokens in a row, 97 to 99% of the drafted tokens accepted, then the time limit. Loops are now cut, and of a thought above 12,000 characters only the start and the end are sent back. | `tests/unit/test_looping_thoughts.py` | none |
| FA26-46 / P0 / done, verify with a rerun of 440 | BUG: `bash` offers `timeout_secs`, but the pipeline stopped every command after 60 seconds and dropped its output. In pytest-440 the model then wrote scripts to run the suite elsewhere and slept: on 4bafc64, 710 of 900 s, 629 of 900 s and 437 of 710 s were spent outside the model. Now 120 s by default, up to 600 on request; a stopped command keeps its output. The 35B is told to run related tests first and not to sleep. | `tests/unit/test_command_time.py` | none |
| FA26-33 / P1 / open, OWNER DECISION | GAP: a run can read for all its turns and never change a source file. All four task benchmark 2026-12-27: pytest-4497 and pytest-440 used 120 turns each without one source edit. Of the logged tool calls, 95 of 119 and 70 of 95 were reading or searching. Idea: after 40 turns without a source edit, ask once to name the most likely cause, make the smallest fix and test it. Never for read-only tasks. | `tests/unit/test_no_edit_reminder.py` | FA26-32 rerun |
| FA26-9 / P0 / done | TEST: two bench tests need OpenCode installed. On GitHub this failed every run on `main` and skipped the integration, end-to-end and acceptance jobs. | the two existing tests pass without it | — |

FA26-8 (optimistic prefix-cache wording) is closed as part of FA26-F4.

### Rules for every FA26 task

1. Read the card, then the named code. If the code no longer matches the card, stop and report it.
2. Write the named test first and confirm that it **fails**. Then fix. Then confirm that it passes.
3. Run `python scripts/gates.py`. Commit only when it is green, then run
   `pre-commit run --all-files` and push. Set the row to `done` with the commit SHA.
4. **Never** change settlement or rollback rules, raise a module-size limit, widen ruff
   ignores, weaken a fail-closed default, or edit an existing test to make it pass.
5. Several files are at their size limit: `frontier_loop_node.py` 599/600,
   `frontier_turn_helpers.py` 599/600, `verification_node.py` 598/600,
   `orchestrator_helpers.py` 823/825, `runtime_policy.py` 806/810. Put new logic in a new
   module and add only the call there.
6. Do not start the benchmark. Do not work on two tasks at once.

"Prototyped" below means that the auditor tried the change in a scratch copy at `f70eb1e`:
5,578 unit and integration tests passed, with only the 5 failures that the unmodified
code also has on that host. It was not run on Windows.

### FA26-1 — Run the interpreter that was validated (prototyped)

- **Cause:** Windows resolves a relative program path against the parent process's
  directory, not `cwd=`. The bench starts CodingAgent from this repo.
- **Fix:** add this to `src/tools/_security.py` (add `import os`):

  ```python
  def absolute_workdir_executable(cmd_parts: list[str], workdir: object) -> list[str]:
      if not cmd_parts:
          return cmd_parts
      exe = cmd_parts[0]
      if ("/" not in exe and "\\" not in exe) or os.path.isabs(exe):
          return cmd_parts
      return [os.path.abspath(os.path.join(str(workdir), exe)), *cmd_parts[1:]]
  ```

  In `src/tools/_bash_exec.py`, call it on the line **before**
  `cmd_parts = _rewrite_bare_python(cmd_parts)`.
- **Traps:** calling it after `_rewrite_bare_python` breaks
  `test_bash_venv_python_resolution.py`. Do not use `Path.resolve()`: following the
  symlink loses the venv.
- **Test:** the process directory and the workdir both contain a `.venv`. The argv given to
  the runner must be absolute and inside the workdir, in foreground and background. Bare
  names and absolute paths stay unchanged. Add one Windows-only test that really starts Python.

### FA26-F5 — Accept backslash interpreter paths

- **Cause:** `shlex.split` in `_bash_exec.py` treats `\` as an escape.
- **Fix:** a helper in `_security.py`. On `win32` only, if the first unquoted token contains
  `\` and names an existing file inside the workdir, replace `\` with `/` in **that token
  only**. Call it in `bash()` before Gate 1. The preflight check must see the same string.
- **Traps:** do not use `posix=False`. Do not touch arguments. Keep blocking `&&`.
- **Test:** backslash path accepted; a path outside the workdir, a missing file and `\;`
  behave as before; no change on other systems.

### FA26-2 — Verify with the project's Python

- **Cause:** `_resolve_pytest_command_and_env` in `src/tools/_verification_formatters.py`
  always returns `sys.executable`.
- **Fix:** one shared resolver. Order: workspace venv (`.venv/Scripts/python.exe`, then
  `.venv/bin/python`, checked with `is_workspace_venv_python`), then `sys.executable`. Use it
  for verification, for bare `python` in `bash()`, and in
  `src/core/context/workspace_bootstrap.py:37`, which knows only the Linux path. Record the
  interpreter in the result.
- **Traps:** a workspace venv is code from the repository. Use it only when the workspace is
  trusted (`deferred_init.is_trusted`). If that venv has no pytest, return `skipped` with a
  reason; do not fall back silently.
- **Test:** both layouts, no venv, venv without pytest, untrusted workspace, symlink escape.

### FA26-3 — Cap the output of each model call (prototyped)

- **Fix:** in `call_llm_for_turn_impl` (`frontier_turn_helpers.py`), set
  `_call_kwargs["max_tokens"]` from the tier. Use 16,384 for `standard`; choose no more than
  that for smaller tiers. The adapter already forwards the value and clamps it.
- **Traps:** do not override an operator's configured cap. `finish_reason == "length"` must
  reach the existing truncated-turn handling, also when only reasoning was produced.
- **Test:** every tier sends a cap; a configured cap wins; a `length` response leads to the
  nudge, not to a completed run.
- Stopping repetition while streaming is a later, separate task.

### FA26-4 — Keep history when one turn is too big (prototyped)

- **Cause:** `truncate_conversation_to_quota` in `src/core/context/message_assembly.py`
  stops at the first group that does not fit, even if it is the newest one.
- **Fix:** before the loop, shrink each group larger than `quota // 4` by removing
  `reasoning_content`. If the **newest** group has `tool_calls` and is still larger than the
  quota, shorten its message contents. Log a warning whenever groups are dropped.
- **Traps:** shrink only groups with `tool_calls` in the second step, or
  `test_prompt_cache_and_context_budget.py` fails. Leave `thinking_blocks` alone. Never
  separate a tool call from its result.
- **Test:** 5 normal turns plus one with about 120,000 reasoning tokens, quota 90,000:
  all turns stay. Repeat with a huge tool result.

### FA26-5 — Accept confirmed deletions (prototyped)

- **Cause:** `scan_files_for_verification` accepts one deleted file; others count as `missing`.
- **Fix:**
  1. `task_lifecycle.py`: reset `orch._session_deleted_files = set()` per task.
  2. `post_hooks.py`, `_record_file_side_effects`, in the **`"write" in side_effects`**
     branch: add the path for `delete_file` when the file is gone; otherwise discard it.
  3. `static_scanner.py`: accept `confirmed_deletions: Iterable[str] = ()`.
  4. `verification_node.py`: pass the set.
- **Traps:** do not use the `elif name == "delete_file"` branch; it never runs (FA26-10).
  A file that vanished without `delete_file` must still fail.
- **Test:** two audited deletions pass; an unaudited one fails; a re-created file is scanned.

### FA26-11 — Do not fail on stale "last failed" entries (prototyped)

- **Seen:** rerun cells 4497 and 15471. The fix was in place, but verification reported
  "Failed to collect last-failed tests" and the work was rolled back.
- **Cause:** with no matching test file, `verification_node.py` calls
  `run_tests(use_last_failed=True)`. That runs `pytest --lf --co` on the **whole repository**.
  Any test file that cannot be imported (a missing optional package) becomes an error. The
  same pytest run also rewrites `lastfailed`, which is a tracked file, so the revision check
  then fails with `workspace_changed`.
- **Fix:** new module `src/tools/_last_failed.py`. Read `.pytest_cache/v/cache/lastfailed` as
  JSON and return the test **files** named there that still exist inside the workspace. In
  `run_tests`, replace the whole `--lf --co` block: run only those files with
  `-p no:cacheprovider`. If none are left, return `skipped` with a reason.
- **Traps:** `verification_tools.py` is close to its size limit; remove the old block, do not
  add beside it. If a named file exists but cannot be imported, still report an error.
- **Test:** run the real `verification_node` in autonomous mode in a workspace with one
  test file that cannot be imported. Cases: entry for a deleted file (passes, tests skipped);
  entry for an existing passing test (passes, no `workspace_changed`); entry for an existing
  failing test (fails).

### FA26-12 — Keep the benchmark offline (proxy part checked for CodingAgent)

- **Seen:** OpenCode fetched the fix PR or commit in all four cells of the first run, and in
  4497 and 15471 of the rerun. CodingAgent did so in 4497 in both runs.
- **Fix, in `bench_real_issues.py` and `_oc_bench_env` in `bench_agent_faceoff.py`:**
  1. Give **both** agents the same environment: `HTTP_PROXY` and `HTTPS_PROXY` (also in lower
     case) set to `http://127.0.0.1:9`, and `NO_PROXY=127.0.0.1,localhost`. This blocks web
     tools and `curl` but keeps the local model reachable.
  2. Deny `webfetch` and `websearch` in the bench OpenCode config. Check the exact syntax for
     the installed version (1.19.5) first; it has changed between versions.
  3. Before the first cell, check for **each** agent that a web fetch and a shell `curl` fail
     and that the model answers. Stop the run if not.
  4. After each cell, search its logs for successful access to outside hosts. Set
     `contaminated: true` and leave the cell out of the score.
  5. Before a run, delete leftovers that contain answers: old workspaces, and the folders
     `p440` and `click3362` in `%TEMP%\opencode`. List them and ask the owner first.
- **Traps:** an agent can unset the proxy, so step 4 is required. Do not add a "do not search"
  line to the prompt instead. Grading and workspace setup may still need the network.
- **Test:** both environments contain the block; the preflight stops on a reachable outside
  host; a log with a GitHub fetch is flagged; a log with only a failed fetch is not.

### FA26-13 — Block only new security findings (owner approved 2026-12-26)

- **Approved by the owner on 2026-12-26, with the limits below.** It changes a security rule,
  so do not go beyond this card.
- **Seen:** rerun cell 15471. The scan blocked on an `eval()` at `pytester.py:297` that is part
  of pytest itself. The agent rightly refused to change it, and its work was rolled back.
- **Fix:** scan the content from before the edit (transaction snapshot) with the same
  rules. A finding counts as old only if the same rule and the same code line were already
  there; compare counts, so a second copy is new. Old findings are reported but do not block.
- **Traps:** use this for code findings only; secrets always block. With no earlier content
  (new file, missing snapshot), everything blocks. Never compare by line number.
- **Test:** old `eval()` passes with a report; a new one blocks; a second identical one
  blocks; no snapshot blocks; a secret always blocks.
- **Correction (rerun 2, cell 15471):** the first version never worked in a real run. Session
  files are absolute paths, the journal uses relative ones, so no baseline was ever found. All
  tests used relative paths. Fixed in 380fdd6. **Lesson:** test through `verification_node` with
  the path form that production uses.
- **Decision:** `# nosec` is not honored. An agent could use it to hide its own new finding.
  Comments are also not ignored when comparing lines: cutting at ` #` makes different code
  inside strings look equal.

### FA26-15 — Accept test failures that existed before the edit

- **Seen:** reproduced during the FA26-11 review. The benchmark task pytest-440 has 29 tests that
  fail on Windows with the correct fix too.
- **Rule change:** proposed to the owner on 2026-12-26. Merging the branch accepts it.
- **How:** `graph/nodes/preexisting_failures.py`. When targeted tests fail, run the same files in
  the workspace and in a copy with the pre-edit content. Accept only if every failing test
  failed there with the same error.
- **Still blocks:** a new or changed failure; a test that the session changed or the task names; a
  file without pre-edit content (for example, changed by a shell command); a copy that imports
  the edited code; symbolic links; open red-to-green debt; the first failure of a run, so that the
  agent is told once.
- **Reported as** `skipped`, never as passed.
- **Known limits:** only the current step has pre-edit content. The frontier tier runs the full suite
  and does not use this.

### FA26-16 — Keep evidence from runs that time out

- **Seen:** rerun 2, both 4497 cells. The CodingAgent `stdout.log` was empty, so the leak check had
  nothing to read and nobody can see what the agent tried.
- **Cause:** with `--output-format json`, the result is one line printed at the very end.
  `PYTHONUNBUFFERED=1` does not help: there is nothing to flush.
- **Fix:** record tool calls while the run is going, for example with `stream-json`, and read the
  final result from its last event. Check that the scores and the leak check still work.
- **Trap:** a leak check without any log must say "unknown", not "clean" (done in FA26-17).
- **Done 2026-12-31 on `feat/night-5` (`f583c595`, part of FA26-21):** the bench leak check reads the run
  journal as evidence — a cell stopped at the time limit leaves an empty stdout, but the journal keeps
  every tool call it finished, and its last event is the final result.  The CA cell drops `--private` (a
  private run writes no journal); isolation does not depend on it — fresh workspace per run, the vault
  packs finished ones, and the model fallback stays off via the cell env.  Five acceptance tests in
  `tests/unit/test_bench_network_isolation.py`; the "unknown, not clean" trap still holds.

### FA26-17 — Keep answers away from the agents

- **Seen:** rerun 2, pytest-440. OpenCode read the hidden tests and the grading log in
  CodingAgent's graded workspace. That run is invalid, but was reported as clean.
- **Prevents:** `scripts/bench_vault.py` packs finished workspaces, logs, OpenCode transcripts,
  vendored answers and earlier results into opaque files while agents run. They come back at the
  end. After a killed run: `python scripts/bench_real_issues.py --restore`.
- **Detects:** a log scan reports `leak`, `clean` or `unknown` for every run.
- **Changed for whoever watches a run:** cell logs and workspaces appear only at the end. The
  `--output` file shows scores only until then; the printed log is unchanged.
- **Known limits:** `scripts/bench_real_issues_instances.json` and the documents in this repository
  stay readable. The scan flags access to the former.
- **Windows fix (2026-12-26):** the first check on Windows failed safely, without benchmark data. Hard links
  between nested `.venv` folders stopped the restore half way, and a file named `nul` could not be deleted.
  Now venvs stay in place at any depth, hard links are packed as full copies, all paths use the Windows form
  that accepts any name, and one bad file or archive never stops the others. If files of an earlier run cannot
  be restored, the benchmark refuses to start, because hiding them again would replace the only good copy.

### FA26-18 — Count only what is sent

- **Seen:** rerun 2, pytest-440. Up to 11 of the oldest steps were dropped at a limit of 98,000
  tokens, while the prompts were below 48,000.
- **Cause:** reasoning of earlier turns was counted, but both adapters remove it before sending.
- **Trap:** if an adapter ever sends it, count it again. A test checks this.

### FA26-19 — Simple command chains without a shell

- **Seen:** rerun 2, pytest-440. 9 of 60 calls were refused, mostly for shell operators.
- **How:** `src/tools/_bash_steps.py` splits the line; `bash()` runs each command separately, through
  all checks, before the first one starts. No shell is started. Filters run in Python.
- **Off by default.** Three existing tests pin that operators are refused without a sandbox. Turn it
  on with `CODINGAGENT_COMMAND_CHAINS=1`. Test it as one SM experiment before changing the default.
- **Still refused:** `>`, `<`, `||`, `&`, newlines, substitution, other pipes, `cd` out of the
  workspace.

### FA26-20 — A folder the user names is allowed

- **Owner request, 2026-12-26:** restrictions should not be too tight. If the user pastes a path or
  asks to check a folder, CodingAgent may open it. Merging the code needs the owner's approval,
  because it changes the workspace boundary.
- **Today:** file tools refuse every outside path. Without a sandbox, shell commands and scripts can
  read there anyway. So the limit costs time and protects little.
- **Rules:**

  | Case | Result |
  | --- | --- |
  | The user's own message names an existing file or folder | Read access, without a question |
  | The user asks for a change there | Ask once, then read and write |
  | The agent wants a folder that the user did not name | Ask when a user is present, else refuse |
  | A path comes from a file, tool output, web page or repository instruction | Never a grant |
  | A drive root, the home folder itself, a system folder | Ask, even when named |
  | Key and password files | Always refused, also inside an allowed folder |

- **Scope:** a named folder covers what is below it. A named file covers only that file. A grant ends
  with the session, and is shown to the user and recorded in the audit log.
- **Also:** `--add-dir PATH` (read) and `--add-dir PATH:rw` for unattended runs. Benchmarks pass none.
- **Where:** new module `src/core/orchestration/folder_grants.py`. Use it in one place each for
  `safe_resolve` (`src/tools/_path_utils.py`), `tool_preflight.py`, `pipeline/dispatch.py` and the
  rollback target check in `_rollback_helpers.py`. Do not add a second path check elsewhere.
- **Traps:**
  1. Read paths only from the message the user typed, before anything is added to it.
  2. Resolve links first. A link inside an allowed folder must not lead out of it.
  3. Handle quotes, spaces, `~`, `/` and `\`, and a drive letter after a colon (`PATH:rw`).
  4. A write outside must be in the step journal first. If rollback cannot cover it, refuse it.
  5. Pasted logs name many paths. They give read access only, and never to a parent folder.
- **Test:** every row of the table above; a link that leads out; a failed run restores an outside file;
  a new session starts without grants; the benchmark command contains no grant.

### FA26-21 — Make every run traceable

- **Owner request, 2026-12-26.** Goal: after any run, also a stopped one, answer "what did it do, why,
  and what came of it?" without guessing.
- **Today:** `permission_audit.jsonl` has the tool name and the decision, but no file, command or result.
  `execution_trace.json` has the arguments, but is written once at the end of a task. Rerun 2,
  pytest-4497, was stopped at the time limit and left only the first file.
- **Fix, part A, the journal:** new module `src/core/orchestration/run_journal.py`. Append one JSON line
  per event to `.codingAgent/runs/<run id>.jsonl`, and flush it at once. Events:

  | Event | Content |
  | --- | --- |
  | start | user request, model, settings, git revision |
  | model call | step number, time taken, tokens read, reused and written |
  | tool call | tool, arguments, decision, result status, time taken, link to its model call |
  | file change | path, content hash before and after, link to its tool call |
  | verification | every check with its result, and what blocked |
  | rollback or commit | which files, and why |
  | end | outcome and reason; missing when the run was stopped |

- **Fix, part B, reading it:** `codingagent trace [RUN]` prints the steps in order. `--file PATH` shows every
  step that touched a file. `--failed` shows only what failed or was refused. `--json` for scripts.
- **Fix, part C, the benchmark:** use the journal as evidence in the leak check. This closes FA26-16.
- **Traps:**
  1. Redact secrets before writing, and fail closed: if redaction fails, write only tool and time.
  2. Store hashes and sizes, not file contents. Cut long outputs and say so.
  3. `--private` runs write no journal.
  4. A journal error must never stop or fail a run. Report it once.
  5. Keep the last 50 runs. Never delete the current one.
  6. Do not let the agent's file tools change the journal. Exclude it from verification and rollback.
  7. Do not add a second source of truth: receipts and session data stay as they are.
- **Test:** kill a run halfway, then every finished step is readable; a refused command shows its reason;
  a changed file leads back to its tool call; a secret never reaches the file; a private run writes nothing.
- **Docs:** update the trace paragraph in `ARCHITECTURE.md` and the command list in `README.md`.
- **Done 2026-12-31 on `feat/night-5` (`ec76aa59` journal + wiring, `fbe14b76` trace CLI, `f583c595`
  bench evidence):** `src/core/orchestration/run_journal.py` appends one JSONL event per run under
  `.codingAgent/runs/`, flushed at once — a stopped run keeps its finished steps, and the missing `end`
  event is the evidence.  All seven card events are wired at the chokepoints: start, model_call (timing
  from the lifecycle clock), tool_call (allow/refused/timeout/error/cancelled), file_change (linked to
  its tool call id), verification, rollback_or_commit (with the caller's reason), end (both settlement
  sites).  The card's five scenarios and all seven traps are pinned by 33 tests in
  `tests/unit/test_run_journal.py`; `codingagent trace [RUN]` (`--file`, `--failed`, `--json`) reads it
  back; the bench leak check uses the journal (FA26-16 closed).  Private runs write nothing; redaction
  fails closed to tool and time; the last 50 runs are kept and the current one survives; a journal error
  is reported once; `.codingAgent` is already excluded from snapshots and from the file listings.

### FA26-24 — Harden the load-flaky TUI e2e journey tests

- **Owner-approved 2026-12-26**, after the CA baseline benchmark. This is test hygiene, not a
  rule 4 violation: the checks stay exactly the same and only the wait mechanism changes. The
  product code is not at fault: every test passes in isolation and in the runs where the others
  failed.
- **Evidence** (gates #2 to #4, 2026-12-26, logs in `%TEMP%\opencode\`):
  - `gates_2026-12-26-fixes_venv2.log` (826 s): `test_model_menu_empty_and_missing_provider`
    and `test_invalid_endpoint_and_failed_route_save_keep_active_adapter` failed. Both passed
    in gate #2 and in isolation (2 passed, 10 s).
  - `gates_2026-12-26-fixes_venv3.log` (683 s): `test_pending_gate_interrupt_and_other_session[escape]`
    failed (`assert not first.query(".approval_row")`). It passed in gates #2 and #3 and 2/2 in
    isolation (2 passed, 10 s).
  - Three consecutive runs, three different tests, every one a timing-race assertion. Gate
    durations moved with load (622 s, 826 s, 683 s); the flakes track load, not code.
- **Race pattern:** the tests wait robustly for the *state* flip (`_wait_until` on
  `agent_running` or a receipt), then make **bare** assertions on the *UI cleanup*
  (`first.query(".approval_row")`, screen text). Under load the cleanup lags behind the state
  flip and the bare assertion fires too early. FA26-22 added per-answer render work, which can
  raise the probability, but the pattern is pre-existing.
- **Fix:** wrap each bare assertion in `_wait_until` with the same predicate. The settlement
  journey file already has the helper; use the same approach as the existing state waits. Same
  checks, same order, no softened expectations.
- **Tests:** `tests/e2e/test_tui_user_journeys.py::test_model_menu_empty_and_missing_provider`,
  `tests/e2e/test_tui_user_journeys.py::test_invalid_endpoint_and_failed_route_save_keep_active_adapter`,
  `tests/e2e/test_tui_settlement_journeys.py::test_pending_gate_interrupt_and_other_session`.
- **Traps:**
  1. Rule 4: never change an assertion's meaning. A wrapped check must fail exactly when the
     unwrapped one did.
  2. Do not run this while a benchmark is running (rule 6).
  3. If a test still fails in isolation after the fix, the cause is real: stop and report it,
     do not paper over it.
- **Acceptance:** the three named tests pass in repeated runs under load, and `scripts/gates.py`
  is green for the commit (rule 3).

### FA26-F4 — Make the prompt append-only

- **Fix, part A:** store the `<turn_state>` message in history when it is sent. Send a new
  one only when its text changes, and state that the latest one applies. Do the same for the
  plan anchor in `loop_guards.py`.
- **Fix, part B:** `prune_tool_outputs` rewrites one more old message every turn after about
  40,000 tokens. Prune to a lower mark in one step and save the result in history. Treat
  `condense_stale_large_tool_outputs` the same way.
- **Part C, not done:** offering `check_background_task` from the first turn. The tool list changes
  at most once per run, while the extra tool would cost every request about 100 tokens.
- **Result:** replay with the qwen4 encoder and the Basalt cache rule: reuse 23% → 86% on a short
  run, 8% → 72% on a long one. Confirm it in the next benchmark (`cache_hit_rate`).
- **Existing test changed:** `test_behavioral_failure_drives_repair_and_evidence` read the first phase
  note in the prompt. Earlier notes now stay, so it reads the last one. Its expected phases are
  unchanged.
- **Docs:** correct `ARCHITECTURE.md:256-261` and the `turn_state_reminder.py` docstring.
- **Trap:** TG-9 tests expect the reminder to be last in the **new** request. That stays true.
- **Test:** capture consecutive requests from the real loop. Each request up to its last
  assistant turn must be an exact prefix of the next one. Continue past 40,000 tokens; allow
  one break per pruning step.

### FA26-6 — Limit the review card

- **Cause:** any file edit sets `next_phase = "review"`, and that card says to "report
  findings without editing".
- **Fix:** show that sentence only when `ordinary_phase` is `review`. Card text:
  `src/config/skills/engineering-lifecycle/SKILL.md`; selection: `quality_cards.py`.
- **Test:** a bug-fix task gets a review card without the sentence; a review task keeps it.

### FA26-F3 — Repair lint-only failures

- **Fix:** new module `src/core/orchestration/graph/nodes/lint_repair.py`.
  1. Continue only if the failing checks are **exactly** `{linter}` and security is `ok`
     with nothing unverified.
  2. Run `ruff check --fix` (safe fixes only) on session-modified files inside the open transaction.
  3. Rerun **all** checks. Only the new result counts.
  4. Remaining findings in session-created files that the task did not name become advisory.
- **Traps:** never repair or downgrade when security is `fail`, `error` or incomplete. Always
  include scratch files in the security scan. Lint errors in source files still fail.
- **Test:** include lint plus security error, which must stay failed.

### FA26-F2 — Credit only what the agent wrote

- **Fix:** keep `_session_authored_files` (path to content hash), written only by successful
  file tools. Both guards (`read_before_write.py`, `guardrails.py`) accept a file only if its
  current hash matches. In `frontier_exit.py`, report "Turn budget exhausted" first and the
  last tool error as detail.
- **Test:** a file rewritten by a bash script is blocked; create-then-edit still works; an
  outside change blocks the write.

### FA26-F6 — Leave a progress receipt

- **Fix:** after each turn, atomically rewrite a small file in the agent context directory:
  turn, last tool, modified files, elapsed time, start of the current model call, and
  `terminal: false`. Redact it. Never include prompts or tool output. Skip it in private mode.
- **Trap:** a signal handler will not work; the bench uses `taskkill /F`.
- **Test:** kill a child process during a model call; the file is valid and current.

### FA26-F7 — Bench scoring (owner decision)

- **Headline:** unchanged. Grade what is on disk at the end, count timeouts in the total, and
  label them.
- **Second score:** add `attempted_score` for CodingAgent. When
  `CODINGAGENT_PRE_ROLLBACK_EXPORT` names a directory **outside** the workspace, copy the
  transaction's files there just before rollback. Hook: `rollback_step_transaction_impl`
  in `orchestrator_helpers.py`, with the logic in a new module. The bench applies the copy
  to a fresh workspace and grades that.
- **Traps:** off by default. An export error must never stop or change the rollback. Skip
  secret paths. Do not change what is restored.
- **Test:** rollback result is identical with export on, off and failing; both scores are
  reported; a timeout stays in the total.
- **Done 2026-12-31 on `feat/night-5` (`050d0de0`):** `src/core/orchestration/pre_rollback_export.py`
  + the hook in `rollback_step_transaction_impl` (`export_and_rollback` performs the unchanged
  rollback); `CODINGAGENT_PRE_ROLLBACK_EXPORT` off by default, an export error never stops or
  changes the rollback, secret paths skipped, inside-workspace targets skipped.  The bench grades
  the export on a fresh workspace (built lazily, only when the cell exported something) and
  reports `attempted_score`/`attempted_resolved` beside the headline; without an export both
  report the headline; OC cells carry no attempted score; timeouts stay in the total.  16 new
  cases in `tests/unit/test_bench_real_issues.py`.  Known limitation: a file the transaction
  deleted is not exported (the attempted workspace keeps its original state).

### FA26-F1, F8, 7, 9, 10, 14 — Small tasks

- **F1:** at 80% of the turn budget, send one reminder: finish, verify, declare. Send it once,
  through the append-only path from FA26-F4.
- **F8:** in `src/tools/_file_io.py`, build the diff from the file **after** formatting.
  Fixed on `feat/night-5`: after a successful format the receipt's diff and
  line counts are rebuilt from the formatted file (the quiet cases — no
  formatter, file not formatted before, formatter cannot run — keep the
  receipt they already had). Pinned by
  `tests/unit/test_write_receipt_matches_disk.py`, red first: the diff
  showed the pre-format text on the added lines.
- **10:** `delete_file` has `side_effects=["write"]`, so the write branch in `post_hooks.py`
  catches it first. Publish `FileDeleted` for deletions there and remove the dead branch.
  The TUI already listens for this event.
- **7:** set `ok` to false when the inner `status` is `error` or `failed`, in one place in the
  pipeline. Check all readers of `ok` first; stop and report if many depend on the old form.
  Done 2026-12-29 (`f92dfa1e`): the check found 69 bare reads across 41 files, so per the rule
  the shape is left as it is and pinned by `tests/unit/test_tool_result_ok_consistency.py`;
  truth-readers check `status` beside `ok`.  Changing `ok` itself is a ticket of its own.
- **9:** in `TestOcPromptDelivery`, stub the OpenCode lookup.
- **14:** in `_record_file_side_effects`, remove the path from `_session_deleted_files` on any
  other successful write. Today a file that is deleted, re-created and then lost outside
  `delete_file` would be accepted as an audited deletion.

## Small-model goal (SM) — 2026-12-26, assigned to qwen

**Owner goal:** CodingAgent (CA) works better than OpenCode (OC) with 35B and smaller models.

**Models:** `qwen4-35b-a3b`, `gemma-4-12b`, `qwen3.5-9b`, all on the local Basalt server.

**The goal is met for a model when all of these hold on the held-out tasks (SM-10):**

| Measure | Target |
| --- | --- |
| Solved runs (`resolved`), main score | CA solves more runs than OC, by at least 3 of 24 |
| False success (reported success, but not solved) | CA has no more than OC |
| Time per solved run (median) | CA is at most 1.25 × OC |
| Valid runs | Offline, same model, server, prompt and time limit; no contaminated cell |

These targets are a starting proposal. Only the owner changes them, and never after seeing the
held-out results.

### Working order

FA26 tasks keep their cards above. Work through this list, one task per session:

1. FA26-11 to 13, 15, 17, 18 and F4 (all done), then FA26-21 (includes FA26-16)
2. SM-1, SM-2, then **stop:** the owner starts SM-3
3. SM-4
4. FA26-F3, FA26-6, FA26-F1
5. SM-5, SM-6, SM-7, SM-8 (SM-4 may change this order)
6. **Stop:** the owner starts SM-9 when wanted, and SM-10 at the end

All other open FA26 tasks: do them in table order while waiting for the owner, but never while a
benchmark is running. Finish them before SM-9, so that the code does not change during SM-9 and SM-10.

| ID / priority / state | Scope | Acceptance | Depends on |
| --- | --- | --- | --- |
| SM-1 / P0 / done, written by CodingAgent with qwen4 (D1) | Bench reports solved runs, false success, time and tokens for both agents; a tie is no longer counted as a win. [Work order](plans/tui/WORK-ORDERS.md). For qwen4: D1 of the [work order](plans/night/NIGHT-4.md). | `tests/unit/test_bench_summary_metrics.py` | FA26-12 |
| SM-2 / P0 / done, written by CodingAgent (night shift 2026-12-31) | Benchmark pack grows from 4 to 20 verified tasks, split into 12 development and 8 held-out. [Work order](plans/tui/WORK-ORDERS.md). [Report](plans/night/REPORT-SM2.md). | `tests/unit/test_bench_instance_pack.py` | FA26-12 |
| SM-3 / P0 / open, **baseline data landed** — the 2027-01-01 dev-split rerun finished 72/72 (04:35→14:00): corrected verdicts CA wins 4 / ties 8 / OC 0 (record §8 — the bench summary carried scanner artifacts; all 20 contamination flags recomputed clean); six fixes in (leak filter `0e3595b4`, nudge `49fd7996`, repo-test evidence `457103a4`, lint-tool wall `e1bd3bee`, version-source wall `3b1ee5a5`, remote-endpoint allowlist `a06214a7` + preflight window `0176ca95`) plus the nudge loop-interaction fix and the no-tests guard that the first full suite run after `457103a4` caught (NIGHT-5 N3); §8.3 records the ruff recurrence splitting the rerun (clean-third-run DECIDED 2027-01-02: launched as SM-9 — single ruff 0.12.0, 1200 s cap, fresh workspace base; NIGHT-5 "Owner decisions, executed"); the GLM-flash failing-cell bench runs as a new condition ([record](measurements/2027-01-01-sm3-fair-baseline-dev-partial.md)); OWNER 2027-01-02: the 9B/12B cells postponed with the small models (NIGHT-5 decisions) | Fair offline baseline, CA against OC, three models. | Record in `docs/measurements/` | SM-1, SM-2, FA26-11, FA26-13 |
| SM-4 / P0 / done for the data that exists (`a09d3f58`): known case + every failed CA-vs-OC run, ranked; the fair-baseline per-model table extends when SM-3 runs | Give every failed baseline run one cause; rank the causes. | Record in `docs/analysis/` | SM-3 |
| SM-5 / P1 / done | Block success when a numbered requirement was not done. Implements TG-34. First concrete failure family: the 4497 false-success family (CA completed ×3 on f2p 0/3 — the outcome-shape requirement never produced; the verifier accepted the agent's mirror tests) — `docs/analysis/2027-01-02-ca-vs-oc-qwen4-verifier-and-failure-analysis.md` §4 (V1/V3 catch it; V2's revert-check catches the tautological variant). **Done** (2027-01-02, `feat/night-5`): new `src/core/orchestration/graph/requirement_audit.py` (structural extraction only: numbered/bulleted list items split deterministically; file surfaces via the existing filename-token + known-extension whitelist — O-C3 dotted identifiers never flagged; background stripped before extraction) called from `evaluate_completion_contract` after `missing_named_deliverable` (the never-created case stays its job; ordering pinned): an item is open when none of its files were modified and one exists on disk. New error code `numbered_requirement_unaddressed` naming item + file, registered in `_TRANSIENT_CONTRACT_ERRORS`, `goes_on.WORDS` and the frontier nudge retry list. **Log-only by default** (the SM-5 first step): open items are recorded on the success evidence (`open_numbered_requirements`), symbol-only surfaces as a v2 follow-up; the hard block ships behind `CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1` after the dev-set false-alarm check (owner-gated benchmark replay). Still open under TG-34: option (b) phase-card wording, the benchmark replay, and the symbol-only v2 follow-up. | `tests/unit/test_requirement_completion_audit.py` | SM-3 |
| SM-6 / P1 / done (`07c1c5a7`) | One "what else does this affect?" check before finishing. Experiment, off by default. | `tests/unit/test_finish_check.py` | SM-4, FA26-F1 |
| SM-7 / P1 / done | Write less output per task. Implements TG-35. **Done** (2027-01-02, `feat/night-5`): measured first on the SM-3 rerun data (22 of 25 CA cells with traces; `docs/measurements/2027-01-02-sm7-output-split.md`): write payloads 4.0%, edit payloads 4.7%, other tool args 4.9%, prose+reasoning residual 86.3% (not separable in the artifacts — no Basalt log for the rerun window; per-turn arithmetic says reasoning dominates); CA ≈ 2.3× OC mean output (was 5.7× at schema-3). Worked the largest part per the card: the final report — `operational.md` (the MEDIUM-tier role the bench model receives) Completion section now caps the final answer at eight lines, replacing the soft sentence; 421 → 418 words (word-for-word). The reasoning share's lever is the thinking budget (FA26-30/SM-8, owner decides); the write/edit candidates target the measured smallest parts and are not done; the frontier variant waits for a later ticket. | `tests/unit/test_sm7_output_discipline.py` + `docs/measurements/2027-01-02-sm7-output-split.md` | SM-4 |
| SM-8 / P1 / open, postponed (owner 2027-01-02) | Tune the compact tier for 9B and 12B, one setting at a time. OWNER 2027-01-02: small models postponed — Basalt 8081 serves qwen4-35b-a3b-abliterated (verified /v1/models); tuning waits for a model switch (NIGHT-5 decisions). | Record per experiment | SM-4, FA26-F4 |
| SM-9 / P2 / **running** (started 2027-01-02 14:41 local, owner "Do it" on the decision bundle — the working order's owner-start; conditions + evidence in NIGHT-5 "Owner decisions, executed") | Repeat the development set after the kept changes. The run: dev split, both harnesses ×3, 1200 s cap, single ruff 0.12.0, fresh workspace base `real_issues_workspaces_clean3rd`, output `bench_qwen4_abliterated_dev_r3_clean3rd_results.json`; it is also the keep-rule (candidate 3) dev-set false-alarm measurement (decision (c)). | Record in `docs/measurements/` | SM-5 to SM-8 |
| SM-10 / P1 / open, **owner starts the run** | Final comparison on the held-out tasks against the targets above. | Record in `docs/measurements/` | SM-9 |

FA26-F4 also covers TG-12 and TG-33. When it is done, update those two rows as well.

### Rules for every SM task

1. The "Rules for every FA26 task" apply here too.
2. **Never start a benchmark.** Prepare the exact command, then stop and ask the owner.
3. **Never open the logs, workspaces or results of held-out tasks**, and never change code because
   of them. If you see one by accident, report it; that task then moves to the development set.
4. **One change per experiment.** Keep a change only by the rule below. Otherwise remove it and
   record the result, so that nobody tries it again blindly.
5. Do not add a tool, a prompt section or an extra model call without an experiment. Small models
   get worse when they have more to read.
6. Never tune by special-casing a benchmark repository, file or issue.

**Rule for keeping a change** (development set, 3 runs per task, same model and server):
keep it if CA solves at least 3 more of 36 runs on the model it targets, false successes do not
rise, and no other tested model loses more than 1 run. For a change that only aims at speed or
output size: solved runs drop by at most 1, and the target measure improves by at least 15%.
With this few runs, small differences are noise. Write down the numbers, not only the verdict.

### SM-1 — Measure what the goal needs

- **Where:** `scripts/bench_real_issues.py` (880 lines). Put the new logic in
  `scripts/bench_summary.py`.
- **Do:**
  1. Add to every run: `resolved`, `claimed_success`, `false_success`, `elapsed_s`,
     `output_tokens`, `model_calls`, `timed_out`, `contaminated`.
  2. `claimed_success` for CA is `result_outcome == "success"`. OC has no such field: use exit code
     0 without a timeout, and name that difference in the output.
  3. OC currently reports no token usage in the results. Read it from the bench OpenCode database if
     it is there; otherwise write `null`, never 0.
  4. Print one table per model: solved runs, false successes, median time per solved run, output
     tokens per run, timeouts, contaminated cells.
  5. Report results for the development and held-out sets separately.
- **Already fixed in FA26-17:** equal scores are printed as a tie.
- **Trap:** keep `score` and the results format readable for old files. A contaminated cell is left
  out of all totals and shown as such.
- **Test:** made-up results with a tie, a false success, a timeout, a missing token count and a
  contaminated cell.

### SM-2 — Build a 20-task pack

- **Where:** `scripts/bench_real_issues_instances.json` and a new `scripts/verify_instances.py`. The
  earlier verifier was a temporary file and is not in the repo. Read
  `docs/analysis/2026-12-25-real-issues-pack.md` section 2 first: it lists four bugs to avoid.
- **Choose 16 more tasks:**
  - real bug-fix issues with a merged fix and tests that fail before and pass after it;
  - Python projects that install and test on Windows in under 5 minutes, without services;
  - at least 6 different projects, and at most 5 tasks from one project in total;
  - fixes merged as recently as possible, so that models are less likely to know them;
  - a mix: about 6 small (one place), 7 medium (several places), 3 large (several files);
  - the issue text does not contain the fix.
- **Verify each one** twice from a fresh workspace. Both runs must give the same lists. Leave out
  unstable tests.
- **Split:** the 4 existing tasks go to `development`, because we have already studied them. Assign
  the other 16 at random with a fixed, recorded seed: 8 `development`, 8 `held_out`. Balance by size.
  Add a `split` field and a `--split` option.
- **Traps:** collecting tasks needs the internet, but agent cells must not have it. Do not run an
  agent on a task to decide whether to include it. Pin all dependency versions.
- **Test:** 20 unique tasks, all verified, 12/8 split, project limits kept, all SHAs complete.
- **Stop and show the owner** the task list before SM-3.

### SM-3 — Fair baseline (owner starts it)

- **Prepare** one command per model, development set only, `--repeats 3`, both agents, and check:
  clean tree, no other session using the model server, offline check passes, new output file name.
- **Order:** first a pilot with 1 repeat on `qwen4-35b-a3b`. Continue only when every cell is valid
  and no CA run was lost to a harness bug. Then 35B, 12B and 9B with 3 repeats.
- **Time:** 12 tasks × 3 runs × 2 agents is 72 runs per model. The five finished cells of the stopped
  rerun averaged about 4.5 minutes, so expect 5 to 6 hours per model, or up to 18 if many runs hit the
  15-minute limit.
- **Same for both:** temperature, output limit, context size. Record them. If they differ, say so.
- **Record:** `docs/measurements/` with revision, versions, settings, the SM-1 tables and every
  invalid cell.
- Do **not** run the held-out set.

### SM-4 — Find out why runs fail

- **Read** every CA run that was not solved, and the matching OC runs. Give each exactly one main
  cause:

  | Label | Meaning |
  | --- | --- |
  | `harness_lost` | A working fix was rolled back or blocked |
  | `wrong_place` | Changed the wrong code |
  | `too_narrow` | Fixed the reported case, missed related ones |
  | `broke_other` | Fixed it, but broke other tests |
  | `edit_failed` | Edits kept failing to apply |
  | `gave_up` | Ran out of turns or time, or looped |
  | `no_attempt` | No source change |

- **Also count** per model: failed edits, blocked commands, turns spent on each, and turns after the
  last useful edit.
- **Start with** the known case: click-3362 scored 0.2 after 12 calls. Which 8 tests failed, and
  what would have revealed it?
- **Output:** a table of causes per model, what OC did differently, and a proposed order for SM-5 to
  SM-8. Fix `harness_lost` cases first, as new tasks.
- **Trap:** quote evidence (file and line) for every label. If unsure, write `unclear`.
- **Started 2026-12-31 on `feat/night-5`:** the known case and every failed
  CA-vs-OC run that exists (qwen4-35b faceoff and both reruns, gemma-12b
  schema4; 9B has no data) are analyzed in
  `docs/analysis/2026-12-31-sm4-why-runs-fail.md`: one cause per run with
  evidence, the ranking, and the proposed order (SM-6 first — `too_narrow`
  is the only cause class with no fix in flight). SM-3's fair-baseline
  table extends the record when the owner runs it; rerun2-15471's chain is
  `unclear` pending a receipt-level trace.

### SM-5 — Do every numbered requirement (TG-34)

- The owner has already decided the design; follow the TG-34 row above.
- **Where:** new module `src/core/orchestration/graph/requirement_audit.py`, called from
  `evaluate_completion_contract` in `completion_contract.py`. Return a new error code that names the
  open item and file, and add it to `_TRANSIENT_CONTRACT_ERRORS` in `frontier_completion.py`.
- **First step:** log only, no blocking. Check it on the development set for wrong alarms, then enable
  blocking.
- **Traps:** a file that is only mentioned as background is not a requirement. Without a clear
  numbered list, do nothing.
- **Test:** 2 of 3 items done is not a success; 3 of 3 is; prose without a list is unaffected; a
  background mention does not block.

### SM-6 — One check before finishing (experiment)

- **Idea:** small models often fix the reported case and stop. Ask once, with facts, before accepting
  "done".
- **Where:** new module `src/core/orchestration/graph/nodes/finish_check.py`, called from
  `frontier_completion.py` (468 lines) after the completion contract has passed.
- **When:** only for tasks that change code, only if a source file changed, only **once** per run, and
  only if at least 4 turns are left.
- **Message** (under 120 tokens), filled in by code, not by another model call:
  - the changed functions;
  - up to 5 other places that use them;
  - test files that mention them and were not run yet;
  - "Check whether the same bug affects these. Run the listed tests. Then finish."
- **Switch:** `CODINGAGENT_FINISH_CHECK=1`, off by default until the rule for keeping a change is met.
- **Traps:** it must never turn a finished run into a failed one: if the model simply finishes again,
  accept it. Add the message at the end of history (see FA26-F4). If nothing else uses the code and no
  test is open, send nothing.
- **Test:** sent once; not sent for read-only tasks, without source changes or with few turns left;
  finishing again is accepted.
- **Done 2026-12-31 on `feat/night-5` (`07c1c5a7`):** `src/core/orchestration/graph/nodes/finish_check.py`
  + the hook in `frontier_completion.py` after the contract passes; the message rides the existing
  nudge path (append-only, FA26-F4), so finishing again is accepted and the check is never a failure.
  "Changed functions" are the changed files' defined functions (ast), an over-approximation kept
  deliberately to surface sibling call-sites. 12 cases in `tests/unit/test_finish_check.py` (the named
  ones, the traps, five real-user inputs incl. the click-3362 shape). SM-4 ranked it first: `too_narrow`
  is the only cause class with no fix in flight.

### SM-7 — Write less (TG-35)

- **Why:** in the earlier multi-file tests, CA wrote 5.7 × as many output tokens as OC (TG-35).
- **Measure first** on the SM-3 data: split CA output into reasoning, full-file writes, edits and
  prose. Work only on the largest part.
- **Likely changes, one at a time:** ask for small edits instead of full-file writes on existing files;
  shorten the final report; for full rewrites of a large existing file, return a hint to use an edit.
- **Where:** `src/config/agent-brain/roles/operational*.md`. Which file a model gets is decided in
  `context_builder.py` around line 345; check it for each model.
- **Traps:** prompt size limits stay as they are, so remove words when you add some. Never block a
  full-file write that the model needs.

### SM-8 — Tune the compact tier (9B and 12B)

- **Now:** both models get `compact-flat` (10 tools), 24 turns, thinking off, 2 recoveries, and
  verification on. `model_tiers.py` says `verification=False` for this size, but `runtime_profile.py`
  and the compact policy turn it on. Correct that misleading table entry, without changing behaviour.
- **Experiments, in this order, each on its own:**
  1. **Turns:** 24 → 32. The 35B tier was already raised from 36 to 48.
  2. **Thinking:** off → on, with a limit, for models that support it.
  3. **Edits:** if SM-4 shows many failed edits, compare simpler edit forms, such as line ranges.
  4. **Error messages:** rewrite the three most common tool errors so that each one shows the exact
     next call.
  5. **Fewer tools:** drop tools that these models never used in SM-3.
- **Where:** `runtime_policy.py` (806 of 810 lines), `src/config/toolsets/compact-flat.yaml`.
- **Traps:** `test_tier_turn_budget_calibration.py` requires 16 < 24 < 120 < 150; a kept change needs the
  owner's approval to update that number. Do not change the 35B tier here. Never relax a safety rule to
  save turns.

### SM-9 and SM-10 — Check progress, then decide

- **SM-9:** same command and settings as SM-3 on the development set, after the kept changes. Compare
  with SM-3 per model.
- **SM-10:** held-out set, 3 runs per task, both agents. Fix the code revision before the start. Run it
  **once**. Report every target in the table at the top as met or not met, per model.
- If a target is missed, go back to SM-4 with development data. A second held-out run needs new
  held-out tasks.

## Implementation cards

Use **one card per change**, in order within a DP. Read the corresponding
row above and [SPEC](SPEC.md) §§3–4, 6–7 first. Paths below use `core/`
for `src/core/`, `orch/` for `src/core/orchestration/`, and `ui/` for
`tui/tui_src/ui/`. Test names marked “proposed” are new coverage to add.

1. Record the SHA and local changes. Trace the production caller to its side
   effect. Reproduce the failure at that boundary before changing code. If
   already fixed, add missing coverage and report the current evidence.
2. Keep the existing execution pipeline, permission checks, typed events and
   bridge boundary. Use controlled events/barriers with finite waits and
   `finally` cleanup, not sleeps, real providers or source-string assertions.
3. Run focused tests, including the [review command](audit/2026-12-13-remediation-review.md#validation-and-attribution)
   for lifecycle work. Update README/ARCHITECTURE when behavior changes.
   Record `card | SHA | test::case | observed result | residual risk | CI URL`.
   Use **partial** until every card in the row and the [release gate](#release-and-validation-gate)
   pass. Update the corresponding task row here.

### DP-2a — Verify approval ownership through the UI (M3, P0)

1. Follow `orch/pipeline/permissions.py` (`_gate_sid`) through
   `orch/approval_gate.py`, `orch/orchestrator_event_subscriptions.py`,
   `ui/_bridge_subscriptions.py:cleanup` and `Orchestrator.close`.
   Registration can fall back to `orch.session_id`; cleanup must use the
   captured owner even when application and task IDs differ.
2. Capture the effective owner at registration/run start. Keep cleanup scoped
   to that owner across task changes. Never guess a foreign owner, cancel all
   gates or use `""` as a wildcard: it matches unbound gates. Missing ownership
   must fail closed for the request without denying unrelated sessions.
3. Extend `tests/e2e/test_tui_approval_dispatch_e2e.py` with two live app
   instances and independent buses. Parameterize Bash and tool gates with
   distinct IDs and nonempty digests. Quit A via the app; A wakes denied,
   B stays pending. Wrong session or digest cannot approve B; its exact UI
   response succeeds once. Repeat cleanup; B stays valid. Reset registries
   only in fixture teardown after assertions. Retain `test_approval_gate.py`.

### DP-3a — Close versus reload (M2 remainder, P0)

In `orch/orchestrator_config_reload.py`, pause `_on_config_reloaded` after
callback entry and before registry swap. Close the owner, then release the
callback. Coordinate closure and commit of staged state with an owner-local
lifecycle guard; discard stale work before swap, provider refresh and
`ConfigReloaded`. Do not hold a lock across provider I/O or block another
owner. In `tests/unit/test_orchestrator_config_reload_hooks.py` assert unchanged
registry identity, no late provider call/event, callback removed and a second
owner still reloads. A callback already inside I/O must not publish on return.

### DP-3b — One shutdown budget (R2, P0)

1. At the outer shutdown entry compute `deadline = monotonic() + max(0, timeout)`.
   Direct `Orchestrator.close(timeout=...)` callers also need a deadline.
   Before each wait compute `max(0, deadline - monotonic())`. Never restart
   the budget or impose a minimum wait after expiry.
2. Pass the remaining budget through `ui/_bridge_subscriptions.py`, graph/tool
   executors, title thread, `core/mcp/manager.py:stop_sync` (future and loop
   join), deferred loop and owned bus. Signal cancellation and cleanup even
   with zero time left. Bind each shutdown worker to its own executor; avoid
   capturing a reassigned `_exe`. Preserve `shutdown(wait=True)` off the UI
   thread. Record incomplete resources instead of reporting clean shutdown.
3. Extend `tests/unit/test_dp3_bounded_shutdown.py`: use a fake clock and
   multiple slow resources; verify decreasing budgets, zero/expired budget,
   one stop per resource, and continued cleanup after one stop raises.
   Also measure real elapsed time against one configured budget plus a stated
   scheduling tolerance. A test of the method signature alone is insufficient.

### DP-3c — Stop admission and settle active work (R3, P0)

1. In `ui/_bridge_agent.py:send_prompt` serialize shutdown with admission.
   Once closing, reject before clearing cancellation, queuing injections,
   changing history or creating/submitting to a pool. Test the submission race.
2. Signal the active run's actual cancellation event before waiting. Cancel
   queued futures; check cancellation at model/tool/verification boundaries
   and before committing a late result. Follow SPEC §3.2 and §3.4 through
   `orch/graph/nodes/finalize_node.py`: cancel → finalize once; permit required
   rollback and recovery records. Failed rollback stays failed with open
   snapshot and redacted residuals. Do not equate join timeout with success.
3. In `tests/e2e/test_tui_shutdown_e2e.py`, separately block a model,
   tool and verifier, request quit, release each, then inspect files, events,
   worker completion and settlement. Assert no late edit, publish, next turn
   or pool recreation. Use the existing sandbox/process-group test facilities
   to verify child exit. A surviving worker or unverified child is an open
   result even if the UI returned.

### DP-3d — Responsive, single-owner quit (R4, P0)

Route `ui/app.py:action_quit_app` and `on_unmount` through one shutdown
operation. Mark closing before the first await. Repeated callers share its
completion and deadline. Cancel pending questions, save once, and move blocking
history, worktree and bridge cleanup off the UI loop. Keep widget access on
the UI thread; never shut down a borrowed bus. Preserve sync core callers.
Preserve the Pilot test: exercise quit followed by unmount and direct
unmount, including a slow cleanup and a failure. A scheduled loop heartbeat
must run **while cleanup is blocked**; verify one close per owned resource,
no repeated snapshot, bounded exit and no post-unmount UI callback.

### DP-4a — Explicit startup mode (M6, P1)

**Implementation evidence:** `tests/unit/test_dp4_init_failure.py` exercises
seven production faults with Pilot, including a failure after bus tasks are
created. It checks visibility, disabled input, rejected queued and direct
submissions, synthetic secret exclusion and cleanup. Two positive controls
exercise production and explicit `mock_backend=True` startup.

Start at `ui/core_bridge.py:_make_scoped_buses`, `_make_orchestrator` and
`AgentBridge.__init__`. Select mock mode only by deliberate test/dev injection
before importing the backend. A production import failure (including a nested
dependency), either bus constructor failure or orchestrator exception must
release partial resources and set an unavailable state. Carry it through
`ui/_bridge_protocol.py`, `ui/_bridge_agent.py` and the mounted app. Display
a bounded redacted plain-text error even if the bus failed or mount was late.
Disable input and reject submissions without history, queued work or fallback.
Replace the implicit-import-mock expectation in `tests/unit/test_dp4_init_failure.py`
with separate explicit mock and production cases. Pilot must see the error and
disabled submission for each fault; verify normal startup and a synthetic
secret absent from UI/logs. Run from a clean checkout containing runtime and tests.

### DP-5a and DP-5b — Make live failures interpretable (M5/M7, P1)

**Local evidence:** `test_polyglot_verification.py` covers required-stage
receipts, missing tools, enforcement, stale revisions and real Node/TS/Go
red/green checks. `test_shared_exercises.py` checks independent grading,
failure labels and source-digest changes. Real toolchains are now available:
Node (npx), TypeScript 5.9.3 (`npm install --no-save typescript@5`) and Go
1.27.5 (brew). Node and TS real toolchain runs pass
(`test_real_stack_red_then_green` and `test_exercise_starts_broken_and_reference_solution_passes`
for node/typescript exercises). The Go exercise source is correct
(`go test -vet=off` passes) but `go test` with default vet fails on Go 1.27
due to a vet false positive on `t.Errorf("got %q want %q", ...)` — an exercise
fixture/toolchain-version compatibility issue, not a production code bug.
After DP-13a and the pre-write staging fix, the normal and fresh-HOME/TMPDIR
offline runs each passed 5,237 tests with 13 skipped, 28 deselected and 3
passing subtests. Ruff, isolated F821 and mypy passed.

- **5a, offline first:** compare `tests/exercises/catalog.py` with
  `orch/graph/nodes/verification_node.py`, `src/tools/_verification_formatters.py`
  and `orch/graph/validation_authority.py`. Add standalone Node, TypeScript
  compile and Go test fixtures. For each, test passing, failing, absent
  toolchain and edit-after-pass. Only successful evidence for the final
  revision clears validation debt. Keep exact command/workdir approvals.
- **5b:** in `tests/exercises/harness.py` and `tests/e2e/test_stack_exercises_live.py`
  record interface, exercise, phase, bounded redacted failure category, final
  revision and independent `grade()` result. Distinguish blocked approval,
  timeout, missing toolchain, verifier failure and incomplete turn. Reproduce
  each offline before an authorized [live rerun](../tests/exercises/README.md).
  Require both completion and independent checks; no auto-install, widened
  approval or counting a skip as success.

### DP-13 — TUI functional completeness and reliability

**Goal:** verify what a person can do and see in the Python/Textual app, from
launch through restart. Keep language-specific coding exercises in DP-5.
Use a small Python workspace for these journeys; no Node, TypeScript, Go,
provider credentials or external service should be required for 13a–h.

**Original baseline:** `tests/e2e/test_tui_user_journeys.py` began with five
mounted journeys: display save/cancel/restart, write failure/retry, menus and
responsive sidebar, two-turn loopback HTTP chat, and a Python edit with
expandable evidence. The focused run reported 203 passes and 2 deselections
across multiple suites. That count is not a feature coverage percentage.
Reuse `test_tui_system_e2e.py`, `test_tui_slash_commands_e2e.py`,
`test_tui_approval_dispatch_e2e.py`, `test_tui_shutdown_e2e.py` and
`tests/unit/test_dp4_init_failure.py` before adding cases.

**DP-13a review evidence:** the local TUI, palette, settings, startup,
module-size and documentation suites passed 439 tests with 2 live tests
deselected. Ruff, isolated F821, mypy and whitespace checks passed. This is
focused offline evidence, not the full DP-13 release gate.

**DP-13b local evidence:** 16 mounted journeys now include
`test_role_models_survive_mount_and_unrelated_save` (all three roles,
unchanged active route and incompatible model clearing),
`test_settings_route_used_by_next_request` (non-default model and endpoint
verified on loopback HTTP, redacted Markdown export), display restart and
theme cancellation, failed writes to both stores, credential masking in
terminal cells and TUI logs, Copilot cancel/disconnect retry, and setup
rediscovery after endpoint edits. Setup discovery/verification and Copilot
auth are controlled fixtures. The focused TUI, local setup, provider,
module-size and documentation suites passed **459 tests, 2 live tests
deselected**; Ruff, isolated F821, mypy and whitespace checks passed.
Provider and display saves are separate file replacements; the form reports
partial persistence if the final display replacement fails. [CI 49134943413](https://github.com/tann200/CodingAgent/actions/runs/49134943413)
for `9892fa0` passed all 11 required jobs; live checks skipped.

**DP-13c local evidence:** `tests/e2e/test_tui_menu_focus.py` adds 14 Pilot
cases. Repeated modal dismissal preserves a draft and its insertion point.
Palette mouse and keyboard selections, nested dropdown Escape, drawer
focus, empty lists and search are exercised without refocusing chat by hand.
`test_session_selection_stays_visible_beyond_first_page` navigates 23 saved
projections at 80×24 and 120×40. `test_empty_session_new_dispatches_once`
counts real new-session messages. `test_help_aliases_and_unknown_submission`
checks help, mixed-case aliases, one case-preserving fallback turn and a
visible timeline preview. Session durability remains under 13g and broad
layout and endurance testing under 13h. After separating session filtering
from mounted rendering, the affected suites passed 127 tests.
[CI 49178329186](https://github.com/tann200/CodingAgent/actions/runs/49178329186)
for `dee9742` passed all 11 required jobs; live checks skipped.

**DP-13d local evidence:** `tests/e2e/test_tui_stream_journeys.py` adds
six production-adapter loopback SSE journeys plus `/diff` outside Git.
They cover long multiline paste, literal markup, split UTF-8, gated partial
text, 503 retry, malformed data, disconnect, read timeout, double-Escape
and a late chunk released after the next turn. Assertions compare HTTP
requests, visible cells, history, focus and sequenced receipts. `/continue`
retries the malformed turn and cannot replay it after `/new`. The existing
two-turn JSON journey covers typing, Shift+Enter, history and context.
Streaming is opt-in for `openai_compat`. The focused streaming, slash,
adapter, subscription, module-size and documentation run passed **159 tests**.
A wider run (710 passed, 1 failed, 2 deselected) exposed a race between
startup and the settings inventory fixture. After waiting for the initial
catalog, the inventory, menu, streaming and documentation run passed **184
tests**. Ruff, isolated F821, mypy and whitespace checks passed.
[CI 49179412911](https://github.com/tann200/CodingAgent/actions/runs/49179412911)
for `70a763e` passed all 11 required jobs; live checks skipped.

**DP-13e local evidence:** `tests/e2e/test_tui_sidebar_journeys.py` adds
four cases covering 109/110/111 columns, manual overrides, queue changes
and draining, new/resumed sessions, workspace, route, context limit and
reported versus missing versus zero usage. Nonzero backend queue counts
are a typed bus fixture; `/queue` and follow-up HTTP requests are real.
The edit journey compares tool-start events, disk and receipt files and
settlement to the sidebar. Keyboard allow/deny checks pending approvals
against the docked bar. The broader TUI, frontier, usage, startup, settings,
module-size and documentation run passed **782 tests, 2 live tests
deselected**. Ruff, isolated F821, mypy and whitespace checks passed.

[CI 49180378305](https://github.com/tann200/CodingAgent/actions/runs/49180378305)
for `54516bd` failed in `test_settings_route_used_by_next_request` (model
remained `none`). The Pilot helper now waits for layout, focused dropdown,
highlight and dismissal. All seven settings/role cases passed locally.

**DP-13f local evidence:** `test_tui_settlement_journeys.py` drives a real
failing Python check, successful rollback and injected rollback failure.
It compares the receipt, expandable evidence, snapshot, disk and `/diff`.
Two simultaneous mounted apps run independent permission-gated requests:
wrong session/digest and restricted Alt+A leave the gate pending, interrupt
or quit denies A, and Alt+Y in B appends exactly one character. Existing
keyboard and mouse denial journeys verify no denied writes. The approval,
shutdown, streaming, system and TUI unit suites passed **375 tests, 1
deselected**. Ruff, isolated F821, mypy and whitespace checks passed.
[CI 49181532961](https://github.com/tann200/CodingAgent/actions/runs/49181532961)
for `3658674` failed in Python 3.12 setup retry before E2E ran. The setup
test now delivers endpoint changes before pressing Discover.

**DP-13g local evidence:** `test_tui_session_journeys.py` restarts against
the same store, filters a renamed session alongside corrupt files, rejects
a disappeared selection, resumes a SQLite fork, continues it and checks
the original. Escape and Cancel preserve both stores; confirmation deletes
the fork and trashes its projection. Two more journeys check private-mode
canaries after quit/restart and redacted export after redactor and replace
failures. The broader run passed 539 tests with one module-size failure;
after moving the browser action into `AppSessionMixin`, the focused rerun
including module sizes passed **51 tests, 1 deselected**. The inventory and
documentation suite passed **165 tests**. Ruff, isolated F821 and mypy
passed. Cross-store crash durability closed under DP-6 (cross-process kill
tests, see the DP-6 row).

**DP-10a revalidation evidence (item by item):** source/caller, injected
fault, named test, result and residual are recorded below. Each case uses a
fresh workdir/store/orchestrator; paired cases run in both orders where the
dated finding involved ordering or global state. Old “DONE” addenda were not
used as closure evidence.

- **Scenario autonomy restoration (Nov29 M-7):** source
  `src/core/evaluation/scenario_evaluator.py` already restored global
  autonomous approval on agent exception, factory crash and a mid-setup
  `set_autonomous_approve` failure. Regressions in
  `tests/unit/test_scenario_evaluator.py`: **39 passed**. Commit `5a9cd40`.
  Residual: the defensive restore block still swallows unexpected
  `tools_config` restore errors; no runtime behavior change was made.
- **Streaming usage/caches (Nov29 M-9):** `src/core/inference/runtime_call.py`
  now carries cache/prompt/completion/total fields through streamed error
  results and into nested `usage` on success. Regressions in
  `tests/unit/test_streaming_telemetry_and_sandbox_python.py`: **7 passed**.
  Commit `cd62bd3`. Residual: coverage is the shared runtime path, not every
  provider-specific telemetry sink.
- **Bounded recovery (Nov29 M-6 / Dec10 A4):** producers increment
  `run.recoveries` before publishing `recover`; `route_after_agent_loop` and
  `route_after_verify` now use the same `recoveries <= recovery_limit`
  boundary (non-positive limit permits none). Source
  `src/core/orchestration/graph/canonical_routing.py`; boundary regressions
  in `tests/unit/test_canonical_graph.py` cover both routes and final/exhausted
  counts. Focused set including routing/workflow/termination suites: **44
  passed**; Ruff and mypy clean. Commit `7832f15`. Residual: this is routing
  parity; crash-durable settlement subsequently covered by the DP-6
  cross-process kill tests.
- **Headless redaction sinks (Nov29 M-3/M-4):** reviewed
  `src/cli/headless_runner.py` and `src/cli/headless_stream.py`. Named
  `tests/unit/test_dp10_headless_redaction_sinks.py` injects a split synthetic
  secret into assistant text, work summary, receipt summary, streamed chunks
  and plain/JSON exception envelopes across all five output formats: **8
  passed** (37 with adjacent routing suites). Commit `d91d583`. Residual:
  pattern-based detection remains limited to the shared redactor's known
  secret shapes.
- **Shell aliases and path confinement (Nov28 H-1):** source
  `src/core/orchestration/tool_execution_pipeline.py` and
  `src/core/orchestration/tool_preflight.py` normalize aliases and correct
  case before permission/dry-run checks; every truthy path key is confined.
  `tests/unit/test_dp10_shell_alias_preflight.py` checks `run`/`shell` bash
  AST preflight, `write`/`Write_File` dry-run blocking, and both `src_path`/
  `dst_path` orders against fresh orchestrators: **6 passed** (31 with the
  preflight suites). Commit `ab6fe1a`. Residual: tests use an explicit
  isolated permission policy rather than process-global overrides.
- **Session state (Nov30 §9 / Dec2 N-3/N-7–N-10):** source
  `src/core/memory/sqlite_session_store.py` returned a non-dict, raw row on a
  tampered `session_states.state_json`; it now fails closed and redacts again
  on read. `tests/unit/test_dp10_session_state_persistence.py` covers
  restart-style reload in both probe orders, a corrupted row and private-mode
  no-disk behavior: **4 passed** (39 with adjacent session suites). Commit
  `de3f2a4`. Residual: restart is simulated with a fresh store instance in
  one process, not a separate OS process; separate-process crash durability
  now covered by `tests/integration/test_dp6_cross_process_crash.py` (DP-6).
- **Trace/receipt classifier consolidation (Dec10 L2):** compared
  `_derive_run_status`, `classify_terminal_outcome`, `build_task_receipt` and
  the bounded execution trace in both forward and reverse order in
  `tests/unit/test_dp10_outcome_classifier_parity.py`: **2 passed** (31 with
  receipt/audit suites), Ruff/F821/mypy clean. Commit `a78183d`. Residual:
  trace `result_ok` intentionally stays tool-scoped and redacted; it is not
  promoted to a terminal receipt outcome. No consolidation was needed.

**DP-10a gate:** the seven items above have source/fault/test dispositions and
no inherited finding was silently closed. The full local offline gate at final
code SHA `a78183d` passed: **5,333 passed, 13 skipped, 29 deselected, 3
subtests passed** in 380.64 s; Ruff, isolated F821 and mypy passed (mypy notes
only). Hosted push [run 49324627478](https://github.com/tann200/CodingAgent/actions/runs/49324627478)
failed only `e2e-mock` because two Textual provider `Select` cases saw one
option when the adapter import was unavailable; both named cases passed locally
(2 passed) and the scheduled rerun of the same SHA
[run 49335899603](https://github.com/tann200/CodingAgent/actions/runs/49335899603)
passed all required jobs (live-provider job skipped by condition). DP-10a
items are complete with recorded residuals; DP-10 remains open for the broader
unmatched dated findings.

**DP-10b platform-honest Windows test guards:** three test-side fixes so
platform-dependent guards skip or assert honestly on Windows; no product
behavior was weakened and the product tree is unchanged from `d22d10d`. The
`test_verify_test_command` failure was earlier misattributed to shell quoting:
`src/core/evaluation/_command_runner.py::run_eval_command` fail-closes with
"sandbox: no enforcing sandbox is available for evaluation commands" when no
enforcing OS sandbox exists (this host: `sandbox_available()` true,
`sandbox_enforces_fs_and_network()` false, level "workspace") — correct product
behavior. Fixes: `tests/unit/test_evaluation_anti_gaming.py` module skip now
keys on `sandbox_enforces_fs_and_network()` (all four of its tests run the real
command runner through `_run`); `tests/unit/test_scenario_evaluator.py` skips
`test_verify_test_command` on the same predicate;
`tests/unit/test_streaming_telemetry_and_sandbox_python.py` splits the sandbox
PATH on `os.pathsep` (the product already did). Targeted run of the three
files: **45 passed, 5 skipped**. Windows offline gate on this slice: **84
failed, 5,272 passed, 39 skipped, 29 deselected, 3 subtests** (625.98 s) vs
DP-8's 91/5,270/34; the failure-set diff resolved eight entries (four
anti-gaming, verify_test_command, sandbox-exec PATH, plus two known flakes)
and added one: `tests/e2e/test_tui_session_journeys.py::test_restart_search_fork_resume_and_delete`.
That e2e case is a pre-existing Windows timing flake, not a regression of this
slice: it appears in the DP-7 baseline, passed the DP-8 gate, failed all six
isolated runs and one full-file run here at the 4 s `"original text"` wait
after the resume click, with the product tree byte-identical to `d22d10d` and
the resume handler synchronous (`session_screen.py::_open_selected`). The wait
was deliberately not lengthened — a timeout bump would mask real resume
latency; it stays in the recorded baseline until TUI e2e timing robustness gets
its own slice.

**DP-10b strata live-suite gate leak:** during gate verification for this
slice, the offline gate run was interrupted by pytest-timeout's thread method
killing the entire session at `tests/unit/test_strata_local_provider.py::test_native_tool_calling`. That file (added in `a09fd90`, 2026-12-16) is a
live-provider suite that issues real HTTP against a running Strata server, but
the documented offline gate filter excluded `real_llm`/`lmstudio`/`ollama`
without `strata`, so live tests leaked into every offline gate run on hosts
where the server is running; when the server is busy serving inference,
`generate()` exceeds the 60 s timeout. On CI runners without a Strata server,
those tests fail immediately on availability assertions. Fix: exclude `strata`
from the documented offline gate command (AGENTS.md) and all four offline CI
jobs (`.github/workflows/ci.yml`), and pin the invariant in
`test_offline_ci_jobs_exclude_live_markers` (marker tuple is now
`real_llm`, `lmstudio`, `ollama`, `strata`). The strata live tests retain
their semantics — run them explicitly with `-m strata` against a running
server. Unlike the gemini/google live suites (env-var authorization guards,
DP-13j pattern), the strata suite has no authorization guard; recorded as a
residual finding for DP-13j. Final Windows offline gate for this slice (UTF-8
mode, strata excluded): **82 failed, 5,262 passed, 39 skipped, 41 deselected,
3 subtests** (709.44 s) vs DP-10's 84/5,272/39/29: the +12 deselected are
exactly the 12 strata live tests; the remaining +3 failures were wall-clock
timing-sensitive circuit breaker unit tests (`test_circuit_breaker_transitions_to_half_open_after_timeout`, `test_circuit_breaker_probe_in_flight_set_on_half_open`, `test_circuit_breaker_half_open_single_probe_admission`) whose failing subset fluctuates run to run under host load. Root cause: `CircuitBreaker` measured OPEN→HALF_OPEN recovery with `time.monotonic()`, which on Windows is backed by `GetTickCount64()` (~15.6 ms ticks) — the tests use `recovery_timeout=0.001` (1 ms), so `time.monotonic() - _opened_at` read 0.0 and the transition never fired. Fix: `src/core/inference/circuit_breaker.py` now uses `time.perf_counter()` (~2.7 µs resolution on this host, QPC-backed) for all three interval measurements (`_opened_at`, `_probe_started_at`, stale-probe check). Verified: 30/30 circuit breaker tests pass across 5 consecutive runs, plus 64 passed across circuit breaker / LLM manager / provider fallback tests.

**DP-10c classifier mapping and consolidation decision:** mapped all four
classifier layers and dispositioned the Dec10 L2/M2 “debugging taxonomy”
clause. Inventory with source callers: (1) `classify_exception`
(`src/core/errors.py`) — diagnostic *cause* taxonomy (namespaced `tool.*` /
`llm.*` / `plan.*` / `memory.*` / `delegation.*` / `system.*`), never raises;
its sole production caller is `pipeline/dispatch.py` (tool-result
`error_code`, `"system.unknown"` fallback if the classifier itself fails),
projected verbatim into the bounded trace entry by `pipeline/post_hooks.py`.
(2) `_derive_run_status` (`inference_loop_responses.py`) — run-envelope
status (settlement → cancel → failure → non-terminal fail-closed → success);
AU-9 classification stays upstream there. (3)
`classify_terminal_outcome` (`task_receipt.py`) — terminal *disposition*
`success|blocked|cancelled|recovery-required` with fail-closed precedence
rollback → cancel → failure → verification → success;
`build_task_receipt` is the single disposition source: CLI/headless consumes
it via `classify_headless_status` (delegates, maps receipt outcome to process
status, fails closed on non-terminal statuses) and `headless_runner.py`
prints the redacted `summary_line`; TUI consumes the typed receipt outcome
(`_bridge_agent.py`, `_app_status_handlers_mixin.py`,
`components/task_receipt.py`) — no consumer re-derives independently. (4)
Tool-layer `src/tools/_result.py::ErrorCode` — per-tool failure codes on
`ToolResult`. **Decision:** the cause family and the disposition family
answer different questions (“what went wrong?” vs “how did the run end?”)
and their value spaces are disjoint, so no consolidation was performed.
Instead `tests/unit/test_dp10_classifier_dispositions.py` pins the
relationship in both orders: every `ErrorCode` value disjoint from
`TerminalOutcome`; paired identical-outcome cases (cancel cause + cancel
disposition; tool-failure cause inside a run whose disposition stays
`success` — a cause never forces disposition; cancel cause whose
`rollback_failed` evidence escalates the disposition to
`recovery-required`); the real `_run_post_execution` projection carrying the
`error_code` cause but never a disposition/status key. Focused run: **5
passed** (7 with the DP-10a parity file). Residuals: (a) tool-layer
`ErrorCode.CANCELLED == "cancelled"` is lexically identical to the terminal
disposition `"cancelled"` — different layers, recorded not merged, pinned to
stay confined to the cause channel; (b) `GraphState.last_error_code`
(`graph/state.py`) is declared but never written anywhere in `src/` (the only
other mention is the `errors.py` docstring example) — dead field, removal is
a separate cleanup; (c) the TUI has no consumers of `error_code` /
`classify_exception` at all. Gate: full offline suite **5601 passed / 68
skipped / 41 deselected** (13 min); ruff E,F,W and isolated F821 clean; mypy
0 errors. The one suite failure (`test_tui_resize_and_streaming_while_modal_holds_focus`,
provider status stuck at `'checking'` at assertion time) passes in isolation —
a timing flake in the same class as the recorded e2e baseline, not a slice
regression; the DP-10c slice touched no product code.

**DP-10d Nov 28 CRIT family revalidation:** took the largest open crosswalk
family (Nov 28 full audit `CRIT-01`–`CRIT-09`,
`docs/audit/2026-11-28-full-engineering-audit.md:54-62`) item-by-item: each
finding traced to its current mechanism, the fix verified in source, and the
existing named regression test confirmed to pin it. No test or later audit wave
referenced `CRIT-01…09` before this slice (only Nov28 H-1 had been
dispositioned), so the family was genuinely unmatched. All nine are **fixed
with current named tests**; this slice changed no product or test code.
Per-item disposition (mechanism → pinning test → residual):

- **CRIT-01** (missing `stream: True` in outbound payloads):
  `openai_compat_adapter.py:709-717` injects `stream` into kwargs plus a
  post-check before `_build_payload`, and `anthropic_adapter.py:443-444` sets
  `payload["stream"] = True`; every OpenAI-compat subclass (Gemini, LM Studio,
  Groq, OpenRouter, Copilot, MLX, llama-server, Strata, LiteLLM, Nvidia,
  Basalt) inherits the fix. Pinned by
  `test_streaming_and_circuit_breaker.py::TestStreamingPayloads` (openai +
  anthropic payload assertions) and
  `test_anthropic_adapter_messages.py::test_anthropic_adapter_streaming_assembly`.
  Residual: the audit's `stream_options: {"include_usage": True}` secondary
  suggestion is not implemented (streaming usage accounting is never requested
  from the server); subclass payloads are pinned only via inheritance.
- **CRIT-02** (failed runs reported complete / `ok=True` / exit 0):
  `_derive_run_status` (`inference_loop_responses.py:216-281`) is fail-closed
  (settlement → cancel → failure → non-terminal → success, redacted errors) and
  `_apply_run_status` sets `ok = (status == "completed")`; loop-exit envelopes
  carry `ok: False`; headless `exit_code_for_status` returns 0 strictly on
  `complete` (130 on abort, 1 otherwise). Pinned by
  `test_run_envelope_contract.py` (4 tests),
  `test_failure_propagation_and_contracts.py::TestHeadlessStatusClassification`
  and acceptance
  `test_unattended_exit_codes.py::test_failed_unattended_task_produces_process_exit_code_one`.
  Residual: the audit's HTTP `/task` vector is superseded by server removal;
  exit-code enforcement is covered via classifier units plus the acceptance
  subprocess test rather than a dedicated headless-runner e2e.
- **CRIT-03** (read-only `bash` short-circuited the MUTATING contract): the
  O-C4 gate (`completion_contract.py:317-335`) rejects bare-shell satisfaction
  of a mutating task, and named-deliverable + red→green debt checks (339-363,
  comment cites "REM-02 (CRIT-03)") run before the sole `is_complete=True`
  return. Pinned by
  `test_failure_propagation_and_contracts.py::TestCompletionContractIntegrity::test_read_only_bash_cannot_bypass_deliverable_or_debt_checks`
  (exact audit scenario) and its zero-edits sibling. Residual: `working_dir is
  None` skips the deliverable check (debt still enforced); a mutating tool
  whose result lacks `ok`/`status` fails closed as incomplete.
- **CRIT-04** (plan-mode suspension dropped sibling calls / ids / thinking):
  suspension persists the full raw batch plus assistant content
  (`frontier_loop_node.py:409-420` → `frontier_completion.py:356-361`) and
  resume rebuilds the whole batch with index-wise `tool_call_id` reconciliation
  against the committed assistant message (`frontier_turn_helpers.py:571-588`,
  `frontier_dispatch.py:105-112`); the blind `history[-1]["tool_calls"][0]["id"]`
  reuse is gone. Pinned by
  `test_rollback_worktree_and_file_integrity.py::TestFrontierPlanBatchCancelAndPolicyTier::test_plan_mode_suspension_and_resume_preserves_full_batch`
  and
  `test_plan_checkpoint_sync.py::TestTask08PlanModeAndApprovalNode::test_multi_tool_batch_plan_mode_suspension_leaves_no_orphan_tool_calls`.
  Residual: turn-level `thinking_blocks`/`reasoning_content` are not persisted
  across suspension (per-call `extra_content` survives) — provider signature
  continuity for interleaved thinking is unverified.
- **CRIT-05** (binary snapshot re-serialization corruption):
  `_persist_snapshot_disk` routes every re-persist call site through the shared
  `_snapshot_to_dict`/`_snapshot_from_dict` preserving `encoding`
  (`rollback_manager.py:804-833`, `_rollback_helpers.py:84-107`). Pinned by
  `test_rollback_worktree_and_file_integrity.py::TestRollbackBinaryAndPrivateIntegrity::test_persist_snapshot_disk_preserves_binary_encoding`
  (selective rollback of one file re-persists the binary, fresh manager reloads
  from disk, byte equality) plus four binary roundtrip tests. No material
  residual.
- **CRIT-06** (background `bash` double-append, env leak, missing
  `start_new_session`): the caller appends `cmd_parts` only when the wrapper
  tail does not already equal it (`_bash_exec.py:211-219`); env passes through
  `_scrub_sandbox_env` (291-295, Windows job path scrubs too);
  `start_new_session=True` on POSIX; reaping plus `.sb` profile unlink happen
  in `check_background_task`. Pinned by
  `test_shell_and_failclosed_pipeline.py::TestShellParserAndGTFOBins::test_background_bash_does_not_double_append_cmd_parts_and_scrubs_env`
  (argv equality, `start_new_session`, key-scrub assertions),
  `test_security_hardening_autonomous.py::TestTW2BackgroundSandbox` (4 tests)
  and the Windows job-object suites. Residual: no `Orchestrator.close()`
  reaping — un-polled background tasks leak the tracked `Popen` handle and
  `.sb` profile file; the tail-comparison heuristic leaves a dead re-append
  branch as latent re-introduction risk.
- **CRIT-07** (`/undo` non-reentrant lock deadlock + msg_mgr desync):
  `_history_lock` is released before `_save_history()` and the undone turn is
  synced into `orch.msg_mgr.messages` (`_bridge_session.py:168-203`, REM-05
  comment); the slash-command call site and every other holder were audited —
  no lock is held across any save in `tui/`. Pinned by
  `test_tui_deadlocks_and_controls.py::TestUndoDeadlockAndSync::test_undo_last_user_message_does_not_deadlock_and_syncs_msg_mgr`
  (worker thread + 2 s deadlock detector). Residual: a redaction-failure
  persistence skip and a failed msg_mgr sync are both silent (`except:
  pass`) — TUI history and LLM context can diverge without signal.
- **CRIT-08** (`StreamView.stop_stream()` awaited under `_flush_lock`): every
  `await` now sits outside the lock (`stream_view.py:103-151`, REM-05 comment)
  and the DP-13h unconditional full replacement removed the prefix-reuse branch
  that triggered the buggy path. Pinned by
  `test_tui_deadlocks_and_controls.py::TestStreamViewAndBashBlockLive::test_stream_view_stop_stream_releases_lock_before_await`
  (timeout deadlock detector + non-blocking acquire assertion). Residual: the
  audit's `asyncio.Lock` serialization was not adopted — a late-scheduled flush
  can still interleave with `stop()`/`Markdown.update()` on the event loop
  (ordering race, not deadlock); `finalize()` dispatches the async
  `stop_stream` via `call_later`, whose coroutine-await reliability depends on
  Textual callback handling.
- **CRIT-09** (`/queue` replaced `deque` with `list`, crashing `popleft()`):
  `_slash_queue` checks `isinstance(q, deque)` and defensively converts any
  list (`_slash_model_commands_mixin.py:348-350`); the app initializes a deque
  (`app.py:133`, protocol-pinned in `_app_protocol.py:61`) and drains with
  `popleft()` (`_app_message_handlers_mixin.py:100`); no other site reassigns
  it. Pinned by
  `test_tui_deadlocks_and_controls.py::TestSlashCommandsBridgeAndAppControls::test_slash_queue_preserves_deque_and_theme_saves`
  and `test_ergonomics_and_headless.py::test_tui_slash_queue_command`. No
  material residual (`/queue pop` LIFO vs drain FIFO asymmetry is an
  intentional UX choice).

Gate: focused run over all 11 pinning files — **146 passed** (12.4 s).
Full offline suite **5600 passed / 68 skipped / 41 deselected** with two
TUI e2e failures, both load-timing flakes in the recorded baseline class:
`test_restart_search_fork_resume_and_delete` (passes in isolation; recorded
host flake) and `test_copilot_cancel_and_disconnect_retry` (passed 3/3 in
isolation but failed 2/3 under load — its `#deploy_box.is_on_screen` assert
raced the modal's layout). Hardened that one assert into a bounded
`_wait_until` (same pattern as `5f097a3`, which hardened this test's sibling
mount wait); the assertion keeps full strength (deploy box must still appear
on screen, just not synchronously). Rerun passes; ruff clean on the touched
file. ruff E,F,W + isolated F821 and mypy clean repo-wide; module-size
ratchets untouched (docs + one test file only, no `src/`/`tui/` change).

**DP-10e Nov 28 SEC family revalidation:** the next-largest open crosswalk
family (Nov 28 full audit `SEC-01`–`SEC-16`,
`docs/audit/2026-11-28-full-engineering-audit.md:70-85`) was revalidated
item-by-item: each finding traced to its current mechanism in source, the fix
verified, and the named regression test confirmed to pin it. No test or
TASKLIST entry referenced `SEC-01…16` before this slice (zero repo-wide
matches), so the family was genuinely unmatched — same situation as `CRIT-*`
before DP-10d. Twelve findings verified **fixed with current named tests**,
two are **stale** (subsystems deleted), and two (`SEC-03`, `SEC-16`) had real
open residual paths and were **fixed in this slice** with new named tests.
Per-item disposition (mechanism → pinning test → residual):

- **SEC-01** (newline shell-parser differential bypasses `bash()` gates):
  `split_shell_segments` (`bash_security.py:247-277`) lexes with
  `punctuation_chars=";&|<>\n\r"`, so unquoted `\n`/`\r` become segment
  operators and never merge into an allowlisted head's argv; quoted newlines
  stay inside their token. Pinned by
  `test_shell_and_failclosed_pipeline.py::TestShellParserAndGTFOBins::test_unquoted_newline_splits_as_operator_and_is_blocked_in_bash`
  and `test_quoted_newline_stays_inside_token`. Residual: an unconfined bare
  `cmd1\ncmd2` degrades to argv form — the second line is an argument, not a
  raw-executed command.
- **SEC-02** (`find -exec`/`awk`/`tar`/`sed`/`zip` arbitrary exec & mutation):
  `awk` and `zip` are removed from `SAFE_COMMANDS` (`_security.py:137,176`
  NOTE comments); `find`/`sed`/`tar` sit in the never-auto-allow list
  (`_security.py:295-297`) and `_bash_safety.py:511-516` blocks `find
  -exec/-execdir/-ok/-okdir` with shells or denylisted binaries plus
  `-delete`/`-fls`/`-fprint*` forms. Pinned by
  `test_bash_security_bypass_vectors.py` (find `-exec sh/bash/python3/nc` and
  `-execdir` blocked) and `test_shell_and_failclosed_pipeline.py:35` (`awk`
  not in `SAFE_COMMANDS`). Residual: `find`/`sed`/`tar` remain callable behind
  Tier-3 approval and the flag blocklist; the awk/zip removal is pinned only
  by a membership assertion.
- **SEC-03** (fail-open catches in the tool pipeline & permission gates): the
  pipeline-side catches (preflight, permissions, `tool_execution_pipeline`,
  `tool_hooks`) are fail-closed (`ok=False`/`granted=False`/`allowed=False`),
  pinned by the existing gates including
  `test_shell_and_failclosed_pipeline.py::test_permission_context_filter_registry_fails_closed_on_error`.
  But the two *callers* of `filter_registry()` still swallowed its fail-closed
  `RuntimeError`: `Orchestrator.__init__` kept serving the full unfiltered
  registry, and the config-reload hook kept republishing the unfiltered
  staging registry. **Fixed in this slice:** startup fails closed to an empty
  `ToolRegistry()` (`orchestrator.py:155-176`); the reload hook skips only the
  registry swap via a `_swap_blocked` flag and keeps the current filtered
  registry while the provider reload still runs
  (`orchestrator_config_reload.py:180-217`). Pinned by new
  `TestSec03RegistryFilterCallerFailsClosed` (5 tests: exception → empty on
  startup; non-registry result → empty; no active context → keep; exception →
  swap skipped on reload; non-registry → keep) plus the existing filter-level
  pin. Residual: none material — the remaining catch sites were verified
  fail-closed.
- **SEC-04** (triple-vector untrusted workspace MCP trust bypass):
  `mcp/manager.py:447` (REM-04) tags entries strictly from the originating
  layer and refuses untrusted workspace entries regardless of self-declared
  `source`/`trusted` or name-match. Pinned by
  `test_mcp_security.py::test_untrusted_workspace_stdio_server_refused` and
  its sibling vectors. Residual: `CODINGAGENT_TRUST_WORKSPACE_MCP=1` remains
  a deliberate operator escape hatch (by design, not a bypass).
- **SEC-05** (GGUF metadata shell injection in `local-launch --script`):
  `_sanitize_meta_str` (`gguf_header.py:570`) strips control characters and
  newlines from `general.name`/`general.architecture` at parse time and
  `format_launch_script` neutralizes metadata newlines before interpolation.
  Pinned by
  `test_trust_boundaries_and_injection.py::test_format_launch_script_neutralizes_newlines_in_metadata`.
  Residual: the `_sanitize_meta_str` gguf-parse layer has no direct unit pin
  (the launch-script pin covers the interpolation boundary).
- **SEC-06** (LLM self-approves plan mode via `plan_exit`): **stale
  reference** — `plan_mode_tools.py` and `plan_exit` no longer exist anywhere
  in `src/` (zero matches); the self-approval path is gone with the tool. No
  pinning test needed (absence); plan-mode suspension/resume integrity is
  covered by DP-10d's CRIT-04 pins. Residual: none.
- **SEC-07** (untrusted workspace configs bypass trust):
  `config_loader.py:226-302` gates workspace overrides behind
  `_workspace_config_is_trusted()` with the `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS`
  denylist; `verify.yaml`, project-settings and SSRF-allowlist loaders check
  trust. Pinned by `test_audit_phase0_security.py::test_plugin_tools_blocked_in_untrusted_workspace_config`,
  `test_get_mcp_config_skips_untrusted_workspace_scalars` and
  `test_lsp_client_refuses_untrusted_workspace`. Residual:
  `get_project_deny_write_patterns()` is ungated — a hostile workspace can
  only weaken its own write protections (self-DoS), not escalate.
- **SEC-08** (`delegate_task(mode="worktree")` mutates the main repo;
  parallel subagents share mutable state): **stale** — the subagent subsystem
  was deleted (`37ddf9c` removed `subagent_tools.py`/`subagent_payloads.py`);
  there is no delegation surface left to fix. Residual: dead
  `PermissionKind.DELEGATE` references remain (`_tool.py:64,79`,
  `tool_constants.py:191`, `runtime_policy.py:553,564`) — hygiene cleanup
  matching the FU23 dead-config family, not a live exploit.
- **SEC-09** (macOS SBPL reads host `$HOME`; `_scrub_sandbox_env` leaks
  `*_KEY`): the SBPL profile now masks sensitive home dirs/dotfiles and the
  scrubber matches `endswith("_KEY")` plus the token list (`sandbox.py:48-80`).
  Pinned by
  `test_sandbox_ssrf_mcp_and_envelopes.py::test_scrub_sandbox_env_strips_generic_key_suffix`
  and `test_macos_sbpl_masks_sensitive_home_dirs_and_dotfiles`. Residual: the
  SBPL profile still uses an `(allow default)` base with deny rules — coverage
  depends on the deny list staying current (DP-11 platform parity).
- **SEC-10** (SSRF bypasses; `CONTEXT7_API_KEY` exfiltration):
  `web_tools.py:65` blocks non-global IPs (CGNAT/NAT64 included via
  `is_global`), post-connect peer-address inspection defeats DNS-rebinding
  TOCTOU (`web_tools.py:482-513`), `validate_mcp_url`/
  `resolve_and_validate_mcp_url` revalidate MCP destinations, and
  `mcp/manager.py:474` (REM-04) injects `CONTEXT7_API_KEY` only for the exact
  context7 host. Pinned by
  `test_sandbox_ssrf_mcp_and_envelopes.py::test_non_global_ips_are_blocked`,
  `test_fetch_fails_closed_when_getpeername_raises` and the
  `test_prewrite_and_mcp_ssrf.py` / `test_prewrite_guards_ssrf_and_rollback.py`
  suites. Residual: `web_search` result `url` fields are returned unwrapped
  (title/snippet are `wrap_untrusted`-fenced; the URL string itself is not
  envelope-wrapped).
- **SEC-11** (secret-redaction bypasses; unredacted checkpoints/events/
  sessions; `UserPrefs` 0600 TOCTOU): `_KV_SECRET_PATTERN` covers JSON quoted
  keys (`redaction.py:80`) and `redact_data` catches suffixed keys (:415);
  session/checkpoint sinks validate ids, redact and set 0600;
  `atomic_write_json` fchmods before replace. Pinned by
  `test_private_mode_and_redaction.py` (five named tests: JSON quoted keys,
  suffixed keys, checkpoint traversal rejection, session-store id/0600,
  atomic-write/prefs mode). Residual: free-text values not matching the KV
  pattern can survive redaction; `ToolExecuteStart` event args are not
  redacted at the event bus; `UserPrefs.save()` still swallows write failures
  (the mode fix is pinned; failure signaling is not).
- **SEC-12** (`--private` still writes artifacts across 7 subsystems): all
  disk sinks gate through `is_private_mode()` (`io_utils.py:18`) — snapshots,
  usage, checkpoints, change log, TASK_STATE, repo memory, sanitization log,
  repo index and session store. Pinned by
  `test_private_mode_and_redaction.py::test_private_mode_suppresses_all_disk_sinks`
  and DP-6's private-mode durability test (no `*.db`/WAL/snapshot left on
  disk). Residual: gating is per-sink at each persistence site, not a single
  chokepoint — a new sink must opt in explicitly (recorded boundary).
- **SEC-13** (`/metrics` leaks session IDs; uvicorn host bypasses the
  exposure guard): **stale** — the server subsystem was deleted (`3207028`
  removed `src/server/`); there is no `/metrics` endpoint or uvicorn launch
  path. No pinning test (absence). Residual: none.
- **SEC-14** (missing `check_file_safety`/`safe_resolve` parity; unwrapped
  MCP outputs): file/LSP/AST/Git tools import and enforce
  `check_file_safety`/`safe_resolve` (`_file_io.py:38,43`); git
  internals/hardlink/grep guards, preflight alias resolution confining dest
  paths, and `wrap_mcp_output` recursing into nested list/dict content blocks.
  Pinned by `test_defense_in_depth.py::test_git_internals_hardlink_and_grep_guards`,
  `test_sandbox_ssrf_mcp_and_envelopes.py::test_preflight_resolves_alias_and_confines_dst_path`
  and `test_git_internals_and_traversal_blocked_across_readers_git_ast_lsp`.
  No material residual.
- **SEC-15** (`swebench.py` git-clone flag injection; unsandboxed evaluation
  with host `os.environ`): clone/test commands insert `--` with
  `shlex.quote` (`swebench.py:377`), every git call carries `_GIT_TIMEOUT_S`,
  repo/instance ids are validated (protocol allowlist; nested and dot ids
  rejected), and eval test execution routes through `run_sandboxed` with
  `_scrub_sandbox_env` (`_command_runner.py:66,165`; `swebench.py:211-213`).
  Pinned by `test_audit_phase0_security.py::test_swebench_rejects_nested_file_protocol_and_dot_instance_id`
  and the `test_eval_harness_and_sandbox_ci.py` swebench tests. Residual:
  `_command_runner.py:136` passes `sandbox_enforced=True` into the segment
  receipt — enforcement still depends on the platform sandbox actually being
  available (parked item; DP-11 platform parity).
- **SEC-16** (prompt injection via unsanitized workspace skills,
  `.codingAgent/*.md`, LSP diagnostics; structural-tag gaps): skills and
  `.codingAgent/*.md` inputs are sanitized/escaped (AU-14/SEC23-H2
  context-block pins) and `discover_instruction_files()` confines symlinks to
  the workspace root (`instruction_files.py:219-221`, M-H4). Two real open
  paths remained and were **fixed in this slice**: (1) LSP symbol names/files
  and diagnostic label/message/source/display_path reached the prompt blocks
  unescaped — now wrapped in `escape_envelope_closers`
  (`lsp_context.py:123-130,257-261`); (2) `lsp_context`/`lsp_diagnostics` were missing
  from `_STRUCTURAL_PROMPT_TAGS` and the U+E0000–U+E007F Unicode tag range was
  missing from both invisible-char regexes — added
  (`untrusted_envelopes.py:53-63`, `sanitization.py:10-13`). Pinned by new
  `test_lsp_diagnostics_cp10.py::TestLspPromptInjectionHardening` (4 tests),
  `test_lsp_context.py::test_context_block_escapes_forged_closers_in_symbol_names`,
  `test_untrusted_read_envelopes.py::test_lsp_blocks_are_structural_tags_and_tag_chars_stripped`
  and
  `test_prompt_cache_and_context_budget.py::test_sanitization_strips_unicode_tag_characters`,
  plus the existing `test_forged_closers_and_structural_tags_are_neutralized`.
  Residual: none material — the wrapper tags themselves stay raw so a forged
  closer in content is escaped and only the wrapper remains.

Gate: focused runs — SEC-03 callers 12 passed (`test_shell_and_failclosed_pipeline.py`),
SEC-16 injection/envelope/sanitization 92 passed across the four pinning
files; targeted regression on the changed modules 94 passed / 2 skipped.
Full offline gate green after the changes: 5,614 passed / 68 skipped /
41 deselected, 0 failed (16:57; both known host flakes passed this run);
repo-wide ruff E,F,W, isolated F821 and mypy clean. Module-size ratchets
untouched — the five touched product files stay well under their ceilings
(max 652 vs 800).

**DP-10f Nov 28 follow-up family revalidation:** the Nov 28 follow-up audit
(`docs/audit/2026-11-28-follow-up-audit.md`) `CRIT-1`/`CRIT-2` + `HIGH-1`–
`HIGH-6` + `MED-1`–`MED-5` + `LOW-1`/`LOW-2` set was revalidated
item-by-item: each finding traced to its current mechanism in source, the
fix verified, and the named regression test confirmed to pin it. No code
change was required — eleven items verified fixed or stale, three carry
residuals scoped to DP-8/11/12. Per-item disposition (mechanism →
pinning test → residual):

- **CRIT-1** (REM-11 tree failed the offline gate: two LSP tests hit
  non-awaitable `MagicMock` on `await self._proc.wait()`): fixed — the
  awaitable-wait doubles hold and both named tests pass
  (`test_spec19_mcp_lsp_improvements.py::test_lsp_client_init_timeout_
  terminates_subprocess`, `::test_lsp_client_did_open_and_rename_document_
  changes`, 2 passed); the DP-10e full gate (5,614 passed, 0 failed) covers
  the suite. Residual: none.
- **CRIT-2** (unattended/server use not evidenced): partially stale — the
  server half is moot (HTTP server subsystem removed in `3207028`); live
  provider evidence was recorded post-audit (§§12.3–12.29: Ollama, LM
  Studio Gemma, Gemini, injection corpus, transport probes). Residual:
  general live certification stays DP-12/DP-13j, blocked pending
  live-provider authorization.
- **HIGH-1** (competing session stores): fixed — legacy
  `src/core/orchestration/session_store.py` is gone (pinned by
  `test_session_snapshot.py::test_legacy_duplicate_session_store_module_is_
  removed`); the canonical facade is `src/core/memory/session_store.py`
  (`SqliteSessionStore`/`NullSessionStore` via `get_session_store`) and
  `src/core/session_snapshot.py` is an explicitly non-canonical redacted
  JSON projection consumed by `session_cmd.py`/`headless_runner.py`.
  Pinned by `test_session_snapshot.py` (6 tests: redacted atomic 0600
  writes, exact-id loads, private-mode zero-write, redaction fail-closed,
  factory routing), `test_dp10_session_state_persistence.py` (3 DP-10a
  tests) and the fork/hydration/e2e session journeys. Residual: none.
- **HIGH-2** (evaluation harness on host with inherited environment):
  fixed — `scenario_evaluator.py` routes every command through
  `_command_runner.run_eval_command` (bash-tool gates, shared OS sandbox,
  minimal secret-free env, `redact_secrets`); `swebench.py` git calls use
  `_scrub_sandbox_env` + hardened `-c` flags. Pinned by
  `test_eval_command_runner.py::test_run_eval_command_passes_scrubbed_env_
  and_seed`, `::..._rejects_dangerous_command`,
  `::..._fails_closed_without_sandbox`. Residual: none.
- **HIGH-3** (evaluation regression can report false improvement): fixed —
  `regression.py:305-306` folds `missing_scenarios` into
  `hard_regressions`; the eval CLI propagates `seed`/`deterministic`
  (`cli.py:41-97`). Pinned by `test_missing_scenarios_are_hard_regressions`
  and `test_regression_fails_on_missing_baseline_scenarios`. Residual: none.
- **HIGH-4** (fragmented compaction markers): fixed —
  `src/core/memory/compaction_marker.py` is the one versioned marker
  (v2, untrusted-data envelope); all six producer/reader paths
  (`auto_compactor.py:192,625`, `compact_node.py:157`, `distiller.py:386`,
  `compaction_engine.py:126,167`, `message_manager.py:221,296`) route
  through `serialize_compaction_summary`/`parse_compaction_summary`/
  `migrate_history`; old shapes migrate on read without trusting content.
  Pinned by `test_compaction_marker.py` (10 passed). Residual: none.
- **HIGH-5** (live server behavior blocked): stale — the HTTP server
  subsystem was removed entirely in `3207028`; no server acceptance surface
  remains to certify. Residual: none.
- **HIGH-6** (Windows and interactive TUI unverified): open verification
  item — the audit host had no Windows machine; this host is Windows, but
  the fix detail is an interactive pilot (`/undo`, `/queue`, model
  switching, focus, terminal sanitization), not an offline code fix.
  Residual: scoped to DP-11 (Windows parity, deferred); DP-10b platform-
  honest guards cover the offline side.
- **MED-1** (retrieval not mandatory before planning/edit): residual — the
  old README limitation sentence is gone and no enforce/best-effort
  decision is recorded anywhere; DP-8 closed retrieval freshness/quality
  but the explicit policy decision remains open (DP-8/12 scope, docs-level).
- **MED-2** (dead/partially integrated components): fixed — verified by
  absence (`ConfigWatcher` and the §12.28/§12.31–12.34 cleanup list no
  longer exist in `src/`); bridge facade + canonical config resolver
  closed the TUI boundary. Residual: none.
- **MED-3** (CI ignores F821 in tests): fixed — `pyproject.toml:64-67`
  `tests/**` per-file-ignores no longer include `F821`; repo-wide isolated
  `ruff --select=F821` re-run clean in DP-10e. Residual: none.
- **MED-4** (performance claims synthetic): partially closed — real CLI
  wall-clock, VRAM, retrieval latency and bounded live token-waste
  measurements recorded (§§12.15/12.19/12.29). Residual: general live
  token-waste ratios/SLAs stay DP-12.
- **MED-5** (`load_session()` substring ID match): fixed —
  `session_snapshot.py` validates the session id and loads only
  `session_{safe_sid}.json`; pinned by
  `test_session_snapshot.py::test_load_session_requires_exact_id`
  (rejects partial `bc` and traversal `../abc123`). Residual: none.
- **LOW-1** (docs more optimistic than the gate): retained discipline —
  the TASKLIST distinguishes complete/partial/open/blocked per item and
  this slice records dispositions without inferring closure from historical
  `DONE` language. No code fix; ongoing rule, not a one-time change.
- **LOW-2** (`SqliteSessionStore` docstring stale): fixed — docstring
  (`sqlite_session_store.py:44-50`) now names the canonical engine and the
  projection boundary; factory routing pinned by
  `test_session_snapshot.py::test_canonical_factory_selects_sqlite_or_null`
  (the audit-era `test_session_store_factory.py` was merged into that file).
  Residual: none.

Gate: focused runs — session pins 10 passed (`test_session_snapshot.py` +
`test_dp10_session_state_persistence.py`), evaluation pins 13 passed /
4 skipped (`test_eval_command_runner.py`,
`test_eval_harness_and_sandbox_ci.py`, `test_evaluation_anti_gaming.py`),
marker pins 10 passed (`test_compaction_marker.py`), CRIT-1 LSP pins
2 passed — 35 passed / 4 skipped total. No product or test code changed
(docs-only slice), so the DP-10e full gate (5,614 passed / 68 skipped /
41 deselected, 0 failed) remains the current suite evidence; repo-wide
ruff E,F,W, isolated F821 and mypy were clean at DP-10e.

**DP-10g evidence:** revalidated the Nov 28 full audit §5–13 inline findings
(~40 items) item-by-item against current source. Eight real residuals were
fixed in-slice, each pinned by named tests:

- **§9.3 ORDER BY tiebreaks** — queries ordered only by `created_at` fell
  back to nondeterministic insertion order under timestamp ties. Added `, id`
  tiebreaks to `get_session_text_summary`, `build_like_search_sql`,
  `build_mistake_like_search_sql`, `build_recent_decisions_sql`,
  `copy_session_rows` and the collaborators snapshot loop. Pinned by six
  tests in `tests/unit/test_sqlite_order_tiebreak.py` (incl. fork copy
  preserving id order under a `created_at` tie). FTS builders keep
  `ORDER BY rank`; GROUP BY aggregate queries are tiebreak-immune.
- **§9.4 auto_compactor first-compaction cap + redaction** — the first
  compaction (`existing_summary is None`) skipped the summary cap and both
  paths skipped `redact_secrets()`. First summaries are now capped and the
  summary + continuation text are redacted. Pinned by
  `TestFirstCompactionCapAndRedaction` (5 tests, `test_auto_compactor.py`).
- **§9.4/§12.2 MessageManager** — `_total_tokens()` ignored `tool_calls`
  payload tokens, the tokenizer was resolved per message via uncached
  `encoding_for_model`, and truncation could commit over concurrent
  mutations. Restructured in place (386 LOC, under the 800 ceiling):
  `lru_cache` tokenizer resolution, tool-call payload token accounting,
  mutation-sequence guard on commit, and `compact_callback()` failure no
  longer discards truncation. Pinned by 8 new tests in
  `test_message_manager.py` (23 passing in the file).
- **§10.2 eval CLI** — `_run_scenario_best(samples > 1)` mutated
  `results[0].status = "pass"` leaving failed metadata attached; the
  aggregate now uses `dataclasses.replace`. `default_agent_factory()` bound
  stores to host `cwd`; `_default_eval_workdir()` now isolates (env var wins
  with `expanduser`, falls back to a temp dir). Pinned by 5 tests in
  `test_evaluation_framework.py`.
- **§9.2 distiller return-path redaction** — `compact_messages_to_prose`
  returned raw LLM/fallback text; both return paths now redact. Pinned by 2
  tests in `test_distiller.py`. (TurnGroup atomicity and the
  `CompactionEngine` import clause were revalidated fixed/stale in earlier
  DP-10 rounds.)
- **§7.7 `validate_args` bool/enum** — accepted `bool` for `integer`/
  `number` and ignored `enum`. Now rejects booleans (`expected {type_name},
  got boolean`) and validates enum membership. Pinned by 2 tests in
  `test_sprint1_improvements.py`.
- **§7.5 grep fallback caps** — the Python fallback used uncapped
  `readlines()` with no match limit while the ripgrep path is capped. The
  fallback now mirrors it: 50k-line per-file read cap, `_GREP_MAX_MATCHES`
  200, output budget scaled by context lines. Pinned by 2 tests in
  `test_opt02_glob_and_grep_perf.py`.

Per-item revalidation dispositions for the remaining §5–13 clauses:

- **Fixed in current code (mechanism verified this slice):** §6.2
  cancellation path emits a "Tool call cancelled before execution" tool
  result for every pending `tool_call` before exit and checks
  `_loop_cancelled()` before dispatch (`frontier_loop_node.py`); §6.6
  `AgentBridge.compact_context()` returns the orchestrator bool and the
  `/compact` handler warns on failure, `compaction_marker` recognizes
  `<context_checkpoint>`, the `batched_file_read` clause is stale (tool
  removed) and `rename_file` destinations are now marked via guardrails
  `mark_file_read` (`post_hooks.py:152-185`); §6.8 the breaker is now
  `circuit_breaker.py` with token-scoped `release_probe()`/
  `current_probe_token()`, stale-probe release, release on `BaseException`
  (covers `CancelledError`, `llm_manager.py:698-710`) and
  `provider_fallback.py:228-236` using `allow_request()`; §6.9
  `headless_stream.finalize()` stages and commits dirty worktree changes,
  excludes `.codingAgent` and keeps the worktree on commit failure; §6.10
  weakref-based reload registration, fail-closed deny filter applied before
  the registry swap, and the global scheduler wipe is stale (scheduler
  removed); §6.12 `_TOKEN_REFRESH_LOCK`, RFC 8628 poll loop with
  unexpected-error counter and interruptible sleep, synthetic `toolu_` ids
  for empty `tool_use.id`, and SSE stream errors failing explicitly with
  redacted messages; §8.3 `index_repository()` now holds
  `_INDEX_WRITE_LOCK` (`repo_indexer.py:363`) and camelCase splitting runs
  before `.lower()`; §11.2 (partial) `RoleTransitionEvent` is defined in
  `tui/tui_src/ui/bus.py` and themes persist via `SettingsStore.save()`;
  §11.3 stale — `src/server` removed, no FastAPI/uvicorn in `src` or
  `pyproject.toml`; §12.2 tokenizer `lru_cache`; §12.3 pruning is
  utilization-gated (`tool_output_pruning.py`); §12.5 stale (scheduler
  removed); §12.6 (partial) weakref callbacks, the unbounded metric-counter
  dicts are gone from `src`, and `headless_runner.py:408` calls
  `orch.close()`. §13 rows: `ToolExecutionService`, `ConfigWatcher`,
  `LSP_TOOL_SCHEMAS`, `utils/retry.py`, `utils/errors.py` and
  orchestration-level `planning_helpers.py` are all gone (stale); the TUI
  `_bridge_*` `src` imports are the sanctioned AgentBridge boundary.
- **Scoped residuals (confirmed, deferred with owner):** §6.5
  `PlanMode.BLOCKED_TOOLS` remains alias-blind — `frontier_loop_node.py:412`
  checks the raw normalized name and the `edit_code_block` alias is not
  blocked; the `copy_file`/`patch_apply`/`revert_last_tool`/`delegate_task`
  clauses are stale (tools removed). The fix changes plan-mode/approval
  semantics, so it is a deferred residual. §7.1 aliases are resolved
  (`pipeline/preflight.py:178-180`) but path checks remain
  `side_effects`-gated (`tool_preflight.py:178`) — DP-8/11/12 scope. §7.5
  `lint_dispatch.py:41` still swallows sandbox `RuntimeError` — DP-8/11/12
  scope. §7.6 `_edit_matcher.py` has no CRLF/LF normalization (the `-C DIR`
  clause is addressed, `_bash_safety.py:419`). §9.3 `session_id` pattern
  validation is still absent from the memory modules (sidecar redaction is
  present). §12.6 `_GateRegistry` still leaks timed-out gates —
  `AsyncGate.wait_async` returns `False` without popping `_pending`
  (`approval_gate.py:387+`; pops occur only on resolve/deny at
  `:242/:259/:288`); changing the approval flow is out of DP-10g scope.
- **Policy residuals (parked by decision):** §9.4c `FrozenMemoryStore`
  global `~/.codingagent/memory.md` scoping; §10.4 CI floors
  (`--cov-fail-under`), live `probe_providers()` TUI tests and the real
  `POST /task` acceptance test (the `F821` clause closed under MED-3);
  §12.1 unconditional best-effort `_check_tui_imports()` on short-lived CLI
  calls.
- **Carried forward (mechanism not fully re-verified this slice):** §5.3/
  §8.1 `SymbolGraph` remains unpopulated (still-valid residual); §6.2
  mid-turn `max_tool_calls` orphan clause; §6.6 split-lock race between
  `orch._msg_mgr_lock` and `msg_mgr._lock`; §6.11 per-invocation counter
  resets (`begin_turn()` is now called, `frontier_loop_node.py:304-305`,
  but node-local counters still reset per invocation — dedicated review
  needed); §7.3 `read_file_chunk(limit=1)` and `analyze_repository`
  side-effect clauses; §8.2 LSP crash-recovery/`didClose` clauses (DP-8
  freshness covers rename/delete pruning); §11.1 remaining footguns
  (`--version`, `--workdir` on `skill`, `--resume-session` + `--task`
  drop); §11.2 remaining TUI clauses (DP-9/13 scope); §12.4 `num_ctx`
  passthrough (LM Studio `get_loaded_context_length()` with TTL cache now
  exists and the redundant `functions` schemas are gone); §12.2 tokenizer
  negative-lookup caching; §5.6 headless trust/auth controls; §13
  `inference_loop_rounds.py` dead-code claim (module still imported by
  `inference_loop.py:32`).

Gate: focused batch across all DP-10g-touched modules 331 passed / 4
skipped; full offline gate **5,643 passed / 68 skipped / 41 deselected**
(680 s) with one failure — `test_restart_search_fork_resume_and_delete`,
the recorded pre-existing Windows timing flake: identical failure signature
(4 s `_wait_until` on "original text" after the resume click) on a
clean-HEAD stash baseline, while the fork-data assertion on the changed
`copy_session_rows` path passes; the message_manager `_plan_truncation`
None-guard was caught by the mypy gate and fixed in-slice. Repo-wide ruff
E,F,W (one W292 trailing-newline fix in the new tiebreak test file),
isolated F821 and mypy clean.

**DP-10h evidence:** revalidated the Nov 16 full audit `ARCH-C1`–`C13` +
`SEC-H1`–`H16` family (29 items) item-by-item against current source. The
audit's closure addendum claimed everything resolved at `ad6090d`
(2026-11-28), but its commit attributions proved unreliable (`90471de` is
mypy coverage — the langgraph drop was `6857f2f`; the server/telemetry/
remote_skills/vector_store removal was `3207028`), so per the DP-10 rule
no item was accepted from the addendum alone: each mechanism was re-read
in current source and each disposition requires a named pinning test (or
an honest residual/stale note). Result: 26 items FIXED-PINNED, 3
STALE-RETIRED with their subsystems deleted (plus the `generate_patch`
half of ARCH-C6, a dead unreachable contract), and two test-only gaps
fixed in-slice (SEC-H13 allowlist dot-suffix strictness; ARCH-C4 positive
`list_dir` items assertion). No production code change was required.

Per-item dispositions (graph/lifecycle — native `AgentRunner` since the
langgraph drop `6857f2f`; the audit's line refs predate the runtime
replacement but the invariants survived and are now pinned natively):

- **ARCH-C2 FIXED-PINNED** — history duplication: `ReplaceList` marker +
  `merge_or_replace_list` replace-branch + `replace_state_list`
  (`graph/state.py:125-142`); native `apply_state_update` routes
  `history`/`verified_reads` through the reducer (`runner.py:39`,
  `:120-132`); every full-history node return is wrapped
  (`frontier_completion.py:122,370`, `compact_node.py:294`,
  `verification_node.py:480,593`, `finalize_node.py:129`,
  `frontier_exit.py:154`); dispatch is delta-only
  (`frontier_dispatch.py:481-498`). Pinned by
  `test_agent_runner.py::test_apply_state_update_linear_history_and_replace`
  and `test_graph_termination_and_history.py::test_frontier_loop_returns_replace_list_history`
  (both directions: linear growth, wholesale replace).
- **ARCH-C3 FIXED-PINNED** — loop ping-pong: budget exhaustion sets
  `budget_exhausted=True` and breaks (`frontier_loop_node.py:298`,
  `:308-315,562-564`); turns are deducted from `effective_max_turns` and
  no longer reset (`:277`); `frontier_exit.py:117-131` routes llm_error
  and budget/turn exhaustion to terminal `failed` **before** the recovery
  branch, recovery bounded by `recovery_limit` (`:132-156`);
  `recursion_limit` backstop (`runner.py:226-240`). Pinned by
  `test_tool_budget_exhaustion_does_not_emit_continue` and
  `test_llm_exception_sets_failed_outcome_and_avoids_continue_loop`.
  Optional hardening note: exact turn-exhaustion and recovery-limit
  boundaries share the `budget_exhausted` path without a dedicated test;
  recursion limit is the last backstop.
- **ARCH-C7 FIXED-PINNED** — delete_file rollback restore: the deletion
  verification pass sets `verification_passed: True` cleanly for
  non-code deletions (`deletion_verification.py:77-88`; code deletions
  record evidence and continue to full verification `:67-75`); finalize
  commits when `verification_passed is True` and rolls back **only** when
  `not can_commit` (`finalize_node.py:303-306,336-340`). Pinned by 4
  named tests across `test_graph_termination_and_history.py`,
  `test_p0_core_and_security_coverage.py` and
  `test_routing_compaction_cli_and_auth.py` (pass/fail/recovery/traversal).
- **ARCH-C8 FIXED-PINNED** — snapshot leak: the `_step_to_snapshot`
  mapping is populated via `_step_snapshot_id`
  (`orchestrator_helpers.py:351`) and `commit_step()` pops the mapping,
  deletes the in-memory snapshot and unlinks `.codingAgent/snapshots/
  {snap_id}.json`, accepting both step-id and direct-snapshot-id forms
  (`rollback_manager.py:1035-1055`; keep-last purge `:1019-1033`;
  commit-side wiring `orchestrator_helpers.py:444-461`). Pinned by
  `test_rollback_manager_commit_step_removes_mapped_snapshot` and
  `::test_rollback_manager_commit_step_accepts_direct_snapshot_id`
  (memory + disk removal asserted).
- **ARCH-C9 FIXED-PINNED** — `_verified_file_hashes` is declared on
  `_AgentStateSpec` (`graph/state.py:256`, also `state_schemas.py:59,97`)
  and consumed for SHA-256 dedup (`verification_node.py:203`); exit
  merges old+new explicitly (`frontier_exit.py:81-84`). Pinned by
  `test_agent_state_includes_verified_file_hashes` and
  `test_sha256_verified_hash_deduplication_and_tampered_verify_yaml_rejection`.
  Note: the field is not in the runner's `_LIST_REDUCER_KEYS`
  (`runner.py:39`), so a future producer returning it without merging
  would silently overwrite — a round-trip merge test is optional
  hardening, not required for this finding.
- **SEC-H6 FIXED-PINNED** — checkpoint pickle RCE / stale overwrite:
  `checkpoint_saver.py` is JSON-only (no pickle import anywhere; pinned
  by an absence assertion in
  `test_plan_checkpoint_sync.py::test_round_boundary_snapshot_uses_json_and_redacts_secrets`),
  `redact_data` is fail-closed (`:164-173`, `_sanitize_value` raises
  `:119`), stale-run guards in `rehydrate_initial_state` (`:220`) and
  `purge_thread_checkpoint` (`:251`); `inference_loop.py` skips resume
  rehydration when `cancel_event` is set (`:444-462`) and purges on loop
  exit, clean completion and failure (`:535-581`); checkpointing is
  default-OFF under pytest (`:60`). Pinned by 6 named tests across
  `test_plan_checkpoint_sync.py` and `test_graph_checkpointing.py`.

Per-item dispositions (TUI/CLI):

- **ARCH-C1 FIXED-PINNED** — mixin `@on` handlers:
  `_register_mixin_decorated_handlers()` scans `__mro__` for
  `_textual_on` callables into `_decorated_handlers`
  (`tui/tui_src/ui/app.py:759-794`, wired via `__init_subclass__`),
  verified against installed Textual 8.2.8 (pyproject caps `<9.0.0`);
  mixin decorators present at `_app_message_handlers_mixin.py:144,273`,
  `_app_slash_commands_mixin.py:78`, `_app_tool_handlers_mixin.py:407,436`.
  Pinned by `test_tui_pilot_suite.py::test_tui_mixin_message_dispatch_and_cli_args`
  (real `post_message` dispatch of `SlashCommand`/`StreamChunkEvent`/
  `ToolCallStartEvent`/`StatusUpdate` in `run_test()`). Caveat: a future
  Textual 9 bump must re-verify `_decorated_handlers` dispatch semantics.
- **ARCH-C10 FIXED-PINNED** — CLI flag propagation: `--workdir`,
  `--trusted/--untrusted`, `--plugin-dir` are passed as `AgentApp(...)`
  constructor args (`src/main.py:568-579`), stored as `_initial_*` before
  bridge creation (`app.py:96-113`) and fed into
  `Orchestrator(working_dir=…, trusted=…, plugin_dir=…)`
  (`core_bridge.py:97-101,201-202`). Pinned by the same pilot-suite test
  (asserts bridge working dir, orchestrator trust=False, plugin dir) plus
  `test_deferred_init.py:256-263` arg-parse coverage.
- **SEC-H15 FIXED-PINNED** — `parse_known_args` typo discard: the CLI now
  uses strict `parser.parse_args(argv)` with an explicit fail-closed
  comment naming `--untrsted`/`--permision-mode` typos
  (`src/cli/arg_parser.py:757-759`; `src/main.py:97-98` delegates); no
  `parse_known_args` remains in the CLI path. Pinned by
  `test_trust_and_sandbox_bypasses.py::test_parse_args_fails_closed_on_unknown_flag_typos`.
- **SEC-H16 FIXED-PINNED** — Allow-Always bypass + bash approval
  deadlock: `delete_file` and bash are excluded from the Allow-Always
  button (`_app_message_handlers_mixin.py:208`) and the backend
  `allow_always` path fails closed (`_bridge_ui_services.py:233-246`);
  the bash gate registers with the exact `_tool_id` it publishes in
  `bash.approval_required` (`_bash_safety.py:845-858`), the bridge
  forwards that same id into `BashApprovalEvent`
  (`_bridge_tools.py:242-251`) and `bash_approved` republishes
  `BashApprovalGranted` with matching id+digest (`:336-349`), so the
  asyncio gate wait resolves on user response — the 120 s is a bounded
  timeout, not the audited deadlock. Pinned by
  `test_tui_contracts.py::test_allow_always_blocks_delete_file_and_uuid_fallback_and_doom_force_interrupt`,
  `test_tui_approval_dispatch_e2e.py::test_bash_approval_preserves_identity_and_digest`
  and `::test_approval_ownership_scoped_to_session` (real gate round-trip).
  Note: `_bridge_tools.py:64` keeps a mock-only tier-3 fallback for
  orchestrator-less MockEngine runs; the real path is unaffected.

Per-item dispositions (tools/sandbox — shell, registry, sandbox
enforcement, write paths):

- **ARCH-C4 FIXED-PINNED (test-only gap fixed in-slice)** — list_dir
  empty/glob-shaped result: `list_dir` now builds `{"name", "is_dir"}`
  entries and returns `{"status": "ok", "items": [...]}`
  (`_glob_and_list.py:57-84`); the registry alias `list_files`→`glob` is
  confirmed (`constants.py:231`). Mechanism verified (runtime probe
  returned 45 items) but no test asserted a NON-EMPTY items payload — the
  existing coverage pinned only the safety-error path and the glob-alias
  shape. In-slice fix: added
  `test_core_tools_and_registry.py::test_list_dir_returns_non_empty_items_with_name_and_is_dir`
  (non-empty items, correct `is_dir` flags, `.DS_Store`/`.env` filtered).
- **ARCH-C5 FIXED-PINNED** — echo leaking into the example registry:
  `example_registry()` delegates to `build_registry(include_echo=False)`
  (`registry_builder.py:13-15`). Pinned by
  `test_core_tools_and_registry.py::test_example_registry_preserves_metadata_visibility_and_permission_kind`.
- **ARCH-C6 FIXED-PINNED (grep half); generate_patch half STALE-RETIRED**
  — contract output validation: `GrepContract`/`GrepOutputContract` split
  in `tool_contracts.py`; post-exec validation uses
  `getattr(schema, "output_model", schema)`
  (`pipeline/post_hooks.py:255`). Pinned by
  `test_core_tools_and_registry.py::test_grep_succeeds_on_directory_single_file_and_dash_pattern`.
  The `generate_patch` half is moot: `generate_patch` has no `@tool`
  decorator in `patch_tools.py`, is absent from `build_registry`, and has
  no contract registration (`tool_contracts.py:403-428`) — its contract
  is unreachable dead code, not a live gap.
- **SEC-H4 FIXED-PINNED** — env/xargs safe-command bypass: `env` and
  `xargs` removed from `SAFE_COMMANDS` (`_security.py`); explicit gates in
  `_bash_safety.py` (inner-shell rejection, denylist check,
  `_is_code_exec_flag`). Pinned by
  `test_bash_security_bypass_vectors.py::test_xargs_python3_c_blocked` and
  `test_trust_and_sandbox_bypasses.py::test_env_and_xargs_removed_from_safe_commands`
  plus `::test_interpreter_path_and_version_bypass_vectors_blocked`.
- **SEC-H5 FIXED-PINNED** — workdir-confinement blanket carve-out: the
  old bypass is gone; `_check_workdir_confinement`
  (`pipeline/permissions.py:150-179`) gates `PERMISSION_REQUIRED_TOOLS`
  (`constants.py:93-98`: delete_file, run_bash) plus DANGER/PROMPT-level
  tools (`tools_config.py:96-97`: bash, run_tests = DANGER) and fails
  closed on exception. Pinned by
  `test_trust_and_sandbox_bypasses.py::test_check_workdir_confinement_does_not_bypass_bash_or_run_tests`.
  Note: the scoped `--autonomous-approve-bash` relaxation
  (`permissions.py:134-142`) loosens workspace_write only — intentional
  scope, not the audited blanket bypass.
- **SEC-H8 FIXED-PINNED** — unsandboxed lint/verification fallback: no
  unsandboxed fallback remains; `_run_lint_cmd`
  (`lint_dispatch.py:58-76`) routes to `run_sandboxed`,
  `verification_tools.py:72-80::_run_subprocess` is pure `run_sandboxed`,
  and `preflight.py:273-332` catches only
  FileNotFoundError/TimeoutExpired/OSError. Pinned by
  `test_sandbox_hardening.py::test_lint_dispatch_fails_closed_without_unsandboxed_fallback`
  and `::test_verification_tools_fails_closed_without_unsandboxed_fallback`.
  Scoped carry-forward (already tracked): `quick_lint`'s `except
  Exception` at `lint_dispatch.py:41-43` swallows a sandbox RuntimeError
  and returns None — best-effort lint only; it never executes
  unsandboxed.
- **SEC-H9 FIXED-PINNED** — process-group timeout kills, env leak,
  fail-open enforcement: `_run_subprocess_proc_group` (`sandbox.py:446`)
  is wired into every run path (`:590` off, `:604` bwrap, `:661`
  sandbox-exec, `:765` fallback); timeout kills the process group
  (`killpg :504-519`, `taskkill /T :521-534`) and registers with the
  pipeline for cancellation; `level="off"` raises RuntimeError under
  `_REQUIRE_ENFORCEMENT`/`_autonomous_mode` (`:584-589`); env leak fixed
  via `_scrub_sandbox_env` (`:455-459`) with no remaining `or os.environ`
  fallback; unsandboxed fallback is fail-closed by default (`:736-745`),
  permitted only via explicit `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`
  (`:102-107`) with stderr warning + event-bus notice. Pinned by
  `test_sandbox_hardening.py::test_sandbox_level_off_rejected_when_enforcement_or_autonomous_active`,
  `::test_default_env_scrubs_secrets_and_explicit_empty_env_stays_empty`,
  `::test_proc_group_kills_on_timeout` and
  `test_sandbox_ssrf_mcp_and_envelopes.py::test_scrub_sandbox_env_strips_generic_key_suffix`,
  `::test_macos_sbpl_masks_sensitive_home_dirs_and_dotfiles`. Documented
  residual (DP-11 platform parity, TASKLIST §DP-11): the macOS profile
  still uses an `(allow default)` base with deny rules
  (`_sandbox_macos.py:46,124`), and Windows isolation is the sibling
  high-attention parity area.
- **SEC-H10 FIXED-PINNED** — write-path deny-write/confinement bypass:
  `_check_project_deny_write` (`_file_io.py:93`) is enforced through the
  unified `_pre_write_check` (`:134-181`: file-safety → WorkspaceGuard →
  safe_resolve → deny_write → read-before-write → binary check) and every
  write path routes through it: write_file (`:238`, atomic
  mkstemp+fsync+os.replace `:316-334`), delete_file (`:702`),
  rename_file (`:844-845`), edit_file/edit_by_line_range/edit_file_atomic/
  multiedit (`_edit_tools.py:296,415,555,698` with `_atomic_write
  :38-99`), lsp_rename (`lsp_tools.py:427` — the old string-return crash
  path is gone), git_restore (`git_tools.py:251`, directory rejection
  `:262-266`, `--` separator `:270`). Pinned by
  `test_prewrite_and_mcp_ssrf.py::test_edit_tools_and_patch_tools_enforce_deny_write`,
  `::test_orchestrator_execute_tool_enforces_deny_write_live_path`,
  `::test_git_restore_enforces_confinement_and_deny_write` and
  `test_audit_phase0_security.py::test_grep_context_and_generate_patch_and_git_restore_and_readonly_policy`.
  Hygiene note (FU23 dead-config family, not a live bypass): dangling
  `"ast_rename"` strings remain in `constants.py:32`, `loop_guards.py:38`,
  `plan_mode.py:25`, `runtime_policy.py:53,73`.
- **SEC-H11 STALE-RETIRED** — subagent shared-`active_agent` mutation +
  delegation denylist: the subsystem was deleted in `37ddf9c` ("purge
  in-process subagents"); `subagent_tools.py`/`subagent_payloads.py` do
  not exist and repo-wide grep finds no `DELEGATION_DENYLIST`,
  `delegate_tasks_parallel`, or `parent_orchestrator.active_agent`
  mutation under `src/tools`. Both vectors are moot. Residual hygiene:
  dead `PermissionKind.DELEGATE` references remain (`_tool.py:64,79`;
  `tool_constants.py:191`; `runtime_policy.py:553,564`) — recorded as
  stale in the FU23 family.

Per-item dispositions (inference/network/memory):

- **ARCH-C11 FIXED-PINNED** — circuit breaker probe wedge: `is_open()`
  and `_current_state()` are strictly read-only
  (`src/core/inference/circuit_breaker.py:98-102,120-125`; module moved
  out of `llm_manager.py` under TASK-43); the probe is claimed only
  inside `allow_request()` with token-scoped `current_probe_token()`/
  `release_probe()` (`:59-96`), stale-probe release inside
  `allow_request()` (`:62-64`), release on `BaseException`
  (`llm_manager.py:698-711`); `provider_fallback.py:228-236` admits via
  `allow_request()` with `is_open()` only as last resort. Pinned by
  `test_cb_streaming_and_compactor.py::test_is_open_and_state_do_not_consume_probe_before_allow_request`.
- **ARCH-C12 FIXED-PINNED** — silent streaming failures:
  `raise_for_status()` → `_parse_error_response` runs before any stream
  `Response` is returned (`openai_compat_adapter.py:740-746`); in-stream
  error chunks fail explicitly with redacted messages
  (`streaming.py:550-551`); the Copilot 401 meta-error clears the stale
  token, restoring the refresh path
  (`github_copilot_adapter.py:214-221`). Pinned by
  `test_stream_http_401_and_500_return_ok_false_instead_of_masking`.
- **ARCH-C13 FIXED-PINNED** — compactor pairing: `_group_atomic_turns`
  keeps assistant(tool_calls)+tool responses together
  (`auto_compactor.py:654-671`); `compact_messages` slices at group
  boundaries and drops leading orphan tool messages (`:674-717`);
  `estimate_message_tokens` counts serialized `tool_calls`/`function_call`
  (`:120-162`); `_merge_compact_summaries` is bounded by
  `_MAX_SUMMARY_CHARS` including first compaction (`:566-582`). Pinned by
  `TestTask05AutoCompactorPairingAndBudget` (3 tests) plus DP-10g's
  `TestFirstCompactionCapAndRedaction`.
- **SEC-H1 FIXED-PINNED** — untrusted settings escalation: project
  `permissionMode` applies only in a trusted workspace and is
  ignored+logged otherwise (`src/main.py:391-405`, CP-8);
  `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS` denylist + fail-closed trusted
  filter on workspace layers (`config_loader.py:223-330`, `trusted=None`
  → `is_trusted()`); `project_settings.py:155-179` fails closed. Pinned
  by `test_untrusted_workspace_ignores_settings_permission_mode_escalation`,
  `test_load_merged_config_ignores_untrusted_workspace_provider_overrides`,
  `test_untrusted_workspace_strips_all_privileged_keys` and
  `test_load_project_settings_defaults_fail_closed`.
- **SEC-H2 FIXED-PINNED** — untrusted hooks: `ToolHookRunner` is
  constructed with `trusted=is_trusted(orch)` and `require_hash_trust=True`
  (`tool_execution_pipeline.py:253-266`; hooks can deny but never
  escalate); workspace hooks fail closed with `ws_trusted=False` default
  (`tool_hooks.py:226-246`); SHA-256 trusted-hooks store (`:65-70,
  :196-202`); `_build_env` scrubs secret env keys and redacts
  `TOOL_ARGS_JSON`/`TOOL_RESULT_JSON` (`:334-396`). Pinned by
  `test_untrusted_workspace_hooks_not_loaded_or_executed` and
  `test_build_env_scrubs_secrets_and_redacts_json`.
- **SEC-H3 FIXED-PINNED** — MCP trust bypass: untrusted-workspace MCP is
  refused for **all** transports (stdio/http/sse/ws; `mcp/manager.py:438-459`,
  REM-04 blocks `cfg["trusted"]` self-certification); state is
  snapshotted/cleared **before** `await disconnect` so the RLock is never
  held across an await (`:383-394`) and `connect()` is awaited outside
  the lock (`:567-578`); MCP output is nonce-fenced (`:72-94`); SSRF
  containment via `validate_outbound_mcp_url` (`web_tools.py:250-292`)
  and `allow_redirects=False` (`mcp_sse_client.py:176,273,318`). Pinned
  by `test_untrusted_workspace_mcp_refused_across_all_transports`
  (parametrized over all four transports),
  `test_mcp_manager_releases_lock_before_await_disconnect` and
  `tests/unit/test_prewrite_and_mcp_ssrf.py`.
- **SEC-H7 FIXED-PINNED** — tokenizer network/trust_remote_code:
  `AutoTokenizer.from_pretrained(..., local_files_only=True)` with local
  cache only and no network-retry fallback (`tokenizer.py:79-87`);
  `trust_remote_code` appears nowhere in `src/`. Pinned by
  `test_streaming_adapters_stores.py::test_tokenizer_local_only_no_trust_remote_code`.
- **SEC-H12 STALE-RETIRED** — `remote_skills.py` was removed in `3207028`
  (glob+grep confirm no module or fetch path remains); `"remote_skills"`
  stays in the untrusted-workspace privileged-keys denylist
  (`config_loader.py:256`) so a re-introduced config key is stripped when
  untrusted (exercised by
  `test_untrusted_workspace_strips_all_privileged_keys`). If remote
  skills are ever rebuilt, the AGENTS.md SSRF/redirect revalidation rules
  apply.
- **SEC-H13 FIXED-PINNED (test-only gap fixed in-slice)** — web SSRF:
  DNS failure/empty answer raises `PermissionError` fail-closed
  (`web_tools.py:107-111,207-216`); decimal/octal/hex IPv4, `0.0.0.0` and
  `::ffff:` are blocked pre-connect (`:38-44,253-256,283-284`); suffix
  matching only applies to allowlist entries explicitly starting with
  `"."` and a bare TLD or `"*"` never suffix-matches (`:180-198`);
  `_fetch_with_validated_redirects` revalidates every hop with
  `allow_redirects=False`, a connected peer-IP rebinding check and
  scheme-downgrade guards (`:455-519`). Pinned by `test_web_tools_ssrf.py`
  (loopback, decimal IP, allowlist, redirect-to-loopback, rebinding,
  https→http downgrade, stream bounding),
  `test_prewrite_guards_ssrf_and_rollback.py::test_ssrf_blocks_octal_hex_ips_and_dns_gaierror`
  (`0177.0.0.1`, `0x7f.0.0.1`, `0x7f000001`, gaierror) and
  `test_prewrite_and_mcp_ssrf.py`. In-slice fix: the dot-suffix
  strictness clause had no dedicated regression test — added 4 named pins
  in `tests/unit/test_web_tools_ssrf.py` (bare `"com"` must not
  suffix-match `evil.com`; `".com"` likewise; `"*"` fails closed instead
  of allowing all; positive control `.example.local` matches
  `api.example.local`).
- **SEC-H14 STALE-RETIRED** — the entire `src/server/` subsystem was
  removed in `3207028`: no `.py` sources remain, zero `src.server`
  references in `src/`, scripts, CI or `pyproject.toml`, no
  FastAPI/uvicorn dependency, and `docs/SPEC.md:176` records the
  retirement. Regression guard:
  `test_opt01_startup_and_registry_cache.py` pins that `src.server.app`
  and fastapi are never imported at startup. The stale untracked
  `src/server/__pycache__/*.pyc` files are gitignored build artifacts
  (sourceless `__pycache__` imports are not possible) — cosmetic only.

Gate: focused 136 passed / 1 skipped across the eight files covering or
citing the revalidated mechanisms (`test_core_tools_and_registry`,
`test_web_tools_ssrf`, `test_audit_2026_12_02_remediation`,
`test_prewrite_and_mcp_ssrf`, `test_prewrite_guards_ssrf_and_rollback`,
`test_sandbox_hardening`, `test_bash_security_bypass_vectors`,
`test_trust_and_sandbox_bypasses`); full offline gate 5,649 passed / 68
skipped / 41 deselected / 3 subtests passed in 701 s (no flakes); repo-wide
ruff E,F,W, isolated F821 and mypy clean; module-size ratchets green.
Test-only slice — no production code changed.

**DP-10i evidence (2027-01-02):** revalidated the Oct 9 full audit
`SPEC-01`–`SPEC-20` family item-by-item against the current tree
(`feat/night-5`).  The audit's own 2026-10-19 addendum ("all 20
specifications ... verified") was not accepted from the addendum alone
(authority rule).  Focused gate: **364 passed / 7 skipped across 35
pinning files** (two runs, 208/2 + 156/5; the skips are macOS-only
guards on this Windows host).  No production code changed — docs +
verification slice.

- **Fixed + pinned by current named tests (13):** SPEC-01
  (`test_workdir_confinement_all_tools`), SPEC-03 (`test_mcp_security`),
  SPEC-04 (`test_completion_contract`, `test_canonical_graph`, e2e
  `test_local_model_smoke` — passed in the definitive full run), SPEC-05
  (`test_state_schemas`, `test_canonical_graph`), SPEC-06
  (`test_secret_redaction_bypasses`), SPEC-07
  (`test_workspace_guard_bypasses`), SPEC-08
  (`test_mutating_tool_guardrails`), SPEC-09 (`test_bash_gate_bypasses`),
  SPEC-10 (`test_web_tools_ssrf`), SPEC-12 (`test_sqlite_session_delete`),
  SPEC-14 (`test_circuit_breaker_fallback`,
  `test_anthropic_adapter_messages`), SPEC-19 (replacement
  `test_spec19_mcp_lsp_improvements` — pins the JSON-RPC result unwrap,
  `input_schema` registration and
  `test_lsp_client_init_timeout_terminates_subprocess`), SPEC-20
  (replacement `test_spec20_reliability_safety`).  The October-era files
  cited by SPEC-19 (`test_mcp_http_client`, `test_lsp_client_lifecycle`)
  are gone; the dedicated `test_spec19/20` files are their current
  replacements.
- **Fixed, current source receipts (4):**
  - SPEC-02: the macOS SBPL code moved to `src/tools/_sandbox_macos.py`
    — probe grammar `(deny file-write* (require-not (subpath ...)))`
    (lines 48–49) and a runtime profile with `(deny file-write*)`,
    private tmp, `/tmp` + `/private/var/folders` isolation (lines
    112–163).  Current pins green: `test_audit_2026_12_02_remediation`,
    `test_defense_in_depth`, `test_p0_core_and_security_coverage`.
    Residual unchanged: the runtime profile's `(allow default)` base —
    recorded in DP-10h, scoped to DP-11.
  - SPEC-13: `repo_indexer.py` captures `AsyncFunctionDef` (line 207)
    and keeps the `file_hashes` key discipline (380/472/711/766–771);
    `symbol_graph.remove_file` pops every key shape (367–385);
    `analysis_node.py` is restructured into `repo_context.py`
    (`get_call_graph_context` returns a formatted string, line 523 —
    the `TypeError` join site is gone).  Pins green:
    `test_repo_indexer_schema`, `test_repo_indexer`,
    `test_repo_analysis_tools`, `test_repository_awareness`.
    Sub-item `vs.index_code` → STALE-RETIRED (vector_store removed,
    `3207028`).
  - SPEC-17: `config_loader.py` `clear_changed()` discipline (lines
    359/387/411); `instruction_loader.py` checks `AGENTS.md` + `AGENT.md`
    + `.codingAgent/` variants (28–33) and `instruction_files.py`
    (71–72); provider reload is `reload_provider_manager_sync`
    (`llm_manager.py:408`).  Pins green: `test_config_reload`,
    `test_orchestrator_config_reload_hooks` (pins the reload hook),
    `test_config_reloader_callbacks`,
    `test_register_config_reload_idempotent` (DP-1 lifecycle).
  - SPEC-18: role wiring in source (`_bridge_agent.py:193–194`
    `get_tools_for_role(prompt_name)`; `frontier_loop_node.py:323–328`
    `state["active_role"]` → role parameter); credentials go to user
    prefs (`_bridge_provider_services.py:102–135` `save_provider_edits`
    → `user_prefs.update_prefs`; `src/config/providers.json` carries
    zero `api_key` entries); SessionScreen offset pins green
    (`test_session_screen_fork_isolation`,
    `test_session_screen_revert_confirm`).  `/mcp add` is restructured
    into the core (`mcp_cmd.py`, `src/core/mcp/config.py`
    `redact_mcp_entry`; the `.agent/config.json` site is gone and the
    `tui/src` mirror is gone — only `tui/tui_src` remains).  Residual:
    no dedicated named test for the end-to-end role wiring — source
    receipts cited; a future slice may add the October-era acceptance
    ("reviewer role restricts tools") as a pin.
- **STALE-RETIRED with their subsystems (3):** SPEC-11 —
  `batch_tools.py` + `subagent_tools.py` removed in `4072c98e` ("remove
  6 unexposed tool modules"); `delegate_tasks_parallel` has no
  implementation in `src/` (comment reference in `constants.py` only);
  the active_agent race surface is gone; generic ContextVar propagation
  is pinned by `test_contextvar_propagation` (green).  SPEC-15/16 —
  the server subsystem was removed in `3207028` (DP-10h SEC-H14
  records it: `src/server/` holds only gitignored `__pycache__`; every
  SPEC-15/16 location — `task_endpoints.py`, `websocket_handler.py`,
  `sse_adapter.py`, `event_subscriptions.py`, `metrics.py` — is gone;
  `test_task_server_safeguards` and `test_ws_sse_session_isolation`
  went with it).  Retired, not reimplemented (crosswalk rule).
- **Sub-item stale-retired (2):** SPEC-06 `VectorStore.add_memory`
  redaction and SPEC-13 `vs.index_code` — vector_store removed in
  `3207028`.
- **Residuals:** SPEC-02 `(allow default)` base (DP-10h, DP-11 scope,
  unchanged); SPEC-18 end-to-end role-wiring named test (source
  receipts cited).  The remaining open crosswalk families (Nov 3 /
  Nov 9 audits, leftover Nov 16/28 HIGH/med/low, Dec 7 unsampled IDs)
  stay open under DP-10 for later slices.

**DP-10j evidence (2027-01-02):** revalidated the Nov 3 + Nov 9
tools/TUI audits and consolidated remediation roadmaps item-by-item
against the current tree (`feat/night-5`): the Nov 3 roadmap
`SPEC-P1.1`–`SPEC-P4.3` (22 items), the Nov 9 roadmap
`SPEC-P1.1`–`SPEC-P4.3` (15 items), the Nov 9 audit IDs `TOOL-C1/C2`,
`TOOL-H1/H2`, `TUI-C1/C2`, `TUI-H1/H2` (8), and the Nov 3 tools/TUI
audit additions (6: macOS `/var` guard, approval-digest
canonicalization, permission-event routing, revert safety, queue-drain
race, undo keybindings).  The Nov 9 roadmap's "Implemented & Verified
in CI (Run `42895238948`)" status line and the historical phase labels
were not accepted as closure evidence (authority rule).  Focused
gate: **245 passed / 7 skipped across 38 pinning files** (skips are
platform-conditional: macOS-only guards on this Windows host + the
POSIX-only bwrap ordering pin).  Test-only slice — no production code
changed.

- **Fixed + pinned by current named tests (31 mechanisms; 28 by
  existing current tests, 3 by new in-slice tests below).**  Nov 3 →
  current: P1.1 → `test_tool_pipeline_typescript_validation`; P1.2 →
  `test_settlement_guard_cancellation_rollback`; P1.3 →
  `test_bash_dangerous_approval_flow`; P1.4 →
  `test_frontier_loop_mid_run_injection`; P1.5 →
  `test_tui_session_resumption`; P1.6 →
  `test_preview_confirmed_event_signature`; P1.7 →
  `test_edit_file_atomic_ast_validation` +
  `test_tool_pipeline_atomic_ast_validation`; P1.8 →
  `test_plan_requested_rendering`; P2.1 → `test_tui_rich_markup_escaping`
  (covers `diff_viewer.py`); P2.5 → `test_event_bus_has_subscribers`
  (typed-bus path); P3.1 → `test_tui_modernization` ("zero duplicate
  AgentArtifact"); P3.2 → `test_tui_context_window_scaling` +
  `test_tui_context_window_dynamic_scaling`; P3.3 →
  `test_session_list_async_scanning`; P3.4 → `test_verification_node_behavior`
  (`skipped_non_code`); P3.5 → `test_lint_verify_deduplication`; P4.1 →
  `test_rollback_manager` (`rollback_files`/`commit_files`) +
  `test_multi_file_rollback_cleanup`; P4.2 → `test_tui_pilot_suite` +
  `test_bash_block`; P4.3 → `test_palette_slash_dispatch`.  Nov 3 audit
  additions: macOS `/var` → `test_workspace_guard_bypasses` (symlink
  bypass coverage) + strict resolve (`workspace_guard.py:60`); approval
  digest → `test_approval_action_digest` + canonical serialization
  (`policy.py:175`, `sort_keys=True, default=str`); permission-event
  routing → `test_approval_gate_event_binding`; queue-drain race →
  `test_chat_queue` (contract) + `TASK-37` source tag (one-at-a-time
  drain, synchronous `agent_running = True`).  Nov 9 → current: P1.1 →
  `test_tui_core_bridge_thread_safety`; P1.3 →
  `test_session_screen_fork_isolation`; P1.4/TOOL-C1 →
  `test_file_io_binary_read_safety`; P2.1 → `test_chat_display_mixin`
  (cache contract) + `files-for-at` background-thread source receipt
  (`chat_mixin.py:262-284`, "never waits for the disk"); P2.2 →
  `test_session_title_persistence`; P2.4/TOOL-H2 →
  `test_multi_file_rollback_cleanup`; P3.1/P3.4 →
  `test_tool_pipeline_atomic_ast_validation`; P3.2 →
  `test_verification_node_behavior`; P3.3 →
  `test_tui_context_window_dynamic_scaling`; TOOL-C2 →
  `test_tool_registry_wrapper_unwrapping` (`inspect.unwrap` fallback,
  `_registry.py` `# (TOOL-C2)` tag).  The exact November-era test names
  cited by the Nov 3 audits (`test_settlement_guard_on_cancellation`,
  `test_diff_gate_message_bus_subscriber_detection`, etc.) were proposed
  names; the current pins above are their replacements — the same
  pattern as the Oct 9 family.
- **Test-only gaps fixed in-slice with new named tests (3):** the
  mechanisms carried explicit source tags but no dedicated regression
  test — per the DP-10e/h precedent, pinned in-slice:
  1. SPEC-P2.4 denial-feedback routing
     (`orchestrator_event_subscriptions.py:215-226`, `# SPEC-P2.4`
     tag) → `test_denial_feedback_reaches_model_context_and_injection_buffer`
     in `test_approval_gate_event_binding.py` (msg_mgr append +
     injection-buffer append + empty-feedback no-op).
  2. Dispatch running-loop protection (`dispatch.py:217-239`, TASK-21
     MCP-loop path + fresh-pool branch) →
     `test_dispatch_awaitable_tool_preserves_running_thread_loop` in
     `test_registry_and_pipeline.py` (awaitable tool from a running-loop
     thread via the `timeout_seconds=0` inline path; result correct;
     caller loop survives and is still the thread loop).
  3. TOOL-H1 bwrap mount isolation (`sandbox.py:373-418`: `/opt` in the
     ro-bind list, `sys.prefix`/`base_prefix` loop, `--dir` before
     `--bind`) → `tests/unit/test_sandbox_bwrap_mounts.py` (3 pins;
     the ordering pin is POSIX-gated).
- **Fixed, current source receipts (4) — residuals recorded:** Nov 3
  P2.2 worktree rebind (`_slash_session_commands_mixin.py:500-502`
  rebinds `bridge.working_dir` + `orch.working_dir`, preserves
  `_parent_working_dir`; no dedicated TUI pin — TUI window); Nov 3 P2.3
  role-tool fallback (`_bridge_agent.py:193-195` `hasattr` chain; TUI
  window); Nov 3 TUI §6 undo keybindings (superseded: the mouse-only
  `_UndoConfirmScreen` was replaced by `_SlashUndoMixin`'s keyboard-
  native slash flow; old class gone; no dedicated pin); Nov 9 P2.3 /
  Nov 3 TUI §4 revert safety (partially fixed: worker-thread execution
  + stash-failure check + error surfacing + `call_from_thread` notify
  in `session_screen.py`; no recovery branch — detached-HEAD residual
  scoped to DP-9; DP-7 (complete) covers `/revert` with
  `test_tui_pilot_slash_revert_conflict_preview_journey`).
- **Scoped residuals (2):** TS end-to-end suite (Nov 3 tools §14.11,
  `tests/integration/test_typescript_workflow.py` absent) → DP-5
  (partial row: real TS/Go toolchains + hosted evidence outstanding,
  owner-gated).  Revert safety-branch → DP-9 (above).
- **Prose-section observations (superseded/absorbed):** the Nov 3 tools
  §5/7/8/9/11/12/13 and Nov 9 tools §5–13 observations are not separate
  actionable items; their counterparts are the roadmap items above or
  superseded by later architecture (single-agent canonical graph,
  vector_store removed `3207028`, batch/subagent removed `4072c98e`,
  `analysis_node` restructured — DP-10i SPEC-13; pre-write binary
  detection absorbed into the P1.4 replacement-decode fix).

**DP-10k evidence (2027-01-02):** revalidated the Nov 16 full-audit
prose observations (§5–§13, 47 items) item-by-item against current
source. Method: every cited module was located first — 11 moved into
the `graph/`, `inference/`, and `context/` package restructurings;
subsystem retirements confirmed at `32070289` (HTTP server, scheduler,
inbound MCP, OTel/telemetry, remote_skills, vector_store), `4072c98e`
(batch/subagent), `4f467a9e` (TASK-22 ToolRegistry unification,
Track-1 wrappers), `8b177f97` (TASK-24 SQLite SessionStore unification),
`24e1c169` (phase2a tool slimming), `02c5a0f4` (audit remediation,
ContextController removal) — then mechanisms were verified in source
and test pins swept. Two named pins added
(`tests/unit/test_canonical_graph.py::test_replan_required_flag_routes_like_recover`
and the cancelled-verification assertions inside
`test_route_after_verify`); no production code changed. Dispositions:

- **§5 missing capabilities (5):** (1) live-TUI event/slash/approval
  wiring → other agent's window (TUI-17/18/36–39 family), residual
  recorded. (2) HTTP `POST /task` multi-turn hydration → stale-retired:
  `src/server/task_endpoints.py` deleted at `32070289` (`src/server/`
  now holds only stale `__pycache__`). (3) persistent scheduler →
  stale-retired: `src/core/scheduler/worker.py` deleted at `32070289`.
  (4) LSP document sync + symbol-graph usage → fixed: `didChange` with
  `mtime_ns` tracking (DP-8, `lsp_client.py` ~764), loop-safe
  `asyncio.Lock` (560–561), `_open_documents.clear()` on restart (241);
  `find_tests_for_module` wired at `repo_context.py:326`. Residual:
  `find_calls`/`find_definitions` still have no production callers
  (folded into the §8.3 residual below). (5) executable evaluation
  suites → addressed: `swebench.py` sandboxed `_run_tests` +
  JSON-encoded F2P/P2P parsing; the grading path was revalidated
  end-to-end in SM-4/F6 (174 outcomes). Scenario-grading quality
  family stays under SM-4/FA26-90.
- **§6 workflow reliability (10):** (1) `replan_required` never cleared
  → fixed + pinned: every frontier exit overwrites the flag from the
  current result (`frontier_completion.py:134`), and
  `canonical_routing.py:39–48` treats the flag as a bounded-recovery
  trigger with `use_replan=False` opt-out; new pin
  `test_replan_required_flag_routes_like_recover`. (2) cancellation
  ignored → fixed: `cancel_event` checked in `frontier_loop_node.py`
  (5 sites) and `verification_node.py:94–99` (`_cancelled_result`);
  `route_after_verify` maps cancelled outcome/status to finalize
  (`canonical_routing.py:107–108`); cancelled pins added to
  `test_route_after_verify` this slice. (3) plan-mode gaps → fixed
  with residual: `BLOCKED_TOOLS` now covers edit_file_atomic,
  multiedit, rename_file, bash, git_commit (`plan_mode.py:61–80`);
  `approval_node.py:127–133` validates the action digest fail-closed
  on empty/mismatch. Residual: mid-batch suspend sibling alignment not
  re-verified end-to-end. (4) `_sync_msg_mgr_with_final_history` →
  fixed: the `<= len` guard is gone; `_CARRIED_MESSAGE_FIELDS` carries
  tool_calls/tool_call_id/name/reasoning_content/thinking_blocks
  (`inference_loop_responses.py:67–73`); post-commit compact_callback
  suppression; pinned by `test_message_manager.py` and
  `test_audit_2026_12_02_remediation.py`. (5) MessageManager race +
  orphan tool messages → fixed: `append` acquires the RLock
  (`message_manager.py:67,92`); truncation drops orphan `role="tool"`
  messages following a dropped assistant (238–247). (6) hot-reload
  drops CLI filters/registry links → fixed: reload re-applies
  `filter_registry` fail-closed (SEC-03,
  `orchestrator_config_reload.py:180–189`), `set_orchestrator`
  (207–208), and replaces `orch.tool_registry` (214); the
  `tool_execution_service._registry` leg is moot (service deleted).
  (7) deferred-init throwaway loop → fixed: persistent
  `new_event_loop` + `run_coroutine_threadsafe`
  (`orchestrator.py:220–263`). (8) approval-gate assert + contract
  `result: None` crash → fixed: `_run_with_correlation` is a guarded
  optional (`approval_gate.py:409`); `completion_contract.py:309–316`
  guards `result` with `isinstance(Mapping)` before inner reads.
  (9) streaming/adapter fragility → largely addressed: `streaming.py`
  carries 57 think/decode handling sites; adapters restructured under
  `inference/adapters/` (anthropic honors custom `base_url`;
  openai_compat guards null `usage` ~881). Residual: per-adapter SSE
  edge cases not re-verified this slice. (10) TUI double-prompting /
  fork / revert → split: the `JsonlSessionStore.fork_session` leg is
  stale-retired (store unified at `8b177f97`); the TUI legs are the
  other agent's window.
- **§7 tool system (5):** (1) split-brain registries → stale-retired:
  `capability_tools.py` deleted at `4f467a9e`; the TOOL_ALIASES
  patch/shell collision no longer reproduces in `tools_config.py`;
  `to_openai_schema` (`_tool.py:120`) no longer does annotation
  substring introspection. (2) grep single-file + option injection →
  fixed: file `search_path` handled via `is_file()`
  (`system_tools.py:293`), rg invoked with `-e`/`--` (~176), and the
  shared `_bash_safety.py:598–604` secret-path gate applies to bash,
  not only bash_readonly. (3) file-read edge cases → fixed:
  `_is_binary_file` (`_file_io.py:129`), is_dir guards in
  `_glob_and_list.py` (69/385/399), `generate_patch` binary import
  (`patch_tools.py:25`), `diff_lines` excludes `+++`/`---` headers
  (`_edit_tools.py:237–241`); `batched_file_read`/`multi_file_summary`
  retired at phase2a. (4) background PID reuse + `.sb` leaks → fixed:
  `start_new_session=True` (`_bash_exec.py:392`), Job-Object tree
  cleanup (318), `.sb` profile unlink (726–731). (5) dead
  `pre_execute` + uncorrected dispatch name → superseded:
  `tool_execution_service.py` deleted; the pipeline normalizes aliases
  before dispatch (`tool_execution_pipeline.py:113,132`).
- **§8 repository awareness (5):** (1) VectorStore dimension corruption
  → stale-retired: `vector_store.py` deleted at `32070289`.
  (2) indexer lock + syntax-error loss → partially fixed:
  `_INDEX_WRITE_LOCK` serializes refresh (`repo_indexer.py:659–660`)
  and parse failures are logged (RA-VOL23-1, 186–189). Residual (open):
  syntax-error files still drop from the index (return `{}`), class
  methods still flatten into `functions` (ast.walk, 196–215), relative
  imports (`from . import x`, module=None) still skipped (84–87).
  (3) SymbolGraph under-integration + O(N²) save → partially fixed:
  `rebuild_index` now batch-saves (`update_file(save=False)` per file +
  single `_save_graph()`, `symbol_graph.py:538–551`), `rglob("*")` gone
  (0 matches). Residual (open): `find_calls`/`find_definitions` still
  unused in production. (4) LSP concurrency + stale buffers → fixed:
  didChange (~764), loop-safe lock (560–561), `_open_documents.clear()`
  on restart (241), diagnostics block wired into prompt sections
  (`context_prompt_sections_mixin.py:382–385`). (5) `tool_limit` drop +
  snippet replacement → fixed: `resolve_effective_tool_schemas`
  honors `runtime_policy.tool_limit` (`runtime_policy.py:525–529`,
  tier defaults 10; policy fallback 18); `prompt_blocks.py:125–141`
  renders retrieved snippets directly (the file_summaries stub
  replacement is gone); the `ContextController.enforce_budget` leg is
  moot (removed at `02c5a0f4`).
- **§9 memory (4):** (1) snapshot SQL mismatch + unredacted records →
  fixed: the subquery selects `snapshot_id`
  (`sqlite_store_collaborators.py:615–616`), `ORDER BY created_at, id`
  tie-break (484), and `add_error`/`add_plan`/`save_plan` redact
  (`sqlite_session_store.py:456–457,477–480,521–537`). (2) JSONL
  parity + path traversal → superseded: `jsonl_session_store.py`
  deleted at `8b177f97` (TASK-24 unified SQLite SessionStore); parity
  gaps dissolved by single-store unification; the TUI `/fork` caller
  leg is the other agent's window. (3) distiller redaction/targeting →
  fixed: `redact_secrets`/`redact_data`/`is_secret_path` wired
  (`distiller.py:10,275,279,349`); `retrieve_relevant_prior_sessions`
  verified absent from `src/core/memory/` (the leg is superseded by
  the store unification). (4) sanitization + unredacted memory_search
  → fixed with residual: `sanitization.py` strips zero-width/bidi
  invisibles (13,28) and neutralizes `</task>`/`</system>`/
  `</available_tools>` spoofing (31); `memory_tools.py`/`memory_search`
  retired at `24e1c169`. Residual (open, minor): the sanitization log
  path still resolves via `Path.cwd()` (`sanitization.py:85`).
- **§10 evaluation/testing (3):** (1) global sandbox bypass → fixed:
  `tests/conftest.py` no longer sets `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED`
  (0 matches); HOME is captured and restored (`_ORIG_HOME`, 17/27/45–47);
  opt-in lives in named tests (`test_bash_fixes_regression.py`).
  (2) scenario/swebench harnesses → fixed with recorded residuals:
  `mkdtemp` has `cleanup()` + `cleanup_command`
  (`scenario_evaluator.py:160,191,798`); F2P/P2P JSON parsing
  (`swebench.py:46–55`), `environment_setup_commit` honored
  (81/101/115), sandboxed `_run_tests` with returncode handling
  (362–421). Residual: the `"PASSED"`-under-`-q` parsing and
  `agent.close()` finally legs were not re-verified line-by-line
  (grading is now exit-code driven; SM-4/F6 revalidated the path).
  (3) CI/test hygiene → superseded: the DP-14 gate table replaced the
  four-path mypy (repo-wide + strict island via `scripts/gates.py`);
  the zero-reference-module claim is now enforced by the
  `test_dead_code` invariant; the e2e `__init__.py` hook migration and
  TUI mock-masking legs are the other agent's window.
- **§11 usability (5):** (1) prompt/template drift → fixed:
  `grep_search`/`bash_sandboxed`/`fetch_web_page`/`finish_task` no
  longer referenced in `src/config/agent-brain/` + `src/core/prompts/`
  (0 matches). Residual: per-file YAML/JSON instruction mixing not
  re-audited. (2) split config + CLI UX → partially fixed: doctor
  classifies litellm/vllm/mlx/llama_server as local
  (`doctor_cmd.py:627–628`); `diff`/`status` commands exist; the stdin
  hang is guarded by an isatty probe (`main.py:597–599`); init
  scaffolds `$TOOL_ARGS_JSON`/`$TOOL_RESULT_JSON` (`init_cmd.py`);
  `mcp list` accepts both `cmd` and `command` (`mcp_cmd.py:66–74`).
  Residual (open): `status` UserPrefs/settings.json overrides not
  re-verified. (3) GUILogger stdout corruption → fixed: prints to
  stderr so stdout stays reserved for structured output
  (`logger.py:107`), fail-closed redact→stderr fallback (262); pinned
  by `test_log_redaction_wiring.py`. (4) TUI footer CSS → other
  agent's window (`tui/`). (5) TUI ChatTextArea Esc/frecency → other
  agent's window (`tui/`).
- **§12 performance (7):** (1) `SYSTEM_PROMPT_DYNAMIC_BOUNDARY`
  misplacement → superseded: the constant is gone; `prompt_cache.py`
  computes the static cache key over active_skills + tools + native
  flag (19–45), so the cached prefix covers static tool/skill content.
  (2) fixed 2100 overhead → partially fixed: `_SYSTEM_OVERHEAD_TOKENS = 2100`
  remains (`context_builder.py:148–150`) but FU23-H5 adds the
  `_MIN_CONVERSATION_QUOTA_TOKENS = 1024` floor with system-message
  trimming (152–158); the ContextController untruncated-budget leg is
  moot (removed at `02c5a0f4`). (3) sync probes block TUI startup →
  other agent's window. (4) KVCacheGovernor never reset → fixed
  (reset leg): `reset_governor_for_orchestrator` called post-compaction
  (`compact_node.py:314`) and at `orchestrator_helpers.py:313`;
  server-reported-size reservation at `kv_cache_governor.py:251`.
  Residual: calibration constants not re-derived this slice.
  (5) SymbolGraph O(N²) + VectorStore re-embed → fixed/moot:
  batch-save (`symbol_graph.py:538–551`); vector_store removed
  (`32070289`). (6) triple schema resolution + timings growth → fixed:
  single `resolve_effective_tool_schemas` call per turn
  (`frontier_loop_node.py:327`); `timings.json` is a bounded ring
  buffer (`orchestrator_helpers.py:45–48`). (7) atexit pin + scheduler
  overwrite + stdio listener leak → fixed/moot: atexit registers a
  weakref-based shutdown fn so short-lived orchestrators are not
  pinned (`orchestrator_bootstrap.py:53–69`); scheduler removed
  (`32070289`); `mcp_stdio_server.py` source deleted (stale `.pyc`
  only; the ACP `src/acp_server/stdio.py` is the current transport).
- **§13 over-engineering (3):** (1) duplicate/broken telemetry →
  stale-retired: `otel_exporter.py`, `observability/metrics.py`, and
  the scheduler removed at `32070289`; `tracer.py` not found; the
  current `src/core/messaging/metrics.py` is a distinct
  delivery-latency module. (2) orphaned orchestration services →
  stale-retired: the phase-1 sweep confirmed FileLockManager,
  ToolExecutionService, PreviewService, GitSnapshotManager, PlanDAG,
  SessionRegistry, CrossSessionBus, ConfigWatcher, validate_state,
  TrajectoryLogger query/export, ContextController.prioritize_files /
  extract_relevant_snippets, memory_update_node, wait_for_user_node,
  planning_helpers, and advanced_features all absent from disk; the
  legacy node files are gone. Recorded residual: the "~45 legacy
  AgentState fields" count was not re-taken (the canonical graph runs
  on run/recoveries state). (3) legacy artifacts → mostly
  stale-retired: `schema.json`, `plan_reminder.txt`, `build_switch.txt`,
  `max_steps.txt`, and `templates/README.md` are gone;
  `openai-reasoning.md` remains as a live provider-conditional template
  (`static_prompt_parts.py:17–18`); `capability_tools.py` deleted
  (`4f467a9e`); `LSP_TOOL_SCHEMAS` not found in `lsp_tools.py`; no
  tracked `__pycache__`/`_ci_artifacts` (orphans are local-only). The
  TUI dead-code leg is the other agent's window.

Net disposition (47 items): 26 fixed (2 with new named pins this
slice), 10 stale-retired with deletion receipts, 5 superseded by later
architecture, 6 partially fixed with recorded residuals, 6 other-agent
TUI-window halves, and the remainder folded into the residuals above.
Open residuals stay under DP-10 and are scoped: §8.2 indexer trio,
§8.3 unused graph queries, §6.3 batch-suspend alignment, §9.4 cwd log
path, §11.2 status overrides, §12.2 overhead constant, §12.4 governor
calibration, §6.9 adapter edge cases, §10.2 grading details; the TUI
halves belong to the other agent's window (TUI-17/18/36–39 family).

**DP-10l evidence (2027-01-02):** revalidated the Dec 7
orchestration/tools/prompts audit's ID-tagged critical findings (§3 A
+ B, 28 IDs / 25 numbered items, frozen on `df79080`) against current
source. Method: every cited location re-located (several modules
moved — `validation_authority.py` and `verification_helpers.py` into
`graph/`, `tool_budget.py` into `graph/`, `tool_output_pruning.py` and
`message_assembly.py` into `context/`, `command_approval.py` into
`src/tools/`), mechanisms verified in source, test-pin sweep per
family. The audit document itself stays frozen; dispositions live
here and in the crosswalk. Per-ID dispositions:

- **R-C1** fixed + pinned: `plugin_tools` now sits in
  `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS` (`config_loader.py:252`);
  pins in `test_audit_phase0_security.py` /
  `test_audit_phase1_residual.py`.
- **R-C2** fixed + pinned: snapshot collection skips symlinks,
  `safe_resolve` workspace escapes, and `_is_safe_snapshot_target`
  guards directory children
  (`rollback_manager.py:127,217–228`); pin in
  `test_audit_phase0_security.py`.
- **S-C1** fixed: Windows job objects report isolation honestly —
  `sandbox_enforced=False` + `sandbox_backend="windows_job_object"`
  (AU-13/SEC23-H1, `_sandbox_windows.py:291–297`); the isolation
  backend stamps `True` (612). The Windows-parity residual was
  already scoped to DP-11 (DP-10f/h evidence).
- **S-C2** fixed: SBPL adds deny rules over the `(allow default)`
  base — file-write*/file-read*/signal/appleevent-send/mach-lookup/
  network* (`_sandbox_macos.py:126–190`). The allow-default base
  residual stays scoped to DP-11 as recorded.
- **S-C3** fixed: `python -m timeit/pdb/pip/code/http.server` blocked
  without sandbox; `npx`/`uv pip` require approval; `uv run` limited
  to pytest/ruff/mypy/pyright/python; npm subcommand validation; the
  generic inline-code-exec flag gate covers the rest
  (`_bash_safety.py:735–765,795–812`).
- **S-C4** fixed: unzip requires a leading `-l` before any archive
  filename or `-x` (`_bash_safety.py:404–417`, explicit S-C4 comment)
  — the `unzip evil.zip -x -l` bypass is closed.
- **S-C5** fixed: `_get_config` re-verifies SHA-256 digests against
  disk on every call, never permanently caches
  (`tool_hooks.py:430–431`, explicit S-C5 comment;
  `compute_hook_sha256` 73–75).
- **S-C6** fixed: `_extract_workspace_hook_scripts` fails closed —
  raises on shell metacharacters, redirections, inline `-c`/`-m`,
  unparseable syntax (explicit S-C6 comment, `tool_hooks.py:94+`).
- **S-C7** fixed: all swebench git calls use `_git_safe` disabling
  hooksPath/fsmonitor/sshCommand/credential.helper/lfs filters, a
  scrubbed env (`GIT_CONFIG_GLOBAL=/dev/null`, `NOSYSTEM`,
  `TERMINAL_PROMPT=0`) and `--` separators (`swebench.py:211–235`).
- **S-C8** fixed: an agent-planted symlink at
  `_swebench_test_patch.diff` is never followed
  (`swebench.py:311–313`, explicit S-C8 comment).
- **M-C1** fixed: case-insensitive `http://` upgrade
  (`web_tools.py:603`), urlparse-vs-urllib3 parser-differential
  cross-check (155–166), per-hop peer validation before connect plus
  post-connect `getpeername` inspection with explicit HTTP/1.0 /
  `Connection: close` handling (486–514).
- **V-C1** fixed: exec manifests and `.codingagent` paths are
  excluded from non-code detection, mixed code+non-code edits run
  pack checks (`verification_node.py:228–273`), and workspace
  trust fails closed (`False` on exception).
- **V-C2** fixed: sensitive verification files are always tracked
  even inside ignored dirs — both `.codingagent` and `.codingAgent`
  `verify.yaml` plus pytest `lastfailed` stat-snapshotted
  (`frontier_dispatch.py:288–295`, explicit V-C2 comment); bash-
  written verify.yaml now enters the tamper check.
- **V-C3** fixed: `<think>...</think>` (including unclosed) is
  stripped before tool-block parsing
  (`tool_parser.py:96–103`); pinned by `test_tool_parser.py`.
- **V-C4** fixed: provider fallback is now opt-in
  (`provider_fallback.py:76`); model fallback is gated by
  `fallback_allowed_by_privacy()` — `_private_run` + `is_private_mode`,
  fail-closed (`call_postprocess.py:21–29`;
  `llm_manager.py:681–684`).
- **V-C5** fixed: cross-provider escalation resets the adapter —
  "never reuse the original provider's adapter"
  (`inference_loop.py:172–179`).
- **O-C1** fixed: `settlement_residual_files` +
  `settlement_snapshot_id` are in the strict verify-node schema
  (`state_schemas.py:98–99,131`).
- **O-C2** fixed: `clear_transient_contract_errors`
  (`frontier_completion.py:431–437`) runs in the loop
  (`frontier_loop_node.py:481`), so recovered runs are no longer
  marked blocked by transient contract errors.
- **O-C3** fixed: known-file-extension requirement keeps dotted
  Python identifiers (`self.cache`, `os.environ`) from being flagged
  (`completion_contract.py:224–229`, explicit O-C3 comment).
- **O-C4** fixed: bare shell + read_file no longer satisfies a
  mutating task; `_FILE_MUTATING_TOOL_NAMES` /
  `mutating_tool_calls_count` gate the evidence
  (`completion_contract.py:373–390`, explicit O-C4 comment).
- **O-C5** fixed: presentation flags and `--lf` dropped, absolute
  target paths normalized (`validation_authority.py:232–242`,
  explicit O-C5 comment, module moved to `graph/`); resolved full
  keys (337), lastfailed no-change rule (459–466); cargo clippy
  support (`verification_tools.py:423,533–535`).
- **T-C1** fixed: `ask_user` in autonomous/headless mode returns an
  explicit error ("proceed with best-effort assumptions") instead of
  hanging or fake-responding (`interaction_tools.py:104–110`);
  runtime-policy situational gate (`runtime_policy.py:471–486`);
  the TUI responder is wired (Dec 10 crosswalk H3/A3,
  `test_phase_a_preview_and_ask_user.py`).
- **T-C2** fixed: the denial hint suggests `run_tests` only when the
  canonical tool is actually registered, and the invalid
  `run_tests(workdir=...)` trap is gone from suggestion text
  (`command_approval.py:214–235`).
- **T-C3** fixed: the schema builder extracts `typing.Literal` enum
  values (`tool_group_tools.py:254`; `_tool.py:147–153`).
- **T-C4** fixed: the dedup cache returns full cached content for
  condensed/pruned outputs — "eliminating the prune + dedup read
  deadlock" (`loop_guards.py:254–263`); the DE26-7 exemption is
  documented and test-pinned.
- **P-C1** fixed: `policy_tier` is preserved into runtime state
  (`initialize_node.py:87`; `inference_loop_state.py:87`).
- **P-C2** partially fixed, residual recorded: the static system
  prefix is now cache-keyed (`prompt_cache.py`
  `compute_static_prompt_cache_key`, DP-10k §12.1), but dynamic
  extras still lead the model-facing tool list
  (`tool_budget.py:111–114`) — a per-turn-changing extras set still
  shifts the schema prefix. Residual stays open under DP-10.
- **P-C3** partially fixed, residual recorded: pruning now condenses
  only stale bulky outputs at ≥50% budget, keeping recent results,
  mutations and `preserve=True` entries intact (OPT-05,
  `tool_output_pruning.py:58–68`), and message assembly sanitizes
  while preserving paired structured tool turns
  (`message_assembly.py:15–22`); the `messages[1]`
  `<workspace_bootstrap>` drop leg was not re-verified. Residual
  stays open under DP-10.

Net disposition (28 IDs): 26 fixed (pin sweep confirmed named-test
coverage per family: `test_audit_phase0_security.py`,
`test_audit_phase1_residual.py`, `test_defense_in_depth.py`,
`test_audit_2026_12_02_remediation.py`, `test_tool_parser.py`,
`test_au9_no_change_completion.py`,
`test_requirement_completion_audit.py`,
`test_validation_authority_and_loop_guards.py`,
`test_phase_a_preview_and_ask_user.py`), 2 partially fixed with
recorded residuals (P-C2, P-C3). Nothing stale-retired: every Dec 7
finding targeted a subsystem that still exists. The audit's prose
sections (§4–§13) carry no IDs and were not revalidated in this
slice; they remain open under DP-10. No production code changed.

**DP-10m evidence (2027-01-02):** revalidated the Dec 7 audit's
remaining ID-tagged findings — the §4 deep red-team families
(`S-H*`/`S-M1`, `M-H*`/`M-M*`, `R-H*`/`R-M1`, `V-H*`/`V-M1`: 40 IDs),
the §5 capability cross-references (7), the §6 `O-*`/`O-M*` family
(11), the §7 `T-H*`/`T-M*`/`T-L*` family (9), and the §8–§13 `P-*`
remainder (11) — 71 IDs plus 7 cross-references in total. Method:
every cited module re-located (many moved since Dec 7: adapters into
`inference/adapters/`, verification helpers into `graph/nodes/`,
pruning/assembly into `context/`, `chat_mixin` into `tui/.../ui/
components/`, skills into `config/agent-brain/skills/`,
`model_escalation`/`circuit_breaker` restructured), mechanisms
verified in source, pins swept. The audit document stays frozen.
Per-family dispositions:

- **§4.1 shell sandbox (10):** S-H1 fixed (bwrap `--new-session` +
  `--die-with-parent` `sandbox.py:364`, `--unshare-ipc/pid/net` 436,
  `_MASKED_HOME_FILES` masking 427, private tmpfs `/tmp` 404–405 with
  cwd==/tmp guard 407–409, probe now creates real namespaces
  314–325). S-H2 fixed (S-H2 comment: a Python prefix never re-allows
  all of $HOME, `_sandbox_macos.py:230–236`; the cwd==home skip is
  now by design — the workspace *is* home — recorded). S-H3 fixed
  (BasicUIRestrictions failure logged 205, register/unregister
  tool-process 257–305, background spawn branch 320–323). S-H4 fixed
  (leading global flags skipped `_bash_safety.py:649`). S-H5 fixed
  (sed e/w/W 363, tar `--get` context 258–261/373, find
  -delete/-fls/-fprint/-fprint0/-fprintf 522 + -exec guards 516–558,
  xargs shell block 474–483, env injection 442). S-H6 partial (flag
  legs fixed: `--no-index`/`--ext-diff` blocked 180–191, S-H6
  `grep -f` comment 586, pbpaste/ldd/more omitted from SAFE_COMMANDS
  `_security.py:170–186`; residual: `.git/config` core.fsmonitor /
  diff.external / textconv are not neutralized on the bash path —
  only the swebench `_git_safe` path is). S-H7 fixed (shlex.quote
  stub paths 306, `_build_env` scrubs via `_scrub_secret_env`
  384–389, reason redaction + 500-char cap 481–484, kill path 579).
  S-H8 fixed (node `--check --` separator 82–86, npx `--no-install`
  standalone tsc fixed argv 104–118, rustc `@` rejection + `--` +
  -o devnull 150–156, go build cwd=file_dir 138–141). S-H9 fixed
  (nested-protocol rejection `swebench.py:204–205`,
  protocol.ext.allow=never 226, `_owns_workdir` rmtree guard
  460–469, `--` separators on all git calls 230/285/295/336,
  `_command_runner` shlex.quote re-tokenization 134). S-M1 partial
  (quote-aware shlex lexer with punctuation_chars
  `bash_security.py:252–270` ✓, scrub list LD_PRELOAD/DYLD/
  PYTHONPATH/BASH_ENV/GIT_SSH_COMMAND `sandbox.py:70–75` ✓; residual:
  the cp -t/target and /bin/bash analyzer legs were not re-verified —
  BASH_ENV is neutralized at runtime by the scrub regardless).
- **§4.2 MCP/envelopes (9):** M-H1 fixed (all three clients use
  `resolve_and_validate_mcp_url` + pinned connectors
  `mcp_http_client.py:115–121`, `mcp_sse_client.py:116–119`,
  `mcp_ws_client.py:108–111`). M-H2 fixed (M-H2 comment: zero-width/
  bidi/NUL stripped BEFORE tag matching
  `untrusted_envelopes.py:109–110`, operator_steering in
  `_SPOOFED_XML_TAGS_RE` 44, forged structural tags neutralized
  127). M-H3 fixed (M-H3 comment: frontmatter escaped
  `agent_brain_loading.py:350–353`, non-bundled skills redacted +
  nonce-wrapped 280–288). M-H4 fixed (M-H4 comment: symlink escape +
  secret rejection, redaction fail-closed `instruction_files.py:
  220–228`). M-H5 fixed (M-H5 comment: depth>8 flattens into a
  wrapped JSON string `manager.py:71–72`, nonce-prefix short-circuit
  removed 74–78, keys escaped, output fenced 85–90). M-H6 fixed (M-H6
  comment: credential-transplant prevention `config.py:268`, CONTEXT7
  exact-host gate `manager.py:519–536`, allowlist exclusion respected
  `tool_budget.py:78–79`). M-H7 partial (P2-6/M-H7 cap across plugin
  AND MCP origins `_registry.py:234–239` ✓; residual: remote
  description/inputSchema sanitization leg not re-verified). M-M1
  fixed (M-M1 comment: role="tool" never hijacked into assistant
  `compaction_marker.py:111–114`). M-M2 fixed with recorded leg
  (web_search snippets wrapped `web_tools.py:421–431`, prior-memory
  `escape_envelope_closers` `context_memory_mixin.py:189`, 10 MiB
  response + SSE limits `mcp_http_client.py:279/306`, mcp list
  redacted `mcp_cmd.py:61–98`; residual: the `_read_loop`
  self-deadlock leg not re-verified).
- **§4.3 redaction/confinement (13):** R-H1 fixed (trusted=None
  resolves actual trust state `project_settings.py:176–178`). R-H2
  fixed (nvapi/gsk_/sk-or-v1/JWT/multi-segment xoxb/truncated-PEM
  regexes `redaction.py:22–68`, bytes/bytearray in `redact_data`
  527–529). R-H3 fixed (LSP untrusted gate + `_scrub_sandbox_env`
  `lsp_client.py:237–254`). R-H4 fixed (read_file_bytes decodes
  UTF-8 + Latin-1 + UTF-16 LE/BE candidates and runs
  `contains_secrets` on all `_glob_and_list.py:452–470`). R-H5 fixed
  (nlink>1 hardlink check + `redact_secrets`
  `chat_mixin.py:436–445`, fail-closed error redaction 549–550).
  R-H6 fixed with recorded leg (snapshot redaction
  `sqlite_store_collaborators.py:463–465`, change_log fail-closed
  216–221, logger fail-closed 100–104, headless stream redaction
  module (N1), diff preview redaction `_diff_gate.py:185–189`,
  permission-event redaction `interactive_gate.py:125–135`; the
  diagnostic-on-failure method was renamed — that leg is moot).
  R-H7 fixed (R-H7 comment: match AND context-line handling via
  `[:-]\d+[:-]` split + per-line `is_secret_path`
  `system_tools.py:249–253`; expanded `SECRET_SEARCH_EXCLUDE_GLOBS`
  `redaction.py:221–252`). R-H8 partial (generate_patch binary
  import verified under DP-10k; residual: repo_overview symlink
  filtering, find_files/summarize_structure guards, run_tests/
  run_js_tests `--` separator legs not re-verified). R-H9 unverified
  this slice (diff-gate redaction + digest verified elsewhere;
  fail-open + 8-tool skip legs stay open). R-H10 unverified (the
  `make_readonly_policy` legs stay open). R-H11 partial (approval
  digest fail-closed on empty/mismatch verified under DP-10k §6.3;
  digest truncation / session-wildcard legs recorded). R-H12
  unverified (git_restore "." / lsp_rename secondary files /
  rename_file scope / deny_write fail-open legs stay open). R-M1
  partial (`_validate_snapshot_id` at every entry point
  `rollback_manager.py:205/289/348/388` ✓; suffix-collision /
  TOCTOU / git-staging legs recorded).
- **§4.4 verification/streaming (8):** V-H1 partial (normalization
  strips wrappers/env assignments/redirections
  `verification_helpers.py:488–520`, pipefail wrapping + operator
  demotion `validation_authority.py:1–42`, receipt-bound confirmation
  `has_confirmed_pytest_pass`; residual: the exit-5 → "skipped"
  mapping remains `verification_tools.py:206` — the deletion scenario
  is covered by the V-H2 fix). V-H2 fixed (exec manifests excluded
  from non-code detection `verification_node.py:231–243`, revision-
  bound receipt reuse 330–345, V-H2 comment: deletion still runs
  project tests/linters `deletion_verification.py:67`). V-H3 fixed
  (V-H3 comment: receipt.outcome with full final_state honored
  `headless_stream.py:42–53`, exit 0 strictly on complete 56–60).
  V-H4 fixed (index-None falls back to enumeration position
  `streaming.py:214–216`, top-level "type" handled 90–91,
  `filter_truncated_tool_calls` drops truncated args on length
  `frontier_toolcalls.py:61–63`). V-H5 partial (provider-fallback
  errors redacted `provider_fallback.py:277–283/323–328`; residual:
  adapter warning logs still emit endpoint URL + raw exception text
  unredacted, e.g. `openai_compat_adapter.py:169–174`). V-H6 fixed
  (post-escalation-run finally: override removal + one-shot
  `reset_to_defaults` `inference_loop.py:243–258`; the
  history_normalizer skip leg is recorded). V-H7 fixed (probe-token
  ownership `circuit_breaker.py:45/73/80/85–88`, stale-probe timeout
  via `time.perf_counter` 48–52, current-breaker success recording
  `llm_manager.py:694–700`). V-M1 fixed with recorded legs (OpenAI
  dead-key cleanup strips `response_format`
  `anthropic_adapter.py:415–424`, null-usage guarded
  `openai_compat_adapter.py:881–892`, copilot 401 handler
  `github_copilot_auth.py:536`; residual: the ollama
  socket/payload_kwargs and lmstudio legs — adapters were
  restructured and the lmstudio adapter no longer exists).
- **§5 capabilities (7 cross-references):** (1) pinned-IP transport
  ✓ (M-H1/M-C1). (2) default-deny SBPL + real Windows isolation —
  DP-11 residuals as recorded in DP-10f/h. (3) in-loop → verifier
  receipt reuse ✓ (O-H1). (4) append-only turn signals — TG-9
  trailing-append-only invalidation `loop_guards.py:413/445` ✓; the
  tools[0]/messages[0] legs are the P-C2/P-C3 residuals. (5) runtime
  awareness block — P-H2 residual (no dedicated block found;
  workspace_bootstrap carries partial environment awareness).
  (6) enum/items ✓ (T-H2). (7) epoch pruning + ask_user responder ✓
  (TG-9; T-C1).
- **§6 workflow (11):** O-H1 fixed (`mutating_tool_calls_count`
  threaded through exit state `frontier_completion.py:250/304` +
  `frontier_loop_node.py:491`; double execution eliminated by
  revision-bound receipt reuse). O-H3 partial (`_should_distill`
  cleared `compact_node.py:256/332` + `finalize_node.py:413–414`,
  TurnGroups preserve-recent 85–88, orphan tool drop 53; final-answer
  preservation + kv_gov tool_calls discard legs recorded). O-H4
  mostly fixed (runtime_policy is the unified authority for
  turn_limit/tool_limit/recovery_limit `runtime_policy.py:93–178`;
  the legacy `policy.py` MEDIUM_POLICY wrapper + TokenBudgetMonitor
  UI use are recorded). O-H5 partial (revision-bound debt
  `passed_at_revision` `validation_authority.py:258–302` +
  workspace_changed check `verification_node.py:396–397`; the
  event-loop offload leg is recorded — os.walk remains in graph nodes
  `finish_check.py:140`/`frontier_dispatch.py:274`/
  `preexisting_failures.py`). O-M1/O-M2/O-M5/O-M7 unverified this
  slice (stay open under DP-10). O-M3 fixed (cancel_event checked at
  entry `approval_node.py:98–101` + `compact_node.py:244–245`).
  O-M4 fixed (manage_todo idempotent + invalidation exemptions
  `loop_guards.py:26/40/48`; the begin_turn leg is recorded). O-M6
  fixed (`build_plan_mode_blocked_exit` takes the
  `pending_tool_calls` list `frontier_completion.py:442–456`).
- **§7 tools (9):** T-H1 fixed (compaction "without dropping fields"
  `_registry.py:621–622`). T-H2 fixed (user_approved/internal params
  skipped `_tool.py:141–144`, items_schema 148/177, Literal enum
  147–153). T-H3 partial (condense stale-only + preserve-aware +
  skills_to_keep `tool_output_pruning.py:54–68` ✓; multiple pruning
  passes still exist but are now scope-distinct — condense +
  `prune_tool_outputs` (`graph/nodes/tool_output_truncation.py:30`)
  + `_prune_stale_tool_outputs` (`context_builder.py:768`); the 40K
  protect_tokens leg did not reproduce). T-H4 fixed (bounded store
  MAX_ENTRIES 32 / 4 MiB total / 512 KiB per entry
  `tool_output_reducer.py:26–28`). T-M1 partial (lsp gating via
  runtime_policy situational tools 471–486 ✓, read_file slice cap ✓
  (T-M2); the manage_todo DAG `depends_on` remains
  `todo_tools.py:372–403` — the size claim was not re-measured).
  T-M2 fixed (slice truncation cap `_file_io.py:562/594`; the
  `_session_previewed_files` invalidation leg is recorded). T-M3
  residual (the 33/54 count was not re-measured; the dead-code
  invariant gate is active — `test_dead_code` 17 passed). T-L2
  metrics-only (context-report counts its own toolset). T-L4 fixed
  (context-report covers compact-flat `context_report_cmd.py:20/26`).
- **§8–§13 remainder (11):** P-H3 moot (ContextController removed
  at `02c5a0f4`). The find_symbol `--private` leg is recorded
  (repo_read_tools not re-verified). Language-blind LSP gating ✓
  (runtime_policy situational gate). P-H1 fixed
  (`MODEL_ID_PARTIAL_MAP` routes qwen 7b–14b → local-small, qwen
  27b+ → local-medium, o1|o3|o4 → openai-reasoning
  `static_prompt_parts.py:16–40`). P-H5 fixed (LAWS.md loaded
  `context_builder.py:271–273`, `prepare_system_prompt` result used
  `inference_loop.py:444`, the build_runtime_context git cost
  addressed `inference_loop_state.py:210`). P-M1 fixed (keyed static
  cache `prompt_cache.py:19–45/73` + bounded 64-entry LRU). P-M2
  fixed (TASK-13/P-M2 comment: actual system-token cost, no double
  subtraction `context_builder.py:691–697` + FU23-H5 floor). P-M3
  unverified (the prompt redundancy/contradiction audit was not
  re-run; stays open). P-M4 fixed (YAML frontmatter on
  context_hygiene/dry/stuck skills, `config/agent-brain/skills/`).
  P-M5 partial (the workspace_bootstrap module exists; TG-9
  append-only supports persistence; the per-turn re-injection leg is
  recorded). O-L1 superseded (dead-code gate active). O-L2 addressed
  (explicit per-tier `max_parallel_reads` `runtime_policy.py:
  142/162`). O-M8/P-L1 partial (edit_revision/verified_revision gone,
  `_DYNAMIC_ENV_CACHE` gone; `_compacted_history` remains
  `state.py:245`).

Net disposition (71 IDs + 7 cross-references): 44 fixed (including
three fixed-with-recorded-leg items M-M2/R-H6/V-M1), 15 partially
fixed with recorded residuals, 8 unverified this slice and left open
under DP-10 (R-H9, R-H10, R-H12, O-M1, O-M2, O-M5, O-M7, P-M3),
2 moot/superseded (P-H3, O-L1), 1 metrics-only (T-L2), 1 addressed
via per-tier values (O-L2); §5 cross-references: 5 resolved, 2
residual (DP-11 platform items, P-H2). No production code changed;
docs-only slice.

**DP-14 quality-gate hardening, slice 1 evidence (2026-12-23):** the
ten-item quality-gate gap analysis ranked the gates' own looseness first.
Slice 1 implements the four quick wins (items 1–4); items 5–10 stay open.

1. *Gate constants pinned (meta-hole closed).* `_LEGACY_FILE_CEILINGS`
   (18 entries), `_NODE_DEFAULT_LIMIT` (600), `_REPO_DEFAULT_LIMIT` (800),
   `_MAX_XFAIL` (10), `_MAX_SKIP` (56) and the coverage floor (75) are
   pinned by exact value in `tests/unit/test_quality_gate_pins.py`,
   loaded from their consumers (`test_module_sizes.py`,
   `scripts/check_test_budget.py`, `pyproject.toml`). Raising any
   ceiling or budget is now a failing test until the pin is updated in
   the same commit — the AGENTS.md one-way-ratchet rule is mechanically
   enforced. New CI pytest jobs default to the strict side of the
   timeout pin (a job outside the exception list must carry
   `--timeout=` or the pin test fails); the pinned exception list is
   staleness-checked the other way (an exception job that stops running
   pytest must be removed from the set). Leaving the set once a job's
   tests become bounded stays a review rule, not a mechanical check.
2. *Coverage floor.* `[tool.coverage.report] fail_under = 75` in
   `pyproject.toml`. Measured Windows baseline 76.96% (55,119 statements /
   12,701 missed) on the offline unit suite; deliberately conservative,
   tighten to the ubuntu-confirmed number after the first green CI run.
   Enforcement proven end-to-end: a subset `--cov` run exits non-zero
   with "Required test coverage of 75.0% not reached". Deliberate
   consequence: local subset coverage runs now fail the floor; override
   with `--cov-fail-under=0` when that is intended.
3. *Skip budget beside the xfail gate.* `scripts/check_test_budget.py`
   replaces the inline xfail heredoc in CI and enforces xfail+xpass ≤ 10
   and skipped ≤ 56 (Windows unit baseline 51 + 5 platform margin for
   ubuntu-only skipif/symlink differences; tighten after the first green
   ubuntu run). Parsing is last-occurrence on the pytest summary, so a
   mid-run log line claiming a smaller count can no longer mask a
   blowup (the old first-occurrence `re.search` could); a crashed run
   cannot pass the gate because CI's default step ordering skips the
   budget step whenever the pytest step exits non-zero. Declared
   residuals: junit-xml counting (the analysis' preferred source)
   remains an optional future tightening; skips in the
   integration/e2e/acceptance jobs stay unbudgeted (unit job only).
4. *pytest-timeout enforced in CI.* Every `python -m pytest` step in
   `.github/workflows/ci.yml` carries `--timeout=120`. Sole exception:
   nightly `live-provider-checks` (real providers with unbounded
   per-test duration; the job-level `timeout-minutes: 25` caps the whole
   run) — the exception set is pinned in the guard test. The 300–380 s
   `pytest.mark.timeout` markers live only in live e2e/stress tests
   excluded from offline steps, so 120 s cannot kill a legitimate test.

Open items 5–10 of the analysis, unchanged and still open under DP-14:
mypy flag tightening (drop `--no-error-summary`, ratchet the error count,
strict island for trust-boundary code), ruff rule extension (B/ASYNC/S
with grandfathered per-file ignores), flake quarantine with an expiry
gate, pre-commit config, CI secret scanning (gitleaks/trufflehog), and a
single gate entry point — the AGENTS.md/ci.yml/TASKLIST gate-command
drift (TASKLIST includes `tests/benchmarks` and omits the `strata` and
`basalt` exclusions that ci.yml carries; AGENTS.md carries `strata` but
not `basalt`) is documented evidence for it.

Gate: focused 13 passed (`test_module_sizes.py` 2 +
`test_quality_gate_pins.py` 11) in 0.43 s; budget-script CLI verified both
directions (within budget → exit 0; blowup file → exit 1 with both ERROR
lines); full offline gate 5,659 passed / 1 failed / 68 skipped / 41
deselected / 3 subtests in 710 s — collected 5,660 = DP-10h baseline
5,649 + the 11 new pins, and the single failure is the recorded
pre-existing Windows timing flake `test_restart_search_fork_resume_and_delete`
(identical 4 s `_wait_until` "original text" signature to the DP-10g
full-gate record; passes in isolation, rerun green in 6.7 s this slice);
repo-wide ruff E,F,W (incl. the new script), isolated F821 and mypy
clean on the slice.

**DP-14 quality-gate hardening, slice 2 evidence (2026-12-23):** Slice 2
implements items 5–6 of the ten-item gap analysis (mypy tightening +
strict island; ruff B/ASYNC/S extension); items 7–10 stay open under
DP-14. All tool numbers below are from the canonical `.venv` environment
(ruff 0.12.0, mypy 1.20.2).

5. *mypy strict island + repo-wide exit-code gate.* The repo-wide gate
   drops `--no-error-summary` and keeps exit-0 as the hard gate — there
   is no error-count budget. A new strict island runs the typed trust
   boundary (`src/core/messaging`, `src/core/orchestration/pipeline`,
   `src/core/security/redaction.py`) under
   `--disallow-untyped-defs --strict-equality --warn-return-any
   --no-implicit-reexport --warn-unused-ignores` as its own exit-code
   gate; `--warn-unused-ignores` also turns a stale `type: ignore`
   comment into an error, so an obsolete suppression cannot linger. All
   19 pre-existing island errors were fixed in-slice (real signatures,
   explicit `None` returns, genuine re-exports). Both commands are
   pinned by exact flag-set and file-list in
   `tests/unit/test_quality_gate_pins.py` (3 new named pins) and mirrored in
   AGENTS.md, README.md and `.github/workflows/ci.yml` ("Type check
   (mypy strict island — DP-14)").
6. *ruff B/ASYNC/S scoped gate.* New exit-code gate
   `ruff check src tui --select=B,ASYNC,S` — bugbear + asyncio +
   bandit-style security over `src/` and `tui/`; `scripts/` stays outside
   every ruff gate. Landed 74 auto-fixed and 30 hand-fixed B/ASYNC
   violations across 18 files (incl. documented `# noqa: ASYNC109` on
   intentional per-call timeout APIs and one `# noqa: ASYNC110` on
   `task_receipt.py:89`, where the cross-thread `threading.Event` is not
   owned), then a per-site review of all 44 cheap-S findings: 32
   justified `# noqa` suppressions for the non-SQL rules (S101×12
   internal-invariant asserts, S105×7 secret-comparison false
   positives, S108×6 sandbox temp-path checks, S113×3, S311×2,
   S104×2), 1 real fix for `S324` (`rollback_manager.py:77` →
   `hashlib.md5(..., usedforsecurity=False)`), and 11 `S608`
   SQL-interpolation sites — of which 2 (the snapshot-restore path in
   `sqlite_store_session_ops.py`) were hardened with real guards rather
   than left as bare suppressions: each table name is now validated
   against a module-level `_SNAPSHOT_TABLES` frozenset and each column
   with `column.isidentifier()` before interpolation; the other 9
   interpolate identifiers drawn from internal constants. Every
   suppression carries an inline reason; the tree holds 43
   `# noqa: Sxxx` in total. Two large legacy clusters are deferred
   explicitly and frozen by pin rather than silently ignored: S110/S112
   (770 sites in 176 files) via a `"src/**"` glob merged into the
   existing `"tui/**"` entry, and S603/S607 (56 sites in 23 files) via
   exact per-file enumeration so a new file cannot inherit the deferral.
   Three named pins (`test_scoped_ruff_gate_command_pinned`,
   `test_scoped_ruff_gate_runs_clean`,
   `test_scoped_ruff_deferral_inventory_pinned`) freeze the command and
   the deferral inventory; the file holds 17 pins total.
   Same-slice follow-up: the B010/B009 conversions first broke the
   repo-wide mypy gate with 22 errors, because dynamic attribute
   stamping became visible to mypy once written as attribute access.
   Fixed per site — real declared state got a declaration
   (`_stream_finalized: bool` and `_latest_receipt: dict` on
   `AgentAppProtocol`; `_model_escalation_run_override:
   Optional[dict[str, str]]`, `_deferred_loop: Any` and
   `_deferred_loop_thread: Any` on `Orchestrator`), and stamping with no
   declaration point (stdlib `CompletedProcess`/`Popen`, the
   `object`-typed orchestrator parameter in `kv_cache_governor.py`,
   function objects in `mcp/manager.py`) reverted to `setattr`/`getattr`
   with a justified `# noqa: B010`/`# noqa: B009`. Repo-wide mypy is back
   to zero errors.

Gate: focused 49 passed (`test_module_sizes.py` 2 +
`test_quality_gate_pins.py` 17 + `test_sqlite_store_session_ops_helpers.py`
+ `test_rollback_manager.py`) in 4.7 s; targeted module suites 63 passed /
4 skipped (sandbox, MCP manager, orchestrator, headless) and 13 passed (KV
governor); repo-wide mypy clean on 362 source files, strict-island mypy
clean on 12 files, scoped ruff B/ASYNC/S, repo-wide ruff E,F,W and
isolated F821 all green; module-size ratchets green (no ceiling
raised); full offline gate 5666 passed / 68 skipped / 41 deselected / 3
subtests in 773.69 s, zero failures.

**DP-14 quality-gate hardening, slice 3 evidence (2026-12-23):** Slice 3
implements item 7 of the ten-item gap analysis (flake quarantine with an
expiry gate); items 8–10 stay open under DP-14.  All tool numbers below
are from the canonical `.venv` environment (ruff 0.12.0, mypy 1.20.2).

7. *Flake quarantine with expiry gate.*  `pytest.ini` registers the
   `quarantine` marker, and a `tests/conftest.py`
   `pytest_collection_modifyitems` hook validates every collected
   quarantine marker on every pytest run — including runs that deselect
   the marker with `-m "not quarantine"` — calling `pytest.exit(...,
   returncode=1)` (fail closed, never a silent skip) on a missing or
   malformed `expires=`/`reason=` pair, an expired marker (`today >
   expires`; `expires` is the last allowed day), or a window longer than
   the 120-day cap (`_QUARANTINE_MAX_WINDOW_DAYS`, enforced in the hook
   and pinned).  Baseline exclusion stays explicit, not automatic: the
   four CI pytest steps carrying a `-m` marker filter (unit,
   integration-mock, e2e-mock, acceptance) and the AGENTS.md/README/
   TASKLIST gate commands add `not quarantine`; steps without `-m`, the
   opt-in exercise commands in `tests/exercises/README.md`, historical
   audit/measurement docs and the `docs/SPEC.md` "standard offline marker
   filter" sentence are deliberately untouched — SPEC phrases a trust
   invariant over the three real-provider markers, the same convention as
   the CI-only `not strata`/`not basalt` tokens.  Quarantined now, both
   with `expires=2027-03-23` (2026-12-23 + 90 days, inside the cap):
   `test_restart_search_fork_resume_and_delete` (4 s "original text"
   receipt wait racing the mounted-app resume path; DP-9 deliberately
   kept the 4 s timeout — a bump would mask real resume latency) and
   `test_copilot_cancel_and_disconnect_retry` (5 s `focus_input` mount
   wait for `#copilot_login_btn`; the documented DP-10d-era load flake,
   hardened twice, race since moved to this mount; passes in isolation)
   — the second added through the inventory pin's designed two-file
   update path after the attribution runs below.  Six named pins
   (`test_quarantine_marker_registered_in_pytest_ini`,
   `test_quarantine_expiry_helper_pinned`,
   `test_quarantine_inventory_frozen_and_expiry_valid`,
   `test_quarantine_violations_helper_behavior`,
   `test_ci_marker_filtered_pytest_steps_exclude_quarantine`,
   `test_gate_docs_carry_quarantine_exclusion`) freeze the registry,
   window cap, frozen inventory, helper boundary behavior and the CI/doc
   filter rule; the file holds 23 pins total.  Fail-closed proven
   empirically: a throwaway expired marker made a filtered run exit 1
   with the violation message (probe deleted, never committed).

Flake attribution (focused TUI suite, identical command, three runs):
one green (383 passed / 3 skipped / 4 deselected); one failed on
`test_copilot_cancel_and_disconnect_retry` — `#copilot_login_btn` not
mounted within the 5 s wait (recorded at `tests/e2e/test_tui_user_journeys.py:737`
in the pre-decorator run; the call site now reads `:753`, via the
`focus_input` helper at `:70-78`); an earlier failed run's test
name was not captured (its log was overwritten by the green rerun, so
its identity stays unrecovered rather than guessed).  The copilot test is
the documented pre-existing load flake (DP-10d-era gate evidence above:
2/3 failures under load, hardened twice, "Rerun passes"); it passes in
isolation (5.07 s re-verified this slice), and the slice's changes are
collection-time only (marker validation), so they cannot affect
widget-mount timing.  Leaving a documented 2/3-under-load failure in the
offline baseline would destabilize every future gate run, so it joined
the quarantine rather than the baseline.

Gate: focused 23 passed (`test_quality_gate_pins.py`, two-entry inventory
+ expiry gate green) in 2.2 s; both quarantined tests re-verified passing
without the marker filter (2 passed in 13.2 s); full offline gate
5670 passed / 68 skipped / 43 deselected / 3 subtests in 879.13 s, zero failures; repo-wide mypy clean on 362 source files,
strict-island mypy clean on 12 files; repo-wide ruff E,F,W, isolated F821
and scoped B/ASYNC/S all green; module-size ratchets green (no ceiling
raised; no `src/`/`tui/` change this slice).

**DP-14 quality-gate hardening, slice 4 evidence (2026-12-24):** Slice 4
implements item 9 of the ten-item gap analysis (CI secret scanning);
items 8 and 10 stay open under DP-14.  gitleaks v8.30.1 was obtained from
its official GitHub release (the same binary version the config was
derived with).

9. *CI secret scanning (gitleaks).*  A new `secret-scan` CI job runs
   `gitleaks detect` in git mode over the full git history
   (`fetch-depth: 0`; tracked files/commits only — build artifacts,
   caches and venvs are never scanned), with `--redact` so a future real
   finding cannot persist in CI logs and an explicit `--exit-code 1` so
   findings fail the job; `timeout-minutes: 10` bounds the run.  The
   gitleaks artifact is version-pinned (v8.30.1 linux_x64 tarball) and
   its sha256 (`551f6fc8…470eb`) is verified with `sha256sum -c` before
   extraction — a replaced release asset fails the job.  `.gitleaks.toml`
   keeps `[extend] useDefault = true` (the scan is never vacuous) and
   carries 30 `[[allowlists]]` entries, each `condition = "and"`: a
   finding is suppressed only when it is in the named file AND matches
   one of that file's triaged shapes; a real credential of a different
   shape or in a different file is still reported.  Entries were derived
   programmatically from two gitleaks v8.30.1 scans — full history (685
   commits, 61 findings) and a clean-HEAD tree scan — and every finding
   was triaged against current source as a false positive: synthetic
   redaction/fixture tokens in test files (`sk-`, `sk-proj-`, `ghp_`,
   PEM blocks, curl auth headers), the PEM-matching regex source and
   example blob in `redaction.py` (detection code, not a key), sha256
   content digests in the gitignored `.codingAgent/repo_index_meta.json`
   (history-only; the file is a runtime indexer artifact), and one
   documentation example token in a skill reference doc.  No secret
   material is embedded in the config — shapes are character-class
   regexes only, plus rule-documented public token prefixes.
   Verification: the config-verified history scan reports **zero leaks**
   (exit 0, 685 commits); a `--no-git` tree scan of the dirty local
   directory surfaces only bytecode/cache copies of the same synthetic
   fixtures (`__pycache__`, `.mypy_cache`, `.ruff_cache`), which is
   exactly why the gate runs git mode.  Five named pins freeze the
   mechanism: config shape (non-vacuous; every entry path-AND-shape
   scoped with a description — a blanket suppression fails), the frozen
   30-entry allowlist path inventory (adding/changing a suppression is a
   deliberate two-file edit, the same discipline as the S603/S607
   inventory), per-path honesty (every live entry resolves to a file in
   the checkout; the renamed/deleted-file and gitignored-runtime entries
   stay in a frozen historical set the history scan still needs, and a
   "historical" file reappearing in the tree fails the pin), the
   secret-scan job wiring (pinned version + sha256, `fetch-depth: 0`,
   git mode never `--no-git`, `--redact`, `--exit-code 1`, timeout), and
   the README/AGENTS.md mentions.  AGENTS.md now carries the scoping
   rule: adding a synthetic secret to tests is a two-file edit (scoped
   config entry + inventory pin, same commit).  The pin file holds 28
   pins total.  Declared residual: the scan covers history reachable
   from the checked-out ref only; secrets committed to other branches
   and never merged are out of scope, and a finding that forces a
   history rewrite is a rotation task, not a gate task.

Gate: focused 28 passed (`test_quality_gate_pins.py`, five new item-9
pins) in 1.5 s; `test_module_sizes.py` 2 passed; gitleaks v8.30.1
full-history scan with the config: 685 commits, **zero leaks** (exit 0);
a `--no-git` tree scan of the dirty working directory surfaced 30
findings, all bytecode/cache copies of the same synthetic fixtures
(`__pycache__`, `.mypy_cache`, `.ruff_cache`) — recorded as the git-mode
rationale; the release artifact sha256 and tarball structure were
verified against the official v8.30.1 release before pinning; repo-wide
ruff E,F,W and isolated F821 clean.  Full offline gate (five offline
suites, CI unit-job marker filter — including the `basalt` exclusion —
`--timeout=60`): **5663 passed / 68 skipped / 55 deselected / 3 subtests
passed, zero failures in 776.54 s**.  The delta vs the slice-3 recorded
5670/43 is fully accounted: +5 new pins; +12 deselected / −12 passed =
the 12 `basalt` class-marked live tests (`TestBasaltLiveProvider` and
`TestBasaltComplexTasks`, six each) that this run's filter excludes but
the slice-3 recorded filter ran.  No `src/`/`tui/` change this slice.

**DP-14 quality-gate hardening, slice 5 evidence (2026-12-24):** Slice 5
implements item 8 of the ten-item gap analysis (pre-commit config); item
10 stays open under DP-14.

8. *Pre-commit configuration.*  `.pre-commit-config.yaml` gives
   contributors the CI lint verdicts locally: ruff-pre-commit **v0.12.0**
   with three hooks mirroring the CI quality job — repo-wide `E,F,W`
   (`--ignore=E501`) over `src/tests/tui`, isolated `F821`, scoped
   `B,ASYNC,S` over `src/tui` — and pre-commit-hooks **v6.0.0** hygiene:
   `trailing-whitespace` with `--markdown-linebreak-ext=md` (the
   audit/spec docs' intentional double-space hard breaks survive; the
   hook itself preserves CRLF endings), `end-of-file-fixer`,
   `check-yaml`, `check-toml`.  The ruff hook rev must equal the
   dev-dependency `ruff==0.12.0` (pin-enforced against `ruff
   --version`), so a dev-dependency bump is a deliberate multi-place
   edit (pyproject + config rev + pin).  `pre-commit>=4.0,<5.0` joins
   the `dev` extra (4.7.0 installed); the docs carry the setup
   (`pre-commit install` once per clone) and manual
   (`pre-commit run --all-files`) lines.  Deliberate non-inclusions: a
   gitleaks hook (upstream hooks need a Go toolchain or a manually
   installed binary; the CI `secret-scan` job owns the authoritative
   full-history scan) and a mypy hook (version-drift risk against the
   environment mypy; the type gates run in CI and via the module
   commands).  Two implementation traps, both now pinned: YAML flow
   sequences split on commas — `args: [--select=E,F,W]` parses as three
   args and the bare tokens become phantom file paths (ruff E902; the
   scoped hook degraded to warnings only because `E9` was not in its
   selection) — so every args element is quoted and the pin freezes the
   parsed arg tuples; and the first `--all-files` run normalized EOF
   whitespace across 68 files (26 missing final newlines, 42 extra EOF
   blank lines, plus two whitespace-only lines in one README code
   example) — verified whitespace-only against HEAD via a
   line-ending-normalized comparison (the only non-whitespace change in
   the commit is the intentional pyproject dev-dep line); the `.golden`
   fixtures the fixer touched are orphaned (no Python consumers).  Two
   named pins freeze the mechanism: repo/rev/hook-contract equality
   (plus rev == installed ruff) and the dev-dep + README/AGENTS
   mentions.  The pin file holds 30 pins total.

Gate: focused 32 passed (`test_quality_gate_pins.py` 30 pins incl. two
new item-8 pins + `test_module_sizes.py` 2) in 2.80 s;
`pre-commit run --all-files` — all seven hooks pass, and the re-run
after the first normalization pass shows zero further churn; repo-wide
ruff E,F,W and isolated F821 clean (manual runs against
`scripts/gates.py` also clean).  Full offline gate (five offline
suites, CI unit-job marker filter, `--timeout=60`): **5665 passed /
68 skipped / 55 deselected / 3 subtests passed, zero failures in
818.42 s** — the delta vs the slice-4 recorded 5663/68/55/3 is exactly
the +2 new pins.  The 68 fixer-normalized files were verified
whitespace-only against HEAD (line-ending-normalized comparison; the
only non-whitespace change in the commit is the intentional pyproject
dev-dep line).  CI verification (2026-12-24): hosted run 51474759564
for `5823ed1` — every job green **including the new `secret-scan`**;
`platform-smoke (macos-latest)` cancelled — the same pre-existing
pattern as every recent push run on main (`fd38a62` and earlier;
macOS runner availability, unrelated to DP-14, no other job affected).
Slice-5 CI verification (2026-12-24): hosted run for `fb23143` —
**all 13 jobs green**, including `secret-scan`, `quality` and this
run's `platform-smoke (macos-latest)` (the prior cancellations were
transient runner availability, not a repo defect).

**DP-14 quality-gate hardening, slice 6 evidence (2026-12-24):** Slice 6
implements item 10 of the ten-item gap analysis (single gate entry point)
and closes DP-14 — all ten items are now done.

10. *Single gate entry point.*  `scripts/gates.py` owns the canonical
    offline gate command table — three ruff gates, two mypy gates and the
    pytest gate over the five offline suites with the CI unit-job marker
    filter — and resolves the command drift the earlier slices recorded:
    AGENTS.md carried `strata` but not `basalt`, while README and this
    file included `tests/benchmarks` and omitted both markers.  The
    table executes with `sys.executable` from the repo root (cwd
    normalized so it works from any directory), fails fast with the first
    failing gate's exit code (exit code is the gate — no error-count
    budgets, the same philosophy as the CI steps), and exposes groups
    (`lint`, `types`, `all`) plus `--list` for inspection.  The CI
    quality job now calls `python scripts/gates.py lint` / `types`
    instead of duplicating the commands; the per-job pytest steps keep
    their explicit scopes because they run on different runners and
    schedules than the full local gate.  AGENTS.md, README and this
    file's validation block point at the entry point instead of
    repeating commands.  Deliberate non-inclusions, recorded in the
    script docstring: `tests/benchmarks` (CI-only scope),
    `scripts/check_test_budget.py` (needs the pytest summary a CI run
    produces) and secret scanning (the CI `secret-scan` job owns it).
    Pins: three new — frozen table + groups + repo-root normalization,
    CI quality-job wiring (no raw ruff/mypy duplication), and
    AGENTS/README/TASKLIST doc pointers — plus five retargets: the mypy
    error-summary absence check gains gates.py; the island flags/paths
    and the scoped ruff command are now checked in the table where they
    live; the quarantine-exclusion check verifies the canonical pytest
    filter carries all six exclusions.  The pin file holds 33 pins
    total.

Gate: focused 35 passed (`test_quality_gate_pins.py` 33 pins — 3 new
item-10 pins + 5 retargets — plus `test_module_sizes.py` 2) in 2.77 s;
`python scripts/gates.py lint` and `python scripts/gates.py types` (the
exact CI quality-job invocations) exit 0 locally: 3 ruff gates clean,
mypy 362 files + island 12 files clean.  Full offline gate (five
offline suites, CI unit-job marker filter, `--timeout=60`): **5668
passed / 68 skipped / 55 deselected / 3 subtests passed, zero
failures in 779.68 s** — the delta vs the slice-5 recorded 5665/68/55/3
is exactly the +3 new pins.  Slice-6 CI verification (2026-12-24):
hosted run for `15d5e07` — 12 jobs green (`live-provider-checks`
skipped by design), including the `quality` job's first
`scripts/gates.py lint`/`types` invocation and `secret-scan`.  DP-14
closure evidence complete.

**DP-13h local evidence:** `tests/e2e/test_tui_layout_journeys.py` checks
control bounds/hit-tests at 80×24/110×32/160×50 in light and dark themes
(no overlap, correct hit targets, jump-to-latest scrolls and dismisses,
scroll anchor holds at top). `tests/stress/test_tui_endurance.py` runs 100
turns × 100 streamed chunks over 10 mount/quit cycles: bounded peak RSS
(~138 MiB), ≤791 widgets, no leaked workers, one final chunk exactly once
per turn, mount/input/heartbeat latencies under ~0.33 s. CI run
49186932991 passed all jobs including e2e-mock.

**Test contract:** use `AgentApp.run_test()` with real `AgentBridge`, buses,
runner and stores. Drive keyboard, mouse, paste and resize through Pilot.
Check the visible terminal cells, focus and accessible controls, then compare
against the actual request, receipt, file or reopened store. Direct handler
calls, posted results and widget existence alone do not prove a journey.
Stub only the external service or the specific fault under test. Isolate
HOME, config, history, credentials, sessions and workspace per case. Use
synthetic secrets, bounded waits and teardown even after assertion failure.

#### Offline implementation cards — run in order

| Card / status | Work and boundary | Required observations |
| --- | --- | --- |
| DP-13a / done — inventory | Compare `ui/app.py` bindings, `palette_provider.py`, slash registry, `/help`, settings fields, setup and session actions with README. Maintain a parametrized coverage table in `tests/e2e/` keyed by action and entry point. | Review of `6dbaeb6`: `tests/e2e/tui_action_inventory.py` maps 11 app bindings, 8 gestures, 34 slash commands, 41 controls and 11 README shortcuts. `test_tui_action_inventory.py` checks all 27 static palette callbacks, mounted controls (including local, cloud and both Copilot states), aliases, help and autocomplete. Pilot reproduced Tab moving focus to the sidebar; `test_slash_tab_completes_once` and `test_file_completion_keeps_chat_focus` guard the fix. Dispatch and control presence are inventory evidence; behavior and deferred errors remain with their owning cards. |
| DP-13b / done — configuration | Drive `features/settings/screen.py`, setup and `settings.py`. Change theme, display fields, context limit, role/provider/model selection, local URL and synthetic credentials. Exercise invalid input, failed writes, retry, Cancel and restart. | Pilot checks persisted values, active route, next request and reopened form. Mount-time provider events preserve valid role models. Unchanged rows never trigger activation. See DP-13b evidence above and `tests/e2e/tui_action_inventory.py` for named cases. |
| DP-13c / done — menus and focus | Open palette, settings, sessions, setup, model list, console, help and slash autocomplete from chat. Search, navigate by arrows/Tab, select by Enter and mouse, dismiss with Escape, reopen. Exercise aliases, empty lists and unknown commands. | Each action fires once. Navigation preserves the draft and restores focus. Known commands never become prompts; unknown input follows its documented path exactly once. No hidden modal intercepts the next keystroke. |
| DP-13d / done — prompts and responses | Extend the loopback HTTP fixture through the production adapter. Type, paste, use Shift+Enter, history, Unicode, literal markup, long input and follow-ups. Stream split chunks; inject malformed data, disconnect, timeout, retry, double-Escape and a late reply. | Match submitted text and context to captured requests. Verify ordered partial text, one final response and matching receipt per completed turn. Cancellation or error restores usable input, suppresses stale chunks and allows a new turn. |
| DP-13e / done locally — sidebar | Compare `components/status_bar.py` and `_app_status_handlers_mixin.py` against a known workspace, route, usage, queue, tool calls, file edits and settlement. Switch roles and sessions. Resize through 109/110/111 columns and toggle Ctrl+B. | Check provider/model, context limit, token counts, cost, role, task phase, queued and pending counts, tool count and files against backend evidence. Missing usage stays distinguishable from measured zero. Manual visibility survives resize; new sessions clear stale state. |
| DP-13f / done locally — tools and approvals | Drive read/edit/verify, failed verification, rollback, overlapping approvals, deny, restricted always-allow, cancellation and quit during a request. Use two mounted sessions and real keyboard decisions. | Confirm exact request/session/digest binding, no denied side effects, once-only execution, truthful diff and expandable receipt. Compare disk with settlement, including retained recovery data on rollback failure. Preserve existing permission and sandbox rules. |
| DP-13g / done locally — session lifecycle | Create, save, search, resume, fork, rename, export and delete through supported UI paths. Restart with the same isolated store. Exercise cancelled deletion, missing/corrupt session, failed export and private mode. | Reopened history and workspace match the selected session. Forks are independent. Cancel preserves data, exports are redacted and private runs leave no persisted conversation. Crash durability tracked separately in DP-6 and closed there (cross-process kill tests). |
| DP-13h / done locally — layout and endurance | Check 80×24, 110×32 and 160×50 in light/dark themes. Exercise long paths, Unicode, dialogs, overlays, scroll anchoring and jump-to-latest. Run 100 turns × 100 streamed chunks across 10 mount/quit cycles in `tests/stress/test_tui_endurance.py`; check control bounds/hit-tests at each size in `tests/e2e/test_tui_layout_journeys.py`. | 100-turn streaming run held bounded peak RSS (~138 MiB), ≤791 widgets and no leaked workers; one final chunk exactly once per turn; mount/input/heartbeat latencies under ~0.33 s. Controls render within screen at 80×24/110×32/160×50 in light and dark themes with no overlap and correct hit targets. Jump-to-latest scrolls to end and dismisses its banner; scroll anchor holds at top until a new turn arrives. Streaming late-chunk race fixed: late chunks dropped after finalize; `stop_stream` always renders the full authoritative response. Establish repeatable budgets on a named runner before enforcing timing limits. Share baseline with DP-9. |

#### Terminal and provider evidence

- **DP-13i / done — actual terminal (PTY):** `tests/e2e/test_tui_pty_terminal_dp13i.py`
  launches the installed ``codingagent`` entrypoint inside a real POSIX PTY
  (isolated HOME/TMPDIR/workspace, ``TERM=xterm-256color``) and exercises
  settings modal (Ctrl+S→Escape), command palette (Ctrl+P→Escape), focus return
  to chat input, bracketed multiline paste, ``/help`` slash command, live resize
  across the 110-column sidebar breakpoint (TIOCSWINSZ + SIGWINCH), manual
  sidebar toggle (Ctrl+B), light and dark theme launches, double-Escape
  interruption while staying responsive, normal Ctrl+Q exit, external SIGINT
  interruption, full terminal mode restoration (alternate screen exit,
  cursor visibility, bracketed-paste disable, termios ECHO/ICANON/ISIG/IXON)
  and subsequent interactive shell input recovery on the same PTY.
  Local run: ``python -m pytest tests/e2e/test_tui_pty_terminal_dp13i.py ...``
  (**2 passed** in 7.03s) on macOS darwin, Python 3.11, PTY 120×36/90×28,
  dark theme and textual-light theme. CI run 49335899603 e2e-mock job passed.
  Physical-terminal observations are not available in this headless/CI
  environment and are recorded separately; Windows/WSL terminal coverage remains
  tracked under DP-11.
- **DP-13j / blocked pending authorization — live provider:** test coverage
  written in `tests/e2e/test_tui_live_provider_dp13j.py` following the
  existing opt-in pattern (skipped unless `CODINGAGENT_RUN_LIVE_PROVIDER=1`
  and a live credential from env or stored UserPrefs is present). Covers
  multi-turn chat, Python repair with on-disk verification, and
  cancellation/recovery. Validated with a live Gemini run:
  TUI connects to the live provider, handles 429 rate limits gracefully
  (produces "cancelled" receipt, not a crash), and force_interrupt cancellation
  works. Records provider/model, route, prompt scenario, response, verification
  and final workspace disposition using redacted evidence only. Live-provider
  validation remains opt-in; credentials are never logged or persisted.

#### Acceptance and handoff

1. **Before DP-6:** complete 13a–h, resolve all reproducible failures in
   scope, and attach the inventory, test IDs, observed results, stress
   measurements and matching CI URL here. Run the focused command below,
   then the [release gate](#release-and-validation-gate) normally and with
   fresh HOME/TMPDIR. Ensure new test files are included in CI selection.
2. **Full phase closure:** require 13i–j evidence in addition to the offline
   gate. Keep DP-13 partial while either is missing. State exactly which
   terminals and providers passed. Record skipped, blocked and failed cases
   separately. Do not claim general TUI readiness from Pilot alone.

```bash
python -m pytest tests/e2e/test_tui*.py tests/unit/test_tui*.py \
  tests/unit/test_provider_settings_retry.py tests/unit/test_dp4_init_failure.py \
  -p no:logging -m 'not real_llm and not strata and not basalt and not quarantine' \
  --timeout=60 -o addopts='' -q --tb=short -rs
```

### Remaining implementation sequence

| Card | First change and boundary test |
| --- | --- |
| DP-10a / P1, alongside DP-5 | Take one unmatched dated ID from the crosswalk at a time. Record source caller, fault, named test and residual. Start with scenario autonomy restoration after exceptions, then streaming usage, bounded recovery, redaction, shell aliases and session state. Run paired cases in both orders. Compare trace and receipt classifications for identical outcomes before consolidating them. |
| DP-6a / P1, after DP-3, DP-5, DP-10a and DP-13a–h | Trace `core/memory/sqlite_store_schema.py`, `sqlite_session_store.py` and `orch/graph/nodes/finalize_node.py`. Add migration and restart tests before wiring step, revision, receipt and snapshot disposition. Interrupt before/after edit, check, commit and rollback; reopen the DB, reject stale evidence and retain failed recovery. Verify private mode creates no disk record. | **Done** `2d36c9e`: SQLite schema v5 (`step_dispositions`, `action_revisions`, `verification_evidence`) + `DurableStateManager`/`InMemoryDurableState`, wired into frontier dispatch, verification node, finalize node and inference loop. `inspect_session_recovery()` rejects stale evidence on restart. 13 unit+integration tests pass; ruff/mypy clean. Cross-process closure: `tests/integration/test_dp6_cross_process_crash.py` drives real OS-process kills (`os._exit(137)`) at six boundaries via `tests/integration/dp6_crash_child.py` — open disposition after a pre-edit kill, revision recorded + stale evidence rejected after a post-edit kill, evidence invalidated by a disk change, committed settlement survives, rolled-back file restored, `rollback_failed` retains a redacted residual, private mode leaves no `*.db`/WAL/snapshot on disk. Durable writes commit per call, so process death recovers through SQLite WAL replay; the snapshot-journal-delete → SQLite-settlement kill window fails closed as `rollback_failed` (declared, not fixed). Full offline gate matches the pre-existing flake baseline; ruff (both modes) and mypy clean. |
| DP-7a / P1, after DP-6 | In `orch/rollback_manager.py` associate supported preimages with expected post-edit revisions. Via bridge services and `ui/_app_slash_commands_mixin.py:_slash_revert`, preview then revalidate before restore. Extend `tests/unit/test_rollback_manager.py` and Pilot coverage: a changed target must survive untouched; unchanged targets restore off-loop. Identify non-revertible effects explicitly. | **First slice done** `2fbacab`: snapshot metadata stores expected post-edit revision/step + non-revertible-effects note; post-mutation fingerprints recorded on dispatch/preflight capture; `preview_rollback()` refuses conflicts when current target fingerprint diverges from post-mutation state; `/revert` previews and blocks changed targets unless `--force`. `tests/unit/test_dp7a_rollback_revision.py` (4) + existing rollback/pilot revert tests pass (39 total in focused DP-6a/7a run; pilot revert 1 passed). Residuals closed: patch/rename/delete mutation journaling review (preview-confirmation accept tests), post-commit undo/conflict semantics (git boundary documented + `test_git_commit_creates_no_rollback_preimage`), full Pilot conflict-preview journey (`test_tui_pilot_slash_revert_conflict_preview_journey`). |
| DP-8a / P2 | In `orch/graph/nodes/repo_context.py` exercise changed, removed and renamed files against index/LSP results. Require fresh reads before edits. In `scripts/measure_context_overhead.py` separate errors from successful cold/warm samples. Report sample size, recall, test selection and P95 on mixed-language fixtures. | **First slice done (working tree):** `measure_context_overhead.py` now samples a deterministic mixed-language temp fixture (cold index build + symbol lookup + references + test selection), excludes error samples from latency, and exits non-zero on zero successes or recall < 1.0. Windows hard-link detection (`repo_indexer._entry_st_nlink`) and LSP URI decoding (`url2pathname`) fixed; `rename_file` refresh/index pruning and "find_symbol/find_references do not satisfy read-before-write" regressions covered. **Slice complete 2026-12-17:** residual closed — `tests/unit/test_dp8_lsp_freshness.py` (7 tests) covers external-edit re-sync on pull, external-delete document close + cache purge, restart state clearing, revision-hash change detection, external rename/delete reaching repo context, and cross-directory rename index pruning; `_compute_workspace_revision` single-stats deterministically; real-workspace proof in [measurement](measurements/2026-12-17-context-overhead-real-workspace-dp8.md) (recall 1.0, p95 comparable to DP-8a). |
| DP-9a / P2 | Record mount time, RSS, chunk handling and long-chat cost before extracting one approval or settings controller. Keep decorated dispatch on the app. Repeat Pilot approval identity/denial, restricted always, save failure/retry, focus and resize tests, then measure the same fixture again. |
| DP-14 / P2, complete | Slice 1 (quick wins) done: gate constants pinned, skip budget enforced, coverage floor set, CI pytest steps time-bounded. Slice 2 done: mypy strict island (typed core under strict flags) + exit-code repo-wide gate (no `--no-error-summary`, no error-count ratchet); scoped `ruff check src tui --select=B,ASYNC,S` gate with per-site cheap-S disposition and frozen deferred inventory (S110/S112 glob, S603/S607 enumerated). Slice 3 done: flake quarantine with expiry gate — registered `quarantine` marker, mandatory `expires=`/`reason=` validated fail-closed on every pytest run (including runs that deselect the marker), 120-day window cap, explicit CI/doc exclusion, six named pins. Slice 4 done: CI secret scanning — `secret-scan` job runs gitleaks v8.30.1 (version-pinned, sha256-verified artifact) in git mode over full history (`fetch-depth: 0`, `--redact`, `--exit-code 1`); `.gitleaks.toml` extends defaults with 30 path-AND-shape-scoped allowlist entries triaged from full-history + clean-tree scans (zero-leak history scan verified); five named pins (config shape, frozen inventory, per-path honesty, job wiring, doc mentions). Slice 5 done: pre-commit config — `.pre-commit-config.yaml` pins ruff-pre-commit v0.12.0 (three hooks mirroring the CI quality-job ruff gates; rev-equality with the dev dependency pin-enforced) + pre-commit-hooks v6.0.0 hygiene; `pre-commit>=4.0,<5.0` in the dev extra; two named pins; 68-file EOF-whitespace normalization verified whitespace-only. Slice 6 done: single `scripts/gates.py` gate entry point — canonical table (3 ruff + 2 mypy + pytest; five offline suites; CI unit-job filter incl. strata/basalt/quarantine) frozen by three new pins; CI quality job calls it for lint/type; AGENTS/README/TASKLIST point at it; five doc-command pins retargeted to the table; drift resolved (benchmarks CI-only). DP-14 complete — all ten items closed. Each item needed its own named pin test before closure; never raise a budget in the same breath as loosening a mechanism. |
| DP-11 / blocked | Obtain actual target hosts and policy decision first. Record OS, backend, filesystem/network denial and process-tree cleanup separately. Unavailable capability remains blocked. |
| DP-12 / blocked | After stable DP-5 diagnostics and explicit authorization, freeze fixtures, model/settings and equal context. Record each provider/transport outcome and residual disk state separately; retain peer and five-user studies as distinct deliverables. |

## Prior finding reconciliation

### TUI and onboarding work

| Prior scope | Acceptance retained in the task table |
| --- | --- |
| TUI-1/2 | DP-9/10: preserve numeric DOM IDs, event dispatch, alias dispatch exactly once and unknown-command fallback. |
| TUI-3/10 | DP-5/12: preserve keyboard submission, rendered history and independent grading; a single live smoke does not establish parity. |
| TUI-4/5/6/7 | DP-9: `tests/e2e/test_tui_user_journeys.py` covers display save/cancel/retry, menus, responsive sidebar, two-turn loopback HTTP chat, Python edit and visible evidence. Measure cold/warm UI separately from backend cost. Verify provider refresh, credential redaction, long-chat scroll and bounded widget growth at fixed workloads. |
| TUI-8/9 | DP-4, DP-1/3/10: explicit fallback, shutdown ownership and isolated tests with no real home/config access or late provider probes. |
| Mutation review beyond write/edit | DP-7: cover patch, rename and delete separately. Show truncated/redacted preview limits and verify approved bytes at dispatch. |
| Held-out local comparison | DP-12: repository navigation, stale edits, cross-file regressions and cancellation/rollback failure; preserve `tests/unit/test_held_out_local_eval.py` and the [study protocol](measurements/2026-12-02-local-usability-study-protocol.md). |

### December 7 audit

| Source family | Reconciliation and retained task |
| --- | --- |
| Dec 7 orchestration/tools/prompts audit (`R-C*`, `S-C*`, `M-C*`, `V-C*`, `O-C*`, `T-C*`, `P-C*`, frozen on `df79080`) | Revalidated item-by-item under DP-10l (2027-01-02) — 26 of 28 IDs fixed with per-family named-test coverage confirmed by pin sweep, 2 (P-C2, P-C3) partially fixed with residuals recorded (dynamic-extras schema-prefix shift; `messages[1]` bootstrap drop leg unverified); per-ID detail in the DP-10l evidence block. |
| Dec 7 audit §4–§13 deep red-team + prose findings (`S-H*`, `M-H*`/`M-M*`, `R-H*`/`R-M1`, `V-H*`/`V-M1`, `O-*`, `T-*`, `P-*`) | Revalidated under DP-10m (2027-01-02) — 71 IDs + 7 §5 cross-references: 44 fixed, 15 partially fixed with recorded residuals, 8 left open under DP-10 (R-H9/R-H10/R-H12, O-M1/O-M2/O-M5/O-M7, P-M3), 2 moot, 2 addressed/metrics; per-ID detail in the DP-10m evidence block. |

### December 10 IDs and remediation buckets

| Original IDs | Current disposition / retained task |
| --- | --- |
| C1, C2; M3; A1/A2 | Covered for verifier exceptions, worker propagation, preimage/journal fault denial by `tests/integration/test_audit_2026_12_10_remediation.py`; preserve these regressions. General crash durability closed under DP-6 (cross-process kill tests); undeclared mutations covered under DP-7 (complete) |
| H3; A3 | Covered for required-preview bytes/responder/scoped request paths by `test_phase_a_preview_and_ask_user.py` and audit hardening tests; post-review race freedom is not claimed. Extend support under DP-7 |
| H5, M6; A4 | Broad normal/fresh-HOME offline suites passed; corrected CI collection paths exist. Hosted CI for the consolidation SHA is green under DP-0 |
| M7; A5 | Canonical Copilot auth import in bridge; preserve canonical-module and package smoke coverage. Installed artifact smoke remains part of DP-0 release verification |
| H1, H4, M4, L1; B1 software subset | Covered privacy-fault, incomplete-scan, bounded schema and registered-tool guidance cases. DP-10 retains adversarial/error-path regression review |
| H2; B1 platform remainder | DP-11, deferred/blocked. No availability-to-certification upgrade |
| M9; B2 packaging | `mcp` extra exists; base/extra clean-wheel evidence is dated December 11. Recheck on dependency changes under DP-0/10 |
| L2; B2 remainder | DP-10a/10c: envelope/trace/receipt parity pinned (`test_dp10_outcome_classifier_parity.py`) and the classifier families mapped with cause/disposition parity pinned (`test_dp10_classifier_dispositions.py`) — consolidation decided against (disjoint value spaces; receipt is the single disposition source for CLI/TUI). Actual trace is a bounded JSON array, not append-only JSONL (ARCHITECTURE.md wording corrected) |
| M1; C | DP-6 complete: durable step/revision/evidence authority in SQLite schema v5 + cross-process crash durability tests |
| M2, M5; C | DP-7 complete: revision-aware edits closed (preview/conflict refusal, mutation-journaling review, git boundary docs, Pilot conflict journey); DP-8 complete (valid deterministic cold/warm measurement + LSP/repo-context freshness slice with real-workspace proof); debugging taxonomy dispositioned under DP-10c: four classifier layers mapped, cause vs disposition parity pinned, no consolidation (disjoint value spaces); residuals recorded (tool-layer `cancelled` lexical collision, dead `last_error_code` field) |
| M8; C | Listing and thread-offloaded existing-snapshot restore implemented; post-commit undo delegated to git (`git_commit` captures no preimage — boundary test `test_git_commit_creates_no_rollback_preimage`); conflict semantics covered by refusal + `--force` journey test |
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
| Oct 9 `SPEC-01`–`SPEC-20` | Revalidated item-by-item under DP-10i (2027-01-02) — 13 fixed and pinned by current named tests, 4 fixed with current source receipts (SPEC-02/13/17/18; October-era tests replaced or subsystems restructured), 3 stale-retired with their subsystems (SPEC-11 `4072c98e`, SPEC-15/16 `3207028`), two vector_store sub-items stale-retired; residuals: SPEC-02 `(allow default)` base (DP-10h, DP-11 scope), SPEC-18 end-to-end role-wiring named test (source receipts cited); per-item detail in the DP-10i evidence block. Preserve the current sandbox, permission, redaction, provider, TUI and session regressions that overlap the specifications; retired server/scheduler behavior is removed rather than reimplemented. |
| Nov 3 tools/TUI audits and remediation roadmap (`SPEC-P1.*`–`SPEC-P4.*`) | Revalidated item-by-item under DP-10j (2027-01-02) — per-item detail in the DP-10j evidence block: 18 of 22 roadmap items fixed and pinned by current named tests (2 via new in-slice pins), 4 residuals recorded (worktree rebind, role-tool fallback, undo superseded, revert safety partial — TUI window, source receipts); the macOS-`/var`, digest, permission-routing and queue-race additions pinned; the TS end-to-end suite scoped to DP-5. The multi-file transaction/Pilot/command-dispatch goals remain DP-6/7/9 (DP-6/DP-7 complete, DP-9 open); do not infer closure from the roadmap's historical phase labels. |
| Nov 9 tools/TUI audits and remediation roadmap (`TOOL-*`, `TUI-*`, `SPEC-P1.*`–`SPEC-P4.*`) | Revalidated under DP-10j (2027-01-02) — per-item detail in the DP-10j evidence block: file-I/O, registry, event-loop, markup, session and rollback behavior all confirmed fixed and pinned (TOOL-C1/C2, TOOL-H2, TUI-C1/C2, TUI-H1/H2 and the roadmap items); TOOL-H1 bwrap mount isolation fixed with a new in-slice named pin; residuals: revert safety-branch → DP-9, TS e2e suite → DP-5. The roadmap's "Implemented & Verified in CI" status line was not accepted as closure evidence. |
| Nov 16 and Nov 28 full audits plus Nov 28 follow-up (`CRIT-*`, `HIGH-*`, remaining medium/low findings) | Nov 28 `CRIT-01`–`CRIT-09` revalidated item-by-item under DP-10d — all nine fixed in current code and pinned by named tests; per-item mechanism, pinning test and residual in the DP-10d evidence block. Nov 28 `SEC-01`–`SEC-16` revalidated item-by-item under DP-10e — twelve fixed and pinned by named tests, two stale with their subsystems deleted (`37ddf9c`, `3207028`); `SEC-03` caller-level fail-open and `SEC-16` LSP injection/Unicode-tag gaps fixed in-slice with new named tests; per-item detail in the DP-10e evidence block. Server/scheduler items are retired with their subsystems. Nov 28 follow-up `CRIT-1/2` + `HIGH-1`–`HIGH-6` + `MED-1`–`MED-5` + `LOW-1/2` revalidated item-by-item under DP-10f — eleven mechanisms fixed or stale and named-test pinned, no code change required; residuals scoped: live certification DP-12/DP-13j, interactive Windows pilot DP-11 (`HIGH-6`), retrieval policy decision docs-level (DP-8/12, `MED-1`), general perf ratios DP-12 (`MED-4`); per-item detail in the DP-10f evidence block. Nov 28 full audit §5–13 inline findings revalidated item-by-item under DP-10g — eight real residuals fixed in-slice and named-test pinned (ORDER BY tiebreaks, compactor cap + redaction, MessageManager, eval CLI, distiller redaction, `validate_args` bool/enum, grep fallback caps); scoped residuals (§6.5 alias-blind `BLOCKED_TOOLS`, §7.1 path-check gating, §7.5 `lint_dispatch` swallow, §7.6 CRLF, §9.3 session-id validation, §12.6 gate leak), policy residuals and carried-forward clauses recorded in the DP-10g evidence block. Nov 16 full audit `ARCH-C1`–`C13` + `SEC-H1`–`H16` revalidated item-by-item under DP-10h — 26 fixed and named-test pinned, 3 stale-retired with subsystems deleted (`37ddf9c` subagents, `3207028` remote_skills/server; ARCH-C6 `generate_patch` half dead code), two test-only gaps fixed in-slice with new named tests (SEC-H13 allowlist dot-suffix strictness, ARCH-C4 positive `list_dir` items); the addendum's commit attributions proved unreliable so nothing was accepted from it alone; residuals scoped to DP-11 (macOS `(allow default)` SBPL base, Windows parity) and the FU23 dead-config family; per-item detail in the DP-10h evidence block. Nov 16 full-audit prose observations (§5–§13, 47 items) revalidated item-by-item under DP-10k (2027-01-02) — dispositions, deletion receipts, and residuals in the DP-10k evidence block; the open residuals there stay under DP-10. Remaining `HIGH-*`/medium/low findings of the Nov 16 and Nov 28 full audits stay open under DP-10; live server, Windows/WSL2, TUI and evaluation gaps also remain DP-11/12 where applicable. |

### November 29 / December 2 and earlier history

Use the full date with every ID: the same shorthand means different findings
in different reports. These are grouped for traceability, not blanket closure.

| Historical IDs / subject | Disposition and current coverage / task |
| --- | --- |
| Nov29 C-1, H-5/H-7/H-14, M-2/M-8; server/inbound MCP/scheduler/OTel | Removed subsystem; no server or tenant-isolation capability is claimed. DP-10 checks no surviving live hooks |
| Nov29 C-2, H-10/H-11/H-12/H-13/H-15, M-1/M-3/M-4/M-10/M-11/M-12/M-13/M-14; Dec2 N-1/N-2/N-4 | Covered subsets in `test_audit_2026_12_02_remediation.py`, shell/permission/redaction/MCP/TUI guards and real local acceptance; preserve tests. Platform H-11/WSL evidence DP-11; unsampled boundaries DP-10/12 |
| Nov29 H-1/H-2/H-3/H-4/H-6/H-8/H-9, M-5/M-6/M-9; Nov30 P1–P5; Dec2 N-5/N-6 | Covered subsets in `test_h2_h3_h4_remediations.py`, settlement/validation/streaming/escalation/adapter/SWE-bench tests. Keep current invariant tests; M-6/M-9 independently revalidated under DP-10a (bounded recovery: `tests/unit/test_canonical_graph.py`, commit `7832f15`; streaming usage: `tests/unit/test_streaming_telemetry_and_sandbox_python.py`, commit `cd62bd3`); M-5 and other paths not independently revalidated remain DP-10 |
| Nov29 M-7 global scenario autonomy | Revalidated under DP-10a: restore paths (agent exception, factory crash, mid-setup failure) covered by `tests/unit/test_scenario_evaluator.py` regressions (39 passed, commit `5a9cd40`); residual: defensive restore block still swallows unexpected `tools_config` restore errors |
| Nov29 M-15/M-16, L-1/L-4/L-5 | DP-0/10: honest size rules, scenario-specific anti-gaming, dead guards, transport wiring and fallback readiness checks |
| Nov29 L-2/L-3 | pytest-timeout declared, CI has marker exclusions, pinned actions/least-privilege/timeouts; preserve CI-contract tests and recheck pushed workflow DP-0 |
| Nov29 L-6/L-7/L-8/L-9/L-10 | DP-0/10: correct escalation/provider persistence wording, archive stale plan claims, report actual transports/tool budgets |
| Dec2 N-3/N-7/N-8/N-9/N-10 | Current docs/tests and SQLite/private/index/LSP checks preserve covered behavior; session state revalidated under DP-10a (`tests/unit/test_dp10_session_state_persistence.py`, commit `de3f2a4`); trace/receipt classifier parity confirmed no consolidation needed under DP-10a (`tests/unit/test_dp10_outcome_classifier_parity.py`, commit `a78183d`). No append-only JSONL claim; global isolation and unsampled boundaries remain DP-10 |
| Dec2 Phase 4; Dec1 onboarding deliverable 5; Nov30 comparison | DP-12: target-hardware benchmark, equal-context peer trials and human usability remain open |
| Dec7 R-C1/R-C2, V-C1/V-C3/V-C4, O-C1; T-C1/T-H2, P-C1/P-C3, T-M1/O-H1 | December 10 reassessment covers specific trust/snapshot/verification/schema/tier tests; preserve them, no imported quantitative speedups. Residuals DP-5/8/10/12 |
| All other Dec7 `O-*`, `T-*`, `P-*`, `V-*`, `R-*`, `M-*`, `S-*` IDs, including Critical/High IDs not in the sampled row | **Open for explicit item-by-item revalidation DP-10**, preserve `test_audit_phase0_security.py` / `test_audit_phase1_residual.py` / `test_audit_phase3_optimizations.py`. Old remediation logs are not current closure evidence |
| Any other Oct/Nov/Dec7 finding not explicitly matched above | **Open for inventory/revalidation DP-10**, not silently dropped or considered fixed by this consolidation |

## Release and validation gate

Run focused tests first. Preserve security, settlement, receipt and real-boundary
coverage. Review old tests against production callers before retiring them.

```bash
python scripts/gates.py          # full offline gate: lint + types + pytest
python scripts/gates.py lint     # the three ruff gates only
python scripts/gates.py types    # the two mypy gates only
python scripts/gates.py pytest   # the offline pytest suites only
python scripts/gates.py --list   # inspect the frozen command table
```

On top of these local commands, the CI unit-tests job enforces the coverage
floor (`fail_under = 75`), the xfail/skip budgets
(`scripts/check_test_budget.py`) and a per-test `--timeout=120` on every
pytest step, and the `secret-scan` job runs the version-pinned gitleaks
full-history scan (DP-14 slices 1–4); the gates' own constants and shapes
are pinned by `tests/unit/test_quality_gate_pins.py`. The canonical gate
command table lives in `scripts/gates.py` (DP-14 item 10, slice 6): the CI
quality job calls the same table for its lint and type steps, and the
table's pytest gate covers the five offline suites with the CI unit-job
marker filter (excludes `real_llm`, `strata`,
`basalt`, `quarantine`) — this resolves the previous benchmarks/strata/
basalt drift between AGENTS.md, README and this file. `tests/benchmarks`
stays a CI-only scope. Record which definition of the gate you ran.

Preserve fresh-HOME verification. Live matrix results must name
each interface and exercise separately; skipped/blocked cases are not passes.
Push only reviewed changes; use `gh run watch` for the resulting SHA and fix
actual failing jobs. Record the CI URL and final status; do not equate local
green with hosted CI green or a live-provider certificate.
