# CodingAgent Full Engineering Audit — 2026-11-29

## 0. Scope and Evidence Base

| Item | Value |
|---|---|
| Audit-start `HEAD` (`B:`) | `450ab52bb91998fc58ac26428a5ca414e40dbed2` |
| Working tree (`T:`) | **Clean** — `git status --short` and `git diff --check` produced no output; `T:` is byte-identical to `B:` |
| Previous audit baseline | `02998294b4ff20df9ea325863b5dcc44874dc571` (`docs/audit/2026-11-28-follow-up-audit.md`) |
| `0299829...HEAD` | `0 33` — 33 new commits, none reverted |
| Branches | `main` tracks `origin/main` at `450ab52`; `git log --oneline --decorate --all --not --remotes` is empty (no unpushed commits) |
| Audit mode | Read-only source/documentation review plus offline and local-loopback executed checks. No live provider calls, no remote repository actions, and no code/config changes were made during the audit. The only file written is this report. |
| Evidence prefixes | `B:` = committed baseline at `450ab52`; `T:` = clean working tree (identical) |
| Failure labels | `PASS` / `FAIL — defect` (`defekt`) / `FAIL — unverified` (`tõendamata`) / `FAIL — blocked` (`blokeeritud`), per `docs/audit/audit-instructions.md` |

### Executed verification commands

1. `.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -p no:logging -m 'not real_llm and not lmstudio and not ollama' --timeout=60 -o addopts='' -q --tb=short` → **5048 passed, 1 skipped, 19 deselected, 3 subtests passed in 104.92s**.
2. `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501` → **All checks passed**.
3. `.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` → **exit 0, no errors**.
4. `.venv/bin/python -m pytest tests/acceptance/test_real_mcp_stdio_transport.py tests/acceptance/test_real_mcp_http_transport.py tests/acceptance/test_real_mcp_sse_ws_transport.py -p no:logging -o addopts='' -q --tb=short` → **4 passed in 0.53s** (local stdio/loopback transports only).
5. `.venv/bin/python -m pytest tests/unit/test_scoped_command_approval.py tests/unit/test_quality_profiles.py tests/unit/test_model_escalation_policy.py -q -p no:logging` → **24 passed**.
6. Two in-process probes (no network, no repository mutation): a `_build_graph_failure_response` result was classified by `classify_headless_status()` as `failed` (exit 1), while its raw key set lacked `ok`/`status`; a `consume_escalation_budget()` sequence using the two production run-ID definitions allowed two grants for one session.

---

## 1. Executive Summary

`B:` is a materially safer and cleaner artifact than the 2026-11-28 baseline: the full offline gate is green, the 33 intervening commits removed duplicate services and dead code, unified config precedence, tightened workspace/TUI trust boundaries, added real local transport acceptance tests, and implemented scoped shell approval, advisory quality profiles, and default-off model escalation. The live graph is the six-node native async `AgentRunner` topology; there is no LangGraph dependency to replace.

However, the audit found **two Critical defects** and numerous High defects that contradict documented guarantees. The most important server-visible pattern is that failure information is lost at response-envelope boundaries: the graph failure fallback returns `error` without `ok:false` or `status:"failed"`, and the HTTP task endpoint checks only `ok`, so a failed task is reported as `COMPLETED`. The most important shell-safety pattern is that `tar` and `sed` remain on the Tier-1 "safe" list even though their command-execution forms are incompletely blocked. Other recurring patterns are over-broad "any passing suite clears all debt" authority, swallowed rollback failures, stream errors surfaced as empty successes, an MCP stdio resource surface that reads secret files without redaction, fail-open permission and redaction handlers, and documentation that overstates exact-command, observability, and SWE-bench grading guarantees.

### Executive decisions

| Use mode | Decision | Basis |
|---|---|---|
| Supervised local, trusted workspace | **PASS — conditional** | Green full offline gate; permission, sandbox, approval-digest, history-boundary, and config-trust controls verified in source. Requires a human in the loop and a trusted workspace; no live adversarial-model certificate. |
| Unattended local (headless CLI) | **PARTIAL** | `classify_headless_status()` fails closed on explicit `error`/status (executed probe), but the `StopAsyncIteration` envelope carries no status or error and is classified `complete`; no broad live adversarial compliance evidence. |
| Server / web deployment | **FAIL — defect** | `src/server/task_endpoints.py:487-515` reports graph failures as `COMPLETED`; exposure guard is launcher-specific; reverse-proxy and external exposure remain unverified. |
| Live provider / model competence | **FAIL — unverified / blocked** | No new live provider test was authorized in this audit; historical local Ollama/loopback evidence is documented but does not certify general model behavior. |
| Documentation status | **FAIL — defect** | `README.md:109-111` overstates scoped-bash wildcards/workdir binding and exact-node-ID SWE-bench credit; `pytest-timeout` is used in the documented gate but not declared as a dependency. |

### Finding index by severity

- **Critical:** C-1 server reports graph failure as `COMPLETED`; C-2 "safe" `tar`/`sed` allowlist entries execute arbitrary commands (GTFOBin).
- **High:** H-1 status-less terminal envelopes; H-2 blanket red→green debt clearing; H-3 rollback failure leaves unverified edits; H-4 streaming errors become empty successes; H-5 MCP stdio resources read workspace secrets; H-6 SWE-bench success path fabricates exact-node-ID credit; H-7 scheduler stop/start race; H-8 escalation one-use cap can be consumed twice in one CLI run; H-9 Anthropic preprocess override drops base sanitization; H-10 malformed `permissions.json` behaviors fail open; H-11 macOS SBPL grants broad `$HOME` reads behind a small denylist; H-12 hook SHA-256 trust is bypassable by environment overrides; H-13 scoped-approval canonicalization differs from the shell parse that executes; H-14 OTel exporter subscribes twice and detaches only once; H-15 redaction is fail-open on import/call errors and raw exceptions are logged.
- **Medium:** M-1 approval gate accepts empty session on resolution; M-2 non-loopback guard is launcher-specific; M-3 headless redaction is format-dependent; M-4 raw provider/MCP error bodies and error strings can leak; M-5 `custom_cmd_*` results can clear targeted debt; M-6 inconsistent recovery bound; M-7 scenario evaluator can leave global autonomous state enabled; M-8 MCP stdio `tools/list` exposes hidden tools; M-9 streamed usage under-reporting; M-10 TUI `/mcp add --yes` skips the documented confirmation; M-11 TUI boundary guard does not cover `src.cli`; M-12 SWE-bench checkout is unsandboxed with inherited environment; M-13 hook environment scrubbing misses generic `_KEY` and URL secrets; M-14 CI acceptance job collects live-marked tests without marker exclusion; M-15 repo-wide `<=400` LOC rule is documented but not enforced; M-16 "rejects vacuous tests and hardcoded returns" is scenario-specific, not a general layer.
- **Low:** L-1 dead `MAX_GRAPH_ROUNDS` guard; L-2 CI offline-filter drift and undeclared `pytest-timeout`; L-3 CI supply-chain pinning; L-4 transport-wiring duplication; L-5 fallback has no auth preflight; L-6 escalation documentation claims unused trusted sources; L-7 "active provider exclusively in UserPrefs" overclaim; L-8 plan document falsely says no CI workflow exists; L-9 plan document still says tool budgets "need correction"; L-10 stale MCP transport comment claims HTTP/SSE is deferred.

---

## 2. Architecture Strengths

- **Single dispatch boundary and test-enforced layering.** `src/main.py` owns CLI parsing and dispatch; TUI backend imports are restricted to an allowlist and enforced by static/dynamic boundary tests (`docs/SPEC.md:28-32`, verified in `src/main.py:150-300`).
- **One live graph topology.** `src/core/orchestration/graph/builder.py:28-63` wires six nodes (`initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`); state schemas enforce strict mode (`state_schemas.py:355-356`); `runner.py:226-268` enforces recursion limits and routes unknown targets to `finalize`.
- **Deterministic authority is mostly separate from model advice.** Completion rejects text-only mutating completions, failed mutations, missing named deliverables, and unpaid debt (`completion_contract.py:249-347`); quality cards are installed-bundle-only and advisory (`quality_profiles.py:1-5`, `context_builder.py:644-667`).
- **Prompt-cache and history hygiene.** Static/dynamic boundary sentinel, OpenAI-compat sentinel stripping, and Anthropic cache block splitting are implemented; model switches normalize native tool calls and strip provider reasoning signatures (`history_normalizer.py:12-220`).
- **Trust boundaries are actively filtered.** Workspace config cannot escalate permissions/providers/hooks/MCP/escalation (`config_loader.py:193-318`); MCP config is provenance-aware and workspace entries cannot self-certify trust (`src/core/mcp/config.py:23-344`); SQLite is canonical and JSON snapshots are redacted projections (`sqlite_session_store.py`, `session_snapshot.py`).
- **Real local evidence exists for once-hypothetical boundaries:** real stdio/HTTP Streamable/SSE/WS MCP transports, real macOS sandbox enforcement, local HTTPS web channel, loopback relay, multi-client WS isolation, and TLS termination are covered by acceptance tests (audit-time rerun of MCP tests: 4 passed).
- **Several historical audit defects are genuinely closed in current source:** pipeline/preflight fail-open catches now fail closed (`pipeline/permissions.py:141-146,199-203,222-226,244-252,272-277,372-390`, `pipeline/preflight.py:153-157,199-203,222-226`); background bash sandbox wrapping and env scrubbing are fixed (`_bash_safety.py:884-913`, `_bash_exec.py:211-263`); the executor now splits newline as an operator (`bash_security.py:228-288`); broad autonomous allowlists cannot suppress shell gates (`tools_config.py:372-400`, `pipeline/permissions.py:303-320`); approval gates are pending-only and session/digest-bound; `delete_file` still strips model-supplied `user_approved` and remains gated (`pipeline/permissions.py:197-198,330`, `tool_execution_pipeline.py:114-116,150-152,224-225`); no direct registry bypass was reproduced (`_registry.py:446-479`). These are source-verified, not merely documented.

---

## 3. Critical Architectural Flaws

### C-1 — Server reports graph failures as `COMPLETED` (FAIL — defect)

- **Evidence (static analysis, `B:`):** `src/core/orchestration/inference_loop.py:543-550` routes graph exceptions to `_build_graph_failure_response`; `src/core/orchestration/inference_loop_responses.py:388-425` returns `{"assistant_message", "error", "exception"}` with **no `ok:false` and no `status:"failed"`**; `src/server/task_endpoints.py:487-493` sets `error_text` only when `not result.get("ok", True)`; `src/server/task_endpoints.py:513-515` then sets `TaskStatus.COMPLETED` because `error_text` is empty.
- **Executed probe (`B:`/`T:`):** `_build_graph_failure_response(...)` returned keys `['assistant_message', 'error', 'exception']`; `classify_headless_status()` classified that dict as `failed` (exit 1) — the CLI boundary is correct, the server boundary is not.
- **Impact:** A model/provider/tool-chain failure can be persisted and returned as a successful task with fallback text. This breaks unattended/server reliability and misleads operators.
- **Fix:** Make every failure envelope carry `ok:false`, `status:"failed"`, and a redacted `error`; make the server treat explicit `error` and non-terminal statuses as failure, not only `ok`. Add a server endpoint test using a scripted graph exception.
- **Post-audit remediation:** see §20. The baseline finding above is preserved as audit evidence; §20 records the verified working-tree fix.

---

### C-2 — "Safe" `tar`/`sed` allowlist entries execute arbitrary commands (FAIL — defect)

- **Evidence (static analysis, `B:`):** `src/tools/_security.py:119-177` places `sed`, `find`, and `tar` in `SAFE_COMMANDS` (auto-allowed without approval). `src/tools/_bash_safety.py:347-371` only partially blocks GNU `sed` `e`/`w` scripts and misses forms such as `1e id`; `:372-394` blocks several dangerous `tar` flags but not `--use-compress-program`; `:708-710,738-743` passes these segments to the safe path instead of tier-3 approval; `_bash_exec.py:192-205,280-287` executes them.
- **Executed read-only probe (`B:`/`T:`):** `bash_security.analyze_command()` classified `tar -tf - --use-compress-program='echo TAR_EXEC_TEST'`, `sed '1e id'`, and `find . -exec sed '1e id' \;` all as `SAFE`; piping empty input to the `tar` command printed `TAR_EXEC_TEST`, confirming the supplied program ran. The analyzer also classified `git\nstatus` as `SAFE` even though the executor splits newline as an operator.
- **Impact:** An allowlisted read-only command can execute arbitrary host commands. Inside an enforcing sandbox this is execution within the sandbox profile; with explicit unenforced opt-out it is arbitrary execution as the local user. This defeats the Tier-1 allowlist and approval model.
- **Fix:** Remove `tar`/`sed`/`find` from blanket `SAFE_COMMANDS` or require exact flag-shape allowlisting plus full GTFOBin analysis; block `--use-compress-program`, `--checkpoint-action`, `-exec`/`+`, and all `sed` `e`/`w` script commands; route remaining uses through tier-3 approval; add regression tests for each probe above.
- **Post-audit remediation:** see §20. The baseline finding above is preserved as audit evidence; §20 records the verified working-tree fix.

---

## 4. High-Risk Safety Issues

### H-1 — Status-less terminal and failure envelopes (FAIL — defect)

- `src/core/orchestration/inference_loop.py:517-542` catches `StopAsyncIteration`, ignores `final_state["run"]` / `verification_passed`, and returns only assistant text, work summary, and dry-run log. `src/cli/headless_stream.py:50-69` maps a dict without status/error to `complete`.
- `src/core/orchestration/inference_loop_responses.py:288-320` marks `ok:true, status:"completed"` for any non-failed/cancelled run state; `awaiting_approval`, `verifying`, `recovering`, or `running` states would be reported complete if they reach the builder.
- **Impact:** Authoritative state can be discarded on exception paths; server and CLI can declare success while work is unverified or unfinished.
- **Fix:** Build all terminal envelopes through one function that derives `ok`/`status` from `final_state` and fails closed on exception; keep the legacy permissive mapping only behind an explicit compatibility flag.

### H-2 — Any passing suite clears all red→green debt (FAIL — defect)

- `src/core/orchestration/graph/nodes/verification_node.py:406-420` treats *any* passing `tests`/`js_tests`/`cargo_test`/`go_test` or `custom_cmd_*` result as verifier success and calls `mark_debt_paid_by_verifier()`; `src/core/orchestration/graph/validation_authority.py:288-292` clears the entire `red_debt` set without comparing the failing target; completion consults that cleared set at `completion_contract.py:321-347`.
- **Impact:** A targeted failing test obligation can be erased by an unrelated passing suite or a permissive custom command, allowing completion without the promised red→green proof.
- **Fix:** Reuse the targeted matching logic already present at `validation_authority.py:275-281`; clear only debts whose exact targets were observed passing, and require an enforcing sandbox result.

### H-3 — Settlement reports rollback failure but does not guarantee disk state (FAIL — defect)

- `src/core/orchestration/graph/nodes/finalize_node.py:164-208` sets `settlement="rollback_unconfirmed"` when rollback raises, swallows the exception (`:204-205`), and marks the run failed (`:206-208`). `quality_report.py:11,48-55` reports `rollback_unconfirmed`.
- **Impact:** Unverified or failed mutations can remain on disk despite a failed run. The run status is honest, but the documented fail-closed disk guarantee is not enforceable.
- **Fix:** Escalate rollback failure to a hard error with an explicit residual-file manifest, keep the transaction open/quarantined, and add a test that asserts no modified files survive when rollback fails.

### H-4 — Streaming/parse errors can surface as empty successful completions (FAIL — defect)

- `src/core/inference/sse_stream_consumer.py:65-137` catches any iteration/parse exception, logs a warning, still calls `finalize_stream()`, and returns a `StreamedTurnText` (possibly empty) with default `finish_reason`/`usage`; `src/core/inference/runtime_call.py:214-225` unconditionally attaches `{"ok": True, "streamed": True}`; `src/core/inference/call_postprocess.py:7-14` only treats explicit `ok:false`/`error` as failure.
- **Impact:** Mid-stream network, decoder, or framing failures are indistinguishable from a legitimate empty answer; circuit breaker, fallback, and budget/usage accounting do not see an error.
- **Fix:** Propagate stream errors into `ok:false`/`error`, finalize usage only on clean completion, and add framed-failure tests for each streaming adapter.

### H-5 — MCP stdio resources expose arbitrary workspace files without secret filtering (FAIL — defect)

- `src/core/orchestration/mcp_stdio_server.py:260-296` enumerates workspace files, skipping only directory names (`.git`, `.venv`, `.codingAgent`, etc.); `:298-324` reads any resolved in-workdir file as `text/plain` and returns full contents. There is no `is_secret_path`/redaction check, unlike the read-tool guards.
- **Impact:** A local MCP client can read `.env`, private keys, or credential stores inside the workspace through `resources/read`; raw exception strings are also returned in error responses (`:322-323`).
- **Fix:** Apply the shared secret-path/redaction guard to enumeration and reads, exclude credential filenames and symlink/hardlink targets, and redact exception messages.

### H-6 — SWE-bench success path fabricates exact-node-ID credit (FAIL — defect)

- `src/core/evaluation/swebench.py:346-352` treats `returncode == 0` as pass; `:353-355` sets `f2p_ok`/`p2p_ok` to the *declared totals*; exact `PASSED` node-ID parsing exists only in the failure branch (`:356-370`). The command may be the instance-supplied `test_command` (`:299-305`).
- **Documentation conflict:** `README.md:111` states SWE-bench grading credits only exact pytest node IDs.
- **Impact:** A command that exits 0 without running the required tests receives full credit; evaluation success rates are not trustworthy.
- **Fix:** Parse observed node IDs on every path, verify each declared `fail_to_pass`/`pass_to_pass` ID explicitly, reject non-zero/unparseable output, and add an anti-gaming test with a trivial `exit 0` command.

### H-7 — Scheduler stop/start race can resurrect a stopped loop (FAIL — defect)

- `src/core/scheduler/worker.py:351-366` `start_scheduler()` clears the shared `_STOP_EVENT` and replaces `_THREAD`; `:369-395` `stop_scheduler()` clears `_THREAD`, `_JOB_EXECUTOR`, and `_RUNNING_JOBS` before joining with a 2-second timeout and shuts down `wait=False`.
- **Impact:** A concurrent start after stop can leave two loops active, lose timeout/failure tracking for in-flight jobs, and permit duplicate dispatch; running jobs can survive a reported stop.
- **Fix:** Hold `_LIFECYCLE_LOCK` across join, use a generation token per loop, do not clear `_RUNNING_JOBS` until futures complete, and test concurrent stop/start with a slow job.

### H-8 — Escalation one-use cap can be consumed twice in one CLI run (FAIL — defect)

- `src/cli/headless_runner.py:208-223` consumes the budget with the **task ID** as `run_id`; `src/core/orchestration/inference_loop.py:125-144` consumes it again with the **session ID** as `run_id` (or a fresh UUID when absent). `model_escalation.py:129-137` keys the budget solely on `run_id`.
- **Executed probe (`B:`/`T:`):** `consume_escalation_budget(orch, "task-1", "session-A")` and `consume_escalation_budget(orch, "session-A", "session-A")` both returned grants; final state showed `used=1` for the second run key.
- **Impact:** The advertised "one confirmed use per run" cap is not enforced across production call sites. Both grants use the same target, so this is not a second model switch today, but the invariant is false and future callers can exploit it. With no session ID, a fresh UUID per task makes the cap effectively per-task.
- **Fix:** Derive one immutable run ID at CLI entry, pass it explicitly to every consumer, and bind the grant digest to it; add a test that runs the real headless + inference-loop path once.

### H-9 — Anthropic preprocess override drops base sanitization (FAIL — defect)

- `src/core/inference/adapters/openai_compat_adapter.py:258,343-388,718-723` defines and calls `_preprocess_messages(messages, preserve_reasoning_content=False)`; `src/core/inference/adapters/anthropic_adapter.py:149-252` overrides it as a static method with only one parameter, so the override wins and base stripping of the boundary sentinel, `thinking_blocks`, and historical `reasoning_content` is not applied (`# type: ignore[override]` at `:150`).
- **Impact:** Outbound Anthropic payloads may retain keys the base adapter deliberately removes; the Anthropic payload builder re-adds some thinking fields (`:471-537`), so this may be partially intentional, but the incompatible signature is unverified against a live provider and risks 400s or unintended payload content.
- **Fix:** Align the override signature with the base method and explicitly document which sanitization steps Anthropic retains; add adapter-level payload tests.

### H-10 — Malformed `permissions.json` rules fail open and explicit `ALLOW` bypasses gates (FAIL — defect)

- `src/core/orchestration/permission_policy.py:123-135` converts an unknown behavior value to `Behavior.ALLOW`; `:296-321` converts an unknown `default_behavior` to `ALLOW` and skips malformed rules; `:324-389` returns an empty policy for missing/unreadable/malformed files; `:473-486,514-531` replaces it with a default whose only rule is `doom_loop=DENY` while the default stays `ALLOW`. `pipeline/permissions.py:330-331` lets an explicit `ALLOW` rule bypass the interactive gate for every tool except `delete_file`.
- **Impact:** A typo such as `{"pattern":"*","behavior":"alow"}` becomes an explicit allow rule and suppresses approval prompts for gated tools. `bash` still reaches the tier-3 gate, but the central permission gate is bypassed and other gated mutating tools can be auto-approved. This contradicts the fail-closed invariants in `docs/SPEC.md:17-18`.
- **Fix:** Treat unknown/malformed behavior and default behavior as `DENY`, reject the whole file on parse errors, and add tests for malformed rules and unknown defaults.

### H-11 — macOS SBPL profile grants broad `$HOME` reads behind a fixed denylist (FAIL — defect)

- `src/tools/sandbox.py:239-264` masks only a fixed list of credential directories/files; `:348-351` starts the generated profile with `(allow default)` followed by `(deny file-write*)`; `:367-390` adds only `/tmp` read denial and a few explicit read allows; `:392-412` adds credential denials last. `ARCHITECTURE.md:125` accurately describes credential masking but does not state that shell reads outside the workspace are broadly allowed.
- **Impact:** A command admitted through `bash` (for example an allowlisted `cat`) can read unmasked files elsewhere under `$HOME` — other repositories, application config, or dotfiles not on the fixed denylist. This weakens workspace confinement for shell reads even though file tools remain confined.
- **Fix:** Replace `(allow default)` with an explicit read allowlist rooted at the workspace, system paths, and approved `--sandbox-expose` paths; keep credential denies as defense in depth; add a macOS acceptance probe reading a non-denylisted home file.

### H-12 — Hook SHA-256 trust is bypassable by environment overrides (FAIL — defect)

- `src/core/orchestration/tool_hooks.py:62-66` lets `CODINGAGENT_TRUSTED_HOOKS_PATH` replace the user-owned hash store; `:99-113` returns trusted immediately when `CODINGAGENT_AUTO_TRUST_HOOKS` is `1|true|yes`; `:153-200` loads workspace hooks when trusted; `:309-363,365-392,394-436` execute hook commands through raw `/bin/sh -c`.
- **Impact:** In a trusted workspace, an actor who controls the environment can skip SHA-256 approval and run arbitrary shell commands on every matching tool call. This defeats the confirmation boundary described in `docs/SPEC.md:100-103` and `ARCHITECTURE.md:125`.
- **Fix:** Remove the auto-trust override or restrict it to an explicit CLI flag with a visible warning; pin the trusted-hash store to a user-owned path that workspace/environment cannot redirect; test that a modified hook hash is refused.

### H-13 — Scoped-approval canonicalization differs from the executed shell parse (FAIL — defect)

- `src/tools/command_approval.py:32-56` uses `shlex.split()` for approval: newline becomes whitespace and `；` is NFKC-normalized into a quoted literal `;`. The executor path uses `_normalize_command()` (`_bash_safety.py:68-79`, preserves newlines, fullwidth punctuation) and `split_shell_segments()` (`bash_security.py:228-288`, treats newline/`;` as operators) before `/bin/bash -c` execution (`_bash_exec.py:150-191`).
- **Executed probe (`B:`/`T:`):** `canonicalize_shell_command("git\nstatus")` → `"git status"` while `split_shell_segments("git\nstatus")` → two commands; `canonicalize_shell_command("echo ； id")` → `"echo ';' id"` while executor normalization turns the fullwidth semicolon into a shell operator.
- **Impact:** The text that receives exact-command approval is not the command sequence that executes, enabling an approved string to authorize a different shell action. `docs/SPEC.md:160` and `ARCHITECTURE.md:76` describe exact command identity, which is not achieved.
- **Fix:** Share one parser between approval and execution; reject any command whose canonical form differs from its normalized/segmented execution form; add differential fuzz tests across newlines, fullwidth punctuation, quoting, and control characters.

### H-14 — OTel exporter subscribes twice but detaches only one (FAIL — defect)

- `src/core/orchestration/orchestrator.py:165-175` constructs and subscribes one `OtelExporter` whenever the class is imported/available; `orchestrator_services_init.py:132-145` constructs and subscribes a second one during bootstrap when `OTEL_EXPORTER_OTLP_ENDPOINT`/`OTEL_SERVICE_NAME` is set; `orchestrator.py:574-583` unsubscribes only the currently stored `_otel_exporter`. Idempotency is per instance (`otel_exporter.py:47-64`), not per EventBus.
- **Impact:** With OTel enabled, one orchestrator can register two subscribers and leave one attached after `close()`, producing duplicate spans and a handler leak. This contradicts `ARCHITECTURE.md:107-111` and `docs/TASKLIST.md:700`.
- **Fix:** Centralize exporter creation in one place, check for an existing subscriber before subscribing, and unsubscribe every registered instance on close; add a two-start/close acceptance test.

### H-15 — Redaction is fail-open on error and raw exceptions are logged (FAIL — defect)

- `src/core/telemetry/tracer.py:191-212` assigns raw values or `str(v)` to span attributes when the redaction import or call raises; `src/core/observability/otel_exporter.py:136-143` returns raw text on redaction failure and that helper processes tool results/errors (`:200-226`); `src/server/task_endpoints.py:495-497` logs raw task exceptions with `log.exception()` before redacting only response fields (`:517-524`).
- **Impact:** Credentials or sensitive tool output can reach spans, logs, and telemetry despite the universal-redaction contract (`redaction.py:1-6`, `docs/TASKLIST.md:313-317`, `ARCHITECTURE.md:107-111`).
- **Fix:** Fail closed: drop attributes/events when redaction is unavailable, redact exception text before logging, and add tests that inject a redaction failure.

---

## 5. Major Missing Capabilities

- **No enforced retrieval-before-planning/edit contract.** Symbol graph and vector store exist and are used (`src/core/indexing/lsp_context.py:49-67`, `repo_context.py:295-316`, `vector_store.py:41-90`), but retrieval is best-effort rather than mandatory; `README.md` documents this limitation.
- **No step controller / durable plan memory.** The prior plan/step/debug graph is retired; the live frontier loop has bounded turn/tool budgets but no persisted plan-step verification object.
- **No general live adversarial-model or cross-provider accuracy evidence.** Existing live Ollama probes are bounded, file-delivered cases; external web/MCP channels, reverse proxies, and deployment exposure are unmeasured.
- **No production-grade server deployment certification.** Loopback, TLS termination, and TCP relay are tested; auth/session isolation under a real reverse proxy and multi-process deployment are not.
- **No declared `pytest-timeout` dependency** for the documented offline gate command (`pyproject.toml:21-29` vs `README.md:116-118`).

---

## 6. Workflow Reliability Issues

- Completion authority is deterministic and strict in the normal path (`completion_contract.py:249-347`), but H-2 and H-3 weaken its two strongest guarantees (red→green proof and disk settlement).
- Recovery-bound inconsistency: `canonical_routing.py:42-48` uses `recoveries <= recovery_limit` while `:114-120` and `verification_node.py:434-439` use `< recovery_limit`, permitting one extra recovery on one routing path (Medium).
- `MAX_GRAPH_ROUNDS` is exported (`inference_loop.py:22-24`, `routing_constants.py:42`) but the live runner performs a single graph invocation (`inference_loop.py:476-490`) and never calls `_prepare_next_round_state`; the round-loop guard in `inference_loop_rounds.py:166-221` has no live producer (Low).
- Multiple fail-open exception handlers: `runtime_policy.py:487-518` skips explicit config overrides on error; `:539-543` maps permission lookup failure to `PermissionKind.NONE`; `:579-585` ignores `is_tool_permitted()` exceptions; `:590-601` treats `_is_git_workspace()` `OSError` as `True`; `frontier_loop_node.py:277-285` and `frontier_turn_helpers.py:283-291` treat cancellation-probe exceptions as not-cancelled. Most are compensated by the execution pipeline's fail-closed gate (`permissions.py:66-91`), but they reduce diagnosability and defense in depth.

---

## 7. Tool System Weaknesses

- **Scoped bash approval is strict about broad allowlists** (`permissions.py:303-320`, `_bash_safety.py:773-779`) but **not as exact as documented**: `command_approval.py:32-56` rejects only a bare `*`; an operator string such as `rm -rf /tmp/*` is accepted verbatim and the shell expands the glob at execution. `autonomous_command_allowed()` (`:134-153`) requires only a resolvable workdir; the workdir is bound into the approval digest (`:95-113`) but is not part of allowlist matching. `README.md:109` overstates both properties (Medium).
- Approval gate session binding is permissive by design: `approval_gate.py:111-125` rejects only an explicitly different non-empty session, so an empty session on resolution can release a session-bound gate (Medium).
- `approval_node.py:150-156` verifies the displayed action digest, but `:197-205` may resume `next_action` without rechecking its arguments against that digest (Medium).
- `mcp_stdio_server.py:208-229` exposes all registered tool names/descriptions to inbound MCP clients, including tools hidden from the model-facing budget (Medium).
- Positive controls: no confirmed shell parser differential in the exact-command path, broad `--autonomous-approve bash`/`*` cannot suppress a shell gate, and `delete_file` retains its explicit prompt (verified in source and focused tests).

---

## 8. Repository Awareness Gaps

- Retrieval is available but not mandatory before edits; there is no measured retrieval-quality metric in the offline gate.
- Symbol graph and LSP context are integrated (`lsp_context.py`, `repo_context.py`), not dead as in the 2026-11-28 baseline.
- The `_get_workspace_config_paths()` seam noted in the prior audit remains a maintenance risk for config provenance, though the live loader filters untrusted keys.
- No external repository-content trust certification: repository content is treated as untrusted in prompt envelopes, but there is no live adversarial repository probe in this audit.

---

## 9. Memory System Evaluation

- SQLite `SqliteSessionStore` is canonical; JSON session snapshots are redacted, mode-`0600` projections and private mode avoids persistence (`src/core/session_snapshot.py:1-141`, `sqlite_session_store.py:189-610`).
- Cross-task read tracking is reset at task start (`inference_loop.py:146-154`), and history normalization strips provider signatures on model switch (`history_normalizer.py`).
- Gaps: streamed usage can be zero when providers omit usage (Medium), memory distillation and vector recall are opt-in, and no multi-process concurrency test backs the SQLite store claims (documented limitation).

---

## 10. Evaluation and Testing Gaps

- Full offline gate passes (5048 tests) and focused Phase 4 tests pass (24 tests). These prove deterministic paths, not model competence.
- H-6 makes SWE-bench success rates unreliable until fixed.
- `src/core/evaluation/_command_runner.py:44-65,158-172` enforces sandbox and minimal environment for test commands, but `swebench.py:187-221` clones/checks out repositories with raw `subprocess.run` and inherited environment (Medium).
- `scenario_evaluator.py:457-472,490-500` can leave global autonomous state enabled if setup raises after `set_autonomous(True)` (Medium); bash remains protected by exact-command approval, but other gated tools could be auto-approved afterward.
- CI exists and contains the jobs documented in `README.md:141`, but the acceptance job runs `tests/acceptance` unfiltered (`:243-245`) while README describes a marker-filtered offline gate; live tests currently rely on skip guards.
- CI has no explicit `permissions:` block and pins actions to mutable major tags (`:25`, `:27`, `:123`) — supply-chain hardening opportunity (Low).

---

## 11. Usability Problems

- Documented offline gate uses `--timeout=60` but `pytest-timeout` is not declared in `pyproject.toml`; a clean install cannot reproduce the command as written.
- `README.md:109` gives operators a false sense that wildcards and workdir binding are enforced in scoped bash approvals.
- Startup failures in scoped approval installation (`src/main.py:284-292`) and escalation policy installation (`:154-173`) are swallowed into debug logs; operators cannot see why an approval/escalation did not take effect.
- Model escalation requires three coordinated CLI flags; this is deliberately conservative but has no discovery helper beyond `--help`.

---

## 12. Performance Bottlenecks

- No new performance regressions were measured in this audit; single-run wall-clock observations from the prior audit remain non-SLA.
- Streamed token accounting is best-effort and may under-report cost; this is correctness as well as performance observability.
- `_run_agent_once` performs several optional imports and env probes per turn; no evidence this is material. Real VRAM/latency/token-waste ratios remain unmeasured.

---

## 13. Over-Engineered Components

- `MAX_GRAPH_ROUNDS` / `inference_loop_rounds.py` round machinery is effectively dead in the live path.
- MCP transport selection exists in two places (`mcp_client.py:501-559` supports stdio/http/ws; `manager.py:430-520` branches all four transports directly), creating drift risk.
- `quality_profiles.py` and `model_escalation.py` are small, focused policy modules and are not over-engineered; they provide clear trust boundaries.
- Vector store and KV-cache governor are opt-in but genuinely integrated; they are not dead subsystems.

---

## 14. Prioritized Fix List

Concrete change shapes, file-level edits, test targets, and acceptance criteria for every task below are in §18.

### Phase 1 — Critical stability and false-success fixes

| # | Task | Location | Prerequisites | Complexity | Expected impact |
|---|---|---|---|---|---|
| 1 | Unify failure envelopes: always emit `ok:false`, `status:"failed"`, redacted `error` from graph exceptions and `StopAsyncIteration`; make server classify `error`/non-terminal status as failure | `inference_loop.py:517-550`, `inference_loop_responses.py:288-320,388-425`, `task_endpoints.py:487-515`, `headless_stream.py:50-69` | Existing scripted graph-failure tests | Medium | Eliminates false `COMPLETED`; restores unattended/server trust |
| 2 | Targeted red→green debt matching on all verifier paths | `verification_node.py:406-420`, `validation_authority.py:275-292` | Debt tracker tests | Medium | Restores completion proof integrity |
| 3 | Make rollback failure explicit and non-silent with residual manifest | `finalize_node.py:164-208`, `quality_report.py` | Transaction snapshot tests | Medium | Enforces fail-closed disk settlement or honest quarantine |
| 4 | Propagate streaming errors instead of empty success | `sse_stream_consumer.py:65-137`, `runtime_call.py:214-225`, `call_postprocess.py` | Adapter payload tests | Medium | Circuit breaker/fallback see real errors |
| 1a | Remove GTFOBin-capable `tar`/`sed`/`find` from blanket safe list; route to approval | `_security.py:119-177`, `_bash_safety.py:347-394,708-743`, `_bash_exec.py:192-287` | Analyzer and executor tests for each probe in C-2 | Medium | Closes arbitrary command execution through "safe" commands |

### Phase 2 — Robustness and safety improvements

| # | Task | Location | Prerequisites | Complexity | Expected impact |
|---|---|---|---|---|---|
| 5 | Apply secret-path/redaction guard to MCP stdio resources and redact error strings | `mcp_stdio_server.py:208-357` | Shared redaction helpers | Medium | Closes workspace secret disclosure through MCP resources |
| 6 | Parse observed SWE-bench node IDs on success and reject vacuous exits | `swebench.py:299-377`, `README.md:111` | Anti-gaming test corpus | Low | Makes evaluation credit trustworthy |
| 7 | Single immutable run ID for escalation budget; pass explicitly to all consumers | `headless_runner.py:208-223`, `inference_loop.py:125-144`, `model_escalation.py:115-149` | Existing policy tests | Low | Enforces one-use-per-run invariant |
| 8 | Scheduler generation token and lifecycle lock across join | `scheduler/worker.py:351-395` | Concurrency test | Medium | Prevents duplicate dispatch and lost tracking |
| 9 | Align Anthropic preprocess signature and document sanitization policy | `anthropic_adapter.py:149-252` | Adapter payload tests | Low | Removes incompatible override and payload risk |
| 10 | Redact all headless output formats and exception envelopes | `headless_runner.py:355-401` | Existing redaction helpers | Low | Prevents secret leakage to stdout/logs |
| 4a | Fail closed on unknown/malformed permission-policy behavior | `permission_policy.py:123-135,296-321,473-531`, `permissions.py:330-331` | Policy fixture tests | Low | Restores fail-closed central gate |
| 4b | Share one parser between approval canonicalization and shell execution; reject divergent forms | `command_approval.py:32-56`, `_bash_safety.py:68-79`, `bash_security.py:228-288` | Differential fuzz tests | Medium | Makes exact-command approval exact |
| 4c | Remove hook auto-trust env bypass and pin trusted hash store | `tool_hooks.py:62-113,153-200,309-436` | Hook hash tests | Low | Restores SHA-256 confirmation boundary |
| 4d | Make redaction failure drop sensitive fields; redact exception logs | `tracer.py:191-212`, `otel_exporter.py:136-143,200-226`, `task_endpoints.py:495-497` | Injected-failure tests | Low | Restores universal-redaction contract |
| 4e | Replace macOS `(allow default)` with explicit read allowlist | `sandbox.py:348-412` | macOS acceptance probe | High | Confines shell reads to workspace/approved paths |
| 4f | Create/detach exactly one OTel exporter per EventBus | `orchestrator.py:165-175,574-583`, `orchestrator_services_init.py:132-145` | Two-start/close test | Low | Removes duplicate spans and handler leak |

### Phase 3 — Capability and documentation improvements

| # | Task | Location | Prerequisites | Complexity | Expected impact |
|---|---|---|---|---|---|
| 11 | Correct README claims on scoped bash (embedded globs, workdir matching) and document exact semantics | `README.md:109`, `command_approval.py:32-56,134-153` | Phase 2 decision on glob policy | Low | Removes overstated safety guarantee |
| 12 | Declare `pytest-timeout` and align CI acceptance job with offline marker filter | `pyproject.toml:21-29`, `.github/workflows/ci.yml:243-245`, `README.md:116-123` | Dependency update | Low | Reproducible documented gate |
| 13 | Harden approval binding: session required for bound gates, revalidate `next_action` digest on resume | `approval_gate.py:111-125`, `approval_node.py:197-205`, `permissions.py:333-352` | Approval integration tests | Medium | Closes residual forgery/staleness surface |
| 14 | Make retrieval-before-edit an explicit, measured contract or keep it clearly best-effort | `repo_context.py`, `lsp_context.py`, `README.md` | Product decision | High | Removes repo-awareness ambiguity |
| 11a | Document or remove the TUI `/mcp add --yes` confirmation bypass and extend the boundary guard to `src.cli` | `SPEC.md:43`, `README.md:44,150`, `_slash_session_commands_mixin.py:112-207`, `test_tui_boundary_guard.py:8-23` | Product decision on `--yes` | Low | Aligns consent/boundary claims with code |
| 11b | Scrub generic `_KEY` and URL secrets in hook environments | `tool_hooks.py:227-253` | Hook tests | Low | Prevents credential exposure to trusted hooks |
| 11c | Enforce repo-wide module-size rule or narrow the documented claim | `docs/TASKLIST.md:302-309`, `tests/unit/test_module_sizes.py` | Complexity policy decision | Low | Removes false complexity-control claim |
| 11d | Correct stale plan/transport documentation (CI workflow, tool budgets, HTTP/SSE clients) | `docs/plan/2026-11-29-python-viability-tools-mcp-plan.md:7,85`, `mcp_client.py:1-7` | Documentation pass | Low | Removes misleading onboarding information |

### Phase 4 — Advanced features and external certification

| # | Task | Location | Prerequisites | Complexity | Expected impact |
|---|---|---|---|---|---|
| 15 | Real reverse-proxy / external-exposure certification with auth and server isolation | `tests/acceptance/test_live_server_orchestrator.py`, deployment config | Explicit user authorization and approved endpoint | High | Converts documented-only server claims into evidence |
| 16 | Broad live adversarial-model corpus across providers | acceptance/e2e suites | Approved providers/models | High | Moves beyond file-delivered deterministic probes |
| 17 | Multi-process SQLite concurrency and Windows/Linux sandbox validation | `sqlite_session_store.py`, sandbox acceptance tests | Target OS runners | High | Closes platform and concurrency gaps |
| 18 | Remove dead round machinery or re-wire it to the live runner | `inference_loop_rounds.py`, `inference_loop.py:22-24,476-490` | Graph design decision | Medium | Reduces misleading API surface |

---

## 15. PASS/FAIL Check Table

| # | Check | Status | Evidence type | Exact evidence (`B:` unless noted) | Command/result |
|---|---|---|---|---|---|
| 1 | Exact artifact frozen; clean tree; no unpushed commits | **PASS** | static analysis | `git rev-parse HEAD`, `git status --short`, `git branch -vv`, `git log --all --not --remotes` | `450ab52`; empty status; `main [origin/main]`; empty unpushed list |
| 2 | Offline unit/integration/acceptance/e2e gate | **PASS** | executed test | tests/unit, tests/integration, tests/acceptance, tests/e2e; markers exclude `real_llm`, `lmstudio`, `ollama` | 5048 passed, 1 skipped, 19 deselected, 3 subtests passed in 104.92s |
| 3 | Lint and type gates | **PASS** | executed test | `src`, `tests`, `tui`; `src`, `tui/tui_src` | ruff all passed; mypy exit 0 |
| 4 | Focused Phase 4 tests | **PASS** | executed test | `tests/unit/test_scoped_command_approval.py`, `test_quality_profiles.py`, `test_model_escalation_policy.py` | 24 passed |
| 5 | Real local MCP stdio/HTTP/SSE/WS transports | **PASS** | executed test | `tests/acceptance/test_real_mcp_{stdio,http,sse_ws}_transport.py` | 4 passed in 0.53s; loopback/local only |
| 6 | Six-node graph, strict state, recursion limits | **PASS** | static analysis | `builder.py:28-63`, `state_schemas.py:355-356`, `runner.py:226-268` | — |
| 7 | Headless exit-code classification on explicit errors | **PASS** | executed test + static analysis | `headless_stream.py:50-78`, in-process probe of `_build_graph_failure_response` | graph-failure dict → `failed`, exit 1 |
| 8 | Server failed-task classification | **FAIL — defect** | static analysis + executed probe | `task_endpoints.py:487-515`, `inference_loop_responses.py:388-425` | failure envelope has no `ok`; server assigns `COMPLETED` |
| 9 | Terminal envelope preserves authoritative state | **FAIL — defect** | static analysis | `inference_loop.py:517-542`, `inference_loop_responses.py:288-320` | `StopAsyncIteration` path drops `run` state; non-terminal states map to `completed` |
| 10 | Red→green validation debt authority | **FAIL — defect** | static analysis | `verification_node.py:406-420`, `validation_authority.py:288-292`, `completion_contract.py:321-347` | any passing suite clears all debt |
| 11 | Fail-closed disk settlement | **FAIL — defect** | static analysis | `finalize_node.py:164-208` | rollback exception swallowed; `rollback_unconfirmed` |
| 12 | Streaming error propagation | **FAIL — defect** | static analysis | `sse_stream_consumer.py:65-137`, `runtime_call.py:214-225` | exceptions logged, `ok:True` retained |
| 13 | MCP stdio resource secret filtering | **FAIL — defect** | static analysis | `mcp_stdio_server.py:260-324` | any in-workdir file readable as text |
| 14 | SWE-bench exact-node-ID grading | **FAIL — defect** | static analysis | `swebench.py:346-377`, `README.md:111` | success branch fabricates counts |
| 15 | Scheduler stop/start lifecycle | **FAIL — defect** | static analysis | `scheduler/worker.py:351-395` | shared stop event/thread cleared before join |
| 16 | Escalation one-use-per-run cap | **FAIL — defect** | static analysis + executed probe | `headless_runner.py:208-223`, `inference_loop.py:125-144`, `model_escalation.py:115-149` | two grants for one session with mixed run IDs |
| 17 | Scoped bash broad-allowlist exclusion | **PASS** | static analysis | `permissions.py:299-320`, `_bash_safety.py:773-779`, `command_approval.py:134-153` | broad bash/`*` cannot suppress gate |
| 18 | Scoped bash "wildcards rejected, workdir-bound" claim | **FAIL — defect** | static analysis | `command_approval.py:32-56,134-153`, `README.md:109` | only bare `*` rejected; workdir not in allowlist match |
| 19 | Workspace config cannot enable escalation/providers/hooks | **PASS** | static analysis | `config_loader.py:193-318`, `model_escalation.py:17,30-39` | trusted sources only; workspace keys filtered |
| 20 | Secret redaction in all headless formats | **FAIL — defect** | static analysis | `headless_runner.py:355-401` vs `:347-364` | JSON result redacted; raw/text/stream and JSON exceptions not |
| 21 | README CI workflow claim | **PASS** | static analysis | `README.md:141`, `.github/workflows/ci.yml:22-263` | workflow exists with claimed jobs |
| 22 | Documented offline gate reproducibility from clean install | **FAIL — defect** | static analysis | `README.md:116-118`, `pyproject.toml:21-29`, `ci.yml:243-245` | `pytest-timeout` undeclared; acceptance job unfiltered |
| 23 | English-only report/documentation text | **PASS** | static analysis | `docs/audit/audit-instructions.md:512-575`, current docs | legacy Estonian tokens only in parentheticals |
| 24 | TUI `/mcp add` mandatory confirmation | **FAIL — defect** | static analysis | `SPEC.md:43`, `README.md:44`, `_slash_session_commands_mixin.py:112-115,151-207` | typed `--yes` writes without modal; manager still blocks untrusted startup |
| 25 | TUI bridge-only backend import claim | **FAIL — defect** | static analysis | `test_tui_boundary_guard.py:8-23`, `_slash_model_commands_mixin.py:23-27,53-55`, `README.md:150` | guard excludes `src.cli`; direct CLI imports exist |
| 26 | Plan document CI claim | **FAIL — defect** | static analysis | `docs/plan/2026-11-29-python-viability-tools-mcp-plan.md:7`, `.github/workflows/ci.yml:1-247` | "no CI workflow" contradicts tracked workflow |
| 27 | Safe command allowlist cannot execute host commands | **FAIL — defect** | static analysis + executed probe | `_security.py:119-177`, `_bash_safety.py:347-394,708-743`, `bash_security.analyze_command()` | `tar --use-compress-program`, `sed '1e id'`, `find -exec sed '1e id'` all `SAFE`; tar probe executed `echo` |
| 28 | Malformed permission policy fails closed | **FAIL — defect** | static analysis | `permission_policy.py:123-135,296-321,473-531`, `permissions.py:330-331` | unknown behavior → `ALLOW`; explicit allow bypasses gate |
| 29 | Scoped approval text equals executed shell parse | **FAIL — defect** | static analysis + executed probe | `command_approval.py:32-56`, `_bash_safety.py:68-79`, `bash_security.py:228-288` | `git\nstatus` and `echo ； id` canonicalize differently from execution |
| 30 | Hook SHA-256 confirmation cannot be bypassed | **FAIL — defect** | static analysis | `tool_hooks.py:62-66,99-113,309-436` | `CODINGAGENT_AUTO_TRUST_HOOKS=1` skips all hash checks |
| 31 | Enforcing sandbox masks host credential dirs | **PASS** | static analysis | `sandbox.py:239-264,392-412` | fixed credential denylist applied last-match-wins |
| 32 | Enforcing sandbox confines shell reads to workspace | **FAIL — defect** | static analysis | `sandbox.py:348-390` | `(allow default)` permits broad `$HOME` reads |
| 33 | Hook environment scrubs common secret keys | **FAIL — defect** | static analysis | `tool_hooks.py:227-253` | generic `_KEY`/`DATABASE_URL` not scrubbed |
| 34 | OTel exporter subscribed once per EventBus and detached on close | **FAIL — defect** | static analysis | `orchestrator.py:165-175,574-583`, `orchestrator_services_init.py:132-145` | two subscriptions; one unsubscribe |
| 35 | Redaction fails closed | **FAIL — defect** | static analysis | `tracer.py:191-212`, `otel_exporter.py:136-143,200-226`, `task_endpoints.py:495-497` | raw values/exceptions on redaction failure |
| 36 | Repo-wide `<=400` LOC rule enforced | **FAIL — defect** | static analysis | `docs/TASKLIST.md:302-309`, `tests/unit/test_module_sizes.py:1-24` | only node files checked, with 600-line limit |
| 37 | Live provider competence/adversarial/external exposure | **FAIL — unverified / blocked** | static analysis | no authorized live call in this audit | external actions not attempted |

---

## 16. Mock Limitations and Live-Provider Results

- The executed offline gate (5048 tests) proves code-path shape, payload construction, parsing, framing, cancellation plumbing, permission routing, and exit-envelope logic. It does **not** prove model competence, real token/VRAM use, provider latency, real OS sandbox enforcement, multi-process concurrency, or resistance to adversarial model output.
- The 4 real MCP acceptance tests exercise local stdio and loopback HTTP/SSE/WS servers with local fixtures. They are not external MCP server certification, nor proof of hostile server behavior.
- The three read-only in-process probes (graph-failure classification, escalation double-consumption, and tar/sed/approval canonicalization) prove those specific code-path behaviors only; they did not mutate the repository, contact a provider, or exercise a hostile model. They are not a general penetration test.
- Scripted adapters and permission mocks prove configured policy routing and fail-closed harvesting only. Server `TestClient` coverage proves dependency order, locks, and event filtering, not live multi-client HTTP/reverse-proxy/deployment exposure.
- Historical live Ollama, Gemini, HTTPS loopback, TCP relay, sandbox-exec, and WebSocket evidence is documented in `docs/audit/2026-11-28-follow-up-audit.md` §12. No new live provider call was made in this audit; no provider, model, endpoint, or credential was used. Live-provider rows are therefore `FAIL — unverified`/`FAIL — blocked`, not `defect`.

---

## 17. Medium and Low Findings (Severity-Grouped)

### Medium

- **M-1 — Approval session binding accepts empty resolution session.** `src/core/orchestration/approval_gate.py:111-125` rejects only an explicitly different non-empty session; an empty `session_id` on `resolve()` releases a session-bound gate. Gates are registered without an explicit session at `pipeline/permissions.py:333-352`, so binding relies on the current `ContextVar`. Impact is bounded: the server approval endpoint validates token/session/digest at `src/server/app.py:82-112,291-300`.
- **M-2 — Non-loopback exposure guard is launcher-specific.** `src/server/server_config.py:43-66` recognizes uvicorn CLI flags and three env vars, otherwise assumes `127.0.0.1`; a different ASGI launcher binding `0.0.0.0` can bypass `validate_server_exposure()` (`:80-86`). The explicit `run_server()` host path is validated at `src/server/app.py:546-550`.
- **M-3 — Headless redaction is format-dependent.** `src/cli/headless_runner.py:347-364` redacts NDJSON and JSON result payloads; `:365-384` prints raw/text/stream assistant text without redaction, and `:396-399` emits an unredacted JSON exception envelope. Stream-json exceptions do redact via `StreamJsonEmitter.emit_final_result()` (`headless_stream.py:169-184`).
- **M-4 — Raw provider/MCP error material can escape redaction boundaries.** `openai_compat_adapter.py:604-680,765-776` returns `raw` provider bodies; `src/core/mcp/manager.py:668-673,289-324` stores and publishes `str(exc)`; `mcp_stdio_server.py:322-323` returns raw exception strings in JSON-RPC errors. No universal redaction is applied at those surfaces.
- **M-5 — `custom_cmd_*` results can pay targeted debt.** The blanket clearing in H-2 is reachable from any `custom_cmd_*` success (`verification_node.py:409-416`), while targeted matching exists only on the other path (`validation_authority.py:275-281`).
- **M-6 — Recovery bound differs by one across routing paths.** `canonical_routing.py:42-48` uses `<= recovery_limit`; `:114-120` and `verification_node.py:434-439` use `< recovery_limit`.
- **M-7 — Scenario evaluator can leave global autonomous state enabled.** `scenario_evaluator.py:457-472` saves and mutates autonomous state, then `:490-500` sets the saved value to `None` on setup exception, disabling restoration. Exact-command bash approval still applies (`tools_config.py:403-410`), but other gated tools could auto-approve afterward.
- **M-8 — MCP stdio `tools/list` exposes all registry entries.** `mcp_stdio_server.py:208-229` returns every registered name/description, including tools hidden from the model-facing budget (`tool_budget.py:49-73`).
- **M-9 — Streamed usage can under-report tokens.** `streaming.py:60-154,314-353` accumulates only chunks that contain usage fields; `runtime_call.py:167-191` keeps prior zeros otherwise, and `llm_manager.py:818-839` skips final telemetry for zero counts.
- **M-10 — TUI `/mcp add --yes` skips the documented confirmation.** `_slash_session_commands_mixin.py:112-115,151-153` writes config immediately, while the modal lives only in the `else` branch (`:154-207`). `docs/SPEC.md:43` and `README.md:44` state the modal is required. Untrusted workspace servers are still refused at manager startup (`src/core/mcp/manager.py:401-426`), so this is a documented consent-flow inconsistency, not an untrusted-start bypass.
- **M-11 — TUI boundary guard omits `src.cli`.** `tests/unit/test_tui_boundary_guard.py:8-23` recognizes only `src.core`, `src.tools`, and `src.inference`; presentation code imports CLI helpers directly at `_slash_model_commands_mixin.py:23-27,53-55`. `README.md:150` and `docs/TASKLIST.md:674-675` claim bridge-only backend imports.
- **M-12 — SWE-bench checkout is outside the enforcing sandbox.** `swebench.py:187-221` uses raw `subprocess.run` with inherited environment for clone/checkout, while test commands use the enforcing sandbox and scrubbed env (`_command_runner.py:44-65,158-172`). Git argument injection is mitigated by list-form args, `--`, and rejection of leading-dash/control characters (`swebench.py:179-184`).
- **M-13 — Hook environment scrubbing misses common secret names.** `tool_hooks.py:227-247` strips tokens `API_KEY`, `PRIVATE_KEY`, `SECRET`, `TOKEN`, `PASSWORD`, `PASSWD`, `CREDENTIAL`, `AUTH` but not generic `_KEY` or `DATABASE_URL`; the copied environment is passed to raw shell hooks (`:329-336,383-390,419-427`). The sandbox scrubber already handles `_KEY` (`sandbox.py:60-68`), so this is an inconsistency in the hook path.
- **M-14 — CI acceptance job collects live-marked tests without exclusion.** `.github/workflows/ci.yml:230-245` runs all of `tests/acceptance` with no `-m` filter; `test_live_ollama_task_completion.py:22`, `test_live_ollama_adversarial.py:26`, and `test_live_ollama_context_waste.py:28` are marked live and rely on endpoint skip guards. A runner with a matching local model could execute live calls despite `README.md:139`.
- **M-15 — `<=400` LOC rule is documented but not enforced repo-wide.** `docs/TASKLIST.md:302-309` states the complexity limit; `tests/unit/test_module_sizes.py:1-24` checks only `src/core/orchestration/graph/nodes/*.py` with a 600-line limit. Most `src/` and `tui/` files exceed 400 lines; the largest is `src/cli/doctor_cmd.py` (1057 lines).
- **M-16 — Anti-gaming "rejects vacuous tests and hardcoded returns" is overstated as a general layer.** `docs/TASKLIST.md:695-696` but `default_scenarios.py:14-23` only returns 23 scenarios; checks are scenario-specific commands (`:53-63,80-84`) and fixture regressions (`tests/unit/test_evaluation_anti_gaming.py:36-93`). There is no universal rejecter; with H-6, SWE-bench credit is not yet trustworthy.

### Low

- **L-1 — Dead graph-round guard.** `MAX_GRAPH_ROUNDS` (`inference_loop.py:22-24`, `routing_constants.py:42`) is not used by the single-invocation live runner (`inference_loop.py:476-490`); `inference_loop_rounds.py:166-221` has no live producer.
- **L-2 — Documented gate is not clean-install reproducible.** `README.md:116-118` uses `--timeout=60`, but `pytest-timeout` is absent from `pyproject.toml:21-29`; CI acceptance runs `tests/acceptance` unfiltered (`.github/workflows/ci.yml:243-245`) while the README describes marker filtering.
- **L-3 — CI supply-chain hardening is minimal.** `.github/workflows/ci.yml:1-21` has no `permissions:` block and pins actions to mutable major tags (`:25`, `:27`, `:123`).
- **L-4 — MCP transport selection is duplicated.** `mcp_client.py:501-559` supports stdio/http/ws while `manager.py:430-520` branches all four transports directly, risking drift.
- **L-5 — Fallback has no credential preflight.** `provider_fallback.py:137-235` does not check auth readiness before calling candidates; it fails safely but adds noise/latency.
- **L-6 — Escalation documentation overclaims trusted sources.** `README.md:161`, `docs/TASKLIST.md:728`, and the plan document describe `tui`/`user_config` escalation sources; `model_escalation.py:17,80-107` allows them, but the only production installer is CLI (`src/main.py:154-170`, `source="cli"`). Fail-closed, so no unauthorized path.
- **L-7 — "Active provider exclusively in UserPrefs" is too absolute.** `ARCHITECTURE.md:104` and `docs/TASKLIST.md:381` overstate; `provider_config.py:99-153` still writes `active` into explicitly configured non-bundled provider JSON. Bundled defaults are protected.
- **L-8 — Plan document falsely says there is no CI workflow.** `docs/plan/2026-11-29-python-viability-tools-mcp-plan.md:7` vs `.github/workflows/ci.yml:1-247` and `README.md:141`.
- **L-9 — Plan document still says tool budget counts "need correction".** `docs/plan/2026-11-29-python-viability-tools-mcp-plan.md:85` vs implemented 10/10/14/18 constants and MCP caps (`runtime_policy.py:5-8,660-786`).
- **L-10 — Stale MCP transport comment.** `src/core/mcp/mcp_client.py:1-7` says HTTP/SSE is deferred to `S3-A-http`, but HTTP and SSE clients exist (`mcp_http_client.py:1-96`, `mcp_sse_client.py:18-113`) and the manager supports all transports (`manager.py:8,392`).

---

## 18. Implementation Appendix — Change Shapes and Test Targets

> **Status:** design guidance only. No remediation code, tests, configuration, or documentation beyond this report was changed during the audit. Every item below is derived from the verified source locations in §15 and is intended to be applied in the dependency order of §14.

### 18.1 Review verdict after re-check

| ID | Review verdict | Implementation nuance |
|---|---|---|
| C-1 | **Retained** | Both the CLI and server need the same envelope contract; the CLI is already stricter than the server. |
| C-2 | **Retained** | The read-only `tar` probe executed the supplied program; the fix must be parser-independent, not another regex patch. |
| H-1 | **Retained** | `StopAsyncIteration` and non-terminal states are the two concrete sources of status-less "success". |
| H-2 / H-3 | **Retained** | Targeted matching logic already exists in `validation_authority.py`; reuse it instead of adding a second authority. |
| H-4 | **Retained** | `consume_sse_stream()` is annotated `-> str` but returns `StreamedTurnText`; the error channel must be explicit. |
| H-5 | **Retained** | The shared `is_secret_path()`/`redact_secrets()` helpers already exist; MCP stdio simply does not call them. |
| H-6 | **Retained** | The success branch credits declared totals without observing node IDs; this is a grading defect, not just a doc issue. |
| H-7 | **Retained** | The race is real; the fix must preserve in-flight job tracking across stop/start. |
| H-8 | **Retained** | Two production call sites derive different `run_id` values; the cap is keyed only on `run_id`. |
| H-9 | **Retained, narrowed** | Anthropic may intentionally keep some thinking fields; the defect is the incompatible override signature and undocumented policy, not necessarily the retained fields. |
| H-10 | **Retained, narrowed** | An absent `permissions.json` defaulting to `ALLOW` is backward-compatible behavior; unknown/malformed values must still fail closed. |
| H-11 | **Retained, staged** | `(allow default)` exists for system-tool compatibility. Replace it with a strict workspace-only profile and keep the current profile as an explicit compatibility mode. |
| H-12 | **Retained** | The environment overrides appear only in the audit report and one test; production has no dependency on them. |
| H-13 | **Retained** | Approval and execution must share one parser; this also closes the "embedded wildcard/glob" doc gap in M-5/README:109. |
| H-14 / H-15 | **Retained** | Both are conditional on optional telemetry being enabled but violate the stated contract when it is. |
| M-10 | **Product decision** | `/mcp add --yes` is internally documented in the usage string but externally documented as always requiring a modal. Either remove the flag or explicitly document it as an operator bypass. |

### 18.2 Global implementation rules

1. **One result envelope.** No code path may return an orchestrator result without `ok: bool` and `status: "completed" | "failed" | "cancelled"`. Failure envelopes must carry a redacted `error`; success envelopes may omit it.
2. **One shell parse.** Exact-command approval, digests, and execution must all derive from the same normalized `split_shell_segments()` output. If approval text and execution text differ, reject before execution.
3. **Fail-closed redaction.** If redaction is unavailable, drop the field or event. Never fall back to raw text.
4. **No silent authority clearing.** Validation debt, rollback state, and task status may change only through explicit, tested transitions that record their evidence.
5. **Regression test first.** Every fix below should land with a test that fails against `450ab52` and passes after the change. Live provider calls are not required for any of these tests.
6. **No behavior hidden in docs only.** Where a guarantee is documented (server status, scoped bash, SWE-bench credit, TUI consent, module size), either implement it or narrow the documentation in the same change.

### 18.3 Finding-by-finding implementation details

#### 18.3.1 C-1 + H-1 — Single fail-closed result envelope

- **Change:** add one builder, for example `build_run_envelope()` in `src/core/orchestration/inference_loop_responses.py` (a separate small module is acceptable if it avoids file bloat). It should accept `orch`, `final_state`, `assistant_message`, `work_summary`, and an optional `error`, then return the canonical dict.
- **Required keys:** `ok`, `status`, `assistant_message`, `work_summary`, `dry_run_intercepted`, `usage`, and optional redacted `error`/`errors`, `quality_report`, `cancelled`/`canceled`.
- **Status precedence:** cancellation first; then explicit failure from `run.status`/`run.outcome` in (`failed`, `error`), `verification_passed is False`, `errors`, or `last_result.error`; then non-terminal states (`running`, `verifying`, `awaiting_approval`, `recovering`, `pending`, `in_progress`, `blocked`) as `failed`; only a terminal success state maps to `completed`.
- **Call sites:** `inference_loop.py:516` success return, `inference_loop.py:517-542` `StopAsyncIteration`, and `inference_loop.py:543-550` graph exception all call the builder. `_build_graph_failure_response()` still attempts the best-effort fallback model, but fallback text may not change `ok` or `status`.
- **Server:** add a pure helper in `src/server/task_endpoints.py` such as `_classify_result(result) -> tuple[str, str | None, bool]` that checks `ok is False`, `error`, `status`, and non-terminal statuses before the existing `cancel_event` override. Replace the `if not result.get("ok", True)` line at `:491` and the `error_text`-only status decision at `:513`. If both an error and cancellation are present, failure must win.
- **Tests:** new `tests/unit/test_run_envelope_contract.py`; extend `tests/unit/test_inference_loop.py`, `tests/unit/test_server_app.py`, and `tests/unit/test_headless_streaming.py`. Cases: graph exception, `StopAsyncIteration` with `verification_passed=False`, non-terminal final state, server scripted graph failure → `FAILED`, CLI exit code still 1 for explicit error.
- **Acceptance:** grep-level invariant — every `return {` in the inference-loop response path either comes from the builder or is a test fixture. No server task can be `COMPLETED` while the envelope contains `error` or a non-terminal status.

#### 18.3.2 C-2 + H-13 + H-10 + H-12 — Shell and trust-boundary hardening

- **C-2 command list:** remove `find`, `sed`, and `tar` from `SAFE_COMMANDS` in `src/tools/_security.py:119-177`. Add them to `TIER3_COMMANDS` in `src/tools/_approval.py` so they require explicit approval unless an exact operator-approved command exists. Do not rely on flag blocklists alone.
- **C-2 flag blocks:** even on the approval path, continue blocking `--use-compress-program`, `--checkpoint-action`, `--to-command`, `--rsh-command`, `find -exec/-execdir/-ok/-okdir`, and all `sed` `e`/`w` script forms including `1e id` and `w file`. Keep `tar -t/--list` available only through an exact approved form.
- **H-13 shared parser:** move `canonicalize_shell_command()` logic into `src/tools/bash_security.py` next to `split_shell_segments()`. The canonical form should be `shlex.join(segments[0])` only when the normalized command has exactly one segment and no operators. `command_approval.py` becomes a thin wrapper/re-export. `compute_bash_action_digest()` and `_check_tier3_approval()` must consume the same canonical string.
- **H-13 rejections:** reject newlines, carriage returns, and any fullwidth punctuation that NFKC-normalizes into an operator. Quoted literal semicolons that remain a single token are acceptable because the executor re-quotes the token.
- **H-10 policy parsing:** in `permission_policy.py`, unknown behavior values and unknown `default_behavior` become `Behavior.DENY`, not `ALLOW`; malformed rule entries invalidate the whole file rather than being skipped. An absent file may keep the current default policy for compatibility, but a malformed file must log a visible warning and use `make_default_policy()`. Explicit `ALLOW` may bypass the interactive gate only for tools that are not permanently gated (`bash` and `delete_file` stay gated).
- **H-12 hook trust:** delete the `CODINGAGENT_AUTO_TRUST_HOOKS` and `CODINGAGENT_TRUSTED_HOOKS_PATH` production overrides. Pin the trusted hash store to a user-owned path derived from `get_hooks_path()`. Tests should monkeypatch `_trusted_hooks_store_path()` or `is_project_hook_hash_trusted()` directly instead of setting environment variables.
- **H-11 sandbox profile:** add a strict SBPL generator that starts with `(deny file-read*)` and then explicitly allows only the workspace, private temp, `/usr`, `/bin`, `/sbin`, `/System`, `/Library`, and `--sandbox-expose` paths. Keep today's profile as an explicit `compat` mode. A macOS acceptance probe must attempt to read a non-denylisted `$HOME` file and fail in strict mode.
- **M-13 hook env:** extend `_SECRET_ENV_KEY_TOKENS` in `tool_hooks.py` with `_KEY`, `DATABASE_URL`, and connection-string markers; reuse the sandbox scrubber's convention.
- **Tests:** `tests/unit/test_bash_security_bypass_vectors.py`, `test_bash_gate_bypasses.py`, `test_bash_tool_denylist.py`, `test_scoped_command_approval.py`, `test_permission_policy.py`, `test_permission_policy_enforcement.py`, `test_task31_defense_in_depth.py`. Analyzer-level tests must assert the command is blocked before any execution is attempted.
- **Acceptance:** the three executed audit probes become negative regression tests; no probe command is auto-allowed.

#### 18.3.3 H-2 + H-3 — Validation debt and rollback settlement

- **H-2 debt matching:** replace the no-argument `mark_debt_paid_by_verifier()` at `validation_authority.py:288-292` with `mark_debt_paid_by_passed_results(results)` or reuse the existing targeted matcher at `:256-281`. For each observed passing `tests`/`js_tests`/`cargo_test`/`go_test`/`custom_cmd_*` result, clear only debts whose normalized target is observed passing. A broad pytest run may clear generic Python debt but not targeted `pytest test_a.py` debt unless that target is actually present. A `custom_cmd_*` result with no observable command/target clears nothing.
- **H-2 completion:** keep `verification_passed=False` while `unpaid_debt()` is non-empty; the existing `completion_contract.py` check then remains authoritative.
- **H-3 settlement:** in `finalize_node.py:191-208`, never swallow a rollback exception. Set `settlement="rollback_failed"`, attach a redacted residual-file manifest to `state["errors"]` and `quality_report`, and keep the run failed. Only set `settlement="rolled_back"` when `rollback_step_transaction()` returns `ok is True`.
- **H-3 manifest API:** if the transaction manager lacks a read-only file list, add `list_step_transaction_files()` or expose the snapshot's modified-path set. Do not copy file contents into the manifest; paths only, redacted.
- **M-6 recovery bound:** choose one boundary (`< recovery_limit` is already used in two of three places) and update `canonical_routing.py:42-48` plus tests so one path cannot grant an extra recovery.
- **Tests:** debt fixture tests in `tests/unit/test_validation_authority.py` or a new targeted file; settlement tests near `tests/unit/test_finalize_node.py`/transaction tests. Cases: unrelated passing suite, targeted exact pass, broad suite, permissive custom command, rollback raises, rollback returns `ok:false`, rollback succeeds.
- **Acceptance:** no red→green debt is cleared without an observed matching pass; no failed run reports `rolled_back`; rollback failure includes a residual manifest.

#### 18.3.4 H-4 + M-9 — Streaming failures and usage accounting

- **H-4 error channel:** change `consume_sse_stream()` to return an explicit result object, for example `StreamConsumption(text: StreamedTurnText, error: str | None)`, or add an `error: str | None = None` field to `StreamedTurnText`. Fix the incorrect `-> str` annotation at `sse_stream_consumer.py:30`.
- **H-4 exception path:** in the `except` at `:126-127`, redact the exception text, set `error`, and mark `finish_reason="error"`. `finalize_stream()` may still be called to close UI events, but it must not turn the turn into a clean success.
- **H-4 caller:** in `runtime_call.py:214-225`, attach `{"ok": False, "error": result.error}` when an error is present; otherwise attach `{"ok": True, "streamed": True}` as today. `call_postprocess.is_error_result()` already recognizes explicit `error`, so circuit breaker and fallback become active without further changes.
- **M-9 usage:** accumulate usage from final chunks, add a `usage_complete` flag when a provider reports final usage, and avoid skipping telemetry solely because counts are zero. Zero-with-complete remains zero; zero-without-complete is reported as estimated.
- **Tests:** `tests/unit/test_sse_adapter_stream.py`, `test_headless_streaming.py`, `test_rem01_streaming_and_circuit_breaker.py`. Cases: iterator raises mid-stream, malformed JSON data line, truncation before `[DONE]`, provider omits final usage.
- **Acceptance:** no mid-stream exception produces `ok:true` or an empty successful assistant turn.

#### 18.3.5 H-5 + M-8 — MCP stdio resource surface

- **H-5 filters:** in `mcp_stdio_server.py`, import `is_secret_path` and `redact_secrets` from `src.core.security.redaction`. Skip secret paths in `resources/list` (`:266-293`) and reject them in `resources/read` (`:298-324`), including symlinks whose resolved target leaves the workspace.
- **H-5 output:** cap resource text size, redact returned text, and return a generic `-32602` "Resource not allowed/not found" error. Never return `str(_re)` at `:322-323`.
- **M-8 tools/list:** build the list from the model-visible tool set (`orch.get_tools_for_role(...)`/budget-filtered tools) instead of every `registry.tools` entry at `:205-209`.
- **Tests:** `tests/unit/test_task18_cleanup_and_mcp_stdio.py` plus the real local stdio acceptance test. Cases: `.env`, private key, symlink escape, oversized binary file, hidden tool absent from `tools/list`.
- **Acceptance:** no workspace secret is enumerable or readable through MCP stdio resources; hidden tools are not advertised.

#### 18.3.6 H-6 + M-12 — Evaluation grading and setup sandboxing

- **H-6 parsing:** parse `PASSED`/`FAILED`/`ERROR` node IDs on every grade path, not only on non-zero exit. Build `observed_passed` and `observed_failed` sets from exact node IDs.
- **H-6 credit:** `fail_to_pass` counts only IDs in `observed_passed`; `pass_to_pass` counts only IDs in `observed_passed` and not in `observed_failed`. If `returncode == 0` but no declared IDs are observed, return `status="error"` with "no exact node IDs observed" rather than full credit. Apply this even when `instance.test_command` is used.
- **H-6 result shape:** add `observed_fail_to_pass` and `observed_pass_to_pass` fields to `GradeResult` so reports show evidence, and update `README.md:111` to match the implemented rule.
- **M-12 setup:** route clone/checkout through a sandboxed helper using list-form args, a scrubbed environment, timeout, and the same redaction policy as `run_eval_command()`. If full sandboxing of network clone is impractical, document it as trusted setup and keep argument hardening at `swebench.py:179-184`.
- **Tests:** `tests/unit/test_swebench_integration.py` and `tests/unit/test_evaluation_anti_gaming.py`. Cases: `test_command="exit 0"`, substring node-ID collision, F2P passed/P2P failed, custom command with no parseable output, clone env contains no secret keys.
- **Acceptance:** credit requires observed exact node IDs on both success and failure paths.

#### 18.3.7 H-7 + H-8 + H-14 + H-15 — Lifecycle, escalation, and telemetry

- **H-7 scheduler:** hold `_LIFECYCLE_LOCK` across the join in `stop_scheduler()`; do not clear `_THREAD`, `_JOB_EXECUTOR`, or `_RUNNING_JOBS` before futures finish. Add a generation token so a new `start_scheduler()` cannot resurrect the old loop. In-flight jobs from a stopped generation must remain tracked or be explicitly reported lost.
- **H-8 escalation:** introduce one `resolve_run_id(orch)` at CLI entry, set `orch._run_id`, and have both `headless_runner.py:208-223` and `inference_loop.py:125-144` consume the budget with that exact value. Remove the fresh-UUID fallback; absence of a run ID means no escalation. Include `run_id` in `build_escalation_digest()` via the existing call.
- **H-14 OTel:** remove exporter creation from `Orchestrator.__init__` (`:165-175`) and keep the single creation in `orchestrator_services_init.py:132-145`. Store exporters in `_otel_exporters: list` and unsubscribe every entry in `close()` (`:574-583`). Enforce "one subscriber per EventBus" across instances with a small module-level registry or an explicit wiring flag.
- **H-15 redaction:** add a helper that returns a drop sentinel when redaction fails. `tracer.py:191-212` drops the attribute instead of assigning raw `v`/`str(v)`. `otel_exporter._redact()` returns a safe placeholder or drops the event. `task_endpoints.py:495-497` logs `redact_secrets(str(exc))` with `exc_info=False` so raw tracebacks do not escape.
- **Tests:** `tests/unit/test_scheduler_worker.py`, `test_scheduler_concurrency.py`, `test_model_escalation_policy.py`, `test_headless_streaming.py`, plus new telemetry redaction tests. Cases: slow job stop/start, two escalation consumers one run, two exporter subscriptions one close, injected redaction failure.
- **Acceptance:** one loop after stop/start, one escalation grant per run, one OTel subscriber per bus, no raw value on redaction failure.

#### 18.3.8 H-9 + M-3 + M-4 + documentation cluster

- **H-9 adapter override:** align `AnthropicAdapter._preprocess_messages()` with the base signature: `messages, *, preserve_reasoning_content=False`. Call the base implementation first, then apply Anthropic cache-block splitting. Document which thinking fields are intentionally re-added by the Anthropic payload builder (`:471-537`) and add payload tests asserting the boundary sentinel is gone and no unintended historical `reasoning_content` remains.
- **M-3 headless redaction:** apply `redact_secrets()` to raw/text/stream assistant output and JSON exception envelopes in `headless_runner.py:355-401`, not only NDJSON result payloads.
- **M-4 error text:** add a shared `safe_error_text(exc)` helper and use it for provider raw bodies, MCP manager/stdio exception strings, and any other `str(exc)` that crosses a response boundary.
- **M-10/M-11 TUI:** decide explicitly whether `/mcp add --yes` is supported. If kept, update `docs/SPEC.md:43` and `README.md:44` to describe it as an operator bypass with a visible warning; if not, remove the flag handling at `_slash_session_commands_mixin.py:112-115,151-153`. Extend `tests/unit/test_tui_boundary_guard.py` backend prefixes to include `src.cli`, or move `doctor_cmd`/`skill_cmd` imports behind the bridge.
- **Documentation fixes:** declare `pytest-timeout` in `pyproject.toml`; align CI acceptance job with the offline marker filter; correct the plan document's CI/tool-budget staleness; narrow "active provider exclusively in UserPrefs"; remove the stale MCP transport docstring.
- **Acceptance:** all documented safety claims are either enforced by a test or explicitly marked as best-effort/compatibility behavior.

### 18.4 Verification plan for the remediation work

Run focused tests per changed module first, then the full offline gate and static gates:

```bash
.venv/bin/python -m pytest tests/unit/test_run_envelope_contract.py tests/unit/test_inference_loop.py tests/unit/test_server_app.py tests/unit/test_headless_streaming.py -q -p no:logging
.venv/bin/python -m pytest tests/unit/test_bash_security_bypass_vectors.py tests/unit/test_scoped_command_approval.py tests/unit/test_permission_policy.py tests/unit/test_permission_policy_enforcement.py tests/unit/test_task31_defense_in_depth.py -q -p no:logging
.venv/bin/python -m pytest tests/unit/test_sse_adapter_stream.py tests/unit/test_rem01_streaming_and_circuit_breaker.py tests/unit/test_task18_cleanup_and_mcp_stdio.py -q -p no:logging
.venv/bin/python -m pytest tests/unit/test_swebench_integration.py tests/unit/test_evaluation_anti_gaming.py tests/unit/test_scheduler_worker.py tests/unit/test_scheduler_concurrency.py tests/unit/test_model_escalation_policy.py -q -p no:logging
.venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -p no:logging -m 'not real_llm and not lmstudio and not ollama' --timeout=60 -o addopts='' -q --tb=short
.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501
.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary
```

A live provider, reverse proxy, hostile MCP server, or external exposure test is **not** part of these remediation gates; those remain Phase 4 certification work requiring explicit authorization.

### 18.5 Rollout order and release gate

1. **First merge:** C-1/H-1 envelope contract and C-2/H-13 shell parser/safe-list fixes. These are the two Critical issues and must not ship deferred.
2. **Second merge:** H-2/H-3/H-4, then H-10/H-12/H-15, because they restore authority, settlement, and redaction before any server or unattended release decision.
3. **Third merge:** H-5/H-6/H-7/H-8/H-14 plus the documentation corrections and CI/dependency fixes.
4. **Fourth merge:** capability/certification work (retrieval contract, external exposure, broad live model corpus), only with explicit user authorization.
5. **Release gate:** do not label the server or unattended mode production-ready while any item in §15 marked `FAIL — defect` remains open. Live-provider rows stay `FAIL — unverified`/`blocked` until real evidence exists.

---

## 19. Final Statement: Changed vs Documented Only

- **Changed during this audit:** only this report. `HEAD` remains `450ab52` and the working tree is clean; no code, tests, configuration, or other documentation was modified.
- **Verified by current source and executed tests:** the checks marked `PASS` in §15, including scoped broad-bash exclusion, config trust filtering, headless explicit-error classification, and local MCP transports.
- **Documented but not verified or contradicted:** the failure-envelope, debt, settlement, streaming, MCP-resource, SWE-bench, scheduler, escalation-cap, and redaction guarantees listed as `FAIL — defect`; all live-provider and external-exposure claims listed as `FAIL — unverified`/`blocked`.
- **Priority action:** fix C-1 and C-2 first (server false-success and safe-list command execution), then H-2/H-3/H-4/H-10/H-13/H-15 before any new unattended or server release decision.
- **Roadmap:** the dependency-ordered Phase 1–4 engineering roadmap is in §14, with description, location, prerequisites, complexity, and expected impact for every task. §18 adds file-level change shapes, test targets, acceptance criteria, and the release gate; it is design guidance only and does not change the audit verdicts.

---

## 20. Post-Audit Addendum — C-1/C-2 Remediation Verification

> **Scope:** §0–§19 remain the frozen audit record. This addendum covers only the C-1 and C-2 implementation made afterward. The changes were committed locally as `a1b872f3d091b19e52bb10924bc446b7abcb2ba0` and were **not pushed**. No live provider, adversarial-model, reverse-proxy, external MCP, external-exposure, or deployment-trust certification is claimed. H-1 and H-13 code paths are exercised by the same fixes, but their §15 verdicts are not re-adjudicated here.

| Item | Baseline finding | Current implementation evidence | Verification | Addendum status |
|---|---|---|---|---|
| C-1 | Server reported a graph-failure envelope as `COMPLETED` because the envelope lacked `ok:false`/`status:"failed"` and the server checked only `ok`. | `src/core/orchestration/inference_loop_responses.py:208-283` adds `_safe_error_text()`, `_derive_run_status()`, and `_apply_run_status()`; `:379` routes normal final states through them; `:445-490` returns a fail-closed graph-failure envelope even when fallback text exists. `src/core/orchestration/inference_loop.py:539` applies the same authority to the `StopAsyncIteration` path. `src/server/task_endpoints.py:340-369` adds `_classify_result()` for `ok:false`, explicit `error`, failed and non-terminal statuses; `:536` uses it; `:563-566` lets an error beat cancellation and redacts exception logs at `:547`. | `tests/unit/test_run_envelope_contract.py:41-105`, `tests/unit/test_server_app.py:453`, `tests/unit/test_rem02_failure_propagation_and_contracts.py`, `tests/unit/test_inference_loop.py`. | **PASS — offline/server contract only.** A scripted `status:"verifying"` result now becomes `FAILED`. Server/web deployment remains `FAIL — unverified` for reverse proxy, authentication under external exposure, and multi-process deployment. |
| C-2 | `find`, `sed`, and `tar` were blanket `SAFE_COMMANDS`; execution forms such as `tar --use-compress-program='echo ...'`, `sed '1e id'`, and `find . -exec sed '1e id' \;` were analyzer-safe. | `src/tools/_security.py:119-178` removes them from `SAFE_COMMANDS` and `:274-300` adds them to `RESTRICTED_COMMANDS`; `src/tools/_approval.py:29-34` adds them to `TIER3_COMMANDS`. `src/tools/_bash_safety.py:348-390` hardens `sed`/`tar` flag analysis, `:666-669` hard-blocks `find`/`sed`/`tar` execution forms before the tier-3 gate, and `:744-748` routes remaining uses through approval. `src/tools/bash_security.py:299-337` and `src/tools/command_approval.py:31-39` share one canonical parser based on `split_shell_segments()`. | `tests/unit/test_bash_security_bypass_vectors.py:166-184`, `tests/unit/test_scoped_command_approval.py:45-72`, `tests/unit/test_bash_security_file_tools_caching.py`, `tests/unit/test_bash_fixes_regression.py`. | **PASS — offline analyzer/approval contract only.** The three executed audit probes are now blocked before execution, and plain forms require approval even when exactly pre-approved. Live adversarial-model behavior is not certified. |

### 20.1 Executed gates for this addendum

1. Focused C-1/C-2 command:

   ```bash
   .venv/bin/python -m pytest tests/unit/test_run_envelope_contract.py tests/unit/test_scoped_command_approval.py tests/unit/test_bash_security_bypass_vectors.py tests/unit/test_bash_security_file_tools_caching.py tests/unit/test_bash_fixes_regression.py tests/unit/test_rem02_failure_propagation_and_contracts.py tests/unit/test_server_app.py tests/unit/test_inference_loop.py tests/unit/test_cli_doctor.py::TestProviderDiagnosis::test_lm_studio_online_diagnosis -q -p no:logging --tb=short
   ```

   Result: **219 passed, no failures** (confirmed by `--collect-only -q`: `219 tests collected`).

2. Full offline gate with only the known baseline-flaky provider-diagnosis test deselected:

   ```bash
   .venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -p no:logging -m 'not real_llm and not lmstudio and not ollama' --timeout=60 -o addopts='' -q --tb=short --deselect tests/unit/test_cli_doctor.py::TestProviderDiagnosis::test_lm_studio_online_diagnosis
   ```

   Result: **5072 passed, 1 skipped, 20 deselected, 3 subtests passed in 109.09s**.

3. Unfiltered full gate caveat: the same command without `--deselect` produced **1 failed, 5072 passed, 1 skipped, 19 deselected, 3 subtests passed in 104.39s**. The failing test was `tests/unit/test_cli_doctor.py::TestProviderDiagnosis::test_lm_studio_online_diagnosis` (`warning` instead of `healthy`). The same failure was reproduced in a pristine detached worktree at baseline `450ab52` (**1 failed, 5047 passed, 1 skipped, 19 deselected, 3 subtests passed**), so it is a pre-existing/order-dependent baseline issue in this verification environment, not a C-1/C-2 regression. The unfiltered gate must therefore **not** be described as green in this session.

4. `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501` → **All checks passed**.

5. `.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` → **exit 0, no errors**.

6. `git diff --check` → **clean** before commit. The changes were committed locally as `a1b872f3d091b19e52bb10924bc446b7abcb2ba0`; no push was made.

---

## 21. Post-Audit Addendum — H-2/H-3/H-4 Remediation Verification

> **Scope:** §0–§19 remain the frozen audit record; §20 remains the C-1/C-2 record. This addendum covers the H-2, H-3, and H-4 remediation made on top of local `HEAD` `a1b872f3d091b19e52bb10924bc446b7abcb2ba0`. The changes were committed as `d4ca23146f48116d9ac8b6e0254e4321bebada58`, pushed to `origin/main`, and verified by GitHub Actions CI run [46423745184](https://github.com/tann200/CodingAgent/actions/runs/46423745184) (success). Evidence below remains offline/scripted contract evidence except the hosted CI status explicitly noted: no live provider, adversarial model, reverse proxy, external MCP server, external exposure, or deployment-trust certification is claimed. H-5+ and other findings are outside this addendum. A later docs-only evidence commit `6099735269d8f44b71de216a9c5bbaff5d8777d9` had CI [46426684753](https://github.com/tann200/CodingAgent/actions/runs/46426684753) fail only acceptance due intermittent TLS WSS test timing; follow-up test-harness fixes `211dd1118361919e646b0eda3c63e7b2ca33c973` / `f4557a8e053a720ee7ea62074da8224c2d10d9b9` restored green CI at [46429956642](https://github.com/tann200/CodingAgent/actions/runs/46429956642).

| Item | Baseline finding | Current implementation evidence | Verification | Addendum status |
|---|---|---|---|---|
| H-2 | Any passing suite or `custom_cmd_*` success cleared all red→green debt through the no-argument `mark_debt_paid_by_verifier()`. | `src/core/orchestration/graph/validation_authority.py:219-303` keeps one obligation per normalized command target with `revision` and `proven_at`; a pass pays a debt only when it is sandbox-enforced, exit 0, confirmed, revision-matched and target-matched. `record_command()` consumes the observed command and `started_at`; `mark_debt_paid_by_verifier()` uses the actual verifier result mapping, and `frontier_dispatch.py` forwards each execution receipt. `run_tests`, `bash`, JS, Rust and Go results carry the command and per-invocation `sandbox_enforced`; `verification_node.py` no longer clears verification when debt is outstanding. | New red/green, revision and target-mismatch tests in `tests/unit/test_h2_h3_h4_remediations.py`; reconciled contract in `test_rem02_failure_propagation_and_contracts.py`; existing `test_task34_validation_authority_and_loop_guards.py`, `test_prompt_token_optimization.py`, `test_sandbox.py`, `test_quality_profiles.py`; full final gate below. | **PASS — offline, revision-bound validation-authority contract only.** |
| H-3 | A rollback exception was logged and swallowed; settlement could remain `rollback_unconfirmed` while mutated files stayed on disk without an attributable manifest. | `orchestrator_helpers.py:382-422` clears `_step_snapshot_id` only when rollback returns `ok is True` and exposes a paths-only snapshot manifest. `finalize_node.py:142-209,236-329` reports `rollback_failed` for failed/raising/missing rollback, preserves failure over cancellation, attaches a bounded redacted manifest, and writes the snapshot identity plus residual paths to the canonical SQLite store. `quality_report.py` exposes `settlement`, `snapshot_id` and at most 20 redacted paths only for this failed settlement; `inference_loop_responses.py` maps it to `failed/settlement_rollback_failed`. `codingagent session errors <id>` reads the durable record. | `test_h2_h3_h4_remediations.py` rollback success/failure/exception cases plus reset/restart and on-disk residual checks; `test_settlement_guard_cancellation_rollback.py`, `test_rollback_manager.py`, `test_run_envelope_contract.py`, `test_quality_profiles.py`, `test_state_schemas.py`, `test_cli_subcommands.py`; full final gate below. | **PASS — offline, scripted transaction-settlement contract only.** |
| H-4 | Mid-stream exceptions, malformed data lines, or truncation could return `{"ok": True, "text": ""}` or partial text as a clean turn. | `streaming.py` adds `StreamedTurnText.error`, redacts generator failures, rejects Ollama `raw` frames and requires native `done:true`; interrupted turns emit no tool calls. `sse_stream_consumer.py` returns a typed `StreamedTurnText`, records redacted provider errors, sets `finish_reason="error"`, rejects malformed data and truncation before `[DONE]`/`message_stop`. `runtime_call.py` maps every explicit error channel to `ok:false` with `finish_reason="error"` and a redacted message. | `test_h2_h3_h4_remediations.py` mid-stream, malformed, truncation, native premature-end, clean native/SSE, generator and runtime-boundary cases; `test_streaming_telemetry_and_sandbox_python.py`, `test_task09_streaming_adapters_stores.py`, `test_anthropic_adapter_messages.py`, `test_headless_streaming.py`, `test_runtime_call_helpers.py`, `test_llm_manager.py` with provider markers excluded; full final gate below. | **PASS — offline/scripted stream contract only.** |

### 21.1 Executed gates for this addendum

1. Red→green proof: the new H-2/H-3/H-4 tests were added first and failed against the pre-remediation code (**13 failures**). The original focused command was:

   ```bash
   .venv/bin/python -m pytest tests/unit/test_h2_h3_h4_remediations.py tests/unit/test_run_envelope_contract.py tests/unit/test_scoped_command_approval.py tests/unit/test_bash_security_bypass_vectors.py tests/unit/test_bash_security_file_tools_caching.py tests/unit/test_bash_fixes_regression.py tests/unit/test_rem02_failure_propagation_and_contracts.py tests/unit/test_server_app.py tests/unit/test_inference_loop.py tests/unit/test_anthropic_adapter_messages.py tests/unit/test_state_schemas.py -q -p no:logging -m 'not real_llm and not lmstudio and not ollama' --tb=short
   ```

   The final focused command in §15 of the 2026-11-30 delta audit is broader and reports **133 passed, no failures**, adding MCP, CLI, SWE-bench and module-size contracts.

2. Full offline gate with the same known baseline-flaky provider-diagnosis test deselected:

   ```bash
   .venv/bin/python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -p no:logging -m 'not real_llm and not lmstudio and not ollama' --timeout=60 -o addopts='' -q --tb=short --deselect tests/unit/test_cli_doctor.py::TestProviderDiagnosis::test_lm_studio_online_diagnosis
   ```

   Earlier interim result: **5086 passed, 1 skipped, 20 deselected, 3 subtests passed in 97.39s** with `test_lm_studio_online_diagnosis` explicitly deselected. The final tree has since passed the **un-deselected** marker-filtered gate: **5105 passed, 1 skipped, 19 deselected by marker, 3 subtests passed in 89.02s**. This is a local, marker-filtered result; it is not a hosted green run or a live-provider claim.

3. `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501` → **All checks passed**.

4. `.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` → **exit 0, no errors**.

5. `git diff --check` → **clean** on the final remediation tree. The remediation is published as `d4ca23146f48116d9ac8b6e0254e4321bebada58` and hosted CI run [46423745184](https://github.com/tann200/CodingAgent/actions/runs/46423745184) completed successfully for that SHA.

---

## 22. Post-Audit Addendum — H-5/H-6 and Gate Alignment

> **Scope:** §0–§19 remain the frozen audit record; §20 and §21 record earlier addenda. This addendum covers H-5, H-6 and CI/dependency alignment on the same uncommitted tree. No live provider, external MCP server, hosted run, peer-agent comparison or deployment certification is claimed.

| Item | Implementation evidence | Verification | Status |
|---|---|---|---|
| H-5 · MCP resource reads | `src/core/orchestration/mcp_workspace_resources.py` applies one bounded admission policy to stdio `resources/list` and `resources/read`: secret-path exclusion, anchored `O_NOFOLLOW` reads, regular-file/nlink/size limits, no symlink following, redacted path and content output, and JSON-RPC `-32602` for denied reads. | New `tests/unit/test_mcp_resource_policy.py` covers secret filenames, traversal, symlinks, in-content secret redaction and the protocol boundary; full final gate below. | **PASS — offline synthetic fixtures only.** |
| H-6 · SWE-bench grading | `grade_runnable()` requires exact observed Pytest verbose node IDs for every declared test on both success and failure exits; a zero exit code alone credits nothing. | `tests/unit/test_swebench_integration.py` covers exit 0 and exit 1 with missing/passing node IDs; full final gate below. | **PASS — offline/scripted grader only.** |
| CI and lockfile | Unit and acceptance jobs use the same provider-marker exclusion as the local gate. `pytest-timeout>=2.3.0` is declared in the dev extra and represented in `uv.lock` with a minimal 14-line addition. `uv lock --check` fails both on this tree and on unmodified `HEAD` because the committed lock already lags `pyproject.toml`; no full re-resolution was performed. | `.github/workflows/ci.yml`, `pyproject.toml`, `uv.lock`; `git diff --check` clean. Hosted CI has not run this SHA. | **PARTIAL — local gate aligned; hosted confirmation pending publication.** |

Final gates for this addendum are the focused 133-test command and the full 5,105-test offline gate recorded in §15 of the 2026-11-30 delta audit, plus `ruff` clean, `mypy` exit 0 and `git diff --check` clean. The remediation is published as `d4ca23146f48116d9ac8b6e0254e4321bebada58`; hosted CI run [46423745184](https://github.com/tann200/CodingAgent/actions/runs/46423745184) completed successfully for that SHA.
