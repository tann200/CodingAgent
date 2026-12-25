# Deep Engineering Audit — 2026-12-24 (DE26)

**Auditor:** OpenCode session (unattended; read-only except this report).
**Method:** five parallel read-only domain sweeps (ORCH orchestration/architecture, TOOLS tool-system/code-safety, MEM memory/context/failure-handling, OBS observability/performance/testing/quality-gates, DELTA commit-delta/docs-freshness), each claim line-verified by the lead auditor against the live tree before inclusion; load-bearing claims additionally confirmed with read-only executed probes (newline translation, registry set-difference) and two executed test runs. Evidence-discipline rules 1–7 of `audit-instructions.md` applied. Findings use the `DE26-*` prefix — collision-checked against the FU23-*, SEC23-*, AU-*, DP-*, Nov-16 (ARCH-C*/SEC-H*), Nov-28 (SEC-*/CRIT-*), Nov-29 (L-*), and 2026-12-12 bare H1/M1 inventories. Known findings are excluded from the new count and re-validated where the delta commits claim fixes (status register: Appendix B).

## Artifact freeze (rule 1)

- `B:` = committed baseline at `85771be` on `main` (tracking `origin/main`, no unpushed commits on main).
- `T:` = current working tree — CLEAN, identical to `B:`; re-verified clean after the audit gate run and all read-only probes (runtime artifacts land in gitignored `output/` and `.codingAgent/`).
- Disclosure: local branch `backup/local-win-pre-pull` carries one unique commit `b54706b` (dated 2026-09-10; diverged from main at `5c3c8a0`; 87 files vs merge-base) — a stale September snapshot, NOT contained in HEAD (FU23's containment claim is outdated). `stash@{0}` `local-win-pre-pull-2026-12-04` intact. Neither affects the audited artifact.
- Scope since the FU23 baseline `55cc530`: 15 commits, 311 files, +19,195/−1,726. Chain: `dca135e` (SEC23/FU23 remediation + autonomy + provider schema + measurement; 179 files) → `60b5fef`/`3bc1b60`/`dcc9bfa`/`1d7cbdd`/`00e88c1`/`7661fbe` (DP-10c–h revalidations) → `0c7143a`/`dcfabcb`/`fd38a62`/`5823ed1`/`fb23143`/`15d5e07` (DP-14 slices 1–6) → `0783c00` (evidence) → `85771be` (Basalt provider switch).

## Executed evidence (rule 3)

1. **Full canonical gate on `B:`/`T:`** — `PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -X utf8 scripts/gates.py`:
   - ruff `E,F,W` (src, tests, tui): PASS. ruff-f821 isolated: PASS. ruff scoped `B,ASYNC,S`: PASS.
   - mypy repo-wide: PASS (362 source files, notes only). mypy strict island: PASS (12 files).
   - pytest five offline suites with the CI unit-job filter (`not real_llm and not lmstudio and not ollama and not strata and not basalt and not quarantine`, `--timeout=60`): **5668 passed, 68 skipped, 55 deselected, 3 subtests passed, 762.27 s** — identical to the post-provider-switch baseline; zero deterministic regressions.
   - Gate observation A: `[ERROR] ProviderManager: adapter module import failed for type "openai"` — live corroboration that FU23-M12 remains open (the declared `openai` type cannot load; the provider silently provides nothing).
   - Gate observation B: the unit suite writes `timings.json` (22 KB) into the repo-root `.codingAgent/` (gitignored; tree stays clean) — recorded as an observation in §10, not filed.
2. **Live Basalt provider** (user-authorized this session; the active default at `B:`): `.venv/Scripts/python.exe -X utf8 -m pytest tests/unit/test_basalt_local_provider.py -p no:logging -q --timeout=120 -o addopts=` → **12 passed in 98.25 s** against http://127.0.0.1:8080/v1 (model qwen4-35b-a3b). No repository mutation (temp dirs only).
3. **Read-only executed probes:** newline-translation probe (`io.TextIOWrapper` over `BytesIO`) corroborating DE26-6; registry set-difference probe (`build_registry`) corroborating DE26-7. No probe wrote to the repository.

## 1. Executive Summary

**No Critical findings. 1 High, 2 Medium, 14 Low — 17 new findings**, every one line-verified by the lead auditor. The system has materially improved since FU23: all five Phase-1 remediations (FU23-H1/H2/H6/M8/M9) and the SEC23-H1/H2 + M1–M7 fixes hold under re-tracing; the DP-14 quality-gate infrastructure is coherent (33 pins, `scripts/gates.py` single entry point, gitleaks checksum honest against the official release); and the full offline gate is green with zero drift.

The most consequential new items:

1. **DE26-6 (High)** — `write_file` corrupts CRLF content into `\r\r\n` on Windows: the atomic-write path translates `\n` → `os.linesep` whenever the preview gate is off (the default), while the sibling `_edit_tools._atomic_write` carries the explicit dca135e guard for exactly this bug class. `read_file` serves CRLF content verbatim, `core.autocrlf=true` makes CRLF checkouts the norm on this platform, and no regression test covers the path. Silent content corruption through a core mutating tool.
2. **DE26-7 (Medium)** — the FU23-H1 remediation registered `lsp_rename` as a mutating tool but missed `INVALIDATING_TOOLS`: renames skip read-cache invalidation (stale reads served from cache), skip `debt.record_mutation()` (prior green verification evidence is not invalidated — the evidence-based completion contract can accept stale verification for a mutated workspace), and skip rollback post-state recording.
3. **DE26-10 (Medium)** — the TUI `_RedactingFilter` (the SEC23-M7 fix) redacts only `record.msg` and string args; `logger.exception()` tracebacks and non-string args bypass it, so secret-bearing exception text still reaches `agent.log` and the visible TUI console panel. The regression test constructs every record with `exc_info=None`.
4. **FU23-L18 closed as a mis-audit** — the pipeline ≤400 LOC ratchet *is* test-enforced (`tests/unit/test_registry_and_pipeline.py:61-70`, CWD-robust) and already existed at FU23's baseline; FU23 inspected only `test_module_sizes.py`.
5. FU23 carry-overs: H3/H4/H5 (session isolation, memory freshness, quota floor) remain open and still gate server/long-lived use; L15 materially worsened (Basalt is the active default yet has zero mentions in README/ARCHITECTURE/SPEC).

**Executive decisions:**

- **Supervised local use:** acceptable now — but **fix DE26-6 first**: on Windows (the primary dev platform, `core.autocrlf=true`) any `write_file` rewrite of CRLF content silently corrupts the file, and the diff receipt is computed pre-write, so the corruption is invisible to the operator.
- **Unattended use (ticket loop / headless):** the exit-code truthfulness contract holds (FU23-H2/M8/M9 fixed and re-verified). **Not fully trustworthy until DE26-6 and DE26-7 are fixed** — unattended runs can silently corrupt CRLF files, and rename mutations bypass verification debt.
- **Server / long-lived embedded use:** **not advisable until FU23-H3, FU23-H4, FU23-H5 are fixed** (unchanged from FU23: cross-session id fallbacks, never-refreshed frozen snapshot, quota-zeroing prompt blocks).

## 2. Architecture Strengths

Clean-verified across sweeps (static analysis, `B:`/`T:`; anchors condensed):

- **6-stage loop & routing:** topology wired (`graph/builder.py:55-64`, strict schema validation default-on `:28-35`); all four routers used (`runner.py:149-158` ↔ `canonical_routing.py:20,73,99,129`); recursion bounded (`runner.py:226-240`); cancellation checkpoints at loop top / post-message-build / post-LLM / pre-dispatch / post-dispatch / per-wave / verify+finalize entries (`frontier_loop_node.py:299-302,367-369,400-402,490-499,522-524`; `frontier_turn_helpers.py:294-310`; `verification_node.py:110-112,207-209`; `finalize_node.py:270-277`); recovery-cap parity producer↔routers (`frontier_exit.py:133-138` vs `canonical_routing.py:42-48,114-124`); cumulative turn accounting across graph re-entries (`frontier_loop_node.py:276-277` + `frontier_exit.py:98-99`).
- **FU23-H2 remediation HOLDS:** budget branch precedes recovery (`frontier_exit.py:121,132`) and modified-files (`:157`) branches; persisted signal `run_state["budget_exhausted"]` (`:130`); declared-completion defence (`:107-111`); 10 regression tests in `tests/unit/test_frontier_exit.py`.
- **Terminal envelopes & settlement:** fail-closed status derivation (`inference_loop_responses.py:216-281`); exceptional-run settlement with rollback + quality report + receipt + checkpoint purge (`inference_loop.py:569-581` → `inference_loop_responses.py:404-481`); headless classification honors the receipt outcome (`headless_stream.py:30-58`; V-H3 fixed); receipts redacted+bounded at construction (`task_receipt.py:445-560`).
- **Crash recovery (CP-3.4) is real:** per-node redacted checkpoints enabled by default outside pytest/private (`runner.py:184-217`; `checkpoint_saver.py:60-89,164-173`); rehydration with stale-run/task guards (`inference_loop.py:438-462`; `checkpoint_saver.py:234-241`); purge on all terminal paths (`inference_loop.py:541,564,578`).
- **FU23-H6 fail-closed rollback journal HOLDS end-to-end:** corrupt-vs-missing via `JOURNAL_CORRUPT_KEY` (`rollback_manager.py:307-310`; `_rollback_helpers.py:18-20`); single atomic persist tier (`atomic_write_json` mkstemp+fsync+chmod-before-replace, bounded Windows replace retry, private writes never fall back to in-place truncation — `rollback_manager.py:804-835`; `src/core/io_utils.py:23-46,115-181,155-158`); `append_to_snapshot` honest `False` with in-memory journal rollback (`:901-977`); capture failures block writes at both call sites (`pipeline/preflight.py:381-393`; `lsp_tools.py:392-419`); settlement fail-closed (`orchestrator_helpers.py:402-408,462-468`). Residual: DE26-2.
- **MessageManager race fix sound:** plan/commit with mutation-sequence + list-identity guard, compaction callback outside the lock, stale plans discarded (`message_manager.py:73-83,172-258,260-341`); tool_call/tool_result pairing preserved in drops (`:227-250`).
- **Durable step state (DP-6a):** sandbox enforcement host-gated fail-closed (`durable_step_state.py:32-43,257-277,399-412`); receipts redacted at the store boundary (`sqlite_durable_state.py:341`); stale-evidence rejection by revision+fingerprint (`durable_step_state.py:418-461`).
- **Tool system:** exactly 25 `@tool` registrations, all registered, toolset YAMLs reference only registered names; edit paths CRLF-safe via the `_atomic_write` guard (`_edit_tools.py:62-67`); atomic writes mkstemp→fsync→replace everywhere; RBW enforced at pipeline and tool level (`tool_execution_pipeline.py:130,163`; `preflight.py:41`; `_file_io.py:170,708`); path confinement `safe_resolve`+realpath (`_path_utils.py:14-106`) and `check_file_safety` (git internals, secrets, dangling symlinks, hardlink laundering — `_workspace_guard.py:57-146`); dispatch-level workdir injection fail-closed (`dispatch.py:144-187`).
- **Bash & sandbox:** fail-closed enforcement (`sandbox.py:841-854`); Gate-1 quote-aware masking; tier-3 approval requires exact canonical command (`_bash_safety.py:823-878`); network-deny check fail-closed (`:881-943`); background spawns wrapped or refused (`_bash_exec.py:211-240`); Windows Job-Object confinement with AU-13 honesty; output redaction on all bash paths incl. timeouts.
- **Network/MCP:** web SSRF dual-parser validation, fail-closed DNS, per-hop redirect revalidation with peer-IP pinning (`web_tools.py:455-556,295-369`; `_pinned_transport.py:33-160`); redirects blocked on HTTP/SSE/WS transports; 10 MiB caps; nonce-fenced untrusted envelopes with forged-closer escaping (`manager.py:71-134`; `untrusted_envelopes.py:124-149`); untrusted workspace MCP refused without explicit trust (`manager.py:438-463`); stdio env scrubbed (`mcp_client.py:139-157`).
- **Redaction on read paths:** read_file secret-path block + content redaction; grep/glob/list redaction on both rg and fallback paths; evicted-output store redacts before storage (`tool_output_reducer.py:104`); pipeline `redact_data` on every tool result (`post_hooks.py:237`); trace redaction with fail-closed fallback (`execution_trace.py:103-115`).
- **Concurrency:** `FileLock` fcntl/O_EXCL with pid-liveness stale reclamation, never reclaims a live holder, NFS-guarded, Windows unlink-race retry (`file_lock.py:196-221,274-301,303-334`).
- **Dispatch boundary & lifecycle:** `src/main.py` remains the only `tui` importer; no orchestration module imports UI; `--parallel` finalize idempotent (`main.py:140-156`); `Orchestrator.close()` closed-first under lock with executor/gate/MCP teardown (`orchestrator.py:570-649`).
- **Dead-code scan:** all `graph/nodes/` modules imported by live code; no orphaned routers/nodes; module-size ratchets compliant (nodes max 598 ≤ 600; pipeline max exactly 400; legacy ceilings honored; no new >800 monoliths).
- **Quality-gate infrastructure (OBS clean list):** gates.py table ↔ pins ↔ CI ↔ docs coherent element-for-element; pre-commit ruff rev pinned equal to the dev dependency; YAML flow-sequence comma trap caught by exact-tuple pinning; gitleaks sha256 matches the official v8.30.1 release digest; quarantine expiry gate fail-closed on every pytest run (89-day window currently valid); CI permissions least-privilege, actions SHA-pinned, per-job timeouts; marker hygiene complete (every used marker registered; long timeouts confined to offline-excluded tests); suite freshness good (dca135e remediations carry named regression tests; determinism fixtures present).

## 3. Critical Architectural Flaws

**None.** No finding meets the Critical bar (unrecoverable repo corruption / infinite loop / broken deterministic execution / unreliable agent) on `85771be`. The closest candidate, DE26-6, is rated High: the corruption is silent and platform-default, but git retains the pre-rewrite content and the defect is confined to the `write_file` full-rewrite path.

## 4. High-Risk Safety Issues

### DE26-6 — High — `write_file` corrupts CRLF content into `\r\r\n` on Windows (defect, verified; static analysis + executed probe, `B:`/`T:`)

- **Mechanism:** `_file_io.py:324` writes via `os.fdopen(_fd, "w", encoding="utf-8", newline="" if reviewed else None)`. The preview gate is off by default (`tools_config.py:401-414` — process-global `_REQUIRE_PREVIEW_CONFIRMATION`, documented "(default)" False), so `reviewed=False` → `newline=None` → Python text mode translates every `\n` to `os.linesep` (`\r\n` on Windows): content already containing `\r\n` becomes `\r\r\n`.
- **Executed probe (this host):** `newline=None` → `'line1\r\r\nline2\r\n'`; `newline=''` → verbatim `'line1\r\nline2\n'`. `git config core.autocrlf` = `true` → CRLF checkouts are the norm on this platform.
- **Reachability:** `read_file` opens `"rb"` and decodes UTF-8 without newline translation (`_file_io.py:527-534`) — the model receives CRLF content verbatim; a verbatim-or-minor-edit `write_file` rewrite silently corrupts the file. The diff receipt is computed pre-write from the intended content, so the corruption is invisible in the receipt.
- **Sibling-path proof:** `_edit_tools._atomic_write` carries the explicit guard added in dca135e with a comment naming exactly this corruption (`_edit_tools.py:62-67`: "that translation would double the carriage return and corrupt the file into '\r\r\n'. Write such content verbatim instead."); every edit path (`edit_file_atomic`, `multiedit`, `apply_patch`→`edit_file`, `edit_by_line_range`) routes through it and is safe. `write_file` is the only unguarded write path.
- **Test gap:** no unit test asserts `write_file` newline behavior for text content (the only `\r\n`-mentioning tests are binary PNG-guard cases in `tests/unit/test_prewrite_guards_ssrf_and_rollback.py:34,136`).
- **Severity rationale (raised from the sweep's Medium):** silent corruption of existing workspace content through a core mutating tool under default platform settings; recoverable via git and confined to the full-rewrite path, hence not Critical.
- **Fix:** apply the `_atomic_write` guard in `write_file` (`if newline is None and "\r\n" in content: newline = ""`) or write verbatim (`newline=""`) — content fidelity is the safer default for a raw-write tool; add a Windows CRLF regression test.

### DE26-7 — Medium — `lsp_rename` missing from `INVALIDATING_TOOLS`: stale dedup reads, verification-debt bypass, rollback post-state gap (defect, verified; static analysis + registry probe, `B:`/`T:`)

- The FU23-H1 remediation made `lsp_rename` a first-class mutating tool (`lsp_tools.py:507-517`, `side_effects=["write"]`; `PermissionLevel.PROMPT` at `tools_config.py:105`; exposed in `frontier-flat.yaml:19`; present in `WRITE_TOOLS_REQUIRING_READ` and `MODIFYING_TOOLS` — probe-confirmed), but `INVALIDATING_TOOLS` (`loop_guards.py:27-49`) was not updated.
- `frontier_dispatch.py:354-368`: the entire mutation-bookkeeping block — `dedup.invalidate()`, `debt.record_mutation()`, `persist_step_mutation()`, `rm.record_snapshot_post_state()` — is gated on `dedup.is_invalidating(t_name)`, which is False for `lsp_rename`. Registry probe set-difference (25 registered tools): mutating tools missing from the set = `{lsp_rename, manage_todo}`; `manage_todo`'s skip reads as deliberate state-tool design but contradicts the `loop_guards.py:66` docstring promise ("Completely invalidated on any mutating tool").
- **Impact:** (1) *Stale reads* — pre-rename cached `read_file`/`grep`/`lsp` results are served from cache after the rename (`frontier_dispatch.py:335-339`, window=6): the model sees stale file content/symbol lists. (2) *Verification-debt bypass* — `debt.revision` is never bumped for rename mutations, so prior green verification receipts are not invalidated (`validation_authority.py:265-268`): the evidence-based completion contract can accept stale verification for a mutated workspace. (3) *Rollback coverage* — post-mutation state/revision tracking diverges (tool-level preimages at `lsp_tools.py:379-419` still capture, so restore itself works).
- **Mitigating:** PROMPT permission + read-before-write gate reachability; `lsp_rename`'s own result is not cached (not in `PURE_READ_DEDUP_TOOLS`, `loop_guards.py:121-127`), so repeated renames are not replayed from cache.
- **Fix:** add `"lsp_rename"` to `INVALIDATING_TOOLS` — better: derive the set from `MODIFYING_TOOLS` + shell names so the two can never drift (this drift is the same failure class as FU23-M13's ghost names).

### DE26-10 — Medium — TUI redaction filter misses `exc_info` tracebacks and non-string args; secret-bearing exception text still reaches `agent.log` and the TUI console (defect, verified; static analysis, `B:`/`T:`)

- `tui/tui_src/ui/logging.py:46-69`: `_RedactingFilter.filter` redacts only `record.msg` (if `str`) and the *string* entries of `record.args`. Two bypass channels: (1) `logger.exception()` records carry `exc_info` — the filter runs before formatting, but `logging.Formatter.format()` appends `formatException(record.exc_info)` *after* the filter, so the original unredacted traceback is emitted; (2) `logger.exception("...: %s", exc)` passes a non-string arg — the filter skips it (`:56-59`) and `getMessage()` interpolates `str(exc)` unredacted.
- The filter is attached to both sinks: FileHandler → `agent.log` (`logging.py:142-146`) and InMemoryHandler → the visible TUI console panel (`:150-154`); `agent_tui` runs `propagate=False` (`:124`) so root-level wiring cannot protect it.
- **Call sites (grep-verified):** `_bridge_agent.py:264` (the SEC23-M7 pre-redaction at `:256-263` redacts only the message line; the appended traceback carries the full original exception), `app.py:714,742`, `settings/screen.py:126` (non-string arg + traceback), `_slash_model_commands_mixin.py:40` (non-string arg + traceback).
- **Test gap:** `tests/unit/test_log_redaction_wiring.py:148,164,189` — every record is constructed with `exc_info=None`; the channel is never exercised.
- **Impact:** secrets carried in exception text (the reason SEC23-M7 pre-redacted `_bridge_agent.py`) persist unredacted in `~/.coding_agent/logs/agent.log` and the visible TUI log panel. The SEC23-M7 remediation table marks the finding "Fixed"; the traceback channel remains open.
- **Fix:** in the filter, pre-format the exception text (`record.exc_text = redact_secrets(traceback.format_exc())` when `record.exc_info` is set) or use a redacting formatter; redact `str(a)` for non-string args that are not safely serializable; add an `exc_info=(type, exc, tb)` regression case.

## 5. Major Missing Capabilities

No new capability gaps found beyond FU23 carry-overs (statuses in Appendix B): the plan-mode subsystem remains dormant (FU23 §5), the delegation-permission chain remains dead (FU23-M1), and the provider error taxonomy is still absent at the orchestration boundary (FU23-M5: HTTP adapters classify correctly — `retry.py:67-108` retries only {429,500,502,503,504}, quota-429 fail-fast `openai_compat_adapter.py:433-465` — but `call_postprocess.py:33-39,108-120` and `provider_fallback.py:280-283,315-318` record a failure for **any** error, so a permanent 401/400/quota error opens the breaker exactly like a transient timeout). One structural observation (ORCH sweep, not filed): the graph builder's `model`/`adapter`/`tier` parameters are vestigial — it always returns the canonical graph (`builder.py:95-121`); intentional under the unified 6-stage architecture, but the docstring slightly overstates tier selection.

## 6. Workflow Reliability Issues

### DE26-16 — Low — loop-detected envelope embeds the entire final graph state (defect, mechanism verified / runtime exposure latent; static analysis, `B:`/`T:`)

- `inference_loop_rounds.py:133-141`: the `infinite_loop*` branch returns `"final_state": final_state` inside the terminal response envelope — the only response builder that does so (success `inference_loop_responses.py:370-401` and the cancellation branch `inference_loop_rounds.py:94-100` never include it).
- **No consumer exists:** repo-wide grep finds zero reads of the envelope's `final_state` key (all other hits are function parameters or comments).
- **If it ever fires:** `headless_runner.py:476-487` (`--output-format json`) prints `redact_data(dict(result))` with `default=str` — the envelope would carry the full `history` (every tool output, model response, repo-context block) plus a live `threading.Event` object (serialized via `default=str`; checkpoints exclude it via `LIVE_CHANNELS` at `checkpoint_saver.py:44-53`, this envelope does not). `redact_data` scrubs known secret *patterns*, not general conversation content.
- **Latency:** the branch is currently unreachable — no producer of `infinite_loop*` errors exists in the live graph (grep `infinite_loop` under `src/core/orchestration/graph`: zero matches; the old producer was deleted in `a641faf`). This overlaps known **Nov-29 L-1** (dead graph-round guard — still open, not re-counted); the residual defect is distinct: even if the guard were re-wired (or a stale checkpoint rehydrated legacy errors via `checkpoint_saver.py:243-247`), the envelope would still dump raw state.
- **Fix:** drop the `final_state` key from the payload.

### DE26-17 — Low — bare `except TypeError` retry around side-effecting dispatch can double-execute mutating tools (defect, mechanism verified / likelihood suspected; static analysis, `B:`/`T:`)

- `frontier_loop_node.py:507-520`: the first `await _dispatch_tool_calls(**dispatch_kwargs, <5 extra kwargs>)` is wrapped in `except TypeError:` which re-invokes the full dispatch with only the base kwargs. If a `TypeError` escapes from *inside* dispatch after partial execution (post-execution bookkeeping in `frontier_turn_helpers.py:378-418` sits outside `execute_raw_tool`'s guard), the retry re-runs the entire batch — including already-executed mutating tools — and appends duplicate history entries; the first run's results are discarded, so the model never sees the side effects.
- **Why suspected, not verified:** the intended use case (a monkeypatched stub with an older signature) raises at kwarg-bind time, *before* any side effect; production signatures all match today (sweep-verified: `_dispatch_tool_calls` `frontier_loop_node.py:151-169` vs call `:508-516`; `_call_llm_for_turn` `:123-134`; `prepare_turn_messages_impl` `frontier_turn_helpers.py:50-63`); realistic in-body TypeErrors are heavily defended (`execute_raw_tool` catches Exception around `execute_tool`, `frontier_dispatch.py:341-352`; `validation_authority.py:475,487`; `compute_action_digest` uses `default=str`; `prepare_turn_messages_impl` catches internally `:122-129`).
- **Same pattern elsewhere:** `_call_llm_for_turn` retry (`frontier_loop_node.py:371-382` — could duplicate an LLM call/quota and re-stream partial output; no mutation risk) and `_prepare_turn_messages` retry (`:351-362` — effectively dead).
- **Fix:** binding-time signature checks (`inspect.signature`) or remove the shims now that signatures are stable.

### DE26-3 — Low — checkpoint saver: fixed temp name, no fsync, corrupt checkpoints silently ignored (defect, mechanism verified / likelihood suspected; static analysis, `B:`/`T:`)

- `checkpoint_saver.py:182-186`: writes to a **fixed** temp path `checkpoint_<thread>.state.jsonl.tmp` (no mkstemp, no fsync), then replaces. `load_thread_state` (`:191-202`) swallows every exception — including parse errors — and returns `None` **without logging**: a corrupt crash-recovery checkpoint is indistinguishable from "no checkpoint", and CP-3.4 recovery (`inference_loop.py:449-455`) silently restarts fresh, redoing completed rounds after `--continue`.
- `thread_key` falls back to `"default"` (`:109-111`, sweep-cited; FU23-H3 vocabulary), so two concurrent processes in the same workdir without a task id share one tmp path; interleaved `write_text` calls can produce a multi-line file. Within a process `_LOCK` serializes, so single-process behavior is sound.
- Note: the surrounding CP-3.4 wiring is real and verified (§2) — the gap is corruption invisibility and the cross-process collision path.
- **Fix:** mkstemp+fsync per write; log a WARNING when the checkpoint file exists but fails to parse.

## 7. Tool System Weaknesses

### DE26-8 — Low — workspace-guard fallback log claims security checks are "bypassed" when the fallback actually fails closed (defect, verified; static analysis, `B:`/`T:`)

- `_workspace_guard.py:45-54`: on ImportError the log reads "using no-op fallback. Security checks will be bypassed." — but the fallback is fail-closed: `is_secret` returns True (`:27-29`), `guard_operation` always blocks (`:31-37`), `is_secret_path` returns True (`:40-42`), and the class docstring (`:16-22`) states the blocking contract.
- **Impact:** no security hole — the behavior is correct. But during an incident an operator reading the log will believe file-security checks are disabled and may respond to a false statement about the security posture (violates the repo's own "keep documentation factual" rule).
- **Fix:** correct the message to "using fail-closed fallback; all guarded operations will be blocked."

### DE26-9 — Low — stdio MCP client lacks the redaction its HTTP/SSE/WS siblings apply (defect, verified; static analysis, `B:`/`T:`)

- `mcp_http_client.py:61-68` defines `_safe_mcp_err` (redacts via `redact_secrets`, falls back to `"[mcp error redacted]"`); it is used by the ws client (`mcp_ws_client.py:157-159,397-399`), the sse client (`mcp_sse_client.py:128-131,210-213,363-365`) and the manager (`manager.py:606-610`). `src/core/mcp/mcp_client.py` (stdio) has **zero** redaction (grep-verified): `call_tool` returns raw `error=str(exc)` (`:288`), `_read_loop` propagates server JSON-RPC error messages raw (`:425`), and the client debug-logs raw server stdout fragments (`:417`, first 120 chars of any non-JSON line) and full stderr lines (`:478`).
- **Impact:** an MCP server that embeds credentials in error messages (common for DB/server connection failures) or writes secrets to stdio leaks them unredacted into debug logs. Mainline path mitigated: the pipeline applies `redact_data(res)` to every tool result (`post_hooks.py:237`) and redacts traces (`execution_trace.py:104-108`). Residual exposure: debug-level logs and standalone/direct client use.
- **Fix:** mirror `_safe_mcp_err` in the stdio client (redact `call_tool` errors; redact or suppress raw stdio debug logging).

**Guard-set hygiene (FU23-M13 class) remains open and gained a new instance (DE26-7):** ghost names persist across the guard sets (`rename_file`, `read_file_chunk`, `read_file_bytes`, `list_dir`, `find_references`, `repo_overview`, `summarize_structure`, `analyze_repository`, `ast_rename`, `run_bash`, `run_tests`, `list_files`, `find_files` — `constants.py:20-37`, `loop_guards.py:12-49`; TOOLS sweep); no CI name-consistency check has been added. FU23-L16 (`format_file` raw `Path(path)`, `_verification_formatters.py:241-246`) and FU23-L17 (direct `manage_todo` call bypassing the pipeline, `task_lifecycle.py:145-147`) remain open, unchanged.

## 8. Repository Awareness Gaps

No new findings. Clean-verified (TOOLS sweep, `B:`/`T:`): repo-index symbol lookup skips secrets/symlinks (`repo_read_tools.py:206-217`); grep secret/noise exclusions appended after model globs + redaction on both the rg and Python-fallback paths (`system_tools.py:144-151,206,314,326`); glob/list redaction (`_glob_and_list.py:128,333`); evicted-output store redacts before storage (`tool_output_reducer.py:104`); `read_tool_output` bound to the per-session store (`repo_read_tools.py:303-332`); indexing/LSP freshness invariants unchanged from prior audits (no delta commits touched them).

## 9. Memory System Evaluation

### DE26-2 — Low — selective rollback ignores the journal-persistence receipt (FU23-H6 residual) (defect, verified; static analysis, `B:`/`T:`)

- `rollback_manager.py:670-674`: after a path-restricted rollback, the in-memory journal is trimmed to `remaining` and `_persist_snapshot_disk(...)` is called, but the bool receipt is **discarded**. Every other FU23-H6 path honors it (`snapshot_files` `:273-277` raises; `capture_preimages` `:790-798` raises; `append_to_snapshot` `:901-977` rolls back memory and returns False).
- **Impact (safe direction only):** if the persist fails, memory says "pruned" while disk keeps the full journal; after restart the stale journal reappears, and a subsequent rollback is either refused by the DP-7a conflict check (`:422-429`, restored preimage ≠ expected post-mutation fingerprint) or idempotently re-restores. No data loss; confusing operator state and an unlogged persistence failure.
- **Fix:** honor the receipt at `:674` — on False, log a warning and retry or keep the entry flagged; do not silently diverge.

### DE26-4 — Low — TokenBudgetMonitor compaction trigger undercounts assistant `tool_calls` (defect, verified; static analysis, `B:`/`T:`)

- `token_budget.py:253-257`: `_estimate_tokens` counts only `role` + `content` (~4 chars/token), but graph-history assistant messages carry `tool_calls` payloads whose JSON args (diffs, shell commands) dwarf the content (`frontier_loop_node.py:423-431`; `frontier_turn_helpers.py:579-591`). `check_budget` (`:126-209`) sums this undercount into `total_raw` and **overwrites** the real provider usage recorded via `record_usage` (`:236-251` ← `call_postprocess.py:123-146`).
- This is the twin of the fixed FU23-M3 undercount: MessageManager `_message_tokens` now includes tool_calls (`message_manager.py:155-170`, fixed in-window by `00e88c1`) — the remediation missed the budget monitor.
- **Impact:** `should_compact` fires late on tool-heavy turns; compaction then yields to silent quota truncation instead of summarized compaction (interacts with open FU23-H5); TUI budget displays under-report. No provider overflow — ContextBuilder's accurate json-dumps estimation still bounds the actual payload.
- **Fix:** include the `tool_calls` serialization in `_estimate_tokens`, mirroring `MessageManager._message_tokens`.

### DE26-5 — Low — SQLite SnapshotManager reports partial capture/revert as full success (dormant) (defect, mechanism verified / reachability dormant; static analysis, `B:`/`T:`)

- `sqlite_store_collaborators.py:461-476` (lead-verified): per-table row-capture failures are logged as warnings but the snapshot still commits and returns `snap_id`; `_revert_to_snapshot` (`:580-615`, sweep-cited) restores only the tables present in `session_snapshot_rows` and returns `{"ok": True}` — uncaptured tables silently keep post-snapshot rows; the timestamp fallback `delete_rows_after_snapshot` never deletes `messages` at all (`sqlite_store_session_ops.py:153-170`).
- **No production caller:** TUI `/revert` uses RollbackManager; `--resume-session` reads `session_snapshot.load_session`/the SQLite transcript (lead-verified `headless_runner.py:40,138`). A latent API-honesty gap, not a live defect.
- **Fix:** track per-table capture failures; return `None`/a partial flag when any table failed; include `messages` in the fallback deletion or document the exclusion.

**Known-finding statuses (verified this window; full register in Appendix B):** FU23-H3/H4/H5 open unchanged — H4 lead-confirmed: `reload()`/`load_memory_snapshot()` have zero production callers (repo grep; only unrelated `provider_manager.reload()`/`agent_brain_manager.reload()` exist); new observation folded into H4's fix scope: `frozen_snapshot._render_snapshot` (`:95-107`) reports the 2200-char limit as a percentage but never truncates to it — the declared limit is advisory only. FU23-M3 partial: the tool_calls-counting half is fixed; the system-prompt-drop half remains at `src/core/orchestration/message_manager.py:204-219` (lead-verified; note FU23 cited the wrong directory — the module lives in `orchestration/`, not `memory/`). FU23-M4 open with narrowed impact (the cited recovery-caller path does not exist; remaining impact is misleading INFO logs + dead disk artifacts). FU23-M5 open at the orchestration boundary (§5). FU23-M6 partially mitigated (injection-time scan+escape+redaction added at `context_memory_mixin.py:124-155`; the promotion side is unchanged — `sqlite_session_store.py:544-553` auto-promotes any non-transient error, `:610-632` has no scan/dedupe/cap, BM25 search has no recency filter `sqlite_store_queries.py:77-89`; confirmed external vector: `import_session_jsonl` feeds file-supplied `error_message` into `add_error`, `jsonl_io.py:125-131`). FU23-L2 open (+ new detail: a PRAGMA failure in `get_writer_connection` leaks the connection before assignment, `sqlite_store_collaborators.py:149-167`). FU23-L3 open (`circuit_breaker.py:52,68,72,118,123` `perf_counter` vs `:79` `monotonic`).

## 10. Evaluation and Testing Gaps

### DE26-1 — Low — SPEC.md's "standard offline marker filter" enumeration is stale and matches no live command (defect, verified; static analysis, `B:`/`T:`)

- `docs/SPEC.md:189` mandates that real-provider tests "MUST be excluded by the standard offline marker filter (`not real_llm and not lmstudio and not ollama`)". The canonical filter everywhere else is the six-exclusion form: `scripts/gates.py:58-61` (lead-verified), all four CI `-m` steps (`ci.yml:147,223,259,297`), AGENTS.md, and README.
- `strata` and `basalt` ARE real-provider markers (`tests/unit/test_basalt_local_provider.py:47,100`), and `quarantine` holds two known-flaky e2e tests — an operator or test author copying the SPEC sentence gets a filter that attempts real endpoints offline and runs quarantined flakes, producing false-red runs.
- `fd38a62` deliberately left the sentence untouched with the rationale that "SPEC phrases a trust invariant over the three real-provider markers"; that rationale does not hold (strata/basalt are real-provider markers, and no live command uses the 3-marker form).
- **Fix:** update `SPEC.md:189` to the canonical six-exclusion filter, or make `scripts/gates.py` the single cited source (its table is already pin-frozen).

### DE26-11 — Low — integration conftest still parses the legacy flat-list providers schema; silently no-ops on the canonical nested payload (defect, verified; static analysis, `B:`/`T:`)

- `tests/integration/conftest.py:14-52`: `pytest_sessionstart` handles only `isinstance(raw, list)` or a single dict with top-level `type`/`name`/`base_url|baseUrl|url|base` keys. The bundled config is nested `{"providers": {...}}` with URLs under `options.baseURL` (`src/config/providers.json:1-12`, lead-verified) → `providers = [raw]`, every entry lacks top-level keys → `continue` → `LM_STUDIO_URL`/`OLLAMA_URL` are never set. `dca135e` migrated the `providers_config` fixture to the nested shape but not this session-start parser.
- **Impact:** limited blast radius (env fallbacks + skip guards; CI endpoints equal the defaults anyway). On a dev machine whose bundled config points ollama/LM Studio at non-default endpoints, live integration tests silently target the default loopback instead (skip or wrong target). The hook is dead logic against the live format while its docstring (`:10-13`) still promises the loading behavior.
- **Fix:** parse via the canonical boundary (`normalize_providers_payload`/`load_providers_file` from `provider_schema`), or delete the hook and document that env vars must be set externally.

### DE26-12 — Low — test HOME-isolation fallback is ineffective on Windows (defect, mechanism verified / impact suspected; static analysis + sweep demo, `B:`/`T:`)

- `tests/conftest.py:21-37` (lead-verified): when `~/.coding_agent/logs` is not writable, the fallback swaps `os.environ["HOME"]` to a temp dir. On Windows `Path.home()`/`expanduser` resolve via `USERPROFILE`, not `HOME` (the sweep demonstrated read-only: with `HOME=C:\fake_home_test`, `Path.home()` still returned `C:\Users\Kasutaja`), and the production paths use `Path.home()` (`src/core/paths.py:22-25`, `tool_hooks.py:70`, `tui/tui_src/ui/logging.py:136` — lead-verified) → the swap redirects nothing for them.
- **Impact latent:** the probe fails only under an unwritable real profile (rare; Windows CI runners are writable), so the broken isolation surfaces only in that exotic case. Related pattern (suspected, same root cause): live tests' `monkeypatch.setenv("HOME", ...)` isolation (`tests/e2e/test_tui_live_provider_dp13j.py:94`, `tests/e2e/test_stack_exercises_live.py:69`) is equally ineffective on Windows for `Path.home()`-based code (they also set XDG vars, which limits exposure).
- **Fix:** also set `USERPROFILE` (and `HOMEDRIVE`/`HOMEPATH`) on Windows in the fallback, or isolate via `CODINGAGENT_DATA_DIR` (`src/core/paths.py:20-22`), which all data-dir code honors.

### DE26-13 — Low — module-size ratchet tests fail open when pytest runs outside the repo root (defect, verified; static analysis, `B:`/`T:`)

- `tests/unit/test_module_sizes.py:12-16` (lead-verified): relative roots `NODE_DIR = Path("src/core/orchestration/graph/nodes")`, `_REPO_ROOTS = (Path("src"), Path("tui/tui_src"))`. Both tests rglob over those relative paths — if CWD isn't the repo root, the roots don't exist, the globs yield nothing, and the tests pass having checked zero files. The pin file freezes the *constants* but not the behavior.
- **Narrow exposure:** the sanctioned paths always run from the repo root (`scripts/gates.py:45,109` normalizes CWD; CI runs at the root) — this bites only ad-hoc `pytest` from a subdirectory, where the ratchet silently verifies nothing instead of erroring. Contrast: the pipeline ratchet (`test_registry_and_pipeline.py:62`) uses CWD-robust `Path(__file__).resolve().parents[2]`.
- **Fix:** resolve the roots from `Path(__file__).resolve().parents[2]` (the pattern the pin file already uses), or assert the resolved root exists before globbing.

### DE26-14 — Low — pin coverage gaps: CI per-job marker filters and gitleaks allowlist regex shapes can drift while every pin still passes (defect, verified; static analysis, `B:`/`T:`)

- **CI marker filters:** `test_ci_marker_filtered_pytest_steps_exclude_quarantine` (`test_quality_gate_pins.py:622-637`, lead-verified) only requires the literal `"not quarantine"` in `-m` steps; nothing pins the provider-exclusion part. Dropping e.g. `and not basalt` from any CI `-m` step (`ci.yml:147,223,259,297`) passes all pins, while the canonical local filter (gates.py, pinned at `:640-656`) keeps the full list — local and CI verdicts can drift apart, exactly what the gates.py design says cannot happen (`scripts/gates.py:4-9`).
- **Gitleaks regex shapes:** the pins freeze allowlist *paths* and require non-empty paths/regexes with `condition = "and"` (pin docstring `:28-33`), but never the regex *shapes* — broadening an entry's regex (e.g. to a bare `sk\-` prefix) suppresses any future sk-shaped finding in that allowlisted file while every pin still passes. Path scoping confines the damage; the shape-scoping contract (`.gitleaks.toml:4-9`) is unenforced.
- Both drift paths require a deliberate, PR-visible edit; the current tree is consistent (all four CI filters carry the full exclusion list; all 30 allowlist entries are path-AND-shape scoped with concrete shapes). This is hardening of the anti-drift system, not a live hole.
- **Fix:** extend the CI marker pin to assert the full exclusion set per `-m` step (reuse the gates.py filter string); freeze each entry's regex list alongside the paths inventory.

### DE26-15 — Low — pin-file docstrings claim doc/CI pin contracts that no longer exist (defect, verified; static analysis, `B:`/`T:`)

- `tests/unit/test_quality_gate_pins.py:14-17` (item 5) claims the strict-island gate must keep its full flag set and island path coverage "in CI, README, and AGENTS.md"; `:22-27` (item 7) claims "the AGENTS.md/README/TASKLIST gate commands carry the exclusion." After DP-14 slice 6 the docs intentionally point at `scripts/gates.py` instead of repeating commands (README has no island-flag text at all), and the actual tests check only the gates.py table plus doc entry-point pointers — the `:640-656` docstring itself records the retarget. The invariants are sound via the CI → gates.py → pinned-table chain; the two docstring bullets describe test contracts that were never retargeted.
- **Fix:** retarget the docstrings to slice-6 reality (flags/exclusions live in the frozen gates.py table; docs are checked for entry-point pointers only).

**Observation (not filed):** the offline gate run wrote `timings.json` (22 KB, twice) into the repo-root `.codingAgent/` (gitignored; tree stays clean; the historical corruption this directory once caused was fixed by `0a693e9`) — some test runs with cwd=repo root. Disk-noise-level isolation smell; the writing test was not identified, so no finding is filed.

**Known-finding statuses:** FU23-LM2 **mitigated, not fixed** — both flaky journey tests are now quarantined instead of made timing-robust (`tests/e2e/test_tui_session_journeys.py:31-36`, `tests/e2e/test_tui_user_journeys.py:722-728`, both `expires=2027-03-23`, 89-day window valid as of today); the timing-robustness fix the reasons promise has not landed, and the expiry forces a decision by 2027-03-23. FU23-L12 open (no dedicated `provider_schema` tests; the module is the single fail-closed boundary for `providers.json`). FU23-L14 open (bench selftest docstring still promises the empty-workspace assertion). FU23-L4 open (bus metrics still test-only; absent from doctor/TUI). **FU23-L18 closed as a mis-audit** — enforcement exists at `tests/unit/test_registry_and_pipeline.py:61-70` (`test_pipeline_modules_under_400_loc_and_stage_unit_tests`, CWD-robust `__file__`-based root) and was present at FU23's baseline (pickaxe: `ecba17e` within `55cc530` history); FU23 inspected only `test_module_sizes.py`. FU23-L1…L11, L13, L16, L17, LM1 were not re-audited in this window except where noted; their FU23 statuses carry forward.

## 11. Usability Problems

DE26-8 (misleading security log message) is the only new usability-adjacent item. Carry-overs, lead-verified: FU23-M11 open — `_provider_payload.py:40-53` still does a bare `json.loads(cfg_path.read_text(...))` at `:51-53` despite the docstring's "empty list when the catalog is unavailable" contract; latent via the caller guard. FU23-M12 open and live-corroborated — the gate run's `openai` adapter-import ERROR is the finding firing in practice. FU23-L15 **materially worsened** — Basalt is now the *active default*, yet `grep -ci basalt` returns 0 for README.md, 0 for ARCHITECTURE.md, 0 for SPEC.md (AGENTS.md's single mention is the gate-filter sentence); the README adapter list ("local Ollama, LM Studio, llama-server and MLX, plus Gemini, Anthropic, NVIDIA NIM, Groq, Copilot and OpenAI-compatible endpoints") omits the default route entirely, and `strata` is also absent.

## 12. Performance Bottlenecks

No new concrete bottleneck. Clean-verified: approval gate is event-driven (no polling, `approval_gate.py:1-56`); tool-surface budgets bounded per tier with whole-schema selection (`tool_budget.py:26-47,157-181`); static prompt cache keyed on all affecting inputs with bounded FIFO eviction (`prompt_cache.py:19-56,67-79`); mtime-keyed context caches under lock with eviction (`context_builder.py:360-404`); task-boundary and post-write cache invalidation (`task_lifecycle.py:182-187`; `context_builder.py:181-212`); wave concurrency and per-tier parallel-read caps unchanged from FU23's clean performance section. DE26-4's undercount affects budget displays and compaction timing, not throughput.

## 13. Over-Engineered Components

FU23 carry-overs (unchanged, Appendix B): the dead active/delegated-agent permission chain (FU23-M1), the dead preview/user-input approval gate that fails closed (FU23-L1), and the dormant plan subsystem (§5). New observations (ORCH sweep, not filed): vestigial graph-builder parameters (`builder.py:95-121`, §5); the Nov-29 L-1 dead `MAX_GRAPH_ROUNDS`/infinite-loop guard remains open with its code moved (consumer `inference_loop_rounds.py:102-141`; the `MAX_GRAPH_ROUNDS` re-export is unused, `inference_loop.py:24,26`; the `max_graph_rounds` config is read only for the dead branch's message, `:114-117`) — DE26-16 is its adjunct.

## 14. Prioritized Fix List (dependency-ordered)

**Phase 1 — Critical stability (do first; each needs a named regression test before closure, per the DP-14 discipline):**
1. **DE26-6** — `write_file` CRLF guard: mirror the `_edit_tools._atomic_write` guard (`src/tools/_file_io.py:324`; guard pattern at `_edit_tools.py:62-67`) or write verbatim; regression test writing `\r\n` content through `write_file` on Windows. *Prereq: none. Complexity: S. Impact: ends silent corruption of workspace content on the primary dev platform.*
2. **DE26-7** — `lsp_rename` mutation bookkeeping: add to `INVALIDATING_TOOLS` (`src/core/orchestration/loop_guards.py:27-49`), preferably deriving the set from `MODIFYING_TOOLS` + shell names so the sets cannot drift; regression test asserting dedup invalidation + debt bump after `lsp_rename`. *Prereq: none. Complexity: S. Impact: restores verification-debt and stale-read guarantees for renames.*
3. **DE26-10** — TUI log redaction completeness: redact rendered exception text (`record.exc_text`) and non-string args in `_RedactingFilter` (`tui/tui_src/ui/logging.py:46-69`); add an `exc_info=(type, exc, tb)` regression case to `tests/unit/test_log_redaction_wiring.py`. *Prereq: none. Complexity: S. Impact: closes the SEC23-M7 traceback channel (secrets in exception text → `agent.log`/TUI console).*

**Phase 2 — Robustness (FU23 carry-overs first; they gate unattended/server trust):**
4. **FU23-H3** session-id fail-closed resolver (unify the three fallback vocabularies; live contamination path `post_hooks.py:367-370`). *Complexity: M.*
5. **FU23-H4** frozen-snapshot refresh at session start + truncate-to-limit in `_render_snapshot`. *Prereq: H3 keying preferred. Complexity: S.*
6. **FU23-H5** prompt-block ceilings + conversation-quota floor. *Complexity: M.*
7. **DE26-4 + FU23-M3 (system-drop half)** — tool_calls counting in `token_budget._estimate_tokens` (mirror `_message_tokens`); make the system message never-droppable in `message_manager.py:204-219`. *Complexity: S each.*
8. **DE26-2** — honor the persistence receipt in selective rollback (`rollback_manager.py:674`). *Complexity: S.*
9. **FU23-M5** — provider error taxonomy at the orchestration boundary (only transient counts toward the breaker; permanent-config aborts the chain). *Complexity: M.*
10. **DE26-9** — stdio MCP redaction parity. *Complexity: S.*
11. **FU23-M12 + FU23-M11 + DE26-11** — provider-config boundary trio: alias or remove the dead `openai` type; route `_provider_payload` through `load_providers_file`; fix the integration conftest parser. *Complexity: S each.*
12. **DE26-3** — checkpoint saver mkstemp+fsync + WARNING on unparseable checkpoints. *Complexity: S.*

**Phase 3 — Capability/hygiene:**
13. **DE26-1** — update `docs/SPEC.md:189` to the canonical six-exclusion filter (or cite `scripts/gates.py` as the single source; the filter is already pin-frozen). *Complexity: S.*
14. **FU23-L15 (worsened)** — document Basalt (and strata) in the README/ARCHITECTURE adapter lists now that Basalt is the default; consider a pin asserting every resolvable provider type appears in the README list. *Complexity: S.*
15. **DE26-8** (log message), **DE26-12** (USERPROFILE isolation), **DE26-13** (CWD-robust ratchet roots), **DE26-14** (extend CI marker pin + freeze gitleaks regex shapes), **DE26-15** (retarget pin docstrings), **DE26-16** (drop `final_state` from the loop envelope). *Complexity: S each.*
16. **FU23-M13** — one truth per tool name: decorate+register or delete config, plus the CI name-consistency check the finding asked for (now with a second instance from DE26-7). **FU23-L16** (format_file confinement), **FU23-L17** (pipeline routing or documented exemption), **FU23-L4** (expose bus metrics or remove collection), **FU23-L12** (provider_schema test suite), **FU23-L14** (bench selftest assertion). **FU23-LM2** — land the promised timing-robustness fix before the 2027-03-23 quarantine expiry. *Complexity: S–M.*

**Phase 4 — Advanced:** derive `INVALIDATING_TOOLS` from the registry (structural fix for the drift class); wire-or-delete the plan subsystem and the dead Nov-29 L-1 graph-round guard together; delegation-chain delete-or-wire decision (FU23-M1); `provider_schema` expansion beyond the FU23-L12 minimum.

## PASS/FAIL check table (rules 3–4)

| # | Check | Result | Reason | Evidence type & location | Artifact |
|---|---|---|---|---|---|
| 1 | Offline gate suite green vs baseline | PASS | — (5668/68/55/3, identical to post-provider-switch baseline) | executed test: `scripts/gates.py` full run, 762.27 s | `B:`/`T:` |
| 2 | Lint/type gates green | PASS | — (3× ruff + 2× mypy clean) | executed test: same gate run | `B:`/`T:` |
| 3 | FU23 Phase-1 fixes hold (H1/H2/H6/M8/M9) | PASS | — (residuals DE26-2/DE26-7 are fix-incompleteness, not regressions) | static: `frontier_exit.py:121-131`, `rollback_manager.py:307-310,804-835,901-977`, `ticket_loop.py:265-285,317-342,405-414,515-521`, `lsp_tools.py:507-517` | `B:`/`T:` |
| 4 | SEC23-H1/H2 + M1–M6 fixes hold | PASS | — | static: `_sandbox_windows.py:288-294`, `durable_step_state.py:268-287`, `context_memory_mixin.py:40-90,124-155`, `todo_tools.py:147-148`, `main.py:189-199` | `B:`/`T:` |
| 5 | TUI log redaction complete (SEC23-M7) | FAIL | defect (DE26-10: `exc_info`/non-string-arg channels) | static: `logging.py:46-69,142-154`; call sites `_bridge_agent.py:264`, `app.py:714,742`, `screen.py:126`, `_slash_model_commands_mixin.py:40`; test gap `test_log_redaction_wiring.py:148,164,189` | `B:`/`T:` |
| 6 | Windows write-path content fidelity | FAIL | defect (DE26-6: `\r\r\n` corruption) | static + executed probe: `_file_io.py:324,527-534`, `_edit_tools.py:62-67`, probe output, `core.autocrlf=true` | `B:`/`T:` |
| 7 | Mutation-tool bookkeeping complete | FAIL | defect (DE26-7: `lsp_rename` absent from `INVALIDATING_TOOLS`) | static + registry probe: `loop_guards.py:27-49`, `frontier_dispatch.py:335-368` | `B:`/`T:` |
| 8 | Verification evidence cannot go stale silently | FAIL | defect (DE26-7 impact 2: debt revision not bumped for renames) | static: `frontier_dispatch.py:354-361`, `validation_authority.py:265-268` | `B:`/`T:` |
| 9 | Session isolation (no shared-state fallbacks) | FAIL | defect (FU23-H3 carry-over, unchanged) | static: `durable_step_state.py:46-53`, `session_store.py:183-189`, `token_budget.py:136`, `post_hooks.py:349,367-370` | `B:`/`T:` |
| 10 | Memory freshness in long-lived processes | FAIL | defect (FU23-H4 carry-over; zero production callers of `reload()`) | static + lead grep: `frozen_snapshot.py:59-61,95-107,141-185` | `B:`/`T:` |
| 11 | Conversation-quota floor / system-prompt ceiling | FAIL | defect (FU23-H5 carry-over) | static: `prompt_blocks.py:50-65`, `context_builder.py:647-651,684`, `message_assembly.py:119-121` | `B:`/`T:` |
| 12 | Rollback journal integrity | PASS | — (residual DE26-2 noted, safe-direction only) | static: §2 anchors | `B:`/`T:` |
| 13 | Ticket-loop exit-code contract | PASS | — (FU23-M8/M9 verified) | static: `ticket_loop.py` anchors (row 3) | `B:`/`T:` |
| 14 | Loop/routing/cancellation bounds | PASS | — | static: §2 anchors (ORCH clean list) | `B:`/`T:` |
| 15 | Provider config loadable end-to-end | FAIL | defect (FU23-M12 carry-over) | executed + static: gate-run ERROR `type "openai"`; `providers.json:252-272`, `provider_loading.py:20-38,166-169` | `B:`/`T:` |
| 16 | Docs vs live code (README/ARCHITECTURE/SPEC/TASKLIST) | FAIL | defect (DE26-1, DE26-15, FU23-L15 worsened) | static: `SPEC.md:189` vs `gates.py:58-61`; pin docstrings `:14-27`; `grep -ci basalt` = 0/0/0 | `B:`/`T:` |
| 17 | Token/context accounting accuracy | FAIL | defect (DE26-4; FU23-M3 partial) | static: `token_budget.py:253-257,188-193,236-251`, `message_manager.py:155-170,204-219` | `B:`/`T:` |
| 18 | Test freshness & gate-pin coherence | PASS | — (hardening notes DE26-13/14/15; no live drift) | static: §10 anchors | `B:`/`T:` |
| 19 | Module-size ratchets green + enforced | PASS | — (FU23-L18 closed as mis-audit; DE26-13 CWD note) | static: `test_registry_and_pipeline.py:61-70`, `test_module_sizes.py:12-16` | `B:`/`T:` |
| 20 | Crash-recovery durability (CP-3.4) | PASS | — (DE26-3 corruption-invisibility note) | static: `runner.py:184-217`, `inference_loop.py:438-462`, `checkpoint_saver.py:182-202` | `B:`/`T:` |
| 21 | Repository awareness read paths | PASS | — | static: §8 anchors | `B:`/`T:` |
| 22 | Live-provider behavior (Basalt default) | PASS | — (12/12, 98.25 s; user-authorized) | executed test: `test_basalt_local_provider.py` | `B:`/`T:` |

**Counts: Critical 0 · High 1 (DE26-6) · Medium 2 (DE26-7, DE26-10) · Low 14 (DE26-1…DE26-5, DE26-8, DE26-9, DE26-11…DE26-17) = 17 new findings.**

## Appendix A — Per-commit verdicts (`55cc530..85771be`, DELTA sweep, lead-reviewed)

| Commit | Subject | Verdict |
|---|---|---|
| `dca135e` | SEC23/FU23 remediation + autonomy + provider schema + measurement (179 files) | Sound (bookkeeping note: message claims "test_module_sizes.py: 26 passed" but the file has exactly 2 test functions; ratchets-green claim holds; no secrets/junk in diff) |
| `60b5fef` | DP-10c classifier mapping + parity pins | Sound (test/docs only) |
| `3bc1b60` | DP-10d Nov-28 CRIT revalidation + copilot e2e hardening | Sound (test/docs only) |
| `dcc9bfa` | DP-10e SEC-03/SEC-16 fixes | Sound (fail-closed registry filter both callers; LSP envelope escaping; `sym['kind']` is an int from LSP — not a gap) |
| `1d7cbdd` | DP-10f docs-only revalidation | Sound |
| `00e88c1` | DP-10g eight residual fixes | Sound (MessageManager restructure fixes FU23-M3 counting half; system-drop half deliberately untouched — consistent with DE26-4/status notes) |
| `7661fbe` | DP-10h Nov-16 revalidation | Sound (no production code change; new SSRF tests are genuine assertions) |
| `0c7143a` | DP-14 slice 1 | Sound |
| `dcfabcb` | DP-14 slice 2 | Sound (43 `noqa: S` sites counted; per-file-ignores match the frozen pin inventory) |
| `fd38a62` | DP-14 slice 3 quarantine | Sound (expiry gate fail-closed; both inventory markers valid, 89-day window) — deliberate non-touch of SPEC.md:189 → DE26-1 |
| `5823ed1` | DP-14 slice 4 gitleaks | Sound (sha256 honest; 30 path-AND-shape entries) |
| `fb23143` | DP-14 slice 5 pre-commit | Sound (whitespace churn re-verified blank-line-only; rev equality pin-enforced) |
| `15d5e07` | DP-14 slice 6 gates.py | Sound (33-pin arithmetic matches the pin file exactly) |
| `0783c00` | Evidence bookkeeping | Sound (docs-only) |
| `85771be` | Basalt active default | Sound (diff is exactly the 2 active-flag lines; type resolves; base URL matches `DEFAULT_BASALT_BASE_URL`; first-active scan picks basalt) — notes: no test pins the new bundled default (acceptable config choice), README omission → FU23-L15 worsened |

## Appendix B — Known-finding status register at `85771be`

**Fixed and re-verified live this window:** FU23-H1 (residual → DE26-7), FU23-H2, FU23-H6 (residual → DE26-2), FU23-M8, FU23-M9; SEC23-H1, SEC23-H2, SEC23-M1, SEC23-M2, SEC23-M3, SEC23-M4, SEC23-M5, SEC23-M6; SEC-03 (both callers); V-H3 (headless honors receipt); AU-13 host-sandbox honesty present.

**Open carry-overs (unchanged or narrowed; not re-counted as new):** FU23-H3, FU23-H4 (+ new advisory-limit observation), FU23-H5, FU23-M3 (partial), FU23-M4 (impact narrowed), FU23-M5 (orchestration boundary), FU23-M6 (partially mitigated), FU23-M11, FU23-M12 (live-corroborated), FU23-M13 (+ DE26-7 instance), FU23-L2 (+ connection-leak detail), FU23-L3, FU23-L4, FU23-L11, FU23-L12, FU23-L14, FU23-L15 (**worsened**), FU23-L16, FU23-L17, FU23-LM2 (mitigated via quarantine; expiry 2027-03-23 forces the decision); SEC23-M7 (partial — the traceback/non-string-arg channel is DE26-10). Not re-audited this window: FU23-M1, FU23-M2, FU23-M7, FU23-L1, FU23-L5, FU23-L6, FU23-L7, FU23-L8, FU23-L9, FU23-L10, FU23-LM1.

**Closed as mis-audit:** FU23-L18 (§10 evidence).

**Other known/deferred:** Nov-29 L-1 (dead graph-round guard — open, code moved; DE26-16 adjunct); macOS platform-smoke CI runner-capacity timeout (deferred by user; `.github/workflows/ci.yml` job `timeout-minutes`); DP-11/DP-12/DP-13j blocked on external hosts/authorization; DP-14 complete and verified (33 pins, all ten mechanisms live).

## Mock limitations and live-provider results (rule 5)

- **No mocks were used.** Every sweep is static analysis of `B:`/`T:` plus two executed test runs and two read-only executed probes. "Verified" means *verified by reading the code path end-to-end* (plus the executed items below), not runtime observation of every branch.
- **Executed gate run** (five offline suites, provider markers excluded): proves test-harness logic, gate coherence, and zero deterministic regressions — not model competence, real token/VRAM use, or provider latency. Permission-mode tests prove configured policy routing, not real OS sandbox enforcement (Windows native without WSL bwrap remains honest fail-closed until DP-11).
- **Live Basalt run** (user-authorized this session): provider Basalt, model qwen4-35b-a3b, endpoint http://127.0.0.1:8080/v1, command and result recorded in the evidence section; 12/12 passed; **no repository mutation occurred** (temp dirs only). It proves the active default's adapter contract end-to-end against the live server — not model competence on the full eval suite (DP-13j remains blocked on certification authorization).
- **Newline probe:** simulates the exact `_file_io.py:324` call shape (`TextIOWrapper` over `BytesIO`) — proves the translation semantics on this host, not a full `write_file` execution. **Registry probe:** `build_registry(validate_toolsets=False)` + set arithmetic — proves registration/membership facts, not runtime dispatch behavior.
- The offline suite's `--timeout=60` is stricter than CI's `120`; the scope split is documented (`scripts/gates.py:6-9`) and no current offline test is known to exceed 60 s (OBS clean-verified item 8).

## Changed vs documented (rule 7.6)

**Changed in this audit session: this report file only** (`docs/audit/2026-12-24-full-engineering-audit.md`). No source, test, config, or documentation file was created, modified, or deleted; no commits, no pushes; the working tree, `main`, `stash@{0}`, and `backup/local-win-pre-pull` are untouched. The report is left untracked per the audit precedent (FU23/SEC23 reports were committed later by remediation commits); commit it on request. **Documented only (pending):** all 17 DE26 findings; the FU23-L18 mis-audit closure recommendation; the DE26-6 severity elevation (sweep Medium → lead High, rationale in §4); every carry-over status in Appendix B.

## Remediation addendum — DE26 Phase 1 (post-`85771be`, 2026-12-24)

The findings and PASS/FAIL table above remain the frozen audit record at
`85771be`. Per the AGENTS.md report-update rule, this addendum records the
§14 Phase-1 resolution evidence; the superseded "Changed vs documented"
note no longer describes this report's git status (it is committed with the
Phase-1 remediation, per the FU23/SEC23 precedent).

- **DE26-6 (High) — RESOLVED.** `src/tools/_file_io.py:324` now opens the
  atomic-write temp file with `newline=""` unconditionally (was
  `newline="" if reviewed else None`): `write_file` is content-faithful —
  disk == pre-write diff receipt == model input — independent of the preview
  gate and host platform, mirroring the dca135e `_edit_tools._atomic_write`
  guard named in this finding. The post-write formatter still runs only for
  unreviewed writes, preserving the SPEC "File Preview Scope" invariant.
  Regression pin: `tests/unit/test_file_write_diff.py::test_write_file_preserves_crlf_content_verbatim`
  (patches `os.linesep` to `\r\n` so the corruption is caught on any host;
  asserts byte-verbatim output and no `\r\r\n`).
- **DE26-7 (Medium) — RESOLVED.** `INVALIDATING_TOOLS`
  (`src/core/orchestration/loop_guards.py`) is now derived:
  `(MODIFYING_TOOLS | _SHELL_EXEC_NAMES) - _INVALIDATION_EXEMPTIONS`
  (exemption: `manage_todo` — agent state, not workspace files; the
  `ReadDedupCache` docstring over-promise is corrected). The registry probe
  reproduced exactly (set-difference `{lsp_rename, manage_todo}`), and
  `lsp_rename` regains dedup invalidation, `debt.record_mutation()`,
  `persist_step_mutation()` and rollback post-state through the existing
  `frontier_dispatch.py:354-368` gates. Pins:
  `test_lsp_rename_invalidates_dedup_cache_and_bumps_validation_debt`
  (behavior) and
  `test_every_registered_mutating_tool_invalidates_read_cache` (registry
  drift guard, FU23-M13 class). Ghost names in the derived set
  (`rename_file`, `ast_rename`, `edit_code_block`, `format_file` —
  probe-confirmed unregistered) are inert until the FU23-M13 cleanup;
  registry-level derivation remains the Phase-4 structural fix.
- **DE26-10 (Medium) — RESOLVED.** `_RedactingFilter`
  (`tui/tui_src/ui/logging.py`) now (1) renders `record.getMessage()`
  eagerly and redacts the rendered string — covering non-string args
  (exception objects) the string-only check missed — and (2) pre-renders
  `record.exc_text` from any `exc_info` form (`True` / bare instance /
  `(type, value, tb)` tuple; probe-verified that `LogRecord` stores it raw
  and that `Formatter.format()` honors a pre-set `exc_text`) so the
  Formatter appends redacted traceback text instead of calling
  `formatException()` after filters run. Fail-closed now suppresses the
  traceback as well. The stdlib→GUILogger bridge (`src/core/logger.py`) was
  checked and is unaffected: `GUILogger.log()` redacts the fully formatted
  message including any appended traceback. Pins:
  `test_redacting_filter_redacts_exc_info_traceback` (new),
  `test_redacting_filter_redacts_msg_and_args_forms` (contract updated to
  eager render), `test_agent_tui_log_file_and_memory_redact_secrets`
  (end-to-end `logger.exception()` through both sinks),
  `test_redacting_filter_fails_closed_when_redaction_unavailable`
  (traceback-suppression case).
- **Gate evidence (remediated tree, identical for all runs):** full
  canonical gate `scripts/gates.py` — ruff E/F/W, ruff-f821, ruff scoped
  B/ASYNC/S, mypy repo-wide (362 files), mypy strict-island (12 files) all
  passed; pytest five offline suites **5,672 passed / 68 skipped / 55
  deselected / 3 subtests** (baseline 5,668/68/55/3 + the 4 new pins; two
  consecutive clean runs: 696.35 s and 675.98 s, identical counts). One
  timing `F` at ~99% of the first, timeout-aborted run did not reproduce in
  either clean run and its identity was not captured (the run was killed
  before the summary printed) — recorded per the DP-10b convention, not
  weakened.
- **Scope:** §14 Phase 2+ items remain open (FU23-H3/H4/H5 carry-overs,
  DE26-4, DE26-2, DE26-9, the provider-config trio, DE26-3, Phase 3/4
  hygiene). The macOS platform-smoke CI timeout fix remains deferred by the
  owner.

## Remediation addendum — DE26/FU23 Phase 2 (post-`85771be`, 2026-12-24–25)

The findings and PASS/FAIL table above remain the frozen audit record at
`85771be`. This addendum records the §14 Phase-2 resolution evidence
(items 4–12: FU23 carry-overs first, then the DE26 robustness items); the
Phase-1 addendum above covers items 1–3. Each fix landed as its own
commit with named regression tests (DP-14 discipline) and a full
canonical-gate verification before push; CI was verified per push via
the GitHub API. Gate baselines progressed 5,672 → 5,683 (H3) → 5,688
(H4) → 5,694 (H5) → 5,699 (DE26-4/M3 + stabilization) → 5,713 (DE26-2 +
FU23-M5 + DE26-9) → 5,725 (trio + DE26-3) → 5,728 (+3 gate-hygiene
pins); skips/deselections constant (68/55/3).

- **FU23-H3 — RESOLVED** (`ad329cb`). Single per-process session-id
  resolver (`src/core/memory/session_ids.py`): the three divergent
  fallback vocabularies are unified; an id-less context gets a random
  `session-<12 hex>` id with one WARNING per context instead of landing
  in shared `"default"`/`session-0` buckets. Display labels unchanged.
  Pins: `tests/unit/test_session_id_resolver.py` (10: passthrough,
  process-stable unique fallback, per-process isolation, once-per-context
  WARNING, facade falsy-id bucketing, durable-state boundary, checkpoint
  thread key, token-budget keying, legacy-literal source drift guard) +
  5 retargeted legacy-vocabulary pins.
- **FU23-H4 — RESOLVED** (`90bb52d`). Session-boundary frozen-memory
  refresh (`refresh_frozen_memory()`, fail-safe on missing file) plus
  `_render_snapshot` truncation to the declared 2,200-char limit (the
  lead-confirmed advisory-limit observation folded in). Prompt-cache
  stability within a session preserved. Pins:
  `tests/unit/test_frozen_snapshot.py` (5: truncation shape, byte-format
  preservation within limit, refresh recapture + fail-safe,
  start_new_task boundary refresh, load_memory_snapshot recapture).
- **FU23-H5 — RESOLVED** (`4450518`). Per-block prompt-token ceilings
  via the shared `truncate_text_to_max_tokens` (`prompt_blocks.py`), a
  1,024-token conversation-quota floor (`context_builder.py`), and a
  loud quota-zero drop WARNING (`message_assembly.py`; empty
  conversations still drop silently). Pins: 6 across
  `test_prompt_blocks.py` / `test_message_assembly.py` /
  `test_context_builder.py`.
- **DE26-4 + FU23-M3 (system-drop half) — RESOLVED** (`5b1fce7`).
  `token_budget._estimate_tokens` delegates to the shared
  `estimate_message_tokens` (tool_calls payload counted, None-content
  safe — the counting half of FU23-M3 was already fixed by `00e88c1`);
  the system message is now never droppable in `_plan_truncation`
  (warn + break; overflow reaches the provider loudly instead of
  silently amputating the agent's identity). Pins: 5 across
  `test_token_budget.py` / `test_message_manager.py`. Test-only
  companion `7ea628f` stabilized two click→focus assertions in
  `tests/e2e/test_tui_menu_focus.py` (Textual focus race under gate
  load; passes 5/5 in isolation; not an audit item).
- **DE26-2 — RESOLVED** (`a0dd223`). The selective-rollback journal
  prune honors its persistence receipt: a False receipt reverts the
  in-memory journal to the full set + WARNING (memory and disk agree);
  the adjacent empty-remaining unlink-swallow branch restores the popped
  entry on failure (same divergence class). Pins:
  `TestSelectiveRollbackPruneReceipt` (3) in
  `tests/unit/test_rollback_journal_failclosed.py`.
- **FU23-M5 — RESOLVED** (`165ebcb`). Provider error taxonomy at the
  orchestration boundary: `is_permanent_config_error` /
  `is_permanent_error_exception` classify {400, 401, 402, 403, 422} +
  `no_model_configured` as permanent (404 deliberately transient —
  ambiguous; all 429s transient — the canonical rate-limit signal);
  status codes are read from every adapter shape (top-level, `meta`,
  `raw.meta`). Permanent errors leave circuit breakers untouched
  (+WARNING) and abort the same-provider model fallback; the
  cross-provider chain still tries candidates (different credentials =
  real resilience) but no longer poisons candidate breakers. Pins: 5 in
  `test_call_postprocess_helpers.py` + 2 in
  `test_circuit_breaker_fallback.py`.
- **DE26-9 — RESOLVED** (`86a6c71`). Stdio MCP redaction parity with
  the HTTP/SSE/WS siblings (`_safe_mcp_err`, lazy import — the ws/sse
  precedent) at all four sites: `call_tool` error, server JSON-RPC error
  redacted at the source (covers every `_request` caller), non-JSON
  stdout debug log (redact-then-truncate), stderr debug log. Pins: 4 in
  `TestMcpClientRedactionParity` (gitleaks-safe marker-aware sentinel;
  no synthetic secret shapes).
- **FU23-M12 + FU23-M11 + DE26-11 (provider-config trio) — RESOLVED**
  (`30558bb`). New `adapters/openai_adapter.py` aliases
  `OpenAICompatibleAdapter` under both probed names (openrouter
  pattern), so the bundled `"type": "openai"` entry resolves and
  instantiates end-to-end instead of silently providing nothing;
  `tui/tui_src/ui/_provider_payload.py` routes through
  `load_providers_file` (the documented "empty list when unavailable"
  contract — raw `json.loads` raised instead); the integration conftest
  parses via the canonical schema boundary (the flat-list parser was
  dead logic against the live nested shape) with the env loop extracted
  into testable `_apply_provider_env`. Gate verification additionally
  exposed a cross-suite leak in the same conftest: the session-scoped
  autouse `providers_config` fixture patched the process-wide
  ProviderManager singleton with restore only at session end, and pytest
  runs all five suites in ONE process — the acceptance/e2e phases ran
  against the leaked temp config (gate stderr: e2e orchestrators logging
  `available providers` from it), and the now-live sessionstart env
  population persisted session-wide. Fixed with a function-scoped
  fixture (per-test mutation confined to tests/integration) plus
  pre-sessionstart env snapshot restored at `pytest_sessionfinish`.
  Pins: 2 in `test_provider_loading_helpers.py`, 2 in new
  `test_tui_provider_payload.py`, 5 in new
  `test_integration_conftest_env.py` (incl. the env-restore and
  fixture-scope guards) — 9 total.
- **DE26-3 — RESOLVED** (`ba8e9f4`). `checkpoint_saver.save_thread_state`
  routes through the shared `atomic_write_text` (mkstemp + fsync +
  bounded-retry replace; the fixed `.jsonl.tmp` name collided between
  concurrent writers and the unsynchronized write had no fsync — a
  crash could promote a torn file as the crash-recovery checkpoint);
  single-line payload format and the best-effort contract unchanged
  (False receipt warns). `load_thread_state` distinguishes missing
  (silent None) from existing-but-corrupt/stateless (WARNING naming the
  path and reason — recovery may redo rounds but the operator can see
  why); unreadable-path races stay silent. Pins:
  `TestCheckpointWriteAtomicity` (5) in
  `tests/unit/test_graph_checkpointing.py`.
- **Gate-hygiene companion (test-only, `787f310`).** Two consecutive
  full-gate runs failed on DIFFERENT e2e tests (stream journeys
  `[retry]`; system git-revert) and both passed isolated reruns on the
  same tree (stream 12/12 incl. the failed mode; system 3/3) —
  timing/lock flakes, not regressions. Triage exposed two fixture
  fragilities, fixed with a named pin (`test_init_git_repo_ignores_agent_state`):
  the fixture repos did not gitignore `.codingAgent/`, so production's
  `git stash --include-untracked` hit the live SQLite `session.db`
  (Windows cannot unlink it while the app holds it — EINVAL — and the
  failed stash races the subsequent checkout); the revert wait predicate
  also read `app.py` without an existence guard, so a transient
  mid-checkout state raised `FileNotFoundError` through `_wait_until`
  instead of keeping the wait alive. The stream-journeys 5s
  first-request wait was deliberately left as-is (passed 12/12
  isolated and under full-gate load in the second run; bumping it
  without a repro would mask a real signal).

- **Gate evidence (remediated trees):** full canonical gate
  `scripts/gates.py` on every remediated tree — ruff E/F/W, ruff-f821,
  ruff scoped B/ASYNC/S, mypy repo-wide, mypy strict-island all passed;
  pytest five offline suites green at each step (counts above). The one
  gate failure encountered this phase (a `test_palette_keyboard_selection_and_drawers`
  click→focus race under load, `7ea628f`) was a Textual timing flake,
  not a regression: the diff had zero TUI-runtime involvement, the test
  passed 5/5 in isolation, and the stabilized file passed clean in the
  re-run and every subsequent gate.
- **CI evidence:** GitHub API verified per push. The `7ea628f` and
  `86a6c71` runs and the trio/DE26-3/e2e-hardening push (tip `787f310`)
  are all-jobs green, including `platform-smoke (macos-latest)` — the
  runner-capacity cancellation that affected earlier runs (692–695) did
  not reproduce; `live-provider-checks` skipped as designed (DP-13j
  still blocked on certification authorization).
- **Scope:** §14 Phase 3/4 items remain open (DE26-1, FU23-L15, DE26-8/12/13/
  14/15/16, FU23-M13/L16/L17/L4/L12/L14/LM2, and the Phase-4 structural
  items). The macOS platform-smoke CI timeout fix remains deferred by the
  owner. DP-13j remains blocked pending live-provider authorization.

<!-- DE26-END -->

## Remediation addendum — local-engine consolidation (post-`a1a0380`, 2026-12-25)

The findings and PASS/FAIL table above remain the frozen audit record at
`85771be`. This addendum records the resolution of §14 Phase-3 doc items
DE26-1 and FU23-L15, and the user-directed ollama/lm_studio removal with
local-engine consolidation that landed them. The removal landed as ONE
atomic commit: intermediate states fail the gates (adapter modules are
deleted while tests still import them), and the two-file-edit filter pins
must share the commit with `scripts/gates.py`. Full canonical gate green
on the consolidated tree before push — pytest 5,660 passed / 68 skipped /
44 deselected (baseline 5,728/68/55; the shift is the deleted
ollama/lm_studio/local-engine test files and D-blocks minus the new
consolidation pins); the first run caught two retarget corrections folded
into the same commit (a destructive shared-module `importlib.reload` in
`test_orchestrator_telemetry.py`, and the interruption generator case's
trigger moved to an error chunk per the generic contract). CI verified per
push via the GitHub API.

- **DE26-1 — RESOLVED.** `docs/SPEC.md:189` now cites the canonical
  filter (`not real_llm and not strata and not basalt and not
  quarantine`), matching `scripts/gates.py`, all four CI `-m` steps,
  AGENTS.md, README and the TASKLIST prescribed TUI command + canonical
  gate description (updated in lockstep; historical ranges untouched).
  The finding's "six-exclusion form" is now four exclusions because the
  removal deleted the `lmstudio`/`ollama` markers themselves (pytest.ini
  registrations, conftest filter tuple, gates.py filter, CI steps) — the
  `fd38a62` "leave the sentence alone" rationale is reversed by that
  deletion: the markers the old sentence enumerated no longer exist, and
  an operator copying SPEC now gets the filter every live command uses.
- **FU23-L15 — RESOLVED (worsened state ended).** The README adapter
  list now describes the generic OpenAI-compatible local-engine surface
  and names the bundled presets (Strata, Basalt, LiteLLM) — Basalt, the
  active default, and strata are no longer omitted. ARCHITECTURE.md
  needs no change: its provider section is engine-agnostic ("Provider
  adapters live in `src/core/inference/adapters/`") and remains truthful
  after the consolidation. The finding's optional README-type pin was
  not landed; the consolidation pin file pins the bundled catalog shape
  instead (no ollama/lm_studio entries; every local entry typed
  `openai_compat`).
- **DE26-11 residual note (Phase-2 fix superseded by the removal).** The
  Phase-2 `_apply_provider_env` engine mapping and `pytest_sessionstart`
  env mechanism retired completely with the engines they served (ollama/
  LM Studio loopback endpoints). `tests/integration/conftest.py` is now
  a function-scoped copy of the bundled nested catalog with per-test
  ProviderManager state restore — the dead-logic surface the finding
  described no longer exists. Pins retargeted to fixture shape:
  `test_providers_config_fixture_is_not_session_scoped`,
  `test_provider_env_mechanism_is_retired`,
  `test_providers_config_copies_bundled_catalog`
  (`tests/unit/test_integration_conftest_env.py`).
- **Consolidation pins (DP-14).**
  `tests/unit/test_local_engine_consolidation_pins.py` (6 groups):
  bundled-catalog shape (removed engines absent; local entries retyped;
  basalt active), retyped-entry resolution + instantiation through the
  generic adapter (parametrized over all five engines), deleted adapter
  modules stay deleted (parametrized over all nine), provider-family
  preservation via both lookup paths (capabilities map + name-first
  manager lookup), generic env absorption (`{NAME}_BASE_URL`/`_URL`/
  `_API_KEY`/`_MODEL`; entry fields win; non-local entries untouched),
  removed-alias canonical-name fall-through. Plus
  `test_settings_store_provider_id_is_name_first_for_consolidated_engines`
  (TUI provider identity keys on name, not the shared transport type)
  and the lockstep filter pins (`test_quality_gate_pins.py` frozen
  filter = gates.py table).
- **Scope:** §14 Phase 3/4 items other than DE26-1 and FU23-L15 remain
  open (DE26-8/12/13/14/15/16, FU23-M13/L16/L17/L4/L12/L14/LM2, and the
  Phase-4 structural items). The macOS platform-smoke CI timeout fix
  remains deferred by the owner. DP-13j remains blocked pending
  live-provider authorization.
