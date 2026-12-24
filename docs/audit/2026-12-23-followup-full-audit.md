# Follow-up Full Audit — 2026-12-23 (FU23)

**Auditor:** OpenCode session (unattended, read-only except this report).
**Method:** six parallel read-only domain sweeps (reasoning/verification, tool-system/code-safety, memory/failure-handling, observability/performance/testing, new-code/docs, architecture/dead-code), each claim line-verified by the lead auditor against the live tree before inclusion. Evidence-discipline rules 1–7 of `audit-instructions.md` applied. Findings use the `FU23-*` prefix — no collision with the existing `SEC23-*` inventory (`docs/audit/2026-12-23-full-security-audit.md`) or the 2026-12-12 bare `H1/M1` labels. Already-reported items (SEC23-H1/H2, M1–M7, L8–L10, AU-9, DP-6 residual) are excluded, not re-counted.

## Artifact freeze (rule 1)

- `B:` = committed baseline at `55cc530` on `main` (tracking `origin/main`, no unpushed commits; `backup/local-win-pre-pull` at `b54706b` fully contained in `origin/main`; `stash@{0}` `local-win-pre-pull-2026-12-04` intact).
- `T:` = current working tree, 127 dirty/untracked entries (Phase A/D ticket-loop work + docs). **All findings below are against `T:`** unless noted.
- Executed-test evidence: full offline suite on `T:` — `PYTHONIOENCODING=utf-8 python -X utf8 -m pytest tests/unit tests/integration tests/integration_real tests/acceptance tests/e2e -p no:logging -m "not real_llm and not lmstudio and not ollama and not strata" --timeout=60 -o addopts='' -q --tb=short` → **5450 passed, 1 failed, 64 skipped, 41 deselected** in 996 s (baseline 5451/64). The single failure is the flaky TUI journey test reported as FU23-LM2 — no deterministic regression.

## 1. Executive Summary

No Critical findings. **6 High, 13 Medium (1 latent), 2 Low-Medium, 18 Low.** The most consequential new items:

1. **FU23-H1** — `lsp(action="rename")` is a registered mutating tool misclassified as `READ_ONLY`: it writes files under `read_only` permission mode, performs real writes in dry-run, and dispatches without an enforced rollback preimage (SPEC.md:76/:94 contract violated).
2. **FU23-H2** — tool/turn budget exhaustion is shadowed by the `mod_files→verify` branch; a budget-exhausted run with files modified settles as `completed` with **exit code 0** — a false-success signal consumed by the unattended ticket loop. Opposite direction from AU-9.
3. **FU23-H3–H6** — memory/rollback integrity cluster: cross-session `"unknown"`/`"default"` id fallbacks, a never-refreshed frozen memory snapshot, unbounded dynamic prompt blocks that can silently zero the conversation quota, and `append_to_snapshot` returning success after swallowing persistence failure.
4. The ticket-loop driver (new untracked code) has its own false-success path (lost todo artifact → exit 0), an uncaught `TimeoutExpired`, and a key-colliding repair regex — three Mediums.
5. Large amounts of dead-but-referenced configuration (tool-name guard sets, delegation-permission chain, dead `openai` provider type) create false assurance rather than live exploits.

**Executive decisions:**

- **Supervised local use:** acceptable now; FU23-H1 should be fixed first because `read_only` mode is the operator's primary contract and is currently violable by a model-driven tool call.
- **Unattended use (ticket loop / headless):** **not trustworthy until FU23-H1, FU23-H2, FU23-M8, FU23-M9 are fixed** — the exit-code contract can report false success on budget exhaustion or a lost todo artifact.
- **Server / long-lived embedded use:** **not advisable until FU23-H3 and FU23-H4 are fixed** — process-lifetime session-id fallbacks and the never-refreshed memory snapshot cause cross-session contamination and stale-prompt injection.

## 2. Architecture Strengths

Verified clean across sweeps (static analysis, `T:`): single dispatch boundary `ToolRegistry.call()` → `orch.execute_tool()` with `user_approved` stripped at three pipeline points and deny-only fail-closed hooks; rollback restore path with mkstemp→`os.replace`, snapshot-id traversal rejection, symlink/secret rejection, byte-fidelity restore (`rollback_manager.py:481-671`); verification flow cannot be silently skipped or downgraded, debt receipts require `sandbox_enforced is True` + exit 0 + confirmed authority with revision binding (`validation_authority.py:297-402`); KV-cache prefix stability (static prefix memoized, dynamic boundary sentinel, date only in trailing user message); cancellation checked at loop top, post-LLM, verification entry, commit points, finalize entry; SQLite WAL + busy_timeout on both reader/writer, upserts avoid read-modify-write races; loop caps (20 turns / 30 tool calls / 2 nudges) persisted so recovery re-entry cannot exceed cumulative bounds; no duplicate-logic defect across 57 AST-detected groups; module-size ceilings currently green (pipeline max exactly 400).

## 3. Critical Architectural Flaws

**None.** No finding meets the Critical bar (repo corruption / infinite loop / broken deterministic execution) on current code. The closest candidates — FU23-H2 (false success) and FU23-M2 (deadline-less plan-approval hang) — are ranked High and latent-Medium respectively because FU23-M2's trigger (plan mode) has no production enable path.

## 4. High-Risk Safety Issues

### FU23-H1 — High — `lsp(action="rename")` bypasses read_only mode, dry-run, and the DP-7 preimage contract (defect, verified; static analysis, `T:`)

- Registered as pure read: no `side_effects` argument → defaults `[]` (`src/tools/_tool.py:388`); permission `READ_ONLY` (`src/tools/tools_config.py:107`); `PERM_ORDER` guard evaluates `0 > 0 → False` in read_only mode (`src/core/orchestration/pipeline/permissions.py:129-132`, `src/tools/constants.py:101-107`).
- In-tool checks cover `explore_mode`/`plan_mode` only, not permission mode (`src/tools/lsp_tools.py:459-479`).
- Dry-run bypass: short-circuit is name-based (`tool_execution_pipeline.py:114`); `"lsp"` is in neither `WRITE_TOOLS_REQUIRING_READ` nor `_EXEC_SIDE_EFFECT_TOOLS` (`constants.py:20-37, 54-69`) → real disk writes in dry-run.
- Name-keyed guard sets (`WRITE_TOOL_NAMES` `constants.py:87`, `plan_mode.BLOCKED_TOOLS` `src/core/orchestration/plan_mode.py:26`, `WRITE_TOOLS_REQUIRING_READ` `constants.py:33`) all list the never-dispatched name `lsp_rename`; `constants.py:186` lists `"lsp"` under IDEMPOTENT "pure reads". SPEC.md:94 requires the 7-step guardrail chain for `lsp_rename`.
- No enforced preimage: snapshot fires only on `"write" in side_effects or name in WRITE_TOOL_NAMES` (`preflight.py:373`) — false for `lsp`; internal fallback swallows failure (`lsp_tools.py:374-379`) vs. the enforced contract at `preflight.py:387-393` and SPEC.md:76.
- Aggravator: per-file failures swallowed, half-applied rename returned as `ok(...)` (`lsp_tools.py:410-418`).
- Mitigating (containment holds): `_validate_lsp_path(for_write=True)` (`:313`), per-edit workdir containment (`:338`), per-file `_pre_write_check` RBW (`:352-356`), change_log record (`:401-407`). Writes cannot escape the workdir; the *mode guarantees and recovery guarantee* are bypassed.
- **Fix:** split rename into a separately registered `lsp_rename` tool (`WRITE_FILE`, `side_effects=["write"]`) — matches SPEC.md:94 and every existing guard-set name — or make classification action-aware; route preimages through fail-closed `capture_preimages`; surface per-file failures in the receipt.

### FU23-H6 — High — `append_to_snapshot` returns success after swallowing persistence failure; rollback journal can silently diverge from disk (defect, verified; static analysis, `T:`)

- In-memory journal mutated first (`src/core/orchestration/rollback_manager.py:881-922`); all three persistence tiers can fail, outer handlers log a warning only, `return True` unconditional (`:1032-1043`). Contrast: `capture_preimages` fails closed (`:764-766`) but its metadata re-persist at `:769` ignores the return.
- `_load_snapshot_data` returns `(None, {})` for both corrupt and missing journals (`:294-301`) — restore cannot distinguish "never captured" from "capture lost" → silent no-rollback after a crash. No `*.tmp` sweep (`cleanup_old_snapshots` globs only `*.json`, ~`:1080`).
- Windows-realistic triggers (AV locks, disk full, permission denial) make this a data-loss-with-green-signal path.
- **Fix:** return `False`/raise on persistence failure; differentiate corrupt vs missing; drop or fsync+replace the non-atomic tier; sweep `*.tmp` at startup. Distinct from DP-6 residual (delete-vs-settlement race).

## 5. Major Missing Capabilities

- **Plan-mode subsystem is dormant, not wired:** `PlanMode.enable()` is called only from tests (`tests/unit/test_plan_checkpoint_sync.py:58-59`); no CLI/config enable path exists. Consequences recorded under FU23-M2 (latent hang), FU23-L1 (dead preview gate), and the dead `goal`/`current_plan` re-injection guards (`loop_guards.py:175-200`; `state["goal"]` has no producer in `src`).
- **Delegation-permission enforcement is inert** (FU23-M1): per-agent `allowed_tools` restrictions would silently not apply if delegation were reintroduced.
- **Provider error taxonomy missing** (FU23-M5): no transient/permanent classification at the provider boundary despite an existing vocabulary (`sqlite_session_store.py:515-518`).
- AU-5 done-mark verified **accurate** (encoding/spawn fix at `ticket_loop.py:276-310`, spawn-env tests at `tests/unit/test_ticket_loop_driver.py:363-422`); its "E2E-validated" claim is not statically verifiable — noted, not counted.

## 6. Workflow Reliability Issues

### FU23-H2 — High — budget exhaustion settles as `completed`, exit 0 (defect, verified; static analysis, `T:`; 7-hop trace)

1. Budget breaks set only a local flag (`frontier_loop_node.py:308-315`, duplicate `:562-564`; `turn_budget_exhausted` `:580-585`).
2. Recover branch cannot catch it (`frontier_completion.py:455`).
3. `mod_files` branch evaluated first (`:480-481`); the budget→failed branch (`:484-488`) is unreachable when files were modified.
4. Flag never persisted to graph state — no downstream node can recover the signal.
5. Success propagation: `verification_node.py:568-570`, `finalize_node.py:280-283`.
6. `classify_terminal_outcome` returns success (`task_receipt.py:35, 303-382, 371-376`); `headless_stream.py:47-58` → **exit code 0**. The unattended ticket loop treats it as done and advances.
- Test gap: `tests/unit/test_frontier_loop_node.py:401-407` asserts only the counter, never the final status.
- **Fix:** evaluate `budget_exhausted or turn_budget_exhausted` before `elif mod_files:`, or persist the signal into `run_state` + error code so receipt/exit fail closed; regression test asserting `failed` when budget exhausts with modified files. Distinct from AU-9 (opposite direction).

### FU23-M2 — Medium (latent) — plan-approval gate has no deadline; unattended hang if plan mode is ever enabled (defect, verified; static analysis, `T:`)

- `wait_for_plan_approval_impl` polls with only cancel-event escapes, no timeout (`src/core/orchestration/task_lifecycle.py:392-415`); approval node awaits it with entry-only cancel check (`approval_node.py:61, 101-111`); no outer `asyncio.wait_for` in `headless_runner.py`/`main.py`. Contrast: reachable AsyncGate denies after 120 s (`permissions.py:60`). Reachability gated by dormant plan mode (see §5). Secondary: if ever reachable, `approval_node.py:121/143` overwrite `errors` without carry-over, unlike every reachable writer.
- **Fix:** bound the wait in non-interactive contexts (deny after N seconds), or gate enablement on an interactive approver; wire or delete the dead `goal`/`current_plan` guards.

### FU23-M8 — Medium — ticket-loop reports false success (exit 0) if the todo artifact is lost/corrupted mid-loop (defect, verified; static analysis, `T:`)

- `_load_todo_json` swallows every failure into `[]` (`src/tools/todo_tools.py:93-112`); `manage_todo("next")` on empty returns `next_step: None` (`:781-786`) → loop breaks (`src/cli/ticket_loop.py:363-365`); `remaining` recomputes from the same failing read (`:420-429`) → "all tickets completed." + exit 0. For an unattended driver whose exit code is the automation contract, this is silent false success.
- **Fix:** distinguish "unreadable/corrupt" from "empty because done"; treat a vanished artifact mid-loop as failure (exit 1, or replan if `--goal-file`).

### FU23-M9 — Medium — `subprocess.TimeoutExpired` uncaught in the ticket-loop driver; attempt already persisted; Windows grandchildren orphaned (defect, verified; static analysis, `T:`)

- `_default_spawn` has no timeout handling (`ticket_loop.py:295-311`); attempt persisted before spawn (`:406-409`); dispatch does not wrap (`src/main.py:287-290`). A hung child → raw traceback + exit 1 with the attempt already counted; on Windows only the direct child is killed.
- **Fix:** catch `TimeoutExpired` at the call site, count as failed attempt; process-tree kill (`taskkill /T /F` or job object).

## 7. Tool System Weaknesses

### FU23-M13 — Medium — class of undecorated/unregistered tool functions still referenced by name in security guards, permission tables, and allowlists (defect, verified; static analysis, `T:`)

- Only `__tool_meta__`-decorated callables register (`_registry.py:294-332`); no `TOOL_ALIASES` entries (`constants.py:213-248`). Group A (5 functions, internally defended but unreachable): `rename_file` (`_file_io.py:773`), `list_dir` (`_glob_and_list.py:57`), `read_file_chunk` (`:87`), `read_file_bytes` (`:406`), `tail_log_file` (`:253`) — referenced across `constants.py`, `tools_config.py`, `runtime_policy.py`, `plan_mode.py`, `post_hooks.py`, etc. Group B (4): `find_references` (`repo_read_tools.py:237`), `repo_overview` (`:97`), `summarize_structure` (`system_tools.py:335`), `analyze_repository` (`_repo_analyzer.py:28`) — zero production call sites (Group B's `find_references` is reachable only via the already-reported SEC23-L9 direct-import channel).
- Impact: guard sets enumerate names no dispatch path can produce (false assurance); the only model-callable rename path is the misclassified `lsp` one (FU23-H1); tests manually register functions production lacks (`tests/integration/test_audit_2026_12_10_remediation.py:74-118`) → regression coverage gives false confidence.
- **Fix:** one truth per function (decorate+register or delete config); CI consistency check that every name in `WRITE_TOOLS_REQUIRING_READ`/`WRITE_TOOL_NAMES`/`MODIFYING_TOOLS`/`TOOL_PERMISSIONS`/`IDEMPOTENT_TOOLS` is registered or aliased.

### FU23-L16 — Low — dead tool config + one latent unconstrained path (defect, verified; static analysis, `T:`)

- `ast_rename`: no definition exists anywhere in `src`, yet listed at `constants.py:32`, `loop_guards.py:38`, `plan_mode.py:25`, `runtime_policy.py:53,73`. `run_tests` (`verification_tools.py:83`): undecorated, never registered, ~15 dead config sites. `run_js_tests` (`_verification_formatters.py:60`): internal-only call (`verification_node.py:272`). **`format_file` (`_verification_formatters.py:241`): zero path confinement** (raw `Path(path)`, no `check_file_safety`/`safe_resolve`) — unreachable today but listed in `constants.py:34,88` and `tools_config.py:99`; if ever wired as-is it is an unconstrained write path. Add confinement now.

### FU23-L17 — Low — direct registered-tool-fn call bypassing the execution pipeline (defect, verified; static analysis, `T:`)

- `task_lifecycle.py:145-147` calls `manage_todo(action="clear")` directly instead of through `Orchestrator.execute_tool()`; analogous driver-loop calls at `ticket_loop.py:363, 375, 387`. Internal lifecycle cleanup with `unlink` fallback (`:149-159`), not model-controlled — judgment-call severity; route through the pipeline or document an explicit exemption.

## 8. Repository Awareness Gaps

No new findings. Clean-verified (`T:`, static): repo-read tools apply lexical + resolved double `check_file_safety` plus secret-path blocking; `read_file_bytes` secret scan fails closed across UTF-8/Latin-1/UTF-16 (`_glob_and_list.py:451-481`); `find_symbol` skips symlinks/secrets in AST fallback (`repo_read_tools.py:210-214`); `model_discovery.py` sanitize/TTL/never-rewrite claims verified against README.md:150-152 and ARCHITECTURE.md:280-288.

## 9. Memory System Evaluation

### FU23-H3 — High — cross-session contamination via `"unknown"`/`"default"` session-id fallbacks (defect, verified; static analysis, `T:`)

Three fallback vocabularies for one concept: `_resolve_session_id` → `"unknown"` (`src/core/orchestration/durable_step_state.py:32-39`); `SessionStore.__getattr__` rewrites falsy ids to `"unknown"` (`src/core/memory/session_store.py:184-189`); `token_budget.py:136` → `"default"`; ~20 more normalization sites in `sqlite_session_store.py` (e.g. `:215, 434, 529, 559, 568`) and `sqlite_store_collaborators.py:100`. Runners set the id (`headless_runner.py:198-222`, `task_lifecycle.py:39`) but subagent/TUI/embedder paths are not guaranteed → concurrent sessions share durable state and token accounting; one session's compaction triggers computed from another's usage. Distinct from SEC23-H2 (injection vs keying).
**Fix:** raise on missing session id at the durable-state boundary (fail closed per AGENTS.md), or per-process random UUID fallback logged at WARNING; unify the three vocabularies into one resolver.

### FU23-H4 — High — frozen memory snapshot never refreshed; `reload()` has zero production callers (defect, verified; static analysis, `T:`)

`_loaded` short-circuit (`src/core/memory/frozen_snapshot.py:59-61`); process-wide singleton (`:152-162`); `get_memory_for_prompt()` lazy-loads once (`:175-185`); grep confirms no production caller of `reload()` (`:141-148`). In long-lived processes the first-session snapshot is reused for the process lifetime: new memory never reaches the prompt, deleted memory keeps being injected.
**Fix:** call `reload()` at each task/session start, or key the cache by session id with mtime check.

### FU23-H5 — High — unbounded dynamic prompt blocks can silently zero the entire conversation budget (defect, verified; static analysis, `T:`)

Injection blocks gated only by *minimum* char counts, no max/truncation (`src/core/context/prompt_blocks.py:44-78`, esp. `:58`); unbounded concatenation (`context_prompt_sections_mixin.py:318-390`); no truncation of `full_system` (`context_builder.py:647-651`; helpers at `:717-725` not applied); `conversation_quota = max(0, max_tokens - system_tokens)` (`:680-684`) → quota 0 drops the **entire history** silently (`message_assembly.py:113-134`), no warning, no compaction trigger.
**Fix:** per-block max via existing `token_truncation.py` helpers; reserve a minimum conversation quota (trim system blocks first); WARNING when quota hits 0.

### FU23-M3 — Medium — MessageManager can drop the system prompt; `tool_calls` never counted (defect, verified; static analysis, `T:`)

System message dropped when it alone exceeds `max_tokens` (`message_manager.py:165-172`); `_total_tokens` counts only `content` (`:119-125`) → assistant tool-call turns undercounted, window overflows real provider usage before truncation fires. Mitigations verified: tool_call/tool_result pairing protected by cascading drops (`:185-211`) + orphan stripping (`message_assembly.py:75-85`) + accurate assembly-path re-truncation (`:113-134`).
**Fix:** system message never-droppable (hard-fail or compact); include `tool_calls` serialization in `_total_tokens`.

### FU23-M6 — Medium — auto-promoted "mistakes" unvalidated, undeduplicated, age-free, re-injected as trusted guidance (defect, verified; static analysis, `T:`)

Any non-transient error auto-promoted to the `mistakes` table, failures swallowed (`sqlite_session_store.py:544-553`); cross-session BM25 search with no recency filter (`:634-673`); no freshness gating at injection (`context_memory_mixin.py`). `error_message` originates from untrusted tool output/provider responses and is only secret-redacted, not injection-scanned (contrast `frozen_snapshot.py:86`) — a mild prompt-injection persistence vector.
**Fix:** `scan_memory_content`-style scanning on promotion; per-session cap + recency/decay filter; dedupe by (error_type, summary hash).

### FU23-L2 — Low — schema bootstrap swallows failures; writer PRAGMAs unwrapped (defect, verified; static analysis, `T:`)

`ensure_tables` catches all exceptions (`sqlite_store_collaborators.py:247-248`) → later writes die with opaque "no such table"; writer `PRAGMA journal_mode=WAL`/`busy_timeout` (`:156-157`) unwrapped while reader PRAGMAs are (`:126-133`). **Fix:** propagate (or degraded-mode flag); wrap writer PRAGMAs.

### FU23-L3 — Low — mixed monotonic clocks in circuit-breaker probe logic (code smell, impact **unverified**; static analysis, `T:`)

`time.perf_counter()` (`circuit_breaker.py:72`) vs `time.monotonic()` (`:79`) in the same probe-claim logic; typically shares one underlying clock on CPython, latent cross-platform hygiene issue. **Fix:** standardize on `time.monotonic()`.

## 10. Evaluation and Testing Gaps

### FU23-LM2 — Low-Medium — flaky TUI journey tests fail under full-suite load (defect, verified; **executed test**, `T:`)

Full offline suite on `T:`: 5450 passed / **1 failed** / 64 skipped (baseline 5451/64). Failure is `test_tui_session_journeys` / `test_tui_user_journeys` — fixed short timeouts (`tests/e2e/test_tui_session_journeys.py:59`, `tests/e2e/test_tui_user_journeys.py:267`) lose to full-suite load; passes in isolation. **Fix:** generous timeouts or event-driven waits; this is the only suite delta vs baseline.

### FU23-L12 — Low — no dedicated tests for `provider_schema` normalize/serialize/merge semantics (defect, verified; static analysis, `T:`)

`load_providers_file` used only incidentally in 5 adapter tests; no direct tests for `normalize_providers_payload` (nested shape, both legacy rejections at `provider_schema.py:173-179, 187-192`, bare-dict path `:180-185`), `serialize_providers_payload` round-trip, `merge_provider_entry`, graceful loaders. The module is the single fail-closed boundary for `providers.json` — a regression silently empties the provider list with no alarm. **Fix:** add `tests/unit/test_provider_schema.py`.

### FU23-L18 — Low — pipeline ≤400 LOC ratchet not test-enforced (defect, verified; static analysis, `T:`)

AGENTS.md mandates pipeline modules ≤400 LOC; `tests/unit/test_module_sizes.py` only guards nodes ≤600 (`:41`) and repo ≤800/legacy (`:51`). Currently green (max exactly 400, `permissions.py`) but the ratchet can silently regress. **Fix:** add a pipeline-dir limit or pin pipeline files into `_LEGACY_FILE_CEILINGS` at 400.

### FU23-L14 — Low — bench selftest docstring promises an empty-workspace assertion never performed (defect, verified; static analysis, `T:`)

`scripts/bench_agent_faceoff_selftest.py:3-4` vs `:125-140`: never scores an empty workspace; a grader regression making empty workspaces score >0 would go uncaught. **Fix:** implement the check or correct the docstring.

## 11. Usability Problems

### FU23-M11 — Medium — `collect_providers_payload` raw parse breaks its documented "empty list when unavailable" contract (defect, verified; static analysis, `T:`)

Docstring promise vs raw `json.loads(cfg_path.read_text(...))` (`tui/tui_src/ui/_provider_payload.py:43-44, 51-53`); `_find_providers_config` returns `None` only for missing files — malformed/undecodable raises out. Live impact currently latent (caller guard at `_bridge_provider.py:52-57`), but the module is newly allowlisted at the TUI boundary (`tests/unit/test_tui_boundary_guard.py:26`) and the correct helpers already exist in the same family (`provider_schema.py:196-225`). **Fix:** use `load_providers_file`.

### FU23-M12 — Medium — bundled `providers.json` declares an `"openai"` type that can never load (defect, verified; static analysis, `T:`)

`src/config/providers.json:252-264` declares `"type": "openai"`; no `openai_adapter.py` exists; `resolve_adapter_class` (`src/core/inference/provider_loading.py:20-38`) can never resolve it and `_build_adapter_for_provider` silently returns `None` (`src/core/inference/provider_manager.py:377-382`, no type aliasing). A configured provider silently provides nothing. **Fix:** alias `openai` → OpenAI-compatible adapter class, or remove/annotate the entry with an explicit error.

### FU23-L5 — Low — `eval swebench --source <bad path>` emits a raw traceback instead of exit 2 (defect, verified; **reproduced read-only**, `T:`)

`src/core/evaluation/cli.py:444` unhandled; `swebench.py:151-152` raises `ValueError`; module docstring (`cli.py:16-17`) promises exit 2 and siblings handle it cleanly (`cli.py:343-345, 537-542, 570-576`); `_parse_jsonl` (`swebench.py:126`) lets `JSONDecodeError` escape. **Fix:** wrap with `except (ValueError, OSError, json.JSONDecodeError)` → stderr + exit 2.

### FU23-L8 — Low — `--max-blocks 0` parsed as `max(0, ...)` but enforced as `max(1, ...)` (defect, verified; static analysis, `T:`)

`ticket_loop.py:329` vs `:378, 390`: operator intent silently rewritten, no warning. **Fix:** reject 0 at parse time or drop the floor and document.

### FU23-L15 — Low — README adapter list omits the newly-added `basalt` provider (defect, verified; static analysis + git diff, `T:`)

README.md:39-41 enumerates adapters without basalt, while the dirty tree adds `basalt_adapter.py` + a `providers.json` entry (`:24-42`). AGENTS.md requires README updates on configuration changes. "include" makes it technically non-exhaustive; basalt is documented in `docs/measurements/2026-12-22-basalt-tool-evaluation.md`. **Fix:** add basalt to the sentence.

### FU23-L7 — Low — completion re-check is index-based; a child that rewrites/reorders the artifact checks the wrong ticket (defect, verified mechanism; likelihood **unverified**; static analysis, `T:`)

`ticket_loop.py:413-414` uses the index captured at selection (`:366`) while `ticket_id` is stable (`_todo_tickets.py:122-123, 151-153`) and already computed (`:368`). Unattended planning runs make artifact mutation realistic. **Fix:** re-identify by `ticket_id`, fall back to index only when no id exists.

## 12. Performance Bottlenecks

No performance defect found (clean-verified, `T:`, static): static-prompt cache, mtime-cached file reads, `lru_cache`'d tiktoken encoders (`src/core/inference/tokenizer.py:25-33`); wave concurrency safe (`execute_raw_tool` contains exceptions; per-tier parallel-read caps; dedup cache invalidated on mutating tools; snapshot bounded at 2500 files); no O(n²) defect in prompt assembly. The only observation is FU23-L4 below.

### FU23-L4 — Low — `MessageBusMetrics` measured but never exposed (defect, verified; static analysis, `T:`)

Counters collected on every publish (`src/core/messaging/bus.py:85, 698, 704`; `metrics.py:18`) with zero product consumers — only tests read them. Ready-made diagnostic (bus overhead per parallel tool wave) misses every `doctor`/telemetry surface. **Fix:** surface via `codingagent doctor` (`doctor_cmd.py:745`) or remove the collection.

## 13. Over-Engineered Components

### FU23-M1 — Medium — dead active-agent / delegated-agent permission enforcement chain (defect, verified; static analysis, `T:`)

`_ACTIVE_AGENT_CTX` (`src/core/orchestration/pipeline/permissions.py:62-63`) is never `.set()` anywhere in `src/` or `tui/` (exhaustive grep; only imports/re-exports and `.get()` reads); `orchestrator.active_agent` never assigned. Permanent no-op branches: `preflight.py:193-201` (allowed_tools denial), `permissions.py:215-219` (merged-policy), `runtime_policy.py:578-584` (per-tool check). `AgentDefinition.is_tool_permitted`/`get_merged_policy` (`agent_types.py:38, 46`) reachable only from these. Corroboration: `PermissionKind.DELEGATE` (`_tool.py:64, 79`) used by no registered tool (`subagent_tools.py` gone); stale refs at `tool_constants.py:191`, `runtime_policy.py:553, 564`; `get_agent_or_default` test-only; `permission_policy.py:31-33` docstring stale. No current exploit (role-based enforcement in `runtime_policy.py` is live), but re-introduced delegation would silently drop `allowed_tools` restrictions.
**Fix:** delete the dead chain or wire the ContextVar at delegated-agent spawn.

### FU23-L1 — Low — preview/user-input approval gate is dead code but fails closed (defect, verified; static analysis, `T:`)

`pending_preview_id`, `preview_confirmed`, `awaiting_user_input=True` have no producers; `_wait_for_user` falls back to the "No approval pending" path with `approved=False` → run cancelled (`approval_node.py:81-85`). Failure mode is cancellation (fail closed), but the dead code gives a false impression of a wired feature. **Fix:** delete or wire.

### FU23-L9 — Low — `_save_ledger` fixed `.tmp` name, no lock; concurrent drivers can corrupt the ledger and silently reset the attempt budget (defect, verified; static analysis, `T:`)

`ticket_loop.py:188-192` writes the same `ticket_loop_ledger.tmp`; `_load_ledger` (`:177-185`) swallows corruption into a fresh ledger. The todo artifact is lock-protected (`todo_tools.py:88-90`); the ledger is not; contrast `write_goal_sidecar` (`_todo_tickets.py:49`, correct `mkstemp`). **Fix:** `mkstemp` in the context dir or hold `.todo.lock` around read-modify-write.

### FU23-L6 — Low — SWE-bench working-dir alignment failures invisible (defect, verified; static analysis, `T:`)

Three nested `except Exception: pass` in `_ensure_working_dir` (`swebench.py:578-601`): misalignment grades the wrong directory with no harness-failure indication. **Fix:** `logger.warning` minimum; ideally an error result distinguishing harness misconfiguration.

### FU23-L10 — Low — `normalize_ticket_step` coerces non-string list entries, making the schema type check dead (defect, verified; static analysis, `T:`)

`str(v).strip()` at `_todo_tickets.py:161` vs the unreachable `isinstance(cmd, str)` branch at `:214-216`; docstring (`:185-193`) promises validation. Security impact limited (downstream allowlist derivation fails closed) — schema-strictness defect. **Fix:** reject non-`str` entries or preserve raw values.

### FU23-L11 — Low — `provider_schema` bare-dict path returns an un-flattened shallow copy, violating the flat snake_case contract (defect, verified; static analysis, `T:`)

`provider_schema.py:180-185`: `dict(raw)` without `_flatten_options`/camelCase conversion, unlike the canonical `nested_to_entry` path (`:130-142`). Downstream `_provider_payload.py:84` reads `base_url` → silently `""`. Also resolves **D2**: ARCHITECTURE.md:268-270's "internal consumers stay flat snake_case" claim is accurate for the canonical path only; once this is fixed, no doc change is needed. **Fix:** route bare dicts through `nested_to_entry`.

### FU23-L13 — Low — `manage_todo("next")` silently satisfies out-of-range `depends_on` and negative-indexes wrong steps (defect, verified; static analysis, `T:`)

`todo_tools.py:792-797`: out-of-range positive deps filtered out (treated satisfied); negative deps index from the end. Fail-open on malformed data; mitigated by create-time validation (`:440-502`, Kahn sort) — reachable only via hand-edited artifacts. **Fix:** treat out-of-range/negative as unsatisfied.

### FU23-M4 — Medium — `save_snapshot` logs success and returns a path even when every write tier failed (defect, verified; static analysis, `T:`)

Swallow wraps the entire save; success log + `return snapshot_file` unconditional (`src/core/orchestration/session_lifecycle.py:378-385`); final fallback non-atomic (`:349-353`). Recovery callers treat the path as "recoverable snapshot exists" → silently unrecoverable session after a crash. Distinct from DP-6. **Fix:** return `None`/raise on total failure; reuse `atomic_write_json` semantics (`session_snapshot.py:90-94` demonstrates correct fail-closed behavior).

### FU23-M5 — Medium — no error classification anywhere in the inference retry/fallback path (defect, verified; static analysis, `T:`)

`record_failure()` for **any** error result (`call_postprocess.py:108-120`, generic shape check `:33-39`; `provider_fallback.py:281, 316`; `circuit_breaker.py:111-118`). A permanent config error (401/400/quota) opens the breaker and exhausts fallback chains exactly like a transient timeout. Classification vocabulary exists but is unwired (`sqlite_session_store.py:515-518`, mistake-promotion only). **Fix:** error taxonomy at the provider boundary; only transient counts toward the breaker; permanent-config aborts the chain.

### FU23-M7 — Medium — post-tool persistence and event failures silently swallowed (defect, verified; static analysis, `T:`)

Six bare `except Exception: pass` in `src/core/orchestration/pipeline/post_hooks.py`: `:293-296` (ToolInvoked publish), **`:321-322` (execution-trace append)**, `:344-345`, `:362-363`, **`:371-372` (session-store `add_tool_call`)**, `:376-377` (`_sync_session_state`). Run continues reporting health while audit/trace evidence is lost — inconsistent with `:305-306` which does log `change_log` failures. **Fix:** WARNING logging on the trace/persistence paths; ideally a failure counter via bus metrics.

### FU23-LM1 — Low-Medium — headless teardown swallows `orch.close()` failure (defect, verified; static analysis, `T:`)

`src/cli/headless_runner.py:406-410` (and `:376-394` provider-override restore): `close()` flushes session store/trace/state; failure means final state never persisted yet the process exits with the run's exit code and zero signal; receipt built from an incompletely-flushed orchestrator. **Fix:** log; include the exception in receipt diagnostics.

## PASS/FAIL check table (rules 3–4)

| # | Check | Result | Reason | Evidence type & location | Artifact |
|---|---|---|---|---|---|
| 1 | Offline suite green vs baseline | FAIL | defect (flaky test, FU23-LM2; no deterministic regression) | executed test: full-suite command above → 5450/1/64 | `T:` |
| 2 | Operator mode contracts enforced (read_only/dry-run) | FAIL | defect (FU23-H1) | static: `tools_config.py:107`, `permissions.py:129-132`, `lsp_tools.py:452-486` | `T:` |
| 3 | Terminal status truthful on budget exhaustion | FAIL | defect (FU23-H2) | static: `frontier_completion.py:480-488`, `task_receipt.py:371-376`, `headless_stream.py:47-58` | `T:` |
| 4 | Rollback preimage guaranteed before tracked write | FAIL | defect (FU23-H1, FU23-H6) | static: `preflight.py:373, 387-393`, `rollback_manager.py:1032-1043` | `T:` |
| 5 | Session isolation (no shared-state fallbacks) | FAIL | defect (FU23-H3) | static: `durable_step_state.py:32-39`, `session_store.py:184-189`, `token_budget.py:136` | `T:` |
| 6 | Memory freshness in long-lived processes | FAIL | defect (FU23-H4) | static: `frozen_snapshot.py:59-61, 141-185` | `T:` |
| 7 | Conversation quota floor / system-prompt ceiling | FAIL | defect (FU23-H5) | static: `context_builder.py:647-651, 680-684` | `T:` |
| 8 | Loop/cancellation/state-threading bounds | PASS | — | static: `frontier_loop_node.py:217-315`, `canonical_routing.py:20-139`, clean list §2 | `T:` |
| 9 | Verification flow cannot be silently downgraded | PASS | — | static: `verification_node.py:429-528`, `validation_authority.py:297-402` | `T:` |
| 10 | Path confinement for model-facing writes | PASS | — | static: clean list §4/§7 (tool sweep) | `T:` |
| 11 | SQLite integrity/concurrency | PASS | — | static: `sqlite_store_collaborators.py:126-157`, `sqlite_session_store.py:284-293` | `T:` |
| 12 | Ticket-loop exit-code contract | FAIL | defect (FU23-M8, FU23-M9) | static: `ticket_loop.py:295-311, 363-365, 406-429` | `T:` |
| 13 | Provider config loadable end-to-end | FAIL | defect (FU23-M12, FU23-M11) | static: `providers.json:252-264`, `provider_loading.py:20-38`, `_provider_payload.py:43-53` | `T:` |
| 14 | Docs vs live code (README/ARCHITECTURE/SPEC/TASKLIST) | FAIL | defect (FU23-L15, FU23-L11/D2) | static: README.md:39-41, ARCHITECTURE.md:268-270 | `T:` |
| 15 | AU-5 done-mark accuracy | PASS | — | static: `ticket_loop.py:276-310`, `test_ticket_loop_driver.py:363-422`; E2E claim not statically verifiable → noted | `T:` |
| 16 | Module-size ratchets currently green | PASS | — | static: pipeline max exactly 400; enforcement gap recorded as FU23-L18 | `T:` |
| 17 | Live-provider behavior | FAIL | blocked (no live runs performed; markers excluded by audit scope) | n/a | n/a |

## Prioritized fix list (dependency-ordered, merged with the in-flight roadmap)

**Phase 1 — Critical stability (do first; AU-13/AU-14 patches already designed and approved in `session-plan-2026-12-23.md`):**
1. AU-13 (SEC23-H1) + AU-14 (SEC23-H2) — approved designs, exact diffs presented before editing. *Prereq: none. Complexity: M. Impact: sandbox honesty + state-file injection.*
2. **FU23-H1** lsp rename split (`lsp_rename` tool, write classification, fail-closed preimages, honest receipt). *Prereq: none. Complexity: M. Impact: restores read_only/dry-run/DP-7 contracts.*
3. **FU23-H2** budget-exhaustion branch ordering + persisted signal + regression test. *Prereq: none. Complexity: S. Impact: exit-code truthfulness for unattended runs.*
4. **FU23-H6** `append_to_snapshot` fail-closed + corrupt-vs-missing differentiation. *Prereq: none. Complexity: M. Impact: rollback guarantee real.*
5. **FU23-M8 + FU23-M9** ticket-loop false-success and TimeoutExpired. *Prereq: none (same file pair). Complexity: S. Impact: unattended driver contract.*

**Phase 2 — Robustness:**
6. **FU23-H3** session-id fail-closed resolver (unify three vocabularies). *Prereq: none. Complexity: M.*
7. **FU23-H4** snapshot refresh at session start. *Prereq: FU23-H3 (keying) preferred first. Complexity: S.*
8. **FU23-H5** prompt-block ceilings + conversation-quota floor. *Complexity: M.*
9. **FU23-M7** post_hooks persistence logging. *Complexity: S.*
10. **FU23-M4** save_snapshot fail-closed. *Complexity: S.*
11. **FU23-M3** MessageManager system-prompt/tool_calls. *Complexity: S.*
12. **FU23-M2** plan-gate deadline or dormancy decision. *Complexity: S.*
13. **FU23-M10** repair-regex range. *Complexity: S.*
14. **FU23-M5** provider error taxonomy. *Complexity: M.*
15. SEC23-M4–M7 then M1/M2/M3 per the existing roadmap (`2026-12-23-full-security-audit.md` §14), unchanged.

**Phase 3 — Capability/hygiene:** FU23-M1 (delete or wire delegation chain), FU23-M11, FU23-M12, FU23-M13 (+CI name-consistency check), FU23-M6, FU23-L16, FU23-L17, FU23-L11, FU23-LM1, FU23-LM2, FU23-L1…L15 as scheduling allows.

**Phase 4 — Advanced:** wire-or-delete the plan subsystem (`goal`/`current_plan` producers), expose bus metrics, `provider_schema` test suite expansion.

## Mock limitations and live-provider results (rule 5)

- **No mocks were used.** Every sweep is static analysis of `T:` plus one executed offline suite run and one read-only CLI reproduction (FU23-L5). "Verified" throughout means *verified by reading the code path end-to-end*, not runtime observation.
- The offline suite with provider markers excluded proves test-harness logic, not model competence, real token/VRAM use, or provider latency. Permission-mode tests prove configured policy routing, not real OS sandbox enforcement (see also the AU-13 accepted consequence: on Windows native without WSL bwrap, `sandbox_enforces_fs_and_network()` is False and bash debt never clears — honest fail-closed behavior until DP-11).
- **No live provider runs were performed** (rule 3.5): reported as `blocked` in the check table; no repository mutation occurred during the audit.

## Changed vs documented (rule 7.6)

**Changed in this audit session: nothing.** No file in the repository was created, modified, or deleted; no commits, no pushes; the working tree, `main`, and `stash@{0}` are untouched. This report and the sweep evidence files under `%TEMP%\opencode\sweeps\` are the only audit outputs. **Documented only (pending):** the FU23 findings themselves; the AU-13/AU-14 patch designs remain designs until their exact diffs are presented and approved; the `docs/TASKLIST.md` AU-13–20 re-addition is still pending per the session plan.

---

## Remediation status (appended 2026-12-23; findings text above untouched)

Roadmap scope of this section: **FU23-H1, FU23-H2, FU23-H6, FU23-M8,
FU23-M9** (Phase 1 + the ticket-loop pair). Everything else (FU23-M2/M3/
M4/M5/M10–M13, FU23-L*, FU23-LM*, Phase 3/4 items) remains open per the
fix list above. Implementation landed on `main` as **uncommitted
working-tree changes** (no commits, no pushes; `stash@{0}` intact). Per
the mapping at :269-270, AU-13 (= SEC23-H1) and AU-14 (= SEC23-H2) were
implemented together in roadmap step T1; their remediation is documented
in `2026-12-23-full-security-audit.md` §"Remediation status" and is not
repeated here.

| Finding | Status | Primary source evidence | Regression tests |
| --- | --- | --- | --- |
| FU23-H1 | Fixed | `src/tools/lsp_tools.py:300,375,485,508,518,527,591,628`; `src/tools/tools_config.py:105`; `src/config/toolsets/frontier-flat.yaml:19` | `tests/unit/test_lsp_tools.py:414,450,485,514`; plus `test_mutating_tool_guardrails.py`, `test_registry_builder.py`, `test_tool_permission_kind_explicit.py`, `test_unified_tools_and_gating.py` |
| FU23-H2 | Fixed | `src/core/orchestration/graph/nodes/frontier_exit.py:107-111,121,130`; wired via `frontier_loop_node.py:29` | `tests/unit/test_frontier_exit.py:50,63,74` (file total 10) |
| FU23-H6 | Fixed | `src/core/orchestration/rollback_manager.py:65-66,308-309,389,484,606,794,850-879` | `tests/unit/test_rollback_journal_failclosed.py` (9) |
| FU23-M8 | Fixed | `src/tools/_todo_tickets.py:67,70` (`TODO_ARTIFACT_CORRUPT`, `load_todo_json_strict`); `src/cli/ticket_loop.py:274-277` | `tests/unit/test_todo_tickets.py` (28); `tests/unit/test_ticket_loop_driver.py:444-477,489,507,515,534,552,569` |
| FU23-M9 | Fixed | `src/cli/ticket_loop.py:265-270` (TimeoutExpired as failed attempt), `:320-337` (`taskkill /PID /T /F` tree kill), `:345` (`_default_spawn(cmd, cwd, timeout)`) | `tests/unit/test_ticket_loop_driver.py:590,614,633,664,678` |

### Per-finding remediation notes

- **FU23-H1 — `lsp(action="rename")` read-only bypass.** `lsp_rename` is
  now a first-class mutating tool with its own `@tool` registration:
  `side_effects=["write"]` (`lsp_tools.py:508`), `PermissionLevel.PROMPT`
  (`tools_config.py:105`), exposed in `frontier-flat.yaml:19`. The DP-7
  preimage contract fails closed — no preimages, no writes
  (`:375`); an explore/plan-mode guard blocks mutating LSP tools
  (`:300`); partial application reports an honest `INCOMPLETE` receipt
  (`:485`) and unexpected errors are never degraded into success (`:591`);
  mutating renames are no longer reachable through read-only paths (`:628`).
- **FU23-H2 — budget exhaustion settled as `completed`/exit 0.**
  `frontier_exit.py` now distinguishes a claimed completion (`:107-111`)
  from budget exhaustion: the budget branch is evaluated **before** the
  modified-files branch (`:121`), sets `run_state["budget_exhausted"] =
  True` (`:130`), and settles the run as failed rather than completed.
  `completed_without_tool` still wins over the budget flag; cancellation
  still wins over both (covered by the test file).
- **FU23-H6 — `append_to_snapshot` swallowed persistence failures.**
  `append_to_snapshot` now returns a bool honoring the journal write
  receipt (`rollback_manager.py:850-879`); a corrupt journal is logged as
  corrupt and surfaced, never reported as "never captured" (`:308-309,
  :389, :484`); stale `*.tmp` files from interrupted writes are swept at
  init (`:65-66`); journal writes go through atomic `.tmp` + replace
  (`:606`); metadata association is still persisted but honors the
  receipt (`:794`). Callers that previously received a silent success now
  get `False` and fail closed.
- **FU23-M8 — ticket-loop false success on lost/corrupt artifact.** The
  strict loader `load_todo_json_strict` with `TODO_ARTIFACT_CORRUPT`
  status lives in `src/tools/_todo_tickets.py:67,70` — deliberately **not**
  in `todo_tools.py`, which sits at its 815-LOC legacy ceiling.
  `ticket_loop.py:274-277` judges the artifact strictly at loop entry and
  mid-loop: a corrupt, unreadable, vanished, or non-list artifact aborts
  with a failure exit instead of exiting 0.
- **FU23-M9 — uncaught `TimeoutExpired`; orphaned grandchildren.**
  `ticket_loop.py:265-270` treats `subprocess.TimeoutExpired` as a failed
  attempt (budget accounting preserved); `:320-337` kills the whole
  process tree via `taskkill /PID <pid> /T /F` on Windows; `:345`
  `_default_spawn(cmd, cwd, timeout)` centralizes spawn-with-timeout.

### Verification state

Focused gates ran green with the full offline suite completing at
**5596 passed** (68 skipped, 41 deselected; the single failure was
triaged as a nondeterministic live-provider flake, out of scope). Module-
size ratchets, ruff (E,F,W + isolated F821) and the mypy gate are clean.
This report and the SEC23 report remain **untracked** by design; the
remediation itself lives in the uncommitted working tree.
