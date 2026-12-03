# CodingAgent Full-Spectrum Engineering Audit — 2026-12-02

> **Audit Mode:** Read-only engineering audit conducted strictly per `docs/audit/audit-instructions.md`. No source code, test, configuration, or repository documentation files were modified during this audit; only this report was written.  
> **Live Provider Policy:** Per `docs/audit/audit-instructions.md` §3.5, **zero live LLM/provider API calls** were executed during this audit. Live provider competence is therefore reported as **`FAIL — unverified`** for this revision, while historical recorded measurements on earlier SHAs are clearly separated and tagged as historical.

---

## Scope, Frozen Artifacts & Evidence Base

| Artifact | Value |
|---|---|
| **Committed Baseline (`B:`)** | `9f7d6caeb145ba1b214bab75efa395ee00ca4ef5` (`main`, matching `origin/main`) |
| **Working Tree (`T:`)** | Clean working tree (`git status --short` empty at start and end of verification); **`T:` is byte-identical to `B:`** |
| **Active Branches** | `main` (`9f7d6ca`, synced with `origin/main`), `backup/pre-docs-sync-20261009-195934` (`0c67999`); zero unpushed commits |
| **Delta vs. Prior Audits** | **+29 commits** since `450ab52bb91998fc58ac26428a5ca414e40dbed2` (`docs/audit/2026-11-29-full-engineering-audit.md`); **+28 commits** since `a1b872f3d091b19e52bb10924bc446b7abcb2ba0` (`docs/audit/2026-11-30-delta-audit-and-local-harness-comparison.md`) |
| **Repository Footprint at `B:`** | `src/`: 277 `.py` files / 90,892 LOC · `tui/tui_src/`: 55 `.py` files / 13,648 LOC · `tests/`: 452 `.py` files / 82,891 LOC (0 numbered sprint test filenames remaining) |
| **Host Environment** | macOS (`darwin`), Python `3.11.15`, pytest `9.0.2`, `.venv/bin/python` |

### Executed Verification Commands on `B:` (`9f7d6ca`)

| # | Command | Result | Evidence Type |
|---:|---|---|---|
| 1 | `.venv/bin/python -m ruff check src tests tui --select=E,F,W --ignore=E501` | **PASS** — `All checks passed!` (exit 0) | static analysis |
| 2 | `.venv/bin/python -m ruff check src tests tui --isolated --select=F821 --no-cache` | **PASS** — `All checks passed!` (exit 0) | static analysis |
| 3 | `.venv/bin/python -m mypy src tui/tui_src --ignore-missing-imports --follow-imports=silent --disable-error-code=import-untyped --no-error-summary` | **PASS** — 0 errors (exit 0) | static analysis |
| 4 | `.venv/bin/python -m pytest tests/unit tests/integration tests/integration_real tests/acceptance tests/e2e tests/benchmarks -p no:logging -m "not real_llm and not lmstudio and not ollama" --timeout=60 -o addopts='' -q --tb=short` | **PASS** — `4,809 passed, 1 skipped, 19 deselected, 3 subtests passed in 85.40s` (exit 0) | executed test |
| 5 | `.venv/bin/python -m pytest tests/acceptance/test_real_mcp_stdio_transport.py tests/acceptance/test_real_mcp_http_transport.py tests/acceptance/test_real_mcp_sse_ws_transport.py tests/acceptance/test_real_web_channel.py tests/acceptance/test_real_macos_sandbox.py -p no:logging -o addopts='' -v` | **PASS** — `8 passed in 2.09s` (exit 0; real local stdio/HTTP/SSE/WS MCP transports, local HTTPS redirect block, real macOS `sandbox-exec`) | executed test |
| 6 | `.venv/bin/python -m src.main context-report --tier {compact,standard,frontier}` | **PASS** — 0 budget violations: `compact-flat` 2,479 tok / 10 tools; `standard-flat` 4,264 tok / 14 tools; `frontier-flat` 4,627 tok / 17 tools | measurement |
| 7 | `.venv/bin/python scripts/measure_context_overhead.py` *(synthetic)* | **PASS** (synthetic) — `approval_gate` 290.97 ms (15 matches), `call_model` 193.38 ms (154 matches), stale-output compaction 6,008 → 2,402 tok (60.0% saved) | measurement (synthetic) |
| 8 | In-process read-only Python probes (no network, no repo mutation) | Empirically reproduced 8 live defects on `B:` (H-1 empty-dict fail-open, H-3/P3 CLI vs. receipt split, C-2 `SAFE_COMMANDS` & `sed -e` bypass, H-13 `#` parser divergence, H-10 malformed `permissions.json` fail-open, M-1 empty `session_id` gate bypass, M-13 `_scrub_secret_env` leaks, `NvidiaAdapter` `_skip_functions_compat` typo) | executed test |
| 9 | `gh run view 46955238119` (GitHub Actions CI on `9f7d6ca`) | **8/9 non-live jobs PASS**: `quality` (35s), `unit-tests` (1m46s), `platform-smoke (ubuntu-latest)` (26s), `acceptance` (37s), `benchmarks` (24s), `integration-mock` (22s), `integration-real` (37s), `e2e-mock` (31s); `platform-smoke (macos-latest)` still queued at check time; `live-provider-checks` skipped (`0s`). Node.js 20 deprecation warnings emitted on all jobs. | executed test (CI) |

---

## 1. Executive Summary

### Overall Engineering Verdict
**Significant architectural simplification landed between `450ab52` and `9f7d6ca`, cutting ~25K+ LOC of dead/redundant subsystems and eliminating 6 prior Critical/High/Medium findings outright — but the remaining single-agent core still contains 14 High-severity security, reliability, and documentation-contract defects and remains `FAIL — unverified` on live providers.**

Between 2026-11-29 (`450ab52`) and 2026-12-02 (`9f7d6ca`), the codebase executed a major pruning pass (Phases 0–3): retiring the HTTP/WebSocket server (`src/server/`), scheduler (`src/core/scheduler/`), inbound MCP stdio server, OpenTelemetry/observability modules (`src/core/telemetry/`, `src/core/observability/`), vector store, remote skills, `/advisor`, `/btw`, `ast_tools`, `memory_tools`, all in-process subagent delegation, and 6 unexposed tool modules; slimming `agent_types.py` (877 → 346 LOC); cleaning up all 54 numbered sprint test filenames; adding an NVIDIA NIM adapter/preset; and fixing core parts of C-2 (`tar`/`sed`/`find` out of `SAFE_COMMANDS`), H-2/P1/P2 (revision-bound `ValidationDebtTracker` with sandbox receipts), H-4/P4/P5 (streaming error/EOF handling), H-6 (exact pytest node-ID grading), M-5 (`custom_cmd_*` debt receipts), and M-14 (CI acceptance offline markers).

However, deep code inspection and empirical probes on `9f7d6ca` uncover **critical gaps in both remediation completeness and post-pruning hygiene**:
1. **Zero Critical (`C-*`) blockers remain at the prior server/auto-allow level** (prior `C-1` was eliminated with `src/server/`, and `C-2`'s `tar`/`sed`/`find` auto-allow was fixed), **but** 14 **High** defects still preclude unattended headless or untrusted-repo production use.
2. **Several "fixed" Nov 29–30 items still have live bypasses**:
   - **H-1**: `classify_terminal_outcome({})` still fails open to `"success"` (exit 0), and `canceled_before_start` omits `status` so headless CLI reports exit 1 (`failed`) instead of exit 130 (`aborted`).
   - **H-3/P3**: `_build_loop_exit_response()` intercepts `cancel_event.is_set()` *before* `_build_success_response()`, stripping `quality_report`/`errors`/`settlement` so CLI emits `status="aborted"` (exit 130) while the attached `receipt.outcome` simultaneously says `"recovery-required"`.
   - **H-13**: `split_shell_segments()` leaves `shlex.shlex.commenters = '#'` enabled while `shlex.split()` disables comments (`pytest # --override-ini=foo` canonicalizes to `'pytest'` but executes with all trailing arguments); separately, `tool_execution_pipeline.py:131` omits `args` when calling `_check_permission_mode_guard()`, breaking `--autonomous-approve-bash` in `workspace_write`.
   - **C-2 residual**: `sort` (`-o`, `--compress-program`), `defaults` (`write`), `plutil` (`-replace`/`-convert -o`), `less` (`-o`), and `codesign` (`-s`) remain in `SAFE_COMMANDS`; `sed -e'1e id'` bypasses `_check_shell_flags` via attached flag syntax.
3. **Newly exposed High security/reliability bugs**:
   - **Outbound MCP SSRF via unvalidated redirects**: `mcp_ws_client.py:121` (`ws_connect` defaults to `max_redirects=10`) and `mcp_sse_client.py:282-289` (`_initialize` POST omits `allow_redirects=False`, leaking `Authorization` headers on redirect).
   - **File safety bypass**: `delete_file`, `rename_file`, `create_directory`, and `list_dir` skip `check_file_safety()`, and `delete_file`/`rename_file` wrap `_check_read_before_write()` in `except Exception: pass`.
   - **Infinite recovery loop** (`M-6` expansion): `verification_node.py:554-557` emits `outcome="recover"` without incrementing `recoveries` when `need_verify=False`, looping until `recursion_limit=50`.
   - **Governance & documentation drift**: `docs/SPEC.md` and `AGENTS.md` still mandate deleted subsystems (`src/server/`, `src/core/scheduler/`, `OtelExporter`, `VectorStore`, `delegate_task`, `ask_advisor`, `/btw`), and `ARCHITECTURE.md:111` falsely claims `src/core/logger.py` emits structured redacted logs (it performs zero redaction and prints plain text to `stderr`).

### Executive Readiness Matrix (`B:` = `9f7d6ca`)

| Deployment / Verification Mode | Verdict | Justification |
|---|---|---|
| **Supervised local interactive TUI / CLI (trusted repo, macOS/Linux)** | **CONDITIONAL PASS (with High defects)** | Core 6-stage `AgentRunner`, flat toolsets (`10/14/17`), real macOS `sandbox-exec`, and 4,809 offline tests pass; however, TUI `/mcp add --yes` bypass (`M-10`), unredacted `/share` export & `logger.py` (`H-15`), `delete_file`/`rename_file` missing `check_file_safety()`, and Rich markup injection require fixes. |
| **Unattended / headless CLI (`codingagent run --autonomous`)** | **FAIL — defect** | Blocked by `H-1` (fail-open empty envelope & misclassified pre-start cancel), `H-3/P3` (cancel + `rollback_failed` exits 130 `aborted`), `H-8` (double escalation consumption), `H-10` (malformed `permissions.json` fails open), `H-12` (hook trust env-var bypass), `H-13` (`#` parser divergence + pipeline `args` omission), `M-3` (unredacted `text`/`raw`/`stream`/`json` errors), and `M-6` (infinite recovery loop). |
| **Untrusted repository / hostile MCP server** | **FAIL — defect** | Blocked by `H-11` (macOS SBPL `(allow default)` broad `$HOME` reads; zero Windows sandbox), `H-12` (external hook scripts unhashed + env bypass), `C-2` residual (`sort`/`defaults`/`plutil`/`less`/`sed -e`), and outbound MCP WS/SSE redirect SSRF (`mcp_ws_client.py:121`, `mcp_sse_client.py:282-289`). |
| **HTTP/WebSocket Server & Scheduler** | **RETIRED (N/A)** | Deleted in Phase 1 (`src/server/`, `src/core/scheduler/`, `mcp_stdio_server.py` removed). Eliminates prior `C-1`, `H-5`, `H-7`, `M-2`, `M-8`. |
| **Live Provider Competence (Ollama, NVIDIA NIM, Cloud)** | **FAIL — unverified** | No live provider calls were executed on `9f7d6ca` (per audit instructions §3.5). Historical recorded runs exist only on pre-pruning SHA `a1b872f` (Ollama `qwen3.5:9b` 10/10 at 32K on synthetic paired suite; SWE-bench/multi-file live runs still absent). |
| **Documentation & Specification Accuracy** | **FAIL — defect** | `docs/SPEC.md` and `AGENTS.md` contain extensive normative contradictions with live code post-Phase 1–3 pruning; `README.md`, `ARCHITECTURE.md`, `docs/TASKLIST.md`, and `requirements.txt` also contain verified inaccuracies. |

### Disposition of Prior Nov 29–30 Audit Findings (`450ab52` / `a1b872f` → `9f7d6ca`)

| Status | Count | Finding IDs |
|---|---:|---|
| **Eliminated by subsystem deletion** | 6 | `C-1` (`src/server/`), `H-5` (`mcp_stdio_server.py`), `H-7` (`src/core/scheduler/`), `H-14` (`src/core/telemetry/`), `M-2` (`src/server/`), `M-8` (`mcp_stdio_server.py`) |
| **Verified FIXED (`PASS`)** | 4 | `H-6` (`swebench.py` exact node-ID grading), `M-5` (`custom_cmd_*` debt receipts), `M-7` (`scenario_evaluator.py` finally cleanup; Low caveat), `M-14` (CI acceptance offline markers) |
| **Partially Fixed (residual defect remains)** | 4 | `C-2` (downgraded to High: `tar`/`sed`/`find` fixed, 5 `SAFE_COMMANDS` + `sed -e` remain), `H-1` (High: empty-dict fail-open & early exits), `H-2/P1/P2` (Medium: 4 verifier paths omit `sandbox_enforced`), `H-3/P3` (High: `_build_loop_exit_response` cancel-before-rollback bypass), `H-4/P4/P5` (Medium: custom-named Ollama & `"error": null`), `H-13` (High: `#` parser divergence + pipeline `args` bug) *(6 grouped items)* |
| **STILL OPEN (`FAIL — defect`)** | 12 | `H-8`, `H-9`, `H-10`, `H-11`, `H-12`, `H-15`, `M-1`, `M-3`, `M-4`, `M-6`, `M-9`, `M-10`, `M-11`, `M-12`, `M-13` *(15 individual IDs)* |
| **Newly Discovered at `9f7d6ca`** | 10 | `N-1` MCP WS/SSE redirect SSRF (High), `N-2` `delete_file`/`rename_file`/`list_dir` skip `check_file_safety` (High), `N-3` `docs/SPEC.md` & `AGENTS.md` severe post-pruning drift (High), `N-4` `pipeline/permissions.py` fail-open & Windows `/` confinement (High), `N-5` `verification_node.py:554` infinite recovery loop (Medium, part of `M-6`), `N-6` `NvidiaAdapter` `_skip_functions_compat` typo (Medium), `N-7` `context_memory_mixin.py:73` SQLite connection leak per turn (Medium), `N-8` `--private` mode repeated full repo re-index & empty disk reads (Medium), `N-9` `guardrails.py` cross-session `_global_read_files` bleed & ContextVar drop (Medium), `N-10` CI supply-chain floating tags/no permissions/Node 20 + unredacted `logger.py` & observability fragmentation (Medium) |

---

## 2. Architecture Strengths

1. **Unified, Clean Single-Agent Core Post-Pruning (`9f7d6ca`):** Removing the redundant HTTP/WS server, scheduler, inbound MCP server, OTel stack, vector store, `/advisor`, `/btw`, and in-process subagents collapsed the live execution architecture to a single 6-stage `AgentRunner` (`src/core/orchestration/graph/runner.py`) with crisp CLI (`src/main.py` → `src/cli/`) and TUI (`tui/tui_src/`) entrypoints.
2. **Disciplined Upfront Context Budgets (`compact-flat` / `standard-flat` / `frontier-flat`):** Verified via `codingagent context-report` on `B:`:
   - `compact-flat`: 10 tools, **2,479 upfront tokens** (15.13% of 16K / 7.57% of 32K), 0 violations.
   - `standard-flat`: 14 tools, **4,264 upfront tokens** (26.03% of 16K / 13.01% of 32K), 0 violations.
   - `frontier-flat`: 17 tools, **4,627 upfront tokens** (28.24% of 16K / 14.12% of 32K), 0 violations.
3. **Strong Core Validation Authority & Sandbox Receipt Design (`H-2/P1/P2` Core + `M-5`):** `ValidationDebtTracker` (`src/core/orchestration/graph/validation_authority.py:194-332`) binds validation passes to `self.revision`, preserves pytest suite/marker/node-ID targets (`_validation_key`), verifies `sandbox_enforced is True` from execution receipts (`src/tools/sandbox.py:728,810`) rather than host capability, and enforces the same receipt contract on `custom_cmd_*` (`M-5` **PASS**).
4. **Real Local Transport & macOS Sandbox Acceptance Tests:** All 8 real local acceptance tests pass in 2.09s on `B:` (`tests/acceptance/test_real_mcp_{stdio,http,sse_ws}_transport.py`, `test_real_web_channel.py`, `test_real_macos_sandbox.py`), proving live nonce-fencing of outbound MCP tool outputs, real local HTTPS redirect SSRF blocking, and real `sandbox-exec` write/network denial.
5. **Solid Linux `bwrap` Isolation & Outbound `web_tools.py` SSRF Defenses:** Linux `bwrap` (`src/tools/sandbox.py:499-584`) uses explicit `--ro-bind` allowlisting (no `/` or `$HOME`), private `/tmp`, `--unshare-pid`, and `--unshare-net`. `src/tools/web_tools.py:347-422` disables automatic redirects, validates every hop, verifies peer IP via `sock.getpeername()`, blocks HTTPS→HTTP downgrade, caps redirects/bytes, and nonce-fences output.
6. **Accurate Exact-Match SWE-bench Grading (`H-6` PASS) & Clean Offline Verification Hygiene:** `src/core/evaluation/swebench.py:362-374` grades verbose pytest output by exact node ID (`green -= non_green`) with zero-exit enforcement. All static checks (`ruff`, `ruff --isolated --select=F821`, `mypy`), 4,809 offline tests, and 8/9 hosted CI non-live jobs pass cleanly on `9f7d6ca`.

---

## 3. Critical Architectural Flaws

No **Critical (`C-*`)** defects equivalent to prior `C-1` (server reporting graph failure as `COMPLETED`) or `C-2` (unconditional `tar`/`sed`/`find` shell auto-allow) remain on `9f7d6ca`:
- **Prior `C-1` — ELIMINATED:** `src/server/` was deleted in Phase 1.
- **Prior `C-2` — PARTIALLY FIXED (Downgraded to High):** `tar`, `sed`, `find`, `awk`, `zip` were removed from `SAFE_COMMANDS` (`src/tools/_security.py:119-195`) and moved to `RESTRICTED_COMMANDS` (`_security.py:296-300`) and `TIER3_COMMANDS` (`src/tools/_approval.py:29-35`). Residual write/exec binaries in `SAFE_COMMANDS` and `sed`/`tar` flag-filter bypasses are tracked as High under §4 (`C-2`).

However, two **cross-cutting architectural flaws** drive most of the High defects in §4:
1. **Fail-Open Exception Handling Across Security & Classification Boundaries:** Instead of failing closed per `AGENTS.md` Security Rules, malformed `permissions.json` (`H-10`), `get_tool_permission()` errors (`permissions.py:165-166`), `_check_read_before_write()` in `delete_file`/`rename_file` (`_file_io.py:742-747,874-879`), `read_file_bytes` secret scanning (`_glob_and_list.py:398-407`), `redact_data()` catches in `checkpoint_saver.py:203-208` / `change_log.py:215-220` / `telemetry.py:28-33,98-102`, and `classify_terminal_outcome({})` (`task_receipt.py:426-428`) all degrade silently to `ALLOW` / unredacted / `"success"`.
2. **Split Terminal-Outcome & Preview State Machines:** Terminal outcomes are classified independently by `_build_loop_exit_response()` (`inference_loop_rounds.py:172-180`), `_derive_run_status()` (`inference_loop_responses.py:218-283`), `build_task_receipt()` (`task_receipt.py:345-428`), and `classify_headless_status()` (`headless_stream.py:50-64`), causing contradictory CLI exit codes vs. receipts (`H-3/P3`). Similarly, diff preview confirmation is split across two parallel implementations (`preview_coordinator.py` vs. `preview_service.py`), leaving 6 of 8 mutating file tools unguarded (`PREV-1`).

---

## 4. High-Risk Safety Issues

| ID | Issue | Status vs. Nov 29–30 | Exact Location (`B:` = `9f7d6ca`) |
|---|---|---|---|
| **C-2** | `SAFE_COMMANDS` still auto-allows write/GTFOBin binaries (`sort`, `defaults`, `plutil`, `less`, `codesign`) and `sed`/`tar` flag filters have bypasses | Partially fixed (High) | `src/tools/_security.py:135,164,167,169,185`; `src/tools/_bash_safety.py:348-408` |
| **H-1** | `classify_terminal_outcome({})` fails open to `"success"`; early exits omit `"status"` and misclassify `canceled_before_start` as `"blocked"` (exit 1) | Partially fixed (High) | `src/core/orchestration/task_receipt.py:426-428`; `src/core/orchestration/inference_loop.py:261-266,449-460`; `src/cli/headless_stream.py:50-64` |
| **H-3/P3** | Cancelled run with `settlement="rollback_failed"` is intercepted by `_build_loop_exit_response()` before `_build_success_response()`, returning CLI `status="aborted"` (exit 130) contradicting `receipt.outcome="recovery-required"` | Partially fixed (High) | `src/core/orchestration/inference_loop.py:507-528`; `src/core/orchestration/inference_loop_rounds.py:172-180`; `src/cli/headless_runner.py:379` |
| **H-8** | `model_escalation.py` one-use budget double-consumed across `headless_runner.py` (`_current_task_id`) and `inference_loop.py` (`session_id`); `_CURRENT_POLICY` never disarmed | **STILL OPEN** (High) | `src/cli/headless_runner.py:213-223`; `src/core/orchestration/inference_loop.py:118-142`; `src/core/inference/model_escalation.py:48,123-149` |
| **H-10** | Malformed `permissions.json` behaviors, invalid rules, parse errors, and `cli_context.blocks` errors all fail open to `Behavior.ALLOW` | **STILL OPEN** (High) | `src/core/orchestration/permission_policy.py:124-135,264-270,297-321,354-389,523-529`; `src/core/orchestration/pipeline/permissions.py:214-220` |
| **H-11** | macOS SBPL `(allow default)` exposes broad `$HOME` reads behind a tiny static denylist; zero native Windows sandbox exists | **STILL OPEN** (High) | `src/tools/sandbox.py:240-264,329-420,614-657,837-877` |
| **H-12** | Project hook SHA-256 verification bypassed via `CODINGAGENT_AUTO_TRUST_HOOKS` / `CODINGAGENT_TRUSTED_HOOKS_PATH`; `require_hash_trust` defaults to `False`; external scripts referenced by `hooks.json` are unhashed | **STILL OPEN** (High) | `src/core/orchestration/tool_hooks.py:62-66,99-102,132,157-175,289` |
| **H-13** | `#` comment parser divergence between `split_shell_segments()` (`commenters='#'`) and `shlex.split()` (`comments=False`); pipeline callsite omits `args`, breaking `workspace_write` scoped bash approval | Partially fixed (High) | `src/tools/bash_security.py:247-250,299-329`; `src/tools/_bash_exec.py:194`; `src/core/orchestration/tool_execution_pipeline.py:131`; `src/core/orchestration/pipeline/permissions.py:117-136,299,341` |
| **H-15** | Unredacted secrets in `dispatch.py` error pipeline, `src/core/logger.py`, and fail-open `redact_data` catches in `checkpoint_saver.py`, `change_log.py`, and `telemetry.py` | **STILL OPEN** (High) | `src/core/orchestration/pipeline/dispatch.py:285-344`; `src/core/logger.py:75-153,194-221`; `src/core/orchestration/graph/checkpoint_saver.py:203-208`; `src/core/orchestration/change_log.py:215-220`; `src/core/inference/telemetry.py:28-33,98-102` |
| **M-3** | Headless `--output text`/`raw`/`stream`/`pretty`/`--dry-run` and `--output json` error paths emit unredacted output; `StreamJsonEmitter.emit` skips nested dicts/lists | **STILL OPEN** (High) | `src/cli/headless_runner.py:165-168,307-315,398-408,434-454,467-472`; `src/cli/headless_stream.py:84-97` |
| **M-10** | Interactive TUI `/mcp add --yes` bypasses **Trust and add** confirmation; `_slash_share` exports unredacted history; 6 `Static(..., markup=True)` calls allow Rich markup injection | **STILL OPEN** (High) | `tui/tui_src/ui/_slash_session_commands_mixin.py:107,112-153,257,306-310,354-470,559-646` |
| **N-1** | **Outbound MCP SSRF via unvalidated redirects:** `mcp_ws_client.py` `ws_connect` follows up to 10 HTTP redirects; `mcp_sse_client.py` `_initialize` POST omits `allow_redirects=False` (leaking `Authorization` headers) | **NEW** (High) | `src/core/mcp/mcp_ws_client.py:121`; `src/core/mcp/mcp_sse_client.py:282-289`; `src/core/mcp/mcp_http_client.py:88,97,235-238` (DNS rebinding gap) |
| **N-2** | `delete_file`, `rename_file`, `create_directory`, `list_dir` skip `check_file_safety()` (`.git` internals, dangling symlinks, hardlinks); `delete_file`/`rename_file` fail open on `_check_read_before_write()` | **NEW** (High) | `src/tools/_file_io.py:712-906`; `src/tools/_glob_and_list.py:62-82,317-351` |
| **N-3** | Normative docs (`docs/SPEC.md`, `AGENTS.md`) mandate deleted subsystems (`src/server/`, `scheduler`, `OtelExporter`, `VectorStore`, `delegate_task`, `ask_advisor`, `/btw`) | **NEW** (High) | `docs/SPEC.md:35,45,69,72,92,113,131,143,155-192`; `AGENTS.md:23-24,38,44,46,53,58,61` |
| **N-4** | `pipeline/permissions.py:165-166` swallows `get_tool_permission()` exceptions (fail-open on `DANGER`/`PROMPT` gate); hardcoded `"/"` confinement checks break on Windows | **NEW** (High) | `src/core/orchestration/pipeline/permissions.py:165-166,180-182,336,344`; `src/core/orchestration/pipeline/dispatch.py:132-134` |

### Selected Empirical Proofs Executed on `B:` (`9f7d6ca`)
- **`C-2`:** `SAFE_COMMANDS` contains `['sort', 'defaults', 'plutil', 'less', 'codesign']`; `_check_shell_flags('sed', ["-e'1e id'", 'file.txt'])` returns `None` (no block). `sed -f`, block braces `{e id}`, uppercase `W`, and `tar -rf`/`-uf`/`--delete`/remote `host:file` are also missed (`src/tools/_bash_safety.py:348-408`).
- **`H-1`:** `classify_terminal_outcome({}) == "success"` and `classify_headless_status({}) == "complete"`.
- **`H-3/P3`:** With `cancel_event.is_set() == True` and `final_state = {'errors': ['settlement_rollback_failed'], 'quality_report': {'settlement': 'rollback_failed'}}`, `_build_loop_exit_response()` returns `status="cancelled"` without `quality_report`/`errors`; `classify_headless_status(exit_resp) == "aborted"` while `build_task_receipt(...)['outcome'] == "recovery-required"`.
- **`H-10`:** `PermissionRule.from_dict({'tool': 'bash', 'behavior': 'dney'}).behavior == Behavior.ALLOW`; loading a malformed `{bad json` `permissions.json` returns `Behavior.ALLOW` with `0` rules.
- **`H-13`:** `canonicalize_approved_shell_command('pytest # --override-ini=foo') == 'pytest'` whereas `shlex.split('pytest # --override-ini=foo') == ['pytest', '#', '--override-ini=foo']`.

---

## 5. Major Missing Capabilities

Compared against strong modern coding agents (e.g., Claude Code, OpenCode, Codex CLI):

1. **No Native Windows Sandbox & No Windows CI Smoke Job (`H-11`):** `src/tools/sandbox.py` has zero Windows isolation (no AppContainer, RestrictedToken, or JobObject tree kill). Running CodingAgent on Windows forces `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` (fully unconfined) and cannot cleanly terminate child process trees on timeout. `.github/workflows/ci.yml` runs only `ubuntu-latest` and `macos-latest`.
2. **No Real Linux `bwrap` Execution Test in CI:** While macOS `sandbox-exec` has real acceptance coverage (`tests/acceptance/test_real_macos_sandbox.py`), Linux `bwrap` is only tested with mocks; `platform-smoke (ubuntu-latest)` does not execute a real `bwrap` confinement test.
3. **Unverified Multi-File Real-Repo & Equal-Context Local Benchmark Suite:** Live provider performance at `9f7d6ca` is unverified (`FAIL — unverified`). Even historically (`a1b872f`), only a 10-task single-file synthetic paired suite was run; no 12–15 task real multi-file / SWE-bench-lite local benchmark exists comparing CodingAgent vs. OpenCode at matched 32K context.
4. **No Persisted Per-Turn / Per-Tool Structured JSONL Run Log:** Following deletion of `src/core/telemetry/` and `src/core/observability/`, `TaskLifecycleClock` timings are ephemeral, `execution_trace.json` buffers in memory and omits durations/tokens/error codes, and `timings.json` records only 3 setup events. Operators lack a single redacted, crash-safe JSONL diagnostic trail with `correlation_id`, TTFT, provider retry status, and tool wall-clock latencies.
5. **No Hash-Anchored / Line-Tagged Edit Primitive:** Models still rely on exact-string `edit_file_atomic` or `write_file` (with a 500-line hard cap), without hash-line anchoring or AST/symbol-aware structural edits (since `ast_tools.py` was retired).

---

## 6. Workflow Reliability Issues

1. **Infinite Recovery Loop in `verification_node.py` & Inconsistent Bounds (`M-6`, Medium/High):**
   - `src/core/orchestration/graph/nodes/verification_node.py:554-557` sets `run_state["status"] = "recovering"; run_state["outcome"] = "recover"` when `not verification_passed and not need_verify and prev_recoveries < recovery_limit`, **without incrementing `run_state["recoveries"]`**. `route_after_verify` (`canonical_routing.py:118`) routes back to `agent_loop` with `recoveries` unchanged, looping until `AgentRunner`'s `recursion_limit=50` raises `RecursionError`.
   - Separately, `route_after_agent_loop` (`canonical_routing.py:46`) checks `recoveries <= recovery_limit` while `route_after_verify` (`canonical_routing.py:118`) checks `<`.
2. **Four Non-Python Verifiers Break Revision-Bound Debt Clearance (`H-2/P1/P2` Residual, Medium):**
   - `run_go_verification`'s `go_vet` (`src/core/orchestration/graph/nodes/verification_helpers.py:248-254`), `_run_clippy` (`src/tools/verification_tools.py:552`), `run_ts_check` (`src/tools/_verification_formatters.py:142-148`), and `run_eslint` (`_verification_formatters.py:195-202`) omit `"sandbox_enforced"` (and `"command"`/`"returncode"` in the latter three), despite being allowlisted in `validation_authority.py:300-303`. Rust/Go/TS/JS edits therefore fail to clear validation debt cleanly.
   - `src/core/orchestration/graph/nodes/frontier_dispatch.py:354` omits `run_js_tests`, `run_ts_check`, `run_eslint` from in-loop `debt.record_command`.
   - `src/core/orchestration/task_receipt.py:402-409` checks `edit_revision`/`verified_revision` state fields that have **zero producers** in `src/`.
3. **Custom-Named Ollama Providers Bypass P5 Stream EOF/Error Guards (`H-4/P4/P5` Residual, Medium):**
   - `src/core/inference/runtime_call.py:284,300,358,374` prefers `adapter.name` over `result.get("provider")` when calling `consume_generator_stream()`. Any Ollama config entry named e.g. `local_ollama` fails `provider == "ollama"` (`streaming.py:496`), disabling `done=True` enforcement and malformed-frame rejection.
   - `src/core/inference/sse_stream_consumer.py:86` checks `if "error" in chunk` instead of `if chunk.get("error")`, falsely aborting OpenAI-compatible gateways that emit `"error": null`.
   - `src/core/inference/adapters/ollama_adapter.py:910-917` falls back to `_post_stream_compatible` (`llm_manager.py:368`), which calls `requests.post(..., timeout=5)` without `stream=True`.
4. **Escalation Budget Double-Consumed & Never Disarmed (`H-8`, High):** `headless_runner.py:213-223` (`_current_task_id`) and `inference_loop.py:118-142` (`session_id`) both invoke `consume_escalation_budget()`; `model_escalation.py:129-137` resets `used=0` whenever `run_id` differs and never clears `_CURRENT_POLICY` after single use.
5. **Anthropic Adapter Drops Base Message Sanitization (`H-9`, Medium):** `src/core/inference/adapters/anthropic_adapter.py:150-211` overrides `_preprocess_messages` without `super()`, drops `isinstance(msg, dict)` checks (`L178`), returns raw unsanitized messages on import failure (`L173-174`), and forwards list content blocks verbatim (`L307-310`).
6. **Streamed Token Usage Systematically Under-Reported (`M-9`, Medium):** `openai_compat_adapter.py:705-712` never sends `stream_options: {"include_usage": true}`; `@with_telemetry` (`telemetry.py:53-95`) fires a premature `0`-token `ModelResponse` before stream consumption; `llm_manager.py:826-849` emits a duplicate event with header/zero latency; `_attach_streamed_turn_metadata` (`runtime_call.py:149-165`) omits `target["usage"]`.
7. **`NvidiaAdapter` Attribute Typo & Credential Precedence Mismatch (`N-6`, Medium):**
   - `src/core/inference/adapters/nvidia_adapter.py:73-74` sets `self.skip_functions_compat = True`, whereas `OpenAICompatibleAdapter._apply_provider_flags` (`openai_compat_adapter.py:415`) checks `getattr(self, "_skip_functions_compat", False)` (verified empirically: `skip_functions_compat=True`, `_skip_functions_compat=None`). Direct instantiation injects legacy `"functions"` into NIM payloads (masked only when loaded via `providers.json:148`).
   - `src/core/inference/effective_route.py:451-475` reports `UserPrefs` key precedence ahead of env vars, contradicting `NvidiaAdapter.__init__` (`nvidia_adapter.py:38-45`), which resolves `NVIDIA_API_KEY` env var first.

---

## 7. Tool System Weaknesses

1. **Inconsistent File-Safety & Read-Before-Write Enforcement (`N-2`, High):**
   - `delete_file` (`_file_io.py:712-795`), `rename_file` (`_file_io.py:801-906`), `create_directory` (`_glob_and_list.py:317-351`), and `list_dir` (`_glob_and_list.py:62-82`) skip `check_file_safety()`, bypassing `.git` internals protection, dangling-symlink checks, and hardlink checks.
   - `delete_file` (`_file_io.py:742-747`) and `rename_file` (`_file_io.py:874-879`) wrap `_check_read_before_write()` in `except Exception: pass` (fail-open).
   - `read_file_bytes` (`_glob_and_list.py:398-407`) wraps `contains_secrets()` in `except Exception: pass`, decodes with `errors="ignore"`, and returns base64 that bypasses post-hook `redact_data()`.
   - `read_file_chunk` (`_glob_and_list.py:125`) calls `_mark_file_read()` even for a 1-byte read, unlocking full-file overwrite.
2. **Diff Preview Confirmation (`PREV-1`) Incomplete & Fails Open Without Subscriber (Medium):**
   - Only `write_file` (`_file_io.py:303-344`) and `edit_file_atomic` (`_edit_tools.py:575-624`) check `requires_preview_confirmation()`. `edit_file`, `edit_by_line_range`, `multiedit`, `apply_patch`, `delete_file`, and `rename_file` commit without waiting.
   - Even `write_file` and `edit_file_atomic` proceed silently when `has_subscribers("file.diff.preview")` is `False` instead of failing closed.
   - `_diff_gate.py:146-170` pre-resolves gates keyed only by `path_key` (no session ID or diff digest, 300s TTL).
3. **Approval Gate Accepts Empty `session_id` (`M-1`, Medium):** Verified empirically on `B:`: `src/core/orchestration/approval_gate.py:119` tests `if binding.session_id and session_id and ...`, allowing `session_id=""` to resolve a gate bound to `session_id="sess-A"` (directly contradicting lines `47-51` docstring).
4. **Cross-Session Read-Before-Write Bleed & ContextVar Drops (`N-9`, Medium):**
   - `src/tools/guardrails.py:34-35,58-60,84-88` maintains a process-global `_global_read_files` synced into every orchestrator by `preflight.py:58-63`, bleeding read permissions across sessions; `_read_files_var` stores an unsynchronized mutable `set` across threads.
   - `src/core/orchestration/pipeline/dispatch.py:207-211,243-249` drops `ContextVar` bindings (`_ACTIVE_ORCHESTRATOR_VAR`, `_ACTIVE_WORKDIR_CTX`, cancel event) on `copy_context()` failure or nested `asyncio.run` fallback.
5. **Hook Environment Scrubbing Leaks `_KEY` & URL Secrets (`M-13`, Medium):** Verified empirically on `B:`: `src/core/orchestration/tool_hooks.py:227-247` leaks `OPENAI_KEY` (missing `endswith("_KEY")`) and `DATABASE_URL=postgres://u:p@h/db` (neither `tool_hooks.py` nor `sandbox.py:60-68` inspects values for URL credentials or secret prefixes).
6. **Raw Provider & MCP Error Leakage (`M-4`, Medium):** `openai_compat_adapter.py:600-672,805,895-902`, `ollama_adapter.py:714-721`, 6 other adapters, and all 4 MCP clients (`manager.py:561-566`, `mcp_http_client.py`, `mcp_sse_client.py`, `mcp_ws_client.py`, `mcp_client.py`) log/store/return raw unredacted URLs, CLI commands, HTTP bodies, and exception strings.
7. **Unexposed Primary Tools Still Registered in `build_registry()` (Low):** Out of 78 registered tools (54 `primary`, 24 `alias_only`), only 20 belong to `frontier-flat.yaml` (17) + `git-write` (3). **37 `primary` built-in tools** (`bash_readonly`, `list_files`, `read_file_chunk`, `read_file_bytes`, `tail_log_file`, `generate_patch`, `repo_overview`, `find_files`, `search_code`, `find_references`, `analyze_repository`, `summarize_structure`, `run_js_tests`, `run_ts_check`, `run_eslint`, `syntax_check`, `apply_patch`, `rename_file`, etc.) remain registered as `primary` outside the flat toolsets, expanding callable surface whenever a caller does not filter to flat YAML toolsets.

---

## 8. Repository Awareness Gaps

1. **`--private` Mode Re-Indexes the Entire Repo Every Turn and Discards Results (`N-8`, Medium):** `src/core/orchestration/graph/nodes/repo_context.py:90-116` skips memoizing `_INDEXED_WORKDIRS[resolved]` when `is_private_mode()` is True (`L112`), causing a full `index_repository()` pass on every turn; meanwhile `repo_indexer.py:439` skips disk persistence and both `get_symbols_for_task()` (`repo_indexer.py:532-543`) and `SymbolGraph._load_repository_index()` (`symbol_graph.py:117`) read only from disk — yielding **100% wasted CPU and empty symbol context**.
2. **Non-Python Indexing & PageRank Blind Spots (Medium):**
   - `src/core/indexing/repo_indexer.py:113-167` (`parse_with_regex`) does not strip comments (indexing commented-out symbols), omits `start_line`/`end_line`, and extracts zero imports — leaving PageRank (`symbol_graph.py:479-521`) with zero graph edges for JS/TS/Go/Rust/Java.
   - `src/core/indexing/symbol_graph.py:135` filters `kind in ("class", "function")`, silently dropping all Go/Rust `struct` and `impl` symbols parsed by `repo_indexer.py:64,68-69`.
   - `repo_indexer.py:320` (`st_nlink == 1`) skips legitimate hard-linked source files.
3. **LSP URI & Language-ID Bugs (Medium/Low):**
   - `src/core/indexing/lsp_context.py:238-244` strips `"file://"` via string replace without `urllib.parse.unquote(urlparse(uri).path)` or `workdir.resolve()`, breaking on percent-encoded paths and macOS `/var` → `/private/var` symlinks.
   - `src/core/indexing/lsp_client.py:675-680` maps `.tsx`, `.jsx`, `.mjs`, `.cjs`, `.rb`, `.php`, `.kt`, `.cs`, `.swift`, `.h`, `.hpp` to `"plaintext"` (disabling React/TSX LSP analysis), and `L609` drops `publishDiagnostics` notifications for unopened workspace files.

---

## 9. Memory System Evaluation

**Strengths:** `SqliteSessionStore` (`src/core/memory/sqlite_session_store.py`), `distiller.py`, `compaction_engine.py`, and `auto_compactor.py` survived Phase 1–2 pruning cleanly with zero broken imports to deleted `vector_store`/`scheduler`/`telemetry`/`subagent` modules. Synthetic compaction testing (`scripts/measure_context_overhead.py`) confirmed 60.0% token reduction on stale tool outputs (6,008 → 2,402 tokens).

**Defects:**
1. **SQLite Connection Leak on Every Prompt Build (`N-7`, Medium):** `src/core/context/context_memory_mixin.py:70-119` (`_get_past_mistakes`) instantiates `store = SqliteSessionStore(str(db_path))` (eagerly opening a writer connection at `sqlite_session_store.py:110` plus a reader connection in `search_mistakes`) and **never calls `store.close()`**, leaking 2 SQLite connections per turn.
2. **Dead `VectorStore` & Subagent Remnants (Low):** `src/core/context/context_builder.py:77` retains `_VectorStore: Any = None`, `context_memory_mixin.py:129-164` retains the dead `_VectorStore` lookup block, and `sqlite_session_store.py:782-826` retains unused child-session tree methods (`register_child_session`, `get_child_sessions`, `get_session_tree`) plus stale `server`/`subagent` docstrings (`L61,186`).

---

## 10. Evaluation and Testing Gaps

### Mandatory Mock / Scripted-Adapter Limitations & Live-Provider Statement (§5)
- **What `4,809 passed` proves:** Offline verification on `9f7d6ca` validates static hygiene (`ruff`, `F821`, `mypy`), unit logic, mock/scripted-adapter orchestration, 21 deterministic evaluation scenarios, and 8 real local transport/sandbox tests (local stdio/HTTP/SSE/WS MCP servers, local HTTPS redirect SSRF block, and real macOS `sandbox-exec`).
- **What `4,809 passed` does NOT prove:** It **does not** prove real LLM tool-calling reliability, multi-turn edit accuracy, streaming protocol edge cases against live Ollama/NVIDIA NIM/OpenAI/Anthropic servers, token-budget behavior under real model verbosity, Linux `bwrap` kernel enforcement, or Windows execution/isolation.
- **Live-Provider Status at `9f7d6ca`:** **`FAIL — unverified`**. No live model calls were executed in this audit. Historical live results (e.g., Ollama `qwen3.5:9b` 10/10 on the 10-task paired benchmark at 32K context on `a1b872f`) predate 28 pruning/refactor commits and cannot certify `9f7d6ca`.

### Specific Evaluation & Test Suite Defects
1. **`swebench.py` Unsandboxed Git Execution (`M-12`, Medium — STILL OPEN):** `src/core/evaluation/swebench.py:207-222` (`checkout_repo`), `247-262` (`_extract_patch`), and `275-282` (`_apply_test_patch`) run raw `subprocess.run(["git", ...])` directly on the host without `sandbox.run_sandboxed` and without disabling git hooks/filters/fsmonitor (`-c core.hooksPath=/dev/null -c core.fsmonitor=false -c filter.lfs.smudge= -c protocol.ext.allow=never`).
2. **Non-Hermetic Background Network Probes During Offline `tests/unit` (Medium):** During the offline pytest run on `B:`, test logs emitted `ProviderManager: cached models for ollama` and `gemini`, showing that unit tests instantiating `Orchestrator`/`ProviderManager` without isolating host `UserPrefs`/env trigger live loopback/network provider probes against the developer machine.
3. **`scenario_evaluator.py` Minor Partial-Setup Caveat (`M-7`, Low):** `src/core/evaluation/scenario_evaluator.py:457-498` restores autonomous globals in `finally` and excludes `bash` (**PASS** on primary bug), but if `set_autonomous_approve` (`L468`) raises after `set_autonomous(True)` (`L467`), `L470` sets `_prev_autonomous = None` and skips restoration; process-global state is also unsafe under concurrent threads.
4. **Module-Size Guard Blind Spot (Low):** `tests/unit/test_module_sizes.py:9-24` enforces a 600-LOC limit **only** on `src/core/orchestration/graph/nodes/*.py`, leaving all 15 files >800 LOC (up to 1,144 LOC) unchecked.
5. **CI Supply-Chain & Hygiene (`N-10`, Medium):** While `M-14` is **PASS** (`.github/workflows/ci.yml:245` properly passes `-m "not real_llm and not lmstudio and not ollama"`), `.github/workflows/ci.yml` pins all actions to floating tags (`@v4`/`@v5`) on deprecated Node.js 20, lacks top-level `permissions:` / `concurrency:` / `timeout-minutes`, emits a stale `Recommended: '>=3.11,<3.12'` warning (`L52-58`), and includes no Windows runner or live Linux `bwrap` check.

---

## 11. Usability Problems

1. **CLI Output Redaction Inconsistency (`M-3`, High):** `--output json` redacts its success payload (`headless_runner.py:420-433`), but `--output text`/`raw`/`stream`/`pretty`, `--dry-run`, `--output json` error/exception paths (`L165-168,307-315,398-408,434-472`), and nested dict/list fields in `StreamJsonEmitter.emit` (`headless_stream.py:84-97`) bypass redaction.
2. **Headless `mcp add` Legacy Bypass (Medium):** `src/cli/mcp_cmd.py:164-180,346-356,394-396` allows `codingagent mcp add <name> <cmd...>` (`legacy_allowed=True`) to mutate **workspace** config in non-TTY headless mode without `--yes`, contradicting `ARCHITECTURE.md:87` and `docs/SPEC.md:43`.
3. **Predictable Unredacted Debug Log in `src/main.py` (Medium):** `src/main.py:36-48,150` writes raw `argv` to `tempfile.gettempdir()/codingagent_debug_main.log` without redaction or `0o600` permissions; module docstring (`L1-6`) still cites deleted `src.ui.app.CodingAgentApp`.
4. **TUI `/mcp add --yes` Confirmation Bypass, Markup Injection & Unredacted `/share` (`M-10`, High):**
   - `tui/tui_src/ui/_slash_session_commands_mixin.py:114,151-152` allows `--yes` to skip the **Trust and add** modal, contradicting `README.md:43` and `docs/SPEC.md:43`.
   - Six `Static(..., markup=True)` calls (`L107,257,306-310,559-564,595-607,641-646`) interpolate unescaped dynamic strings (including git diffs containing `[...]`) into Rich markup.
   - `_slash_share` (`L354-470`) exports conversation transcripts to clipboard/`export_*.md` with zero secret redaction.
5. **TUI Boundary Guard Bypassed via `src.cli` (`M-11`, Medium):** `tests/unit/test_tui_boundary_guard.py:8-9` omits `"src.cli"` from `_BACKEND_PREFIXES`; `tui/tui_src/ui/_slash_model_commands_mixin.py:27,55` directly imports `src.cli.doctor_cmd` and `src.cli.skill_cmd`, and `src/cli/doctor_cmd.py` (1,144L) embeds Textual Rich markup rendering (`format_doctor_tui_markup`, 125L) inside `src/cli/`.
6. **Fragmented Observability & Unredacted `GUILogger` (`N-10`, Medium):** Post-OTel removal, diagnostics are split across 6 inconsistent sinks (`GUILogger`, `TaskLifecycleClock`, `change_log.jsonl`, `execution_trace.json`, `timings.json`, `SessionCostTracker`). `src/core/logger.py:33-290` performs **zero secret redaction** (contradicting `ARCHITECTURE.md:111`), dumps `DEBUG` to `stderr`, and lacks `correlation_id`/`session_id`. `execution_trace.json` is memory-buffered until task end (lost on crash) and records no tool durations or token costs.

---

## 12. Performance Bottlenecks

| Measurement | Executed Result on `B:` (`9f7d6ca`) | Assessment |
|---|---|---|
| `compact-flat` upfront prompt | 2,479 tok (10 tools: 1,159 tok; base 397; instructions 858; skills catalog 65) | **PASS** — 15.13% of 16K / 7.57% of 32K |
| `standard-flat` upfront prompt | 4,264 tok (14 tools: 1,711 tok; base 397; instructions 1,830; skills catalog 326) | **PASS** — 26.03% of 16K / 13.01% of 32K |
| `frontier-flat` upfront prompt | 4,627 tok (17 tools: 2,074 tok; base 397; instructions 1,830; skills catalog 326) | **PASS** — 28.24% of 16K / 14.12% of 32K |
| `scripts/measure_context_overhead.py` *(synthetic)* | `approval_gate`: 290.97 ms (15 matches); `call_model`: 193.38 ms (154 matches); stale output compaction: 6,008 → 2,402 tok (60.0% saved) | **PASS** (synthetic; explicitly labeled non-production) |

**Identified Runtime Bottlenecks:**
1. **`--private` Mode Full Repo Re-Indexing Every Turn (`N-8`):** `repo_context.py:90-116` repeats full `index_repository()` on every turn in private mode and discards the result.
2. **Per-Turn SQLite Connection Leak (`N-7`):** `context_memory_mixin.py:70-119` opens and leaks 2 SQLite connections on every prompt assembly, risking FD exhaustion and WAL contention in long sessions.
3. **Hardcoded `"lm_studio"` Background Probe (`orchestrator_helpers.py:678-701`):** Runs a background LM Studio check irrespective of active provider (Ollama, NVIDIA NIM, cloud).
4. **Zero Persisted Per-Turn LLM / Per-Tool Latency Telemetry:** `timings.json` records `elapsed: 0.0` for `begin_step_transaction` (`orchestrator_helpers.py:358`) and zero LLM/tool durations, making real latency regressions invisible post-run.

---

## 13. Over-Engineered Components

Despite Phases 0–3 deleting ~25K+ LOC, `src/` + `tui/tui_src/` still spans **332 files / 104,540 LOC**, with significant residual complexity and dead plumbing:

### Top 10 Largest Python Files (`B:` = `9f7d6ca`)
| Rank | LOC | File | Primary Bloat / Over-Engineering Driver |
|---:|---:|---|---|
| 1 | 1,144 | `src/cli/doctor_cmd.py` | 3 provider diagnostics + ANSI CLI + TUI Rich markup (`format_doctor_tui_markup`) in one module |
| 2 | 1,033 | `src/core/memory/sqlite_session_store.py` | Monolithic SQLite facade + dead subagent child-session tree methods (`L782-826`) |
| 3 | 1,023 | `src/core/inference/adapters/ollama_adapter.py` | Streaming, native tools, KV/ctx probing, non-streaming fallback in one class |
| 4 | 990 | `src/tools/repo_read_tools.py` | **~95% unexposed legacy repo analysis** (only `find_symbol` 18L + `read_tool_output` 30L are in flat toolsets) |
| 5 | 959 | `src/core/inference/adapters/openai_compat_adapter.py` | Shared cloud/local compat adapter |
| 6 | 940 | `src/tools/_bash_safety.py` | Shell safety rules & AST inspection |
| 7 | 934 | `src/tools/sandbox.py` | `sandbox-exec` + `bwrap` + POSIX proc-group wrapper (no Windows backend) |
| 8 | 916 | `src/core/orchestration/rollback_manager.py` | 0-caller methods (`rollback_files`, `commit_files`, `cleanup_old_snapshots`) + duplicated 176L/207L snapshot builders |
| 9 | 906 | `src/tools/_file_io.py` | File I/O, guards, previews (while skipping `check_file_safety` on delete/rename) |
| 10 | 905 | `tui/tui_src/ui/_bridge_ui_services.py` | 45-method TUI backend service-locator god-mixin |

### Remaining Dead / Redundant Plumbing Post-Phases 0–3
1. **`src/tools/todo_tools.py` (807L):** Single checklist tool wrapped in 139L of custom `.bak.<ts>` dual-file storage, dead `_metrics: Any = None` (`L22`), stale `.agent-context/TODO.md` docstring (`L4`), and an indentation bug where `_prune_backups(md_path)` (`L248`) runs **outside** `_FileLock` while `_prune_backups(json_path)` (`L247`) runs inside it.
2. **Duplicate Diff-Preview State Machines:** `preview_coordinator.py` (112L sync `threading.Event`) and `preview_service.py` (155L async `asyncio.Event`) are both wired in `orchestrator_services_init.py`.
3. **Orphaned Scheduler, Subagent & VectorStore Plumbing:**
   - `orchestrator_event_subscriptions.py:137-280,428` still subscribes every `Orchestrator` to `"scheduler.distill_request"` (0 publishers); `SchedulerDistillRequest`/`SchedulerDistillCompleted` remain in `event_types.py:32,657-675` and `event_bus.py:246-247`.
   - `event_bus.py:575-673` & `agent_session_manager.py` (230L) retain dead multi-agent P2P routing (`AgentRole.SCOUT/RESEARCHER/...`, `publish_to_role`, `broadcast_to_agents`).
   - `agent_types.py:16,195-290` retains `mode="subagent"` on 10 built-in presets; `graph/state.py:175,239-242,255-257,288` retains dead `delegations`, `delegation_results`, `delegation_depth`, `use_vector_memory`, `_p2p_context`, `task_history`; `inference_loop_rounds.py:52-163` (`_prepare_next_round_state`) has 0 callers; `node_utils.py:9-11` (`span_node`) is a pure `nullcontext()` OTel stub.
   - `tui/tui_src/ui/` retains stale subagent/advisor/BTW comments and dead `# GAP-FOOTER-3` child-session logic (`session_list.py:188,193`).
   - `requirements.txt:3,11-12,25-33` still pins deleted `langgraph>=0.2.0` / `langchain-core>=0.3.0`, contradicts `pyproject.toml` on `requests==2.31.0`, and retains OTel comments.
   - `scripts/` still holds 26 scripts, ~15 of which are legacy March–May 2026 diagnostic/benchmark wrappers (`simulate_tui.py`, `run_generate.py`, `test_agent_stability.py`, `test_llm_stability.py`, `test_tools.py`, `dump_metrics.py`, `collect_timings.py`, `analyze_timings.py`, `analyze_tokens.py`, `summarize_sidecars.py`, etc.).

---

## 14. Documentation Audit, Comprehensive PASS/FAIL Table & Prioritized Roadmap

### 14.1 Documentation vs. Live Code Audit (§6)

| Document | Verdict | Severity | Key Drift Defects (`B:` = `9f7d6ca`) |
|---|---|---|---|
| `docs/SPEC.md` | **FAIL — defect** | **High** | Mandates deleted `ask_advisor`/`/btw` (`L35`), `telemetry`/HTTP (`L45`), `ast_rename` (`L69,92`), `JsonlCheckpointSaver` (`L72`), `delegate_task`/`#subagent_footer_chip` (`L113,131,155-161`), `VectorStore` (`L143`), entire §6.2 `src/server/` & `scheduler` (`L166-173`), `OtelExporter`/`tracer.py` (`L186`), `POST /task` CI (`L192`); hardcodes developer machine paths (`L6-11,17,22,55-56`). |
| `AGENTS.md` | **FAIL — defect** | **High** | References deleted `src/server/` (`L38,44,46,61`) and `telemetry` (`L44`); cites outdated `2026-10-09` audit (`L53`); claims full graph disabled/frontier-only instead of unified 6-stage `AgentRunner` (`L58`); dev commands (`L23-24`) omit `acceptance`/`e2e`/`integration_real`, `--timeout=60`, and `ruff --isolated --select=F821`. |
| `README.md` | **FAIL — defect** | **Medium** | Lists deleted memory/planning tools (`L3`); omits Nov 29–30 audit links (`L5`); claims TUI `/mcp add` requires confirmation while `--yes` bypasses it (`L43`); cites "server-enabled deployments" (`L117`). (`10/14/17` flat tools & `10/10/14/18` ceiling accurate at `L66,161`.) |
| `ARCHITECTURE.md` | **FAIL — defect** | **Medium** | **False claim at `L111`:** "`src/core/logger.py` collects structured redacted logs" (actually unstructured plain text with zero redaction); stale `metrics` (`L115`) & `HTTP responses` (`L131`); `L87` claims headless setup mutations require `--yes` (contradicted by `mcp_cmd.py:167-168,394-396`). (`10/14/17` tools, `21` scenarios, retired modules list accurate.) |
| `docs/TASKLIST.md` | **FAIL — defect** | **Medium** | Frozen at `0299829`/`ad6090d` (`L21-26`); cites `23` scenarios vs. live `21` (`L31,647`), `18` frontier tools vs. `17` (`L34,664`), `memory|ast` tool groups vs. `git-write` only (`L667`); lists deleted server/scheduler/delegation/OTel suites as active (`L36,678-734`); hardcodes developer file paths (`L4-10,44,63,86,105`). |
| `pyproject.toml` | **PASS** | — | All documented dev/test dependencies (`pytest`, `pytest-asyncio`, `pytest-cov`, `pytest-timeout`, `ruff==0.12.0`, `mypy`, `aiohttp`) declared cleanly; no stale `server` extra. |
| `requirements.txt` | **FAIL — defect** | **Low** | Retains deleted `langgraph`/`langchain-core` (`L11-12`), conflicting `requests==2.31.0` (`L3`), OTel comments (`L25-33`), and omits `pytest-timeout`/`aiohttp`. |

### 14.2 Comprehensive PASS/FAIL Check Table (`B:` = `9f7d6ca`, `T:` = identical clean tree)

| Check ID | Area / Requirement | Verdict & Reason | Evidence Type | Location / Node ID | Executed Command / Result | Tag |
|---|---|---|---|---|---|---|
| `CHK-01` | Ruff lint (`E,F,W`, ignore `E501`) | **PASS** | static analysis | `src/`, `tests/`, `tui/` | `ruff check src tests tui --select=E,F,W --ignore=E501` → exit 0 | `B:` / `T:` |
| `CHK-02` | Undefined-name gate (`F821` isolated) | **PASS** | static analysis | `src/`, `tests/`, `tui/` | `ruff check src tests tui --isolated --select=F821 --no-cache` → exit 0 | `B:` / `T:` |
| `CHK-03` | Mypy static type check | **PASS** | static analysis | `src/`, `tui/tui_src/` | `mypy src tui/tui_src --ignore-missing-imports ...` → exit 0, 0 errors | `B:` / `T:` |
| `CHK-04` | Offline pytest suite (all 6 suites) | **PASS** | executed test | `tests/{unit,integration,integration_real,acceptance,e2e,benchmarks}` | `pytest ... -m "not real_llm and not lmstudio and not ollama" --timeout=60` → `4,809 passed, 1 skipped, 19 deselected` (85.40s) | `B:` / `T:` |
| `CHK-05` | Real local MCP transports, HTTPS SSRF & macOS `sandbox-exec` | **PASS** | executed test | `tests/acceptance/test_real_{mcp_*,web_channel,macos_sandbox}.py` | `pytest ... -v` → `8 passed in 2.09s` | `B:` / `T:` |
| `CHK-06` | Upfront prompt context budgets (`compact`/`standard`/`frontier`) | **PASS** | measurement | `src/config/toolsets/*-flat.yaml` | `context-report` → 2,479 / 4,264 / 4,627 tok (0 violations) | `B:` / `T:` |
| `CHK-07` | Hosted GitHub Actions CI (`46955238119`) | **FAIL — blocked** *(partial: 8/9 PASS, macOS runner queued)* / **FAIL — defect** (pinning/Node 20) | executed test (CI) + static analysis | `.github/workflows/ci.yml:1-263` | `gh run view 46955238119` → 8/9 non-live PASS, `platform-smoke (macos-latest)` queued; floating tags + Node 20 + no `permissions:`/`timeout-minutes` | `B:` |
| `CHK-08` | Live provider competence (Ollama, NVIDIA NIM, Cloud) | **FAIL — unverified** | static analysis | `tests/acceptance/test_live_ollama_*.py` | Not executed per `audit-instructions.md` §3.5 (live calls require explicit permission) | `B:` / `T:` |
| `CHK-09` | `C-2` Shell safe allowlist & `sed`/`tar` flag filters | **FAIL — defect** | executed test + static analysis | `src/tools/_security.py:135,164,167,169,185`; `src/tools/_bash_safety.py:348-408` | Probe confirmed `sort`,`defaults`,`plutil`,`less`,`codesign` in `SAFE_COMMANDS` & `_check_shell_flags('sed', ["-e'1e id'", 'file.txt']) == None` | `B:` / `T:` |
| `CHK-10` | `H-1` Terminal outcome fail-closed & early exits | **FAIL — defect** | executed test + static analysis | `src/core/orchestration/task_receipt.py:426-428`; `inference_loop.py:261-266,449-460` | Probe confirmed `classify_terminal_outcome({}) == "success"` and `classify_headless_status({}) == "complete"` | `B:` / `T:` |
| `CHK-11` | `H-2/P1/P2` Revision-bound debt & sandbox receipts | **FAIL — defect** | static analysis | `verification_helpers.py:248-254`; `verification_tools.py:552`; `_verification_formatters.py:142-148,195-202` | Core `validation_authority.py` fixed, but `go_vet`/`_run_clippy`/`run_ts_check`/`run_eslint` omit `sandbox_enforced`/`command` | `B:` / `T:` |
| `CHK-12` | `H-3/P3` Cancelled run with `rollback_failed` | **FAIL — defect** | executed test + static analysis | `inference_loop.py:507-528`; `inference_loop_rounds.py:172-180`; `headless_runner.py:379` | Probe confirmed `classify_headless_status(exit_resp) == "aborted"` vs `receipt['outcome'] == "recovery-required"` | `B:` / `T:` |
| `CHK-13` | `H-4/P4/P5` Streaming errors & Ollama EOF | **FAIL — defect** | static analysis | `runtime_call.py:284,300,358,374`; `sse_stream_consumer.py:86`; `ollama_adapter.py:910-917` | Custom-named Ollama providers bypass P5 `done=True` check; `"error": null` falsely aborts SSE | `B:` / `T:` |
| `CHK-14` | `H-6` SWE-bench exact pytest node-ID grading | **PASS** | static analysis + executed test | `src/core/evaluation/swebench.py:362-374` | Exact `re.fullmatch` + `green -= non_green` + `returncode == 0`; covered in `4,809 passed` | `B:` / `T:` |
| `CHK-15` | `H-8` Model escalation one-use budget | **FAIL — defect** | static analysis | `headless_runner.py:213-223`; `inference_loop.py:118-142`; `model_escalation.py:48,123-149` | Double-consumed across `_current_task_id` vs `session_id`; `_CURRENT_POLICY` never disarmed | `B:` / `T:` |
| `CHK-16` | `H-9` Anthropic `_preprocess_messages` sanitization | **FAIL — defect** | static analysis | `src/core/inference/adapters/anthropic_adapter.py:150-211,307-310` | Overrides without `super()`, lacks dict guard, fails open on sentinel import error | `B:` / `T:` |
| `CHK-17` | `H-10` Malformed `permissions.json` fail-closed | **FAIL — defect** | executed test + static analysis | `src/core/orchestration/permission_policy.py:124-135,264-270,297-321,354-389` | Probe confirmed typo `'dney'` → `Behavior.ALLOW` and `{bad json` → `Behavior.ALLOW` (0 rules) | `B:` / `T:` |
| `CHK-18` | `H-11` OS sandboxing (macOS SBPL / Linux `bwrap` / Windows) | **FAIL — defect** | static analysis + executed test | `src/tools/sandbox.py:240-264,329-420,499-584,837-877` | macOS `(allow default)` exposes `$HOME`; Windows sandbox unimplemented; Linux `bwrap` design `PASS` (mock-only in CI) | `B:` / `T:` |
| `CHK-19` | `H-12` Hook SHA-256 trust enforcement | **FAIL — defect** | static analysis | `src/core/orchestration/tool_hooks.py:62-66,99-102,132,157-175,289` | Bypassed via `CODINGAGENT_AUTO_TRUST_HOOKS` / `CODINGAGENT_TRUSTED_HOOKS_PATH`; external scripts unhashed | `B:` / `T:` |
| `CHK-20` | `H-13` Scoped `--autonomous-approve-bash` parity | **FAIL — defect** | executed test + static analysis | `bash_security.py:247-250`; `_bash_exec.py:194`; `tool_execution_pipeline.py:131` | Probe confirmed `'pytest # --override-ini=foo'` canonicalizes to `'pytest'` vs `shlex.split` 3 tokens; pipeline L131 omits `args` | `B:` / `T:` |
| `CHK-21` | `H-15` Redaction fail-closed across sinks | **FAIL — defect** | static analysis | `pipeline/dispatch.py:285-344`; `src/core/logger.py:75-153`; `checkpoint_saver.py:203-208`; `change_log.py:215-220`; `telemetry.py:28-33,98-102` | Unredacted error events/DB/logger + fail-open `except Exception: pass` redaction catches | `B:` / `T:` |
| `CHK-22` | `M-1` Approval gate session binding | **FAIL — defect** | executed test + static analysis | `src/core/orchestration/approval_gate.py:111-125` | Probe confirmed `reg.resolve(tool_id='g1', approved=True, session_id='') == True` on `sess-A` gate | `B:` / `T:` |
| `CHK-23` | `M-3` Headless CLI redaction across output formats | **FAIL — defect** | static analysis | `src/cli/headless_runner.py:165-168,307-315,398-408,434-472`; `headless_stream.py:84-97` | Only JSON success path redacts; `text`/`raw`/`stream`/`pretty`/`--dry-run`/JSON errors unredacted | `B:` / `T:` |
| `CHK-24` | `M-4` Provider & MCP error redaction | **FAIL — defect** | static analysis | `openai_compat_adapter.py:600-672,805,895-902`; `src/core/mcp/{manager,mcp_*_client}.py` | Raw HTTP bodies, URLs, CLI commands, and exception strings logged/stored/returned unredacted | `B:` / `T:` |
| `CHK-25` | `M-5` `custom_cmd_*` validation debt receipt | **PASS** | static analysis + executed test | `validation_authority.py:290-328`; `verification_helpers.py:271-394` | Routed through exact `record_command` with revision & `sandbox_enforced` checks | `B:` / `T:` |
| `CHK-26` | `M-6` Recovery limit enforcement | **FAIL — defect** | static analysis | `canonical_routing.py:46,118`; `verification_node.py:554-557` | Inconsistent `<=` vs `<` AND `verification_node.py:554-557` emits `recover` without incrementing `recoveries` | `B:` / `T:` |
| `CHK-27` | `M-7` `scenario_evaluator.py` autonomous cleanup | **PASS** *(Low caveat)* | static analysis | `src/core/evaluation/scenario_evaluator.py:457-498` | Restores globals in `finally` & excludes `bash`; minor partial-setup gap at `L467-470` | `B:` / `T:` |
| `CHK-28` | `M-9` Streamed token usage accounting | **FAIL — defect** | static analysis | `openai_compat_adapter.py:705-712`; `telemetry.py:53-95`; `llm_manager.py:826-849`; `runtime_call.py:149-165` | Missing `stream_options.include_usage`, premature 0-token event, duplicate event, missing `target["usage"]` | `B:` / `T:` |
| `CHK-29` | `M-10` TUI `/mcp add` confirmation, Rich escaping & `/share` | **FAIL — defect** | static analysis | `tui/tui_src/ui/_slash_session_commands_mixin.py:107,112-153,257,306-310,354-470,559-646` | `--yes` skips modal; 6 unescaped `markup=True` calls; unredacted `/share` export | `B:` / `T:` |
| `CHK-30` | `M-11` TUI backend import boundary guard | **FAIL — defect** | static analysis | `tests/unit/test_tui_boundary_guard.py:8-9`; `tui/tui_src/ui/_slash_model_commands_mixin.py:27,55` | Guard omits `src.cli`; mixin imports `src.cli.doctor_cmd` and `src.cli.skill_cmd` directly | `B:` / `T:` |
| `CHK-31` | `M-12` `swebench.py` sandboxed git execution | **FAIL — defect** | static analysis | `src/core/evaluation/swebench.py:207-222,247-262,275-282` | Raw unsandboxed `subprocess.run(["git", ...])` without disabling hooks/filters/fsmonitor | `B:` / `T:` |
| `CHK-32` | `M-13` Hook environment secret scrubbing | **FAIL — defect** | executed test + static analysis | `src/core/orchestration/tool_hooks.py:227-247`; `src/tools/sandbox.py:60-68` | Probe confirmed `_scrub_secret_env` leaks `OPENAI_KEY` and `DATABASE_URL` | `B:` / `T:` |
| `CHK-33` | `M-14` CI acceptance offline marker exclusion | **PASS** | static analysis + executed test | `.github/workflows/ci.yml:245`; `tests/acceptance/test_live_ollama_*.py` | `-m "not real_llm and not lmstudio and not ollama"` enforced; CI `acceptance` passed in 37s | `B:` / `T:` |
| `CHK-34` | `N-1` Outbound MCP & Web SSRF / redirect validation | **FAIL — defect** | static analysis | `mcp_ws_client.py:121`; `mcp_sse_client.py:282-289`; `web_tools.py:347-422` (`PASS`) | `ws_connect` missing `max_redirects=0`; SSE `_initialize` POST missing `allow_redirects=False` | `B:` / `T:` |
| `CHK-35` | `N-2` File I/O safety parity & `PREV-1` gate | **FAIL — defect** | static analysis | `_file_io.py:303-344,712-906`; `_glob_and_list.py:62-82,125,317-351,398-407`; `_diff_gate.py:146-170` | `delete_file`/`rename_file`/`create_directory`/`list_dir` skip `check_file_safety`; RBW & `read_file_bytes` fail open | `B:` / `T:` |
| `CHK-36` | `N-4` Tool pipeline permission fail-closed & OS paths | **FAIL — defect** | static analysis | `pipeline/permissions.py:165-166,180-182,336,344`; `pipeline/dispatch.py:132-134` | `get_tool_permission` catch fails open; hardcoded `"/"` confinement breaks Windows | `B:` / `T:` |
| `CHK-37` | `N-6` `NvidiaAdapter` payload hygiene & route precedence | **FAIL — defect** | executed test + static analysis | `nvidia_adapter.py:38-45,73-74`; `openai_compat_adapter.py:415`; `effective_route.py:451-475` | Probe confirmed `skip_functions_compat=True` vs `_skip_functions_compat=None` typo | `B:` / `T:` |
| `CHK-38` | `N-7` Memory SQLite connection lifecycle | **FAIL — defect** | static analysis | `src/core/context/context_memory_mixin.py:70-119`; `sqlite_session_store.py:110` | Opens `SqliteSessionStore` per prompt build without `close()`, leaking 2 connections/turn | `B:` / `T:` |
| `CHK-39` | `N-8` Repository awareness (`--private`, non-Python, LSP) | **FAIL — defect** | static analysis | `repo_context.py:90-116`; `repo_indexer.py:113-167,439,532-543`; `symbol_graph.py:135`; `lsp_context.py:238-244`; `lsp_client.py:675-680` | `--private` thrashing with empty reads; Go/Rust `struct`/`impl` dropped; LSP URI/TSX bugs | `B:` / `T:` |
| `CHK-40` | `N-3` Docs & packaging alignment (`SPEC`/`AGENTS`/`README`/`ARCHITECTURE`/`TASKLIST`/`pyproject`/`requirements`) | **FAIL — defect** (`pyproject.toml` `PASS`) | static analysis | `docs/SPEC.md`, `AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `docs/TASKLIST.md`, `requirements.txt` | Extensive stale references to deleted subsystems; false redaction claim at `ARCHITECTURE.md:111` | `B:` / `T:` |

---

## Prioritized Engineering Roadmap (Dependency-Ordered)

### Phase 1 — Security & Fail-Closed Core Hardening (Must Complete Before Unattended / Untrusted Use)

1. **Fix Outbound MCP SSRF Redirects (`N-1`):**
   - **Location:** `src/core/mcp/mcp_ws_client.py:121`, `src/core/mcp/mcp_sse_client.py:282-289`, `src/core/mcp/mcp_http_client.py`
   - **Change:** Pass `max_redirects=0` to `session.ws_connect()`, pass `allow_redirects=False` to `_initialize` POST, and add peer-IP validation matching `web_tools.py:375-399`.
   - **Prerequisites:** None · **Complexity:** Low · **Impact:** High (eliminates remote-to-localhost SSRF & Bearer token exfiltration).
2. **Enforce Fail-Closed Permissions, Approvals & Hooks (`H-10`, `H-12`, `H-13`, `M-1`, `M-13`, `N-4`):**
   - **Location:** `permission_policy.py`, `tool_hooks.py`, `bash_security.py:247-250`, `tool_execution_pipeline.py:131`, `pipeline/permissions.py`, `approval_gate.py:119`
   - **Change:** Make malformed/unknown `permissions.json` fail closed (`DENY`); remove env-var hook trust bypasses and hash external hook script targets; set `lexer.commenters = ""` in `split_shell_segments()`; pass `args` at `tool_execution_pipeline.py:131`; reject empty `session_id` on session-bound gates (`approval_gate.py:119`); scrub `*_KEY` and URL credential values in `_scrub_secret_env`/`sandbox.py`; replace `"/"` confinement checks with `Path.is_relative_to()`; fail closed on `get_tool_permission()` exceptions.
   - **Prerequisites:** None · **Complexity:** Medium · **Impact:** High.
3. **Close Shell `SAFE_COMMANDS` & File I/O Safety Gaps (`C-2`, `N-2`):**
   - **Location:** `src/tools/_security.py`, `src/tools/_bash_safety.py`, `src/tools/_file_io.py`, `src/tools/_glob_and_list.py`
   - **Change:** Remove `sort`, `defaults`, `plutil`, `less`, `codesign` from `SAFE_COMMANDS` (or restrict flags strictly); fix attached `-e`/`--expression`/`-f` in `sed` and `-rf`/`-uf`/`--delete`/remote targets in `tar`; invoke `check_file_safety()` in `delete_file`/`rename_file`/`create_directory`/`list_dir`; remove fail-open `except Exception: pass` on `_check_read_before_write()` and `read_file_bytes` secret check.
   - **Prerequisites:** None · **Complexity:** Medium · **Impact:** High.
4. **Universal Secret Redaction Across All Sinks (`H-15`, `M-3`, `M-4`, `M-10`):**
   - **Location:** `src/core/logger.py`, `pipeline/dispatch.py`, `checkpoint_saver.py`, `change_log.py`, `telemetry.py`, `headless_runner.py`, `headless_stream.py`, `openai_compat_adapter.py`, `src/core/mcp/*`, `tui/tui_src/ui/_slash_session_commands_mixin.py`
   - **Change:** Redact inside `GUILogger`, `dispatch.py` error paths, all headless output formats (`text`/`raw`/`stream`/`pretty`/JSON errors/nested dicts), provider/MCP error bodies, and TUI `/share`; replace fail-open `redact_data` catches with fail-closed placeholder masking; remove `--yes` bypass on TUI `/mcp add` and escape all 6 Rich `markup=True` interpolations.
   - **Prerequisites:** None · **Complexity:** Medium · **Impact:** High.

### Phase 2 — Orchestration & Provider Correctness

5. **Unify Terminal Outcome & Recovery Loop Invariants (`H-1`, `H-3/P3`, `H-8`, `M-6`):**
   - **Location:** `task_receipt.py:426-428`, `inference_loop.py`, `inference_loop_rounds.py:172-180`, `verification_node.py:554-557`, `canonical_routing.py`, `model_escalation.py`
   - **Change:** Make `classify_terminal_outcome({})` fail closed (`"blocked"`); attach explicit `status` to `canceled_before_start` and `max_turns`; preserve `rollback_failed`/`quality_report`/`errors` in `_build_loop_exit_response()` so CLI exit code matches `receipt.outcome`; increment `recoveries` in `verification_node.py:554-557` and align `<=`/`<` bounds; consume escalation budget in one place only and disarm `_CURRENT_POLICY` after use.
   - **Prerequisites:** Phase 1 · **Complexity:** Medium · **Impact:** High.
6. **Complete Verifier Receipts, Streaming & Adapter Fixes (`H-2/P1/P2`, `H-4/P4/P5`, `H-9`, `M-9`, `N-6`):**
   - **Location:** `verification_helpers.py`, `verification_tools.py`, `_verification_formatters.py`, `frontier_dispatch.py`, `runtime_call.py`, `sse_stream_consumer.py`, `anthropic_adapter.py`, `openai_compat_adapter.py`, `nvidia_adapter.py`, `effective_route.py`
   - **Change:** Emit `sandbox_enforced`/`command`/`returncode` from `go_vet`, `_run_clippy`, `run_ts_check`, `run_eslint` and wire JS/TS tools into `frontier_dispatch.py`; prefer `result["provider"]` over `adapter.name` in `runtime_call.py`; guard `if chunk.get("error"):` in `sse_stream_consumer.py`; fix `AnthropicAdapter._preprocess_messages` to call `super()`; send `stream_options: {"include_usage": true}` and eliminate duplicate 0-token `ModelResponse`; fix `self._skip_functions_compat = True` in `NvidiaAdapter` and unify env > `UserPrefs` precedence.
   - **Prerequisites:** Phase 1 · **Complexity:** Medium · **Impact:** Medium–High.

### Phase 3 — Sandbox, Memory, Indexing, Observability & Governance Hygiene

7. **Harden macOS SBPL, Add Linux `bwrap` Live CI & Sandbox `swebench.py` (`H-11`, `M-12`):**
   - **Location:** `src/tools/sandbox.py`, `src/core/evaluation/swebench.py`, `.github/workflows/ci.yml`
   - **Change:** Migrate macOS SBPL from `(allow default)` to `(deny default)` with explicit system/toolchain + `workdir` read allowlists; add a real `bwrap` acceptance test to Ubuntu CI; harden `swebench.py` git calls with `-c core.hooksPath=/dev/null -c core.fsmonitor=false -c filter.lfs.smudge= -c protocol.ext.allow=never` inside `run_sandboxed`; design/implement a Windows JobObject/AppContainer sandbox backend if Windows local execution is targeted.
   - **Prerequisites:** Phase 1 · **Complexity:** High · **Impact:** High.
8. **Fix Memory Leak, `--private` Indexing, LSP & Structured Run Log (`N-7`, `N-8`, `N-10`):**
   - **Location:** `context_memory_mixin.py`, `repo_context.py`, `repo_indexer.py`, `symbol_graph.py`, `lsp_context.py`, `lsp_client.py`, `execution_trace.py`
   - **Change:** Close `SqliteSessionStore` via context manager in `_get_past_mistakes` (or reuse orchestrator's store); hold an in-memory index in `--private` mode instead of re-parsing every turn; include Go/Rust `struct`/`impl` in `SymbolGraph`; fix `unquote(urlparse(uri).path)` in `lsp_context.py` and add `.tsx`/`.jsx` language IDs; consolidate `execution_trace.json` + `timings.json` into a single append-only redacted JSONL run log with `correlation_id`, TTFT, and per-tool durations.
   - **Prerequisites:** Phase 2 · **Complexity:** Medium · **Impact:** Medium.
9. **Sync All Governance Docs, CI Supply-Chain & TUI Boundary (`N-3`, `M-11`, `N-10`):**
   - **Location:** `docs/SPEC.md`, `AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `docs/TASKLIST.md`, `requirements.txt`, `.github/workflows/ci.yml`, `tests/unit/test_tui_boundary_guard.py`
   - **Change:** Rewrite `docs/SPEC.md` and `AGENTS.md` to reflect the live single-agent architecture; fix `README.md`, `ARCHITECTURE.md:111`, `docs/TASKLIST.md`, and `requirements.txt`; pin GitHub Actions to SHA digests on Node 24-compatible versions with `permissions: contents: read`, `concurrency:`, and `timeout-minutes`; add `"src.cli"` to `test_tui_boundary_guard.py` and move `format_doctor_tui_markup` out of `src/cli/doctor_cmd.py`.
   - **Prerequisites:** Phase 1–2 · **Complexity:** Low–Medium · **Impact:** Medium.

### Phase 4 — Residual Pruning & Live-Provider Validation

10. **Prune Remaining Post-Phase-3 Dead Plumbing & Non-Hermetic Test Probes:**
    - **Location:** `repo_read_tools.py`, `todo_tools.py`, `rollback_manager.py`, `event_bus.py`, `agent_session_manager.py`, `orchestrator_event_subscriptions.py`, `graph/state.py`, `agent_types.py`, `preview_coordinator.py` vs `preview_service.py`, `scripts/`
    - **Change:** Remove dead scheduler/subagent/P2P/VectorStore state fields & subscriptions; unify the two diff-preview services; demote or remove the 37 unexposed primary built-in tools; fix `todo_tools.py:248` lock indentation; isolate `ProviderManager` in `tests/unit` fixtures so offline unit tests never probe host Ollama/cloud keys; expand `test_module_sizes.py` beyond `graph/nodes/`.
    - **Prerequisites:** Phase 2–3 · **Complexity:** Medium · **Impact:** Medium.
11. **Execute Live-Provider Validation & Multi-File Local Benchmark (Explicit User Opt-In):**
    - **Scope:** Run `tests/acceptance/test_live_ollama_*.py`, live NVIDIA NIM smoke tests, and a 12–15 task real multi-file benchmark at matched 32K context on the target GPU rig (RTX 5070 Ti / 5060 Ti) to retire `FAIL — unverified` for live provider competence.
    - **Prerequisites:** Phases 1–3 + explicit user permission · **Complexity:** Medium · **Impact:** High.

---

## Final Statement: What Was Changed vs. Documented Only

- **Changed (1 file created):**
  - Created `docs/audit/2026-12-02-full-engineering-audit.md` (this report).
- **Documented Only (0 mutations):**
  - **Zero** source files (`src/`, `tui/`), test files (`tests/`), configuration files (`pyproject.toml`, `requirements.txt`, `.github/workflows/ci.yml`), or repository docs (`README.md`, `ARCHITECTURE.md`, `AGENTS.md`, `docs/SPEC.md`, `docs/TASKLIST.md`) were modified.
  - **Zero** live LLM/provider API calls were executed.

---

## Post-Audit Remediation Addendum (2026-12-03)

All Phases 1–4 remediation items from the roadmap above were implemented on `main` following frozen baseline `9f7d6ca` (commits `08f971c`, `12aae5d`, `b7fb752`, `9d3f608`, and Phase 4 cleanup follow-up):

- **Phase 1 (Security & Fail-Closed Core — `08f971c`, `12aae5d`):** Closed MCP WS/SSE redirect SSRF (`N-1`), fail-closed `permissions.json` (`H-10`), hook SHA-256 & script trust (`H-12`), bash `#` comment parser parity (`H-13`), `C-2` `SAFE_COMMANDS`/`sed`/`tar`, file-safety & RBW parity (`N-2`), approval gate session binding (`M-1`), env secret scrubbing (`M-13`), pipeline `Path.is_relative_to` confinement (`N-4`), and fail-closed redaction across `GUILogger`, headless CLI formats, provider/MCP errors, execution trace, and TUI `/share` (`H-15`, `M-3`, `M-4`, `M-10`).
- **Phase 2 (Orchestration & Providers — `08f971c`, `b7fb752`):** Closed fail-closed terminal outcome classification (`H-1`), cancelled `rollback_failed` receipt/CLI parity (`H-3`), recovery counter & bounds (`M-6`), single-use escalation budget (`H-8`), JS/TS/Go/Rust verifier receipts (`H-2`), streaming EOF/error/usage parity (`H-4`, `M-9`), `AnthropicAdapter` sanitization (`H-9`), `NvidiaAdapter` payload & precedence (`N-6`), plus a live-discovered Ollama `num_ctx=4096` reload feedback loop (`src/config/providers.json`, `_ollama_format.py`, `inference_loop.py`, `provider_probe.py`).
- **Phase 3 (Sandbox, Memory, Indexing, Observability & Governance — `08f971c`, `12aae5d`, `b7fb752`, `9d3f608`):** Migrated macOS SBPL to deny `$HOME` reads by default (`H-11`), added live Linux `bwrap` acceptance tests (`tests/acceptance/test_real_linux_bwrap_sandbox.py`) and Ubuntu CI `bubblewrap` install, added native Windows Job Object sandbox (`src/tools/_sandbox_windows.py`, process-tree/UI/temp/env containment — not kernel FS/network namespaces) + `windows-latest` CI smoke runner, sandboxed `swebench.py` git calls (`M-12`), fixed per-turn SQLite leak (`N-7`) and `--private` re-indexing (`N-8`), unified `execution_trace.py` redacted append-only JSONL telemetry (`N-10`), enforced `"src.cli"` in `test_tui_boundary_guard.py` (`M-11`), and synced `docs/SPEC.md`, `AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `docs/TASKLIST.md`, and `requirements.txt` (`N-3`).
- **Phase 4 (Pruning, Ratchet & Live Ollama Validation — `b7fb752`+):** Pruned 16 legacy scripts from `scripts/`, moved `format_doctor_tui_markup()` out of `src/cli/doctor_cmd.py` into `tui/tui_src/ui/_doctor_markup.py` with Rich escaping, cleaned `todo_tools.py` / 0-caller methods, expanded `tests/unit/test_module_sizes.py` to enforce an 800-LOC repo-wide ratchet, built 12-task multi-file local benchmark harness (`scripts/bench_multifile_local.py`), and verified live local Ollama `qwen3.5:9b` (`6/6` live acceptance passed; `2/3` multi-file pilot passed, recorded in `docs/measurements/2026-12-03-live-ollama-post-remediation.md`).
- **Still Unverified / Out of Scope on macOS Host:** Full 12-task GPU/NVIDIA NIM benchmark (`NVIDIA_API_KEY` not configured on this macOS host), external live web/MCP servers, and Windows kernel filesystem/network isolation (AppContainer/WSL2).
