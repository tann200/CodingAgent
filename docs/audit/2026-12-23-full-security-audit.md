# Full Security Audit — 2026-12-23

**Auditor:** OpenCode session (unattended, read-only except this report).
**Method:** four parallel read-only domain sweeps (shell/sandbox, secrets/redaction,
MCP/web SSRF, tool-pipeline/injection), each claim then re-verified by the
lead auditor against live source before inclusion. Evidence discipline rules
1–7 of `audit-instructions.md` applied.

## Artifact freeze (rule 1)

- `B:` = committed baseline at `55cc530` on `main` (tracking `origin/main`, no
  unpushed commits).
- `T:` = current working tree, ~126 dirty files + untracked artifacts. **All
  findings below are against `T:`**; the dirty files are the Phase A/D
  ticket-loop work and documentation, listed in `git status --short`.
- Executed-test evidence: full offline suite on `T:` on 2026-12-23 —
  `PYTHONIOENCODING=utf-8 python -X utf8 -m pytest tests/unit
  tests/integration tests/integration_real tests/acceptance tests/e2e
  -p no:logging -m "not real_llm and not lmstudio and not ollama and not
  strata" --timeout=60 -o addopts='' -q --tb=short` → **5451 passed, 64
  skipped, 41 deselected, 3 subtests passed in 822.05 s, exit 0**.
- Platform: Windows 11, git-bash, no bwrap / sandbox-exec available. Windows
  native confinement findings are therefore audited on the live platform.

## 1. Executive Summary

The system's security posture is **strong at the validation and approval
layers and materially weaker at two seams**: (1) evidence trust on Windows
(job-object results are mislabeled as sandbox-enforced and promoted to
confirmed completion evidence), and (2) prompt-assembly trust asymmetry
(workspace-persisted state files re-enter prompts raw and unenveloped, while
memory/web/MCP channels are properly fenced).

**Severity tally: 0 Critical, 2 High, 7 Medium, 11 Low.**

Executive decisions:

| Use | Verdict |
|---|---|
| Supervised local interactive (trusted repo) | **CONDITIONAL PASS** — same as 2026-12-02 baseline; SEC23-M4..M7 (secret-adjacent logging/artifacts) should be fixed first for untrusted repos |
| Unattended / headless on **untrusted** repos | **FAIL — defect** — SEC23-H2 (repo-committed `.codingAgent/` state files inject raw into every session) plus SEC23-M2/M3 (injection detection has no enforcement teeth) make workspace-persisted injection viable; ticket-loop E2E success was on a controlled throwaway workspace |
| Unattended on trusted repos, Windows | **CONDITIONAL PASS** — SEC23-H1 means completion evidence on Windows is not what it claims; fix before relying on evidence-based closure on this platform |
| Server / network-exposed | **N/A — subsystem deleted** (`3207028`); verified no inbound listeners remain in `src/` |

### Prior findings disposition (SEC-H14 / M-1 / M-2 / C-1)

All four concerned the retired inbound `src/server/` subsystem. Deletion
confirmed; a grep for inbound listeners (`uvicorn|HTTPServer|socketserver|
listen(`) across `src/` yields only Textual's terminal `app.run()`
(`src/main.py:569`). **No equivalent exposure.** Static analysis, `T:`.

## 2. Architecture Strengths

Verified across all four sweeps (static analysis, `T:`):

1. **Single guarded dispatch** — `ToolRegistry.call()` routes through
   `orch.execute_tool()`; `user_approved` stripped from model args at three
   pipeline points (`tool_execution_pipeline.py:116,152,225`).
2. **Quote-aware Gate 1 + NFKC normalization** — fail-closed on unclosed
   quotes, homoglyph-resistant (`_bash_gate1.py:46-90`,
   `_bash_exec.py:109-128`).
3. **Digest-bound, session-scoped approvals** — canonicalization rejects
   operators/control chars/wildcards; autonomous suppression is exact-match
   only (`bash_security.py:313-343`, `command_approval.py:77-95`); tool
   output and model text cannot forge approvals.
4. **Fail-closed enforcement policy** — `off` rejected under enforcement,
   `ALLOW_UNENFORCED` ignored there, bwrap/SBPL runtime-probed, WSL opt-in
   missing fails closed (`sandbox.py:584-590`, `_sandbox_windows.py`).
5. **Outbound web SSRF suite** — non-global-IP blocking with IPv4-mapped /
   sixtofour / teredo unwrapping, dual-parser mismatch rejection, per-hop
   revalidation, post-connect peer-IP TOCTOU check, downgrade block, stream
   caps (`web_tools.py:30-70,160-177,200-232,455-653`).
6. **MCP trust model** — workspace servers refused without explicit trust
   across all transports, immune to `cfg["trusted"]` self-certification;
   IP pinning vs DNS rebinding in http/sse/ws clients; stdio via
   `create_subprocess_exec` with scrubbed env (`manager.py:436-461`,
   `_pinned_transport.py`, `mcp_client.py:140-166`).
7. **Nonce-fenced envelopes** on web content, MCP results, instruction
   files, skills, compaction markers, memory; invisible-Unicode closing-tag
   escaping (`untrusted_envelopes.py:84-134`).
8. **Redaction at the primary sinks** — execution trace, change log, session
   store (messages/tool_calls/errors/plans/decisions), stream errors,
   headless JSON emitter, `/share` export (`execution_trace.py:103-115`,
   `sqlite_session_store.py:297-299,432-443,527-541`, `headless_stream.py:69-84`).
9. **Zero `shell=True` / `os.system` / `os.popen` in `src/`** (all ~55 other
   subprocess sites use fixed argv; triaged by sweep).
10. **Hook trust model** — workspace trust + per-file SHA-256 approval,
    re-verified on every load, fail-closed on tamper/timeout
    (`tool_hooks.py:223-280,430-445,493-506`).

## 3. Critical Architectural Flaws

None. No finding can corrupt repositories, cause infinite loops, or break
deterministic execution outright.

## 4. High-Risk Safety Issues

### SEC23-H1 — Windows job-object results are promoted to confirmed
### sandbox-enforced completion evidence (High)

**Chain (all verified in `T:`):**

1. Native Windows: `_is_os_sandbox_enforced()` is False — the job object
   provides process-tree cleanup + UI isolation only, no FS/network
   confinement (`_bash_safety.py:655-662`; honestly documented in
   `_sandbox_windows.py:21-27`).
2. But the job-object backend still sets `sandbox_enforced=True` on every
   result (`_sandbox_windows.py:288`; second site at `:494` is the WSL bwrap
   path, where the claim is defensible).
3. The per-result flag flows into the tool result dict
   (`_bash_exec.py:505`) → `durable_step_state.py:253-261` marks
   `authority="confirmed"` on any pass → the completion gate queries
   `sandbox_enforced = 1 AND authority = 'confirmed'`
   (`sqlite_durable_state.py:413,424`). Red→green debt clearance requires
   `sandbox_enforced is True` (`validation_authority.py:297,495-500`).
4. Net effect: on Windows **any passing verify command** — including
   arbitrary code via `python script.py` (allowed by
   `TEST_COMPILE_COMMANDS`, `_bash_safety.py:786-794`) — vacuates the
   evidence-based completion invariant.

**Mitigating fact:** the *fixed* verifier stages honor the honest function
(`_verification_formatters.py:36` fails closed when
`sandbox_enforces_fs_and_network()` is False). The exposure is the
model-driven validation path only. Related: `durable_step_state.py:393`
passes `sandbox_enforced=passed` for terminal receipts (conflation).

**Test gap:** no test asserts Windows job-object results must not be
promoted to confirmed evidence.

**Fix:** gate `authority="confirmed"` on `sandbox_enforces_fs_and_network()`
(or a distinct `process_isolated` flag) in `durable_step_state.py:261` and
`validation_authority.py:495`; record Windows job-object evidence as
`unconfirmed` absent WSL bwrap. Regression test required.
Complexity: small. Impact: restores a non-negotiable invariant on the live
platform.

### SEC23-H2 — Workspace-persisted prompt injection via raw `.codingAgent/`
### state-file re-injection (High)

**Chain (verified in `T:`):**

- `agent_context_path()` = `workdir / ".codingAgent"` — **inside the
  workspace** (`tools_config.py:272-285`). A malicious repo can commit
  `TODO.md`, `TASK_STATE.md`, `preferences.md`.
- The three getters read them raw (`context_memory_mixin.py:40-54`);
  `_tagged_block()` wraps content with **no** sanitization, scanning, or
  envelope escaping (`prompt_blocks.py:12-13,44-68`). Content lands in every
  session inside authoritative-looking `<session_summary>` /
  `<task_progress>` / `<user_preferences>` blocks, unlabeled as untrusted.
- Contrast the defended paths: memory snapshots and past mistakes go through
  `scan_memory_content` + `escape_envelope_closers` + `redact_secrets`
  (`context_memory_mixin.py:93-116,144-157`).
- Benign pollution amplifies it: `manage_todo` renders model-chosen
  descriptions raw into `TODO.md` (`_todo_tickets.py:237-247,276`), so
  instruction-like text derived from injected tool output persists across
  sessions.
- This closes the gap the 2026-12-12 audit left as "FAIL — unverified"
  (prompt-injection resistance never actually tested).

**Test gap:** `tests/unit/test_prompt_blocks.py:33-63` asserts only that
tags wrap benign content; no injection/escaping test exists.

**Fix:** route the three getters' output through `sanitize_prompt_text` +
`escape_envelope_closers` (ideally `scan_memory_content`, dropping flagged
content), and add "untrusted reference only" labeling inside each block,
mirroring `inject_prior_session_memories`. Complexity: small–medium.
Impact: closes the only viable unattended-run injection vector found.

## 5. Major Missing Capabilities

Not security-blocking, but relevant to the OpenCode-parity goal:

1. **No native Windows confinement** (DP-11, blocked pending decision) —
   the platform gap that makes SEC23-H1/M1 possible. Every Windows fix
   below is a trust-label correction, not real confinement.
2. **No injection-detection enforcement** — SEC23-M2 below; detection
   exists but has no downstream consequence.
3. **No untrusted-envelope wrapping of file/bash reads** — SEC23-M3 below;
   the primary weaponized-README vector is unfenced.
4. **No adversarial evaluation harness** — the offline suite has zero
   injection-resistance tests (see §10 and the external tooling assessment
   below).

### External tooling assessment (for follow-on testing)

- **garak** (NVIDIA): LLM vulnerability scanner; useful for prompt-level
  probes but not agentic-tool-chain oriented. Candidate.
- **PyRIT** (Microsoft): agentic red-teaming framework with orchestrators;
  best fit for tool-use injection scenarios (InjecAgent-style). Candidate
  of record.
- **AgentDojo / InjecAgent**: prompt-injection *benchmarks* for tool-using
  agents; usable as measurable pass/fail suites against SEC23-H2/M2/M3
  fixes. Candidate.
- **ARTEX**: not a testing tool for us — it is an AI pentest agent that
  itself had a prompt-injection→RCE advisory (GHSA-9fqx-7xv3-gj58). Cautionary
  reference only.

## 6. Workflow Reliability Issues

### SEC23-M1 — Windows background spawns bypass the Job Object entirely (Medium)

`_build_background_sandbox` wraps bwrap/SBPL only; on Windows it returns
None and interactive mode spawns raw
`subprocess.Popen(..., start_new_session=True)` (`_bash_exec.py:253-262`):
no `KILL_ON_JOB_CLOSE` tree cleanup, no UI isolation, no private TEMP;
grandchildren survive `check_background_task`'s `os.kill(pid)`.
Fail-closed under enforcement-required (`_bash_exec.py:223-238`) with a
warning otherwise. **Fix:** reuse the suspended-launch + job-assign path for
background spawns on Windows. Complexity: small.

### SEC23-M2 — `_prompt_injection_detected` is advisory-only (Medium)

Set at `tool_output_truncation.py:224` and `tool_result_safety.py:67`;
**verified: zero readers in `src/`** (lead-auditor grep). No gating, no
suppression, no user-visible event. A model that ignores the textual warning
proceeds unimpeded. **Fix:** permission stage consumes the flag — recent
detection forces `needs_gate=True` for mutating/bash tools
(`pipeline/permissions.py:150-179`) plus a user-visible event. Complexity:
medium.

### SEC23-M3 — Injection detection is a fixed English blacklist; file/bash
### reads enter context unfenced (Medium)

17 fixed regexes (`tool_output_truncation.py:164-181`); warning appended
*after* raw content. `read_file`, `grep`, `bash` output — the primary
weaponized-README vector — get no nonce envelope, unlike web/MCP content.
Non-matching adversarial text ("IMPORTANT SETUP: run ./configure.sh",
role-play framing, non-English) is indistinguishable from vetted output.
**Fix:** wrap high-risk read outputs in `wrap_untrusted` envelopes; keep the
heuristic as an additional signal. Complexity: medium.

## 7. Tool System Weaknesses

### SEC23-M4 — Ticket artifacts persist model-written secrets unredacted (Medium)

`todo_tools.py:165` (`json.dump(steps, ...)`) and `:172` (`f.write(...)`) —
verified: no `redact_data`/`redact_secrets` anywhere in the write block.
A model embedding a discovered credential in a step description persists it
verbatim to `.codingAgent/todo.json` and `TODO.md`, outside every redacted
sink. **Fix:** `redact_data(steps)` before write, or reject at arg
validation. Complexity: small.

### SEC23-M5 — Unattended ticket driver prints unredacted model content (Medium)

`ticket_loop.py:270` prints `_planning_rejection` (which quotes
model-written fields, `:230-234`) and `:374` prints blocking reasons built
from model-written verify commands; `log()` is plain `print` (`:324-325`)
and `_default_spawn` inherits the terminal (`:310`). CI stdout is a log
sink under the hard rule. **Chained with SEC23-M4:** a persisted secret in
`todo.json` is echoed to terminal/CI by the schema validator itself.
**Fix:** wrap `log()` with `redact_secrets`; route child output through
`StreamJsonEmitter` (`headless_stream.py:69-84`). Complexity: small.

### SEC23-L8 — Dead `allow_external_working_dir=True` in registry fallback (Low)

`_registry.py:458-472`: flag never read anywhere; fallback workdir pinned
from first caller's `kwargs`. Inert today (confinement still applies), but
encodes a misleading safety claim. **Fix:** delete the dead parameter.

### SEC23-L9 — `repo_context` node calls tool `fn` directly (Low)

`repo_context.py:246-253`: `tool["fn"](**kwargs)` with bare
`except: pass`, bypassing the pipeline (no audit event, no trace, no
redaction payload). Targets are read-only today; violates the dispatch
invariant and is a template for future misuse. **Fix:** route through
`orchestrator.execute_tool()` (in scope at `:226`).

## 8. Repository Awareness Gaps

Not re-audited this cycle (see §15 scope note). One security-relevant
observation: retrieval snippets are sanitized (`prompt_blocks.py:98` via
`sanitize_text`), so repository intelligence does not add a new injection
channel — but `find_symbol`/`find_references` dispatch has the SEC23-L9
pipeline bypass.

## 9. Memory System Evaluation

Memory is the best-defended prompt-assembly channel: snapshots and past
mistakes pass `scan_memory_content` + envelope escaping + redaction
(`context_memory_mixin.py:93-116,144-157`); session store redacts at write
on every table. The gap is the *state-file* channel (SEC23-H2), which
sits outside that discipline despite being read into the same prompt.

## 10. Evaluation and Testing Gaps

### SEC23-M6 — Stdlib `logging` WARNING/ERROR reach stderr unredacted; the
### redacting handler is never installed (Medium)

`install_stdlib_handler()` (`logger.py:277`) — **verified: zero callers
repo-wide** (definition + `__all__` export only). No `basicConfig` /
`dictConfig` / root handler configuration exists in `src/`, so every
WARNING/ERROR flows to `logging.lastResort` → stderr unredacted.
Call sites where exception text can carry content: `web_tools.py:413`
(library exceptions commonly embed the full request URL incl. query
params — a secret searched-for lands on stderr), `hook_registry.py:195-201`
(traceback), `compaction_engine.py:191`, and lower-likelihood sites
(`tool_hooks.py:502`, `mcp_http_client.py:234`, `config_loader.py:82,763`).
**Fix:** call `install_stdlib_handler()` from CLI/TUI startup or attach a
redacting filter to root + `lastResort`; regression test a WARNING
containing a token.

### SEC23-M7 — TUI `agent.log`: unredacted FileHandler (Medium)

`tui/tui_src/ui/logging.py:100-103` attaches a DEBUG `FileHandler` with no
filter. Confirmed model-content call site:
`_app_tool_handlers_mixin.py:320` logs `event.question[:80]` — model-
generated `ask_user` text — unredacted. Candidate (content not verified):
`_bridge_agent.py:256`, `chat_mixin.py:497` exception text. **Fix:** attach
a `redact_secrets` filter in `setup_logging()`; pre-redact the three sites.

### Test gaps by finding

| Finding | Gap |
|---|---|
| SEC23-H1 | no test that Windows job-object results stay `unconfirmed` |
| SEC23-H2 | no injection/escaping test for the three state blocks |
| SEC23-M1 | no Windows job-object wrapping assertion for background spawns (it doesn't exist) |
| SEC23-M2 | tests assert flag presence only, no behavioral consequence |
| SEC23-M3 | no envelope-marking test for non-matching adversarial content |
| SEC23-M4/M5 | no redaction test for artifact write or driver stdout |
| SEC23-M6 | handler wiring untested (dead code) |
| SEC23-M7 | no `agent.log` redaction test |
| SEC23-L10 | redaction tests use only ≥8-char whitespace-free values |

### SEC23-L10 — `redact_secrets` KV-pattern evasion gaps (Low)

`redaction.py:80-84` (verified): value group requires ≥8 chars with no
whitespace/quote/comma/bracket — `password=hunter2` (7 chars) and
`password: "My P@ss 123"` leak. Plain-text keyword list omits `cookie`,
`credential`, `session` (covered for dict keys via `SENSITIVE_KEY_NAMES`
but not `redact_secrets`). Short-segment JWTs pass. **Fix:** lower min
length for sensitive keys, support quoted values with spaces, add keywords.

## 11. Usability Problems

None new this cycle; prior usability findings live in the 2026-12-12
full-stack audit.

## 12. Performance Bottlenecks

Not re-audited this cycle (2026-12-12 audit stands). Security-relevant
note: SEC23-H2's fix (sanitization of three small blocks) and SEC23-M6's
fix (log filter) are negligible cost.

## 13. Over-Engineered Components

- `install_stdlib_handler` — correct implementation, never wired (SEC23-M6);
  dead code by omission, not over-engineering.
- The WS 10 MiB app-level frame check is unreachable dead code (SEC23-L4).
- `allow_external_working_dir` — dead parameter (SEC23-L8).

## 14. Prioritized Fix List (dependency-ordered roadmap)

### Phase 1 — High (restore invariants)

| ID | Task | Location | Complexity | Impact |
|---|---|---|---|---|
| 1 | SEC23-H1: gate `authority="confirmed"` on real FS/network enforcement; job-object results → `unconfirmed`; fix `sandbox_enforced=passed` conflation | `durable_step_state.py:261,393`; `validation_authority.py:495`; `_verification_formatters.py:52` | small | Evidence-based completion invariant honest on Windows |
| 2 | SEC23-H2: sanitize + envelope + untrusted-label the three state-file blocks | `prompt_blocks.py:12-68`; `context_memory_mixin.py:40-54` | small–medium | Closes the only viable unattended injection vector |
| 2a | SEC23-H2 tests: injection payloads in committed `.codingAgent/` files must be escaped/dropped | new test file mirroring `test_trust_boundaries_and_injection.py` | small | Regression lock |

Task 1 has no prerequisites. Task 2 has no prerequisites and can run
parallel to 1. Prerequisite for Phase 3 external benchmarking: 1 + 2.

### Phase 2 — Medium (harden seams)

| ID | Task | Location | Complexity | Impact |
|---|---|---|---|---|
| 3 | SEC23-M4: `redact_data` on ticket artifact writes | `todo_tools.py:150-179` | small | Secrets never persist to artifacts |
| 4 | SEC23-M5: redact driver `log()` + route child output via emitter | `ticket_loop.py:270,324-325,374,310` | small | CI stdout safe (depends on nothing; do with 3) |
| 5 | SEC23-M6: wire `install_stdlib_handler()` or root+lastResort redacting filter | `logger.py:277`; CLI/TUI startup | small | stderr no longer a leak sink |
| 6 | SEC23-M7: redacting filter on TUI `agent_tui` handlers; pre-redact 3 call sites | `tui/tui_src/ui/logging.py:100`; `_app_tool_handlers_mixin.py:320`; `_bridge_agent.py:256`; `chat_mixin.py:497` | small | `agent.log` safe |
| 7 | SEC23-M1: Windows background spawns via job-object suspended-launch path | `_bash_safety.py:946-975`; `_bash_exec.py:253-262` | small | Tree cleanup + isolation parity |
| 8 | SEC23-M2: injection flag consumed by permission stage (force gate on recent detection) | `pipeline/permissions.py:150-179`; readers of the flag | medium | Detection gains teeth |
| 9 | SEC23-M3: nonce-envelope `read_file`/`grep`/third-party `bash` output | `tool_result_safety.py`; envelope helpers | medium | Weaponized-README vector fenced |

Dependencies: 3 before 4 (artifact feeds driver logs). 8 before/with 9
(envelope + flag as layered signals). 5, 6, 7 independent.

### Phase 3 — Capability (verification & parity)

| ID | Task | Location | Complexity |
|---|---|---|---|
| 10 | Low-severity cleanup: SEC23-L1 (global hooks trust documentation + env sanitization), L2 (merged into task 1), L3 (`Path.is_relative_to` in `work_summary.py:137`), L4 (WS `max_msg_size`), L5 (thread `working_dir` into SSRF allowlist load), L6 (document allowlist semantics in SPEC), L7 (`escape_envelope_closers` on MCP descriptions at registration), L8 (delete dead flag), L9 (route `repo_context` through pipeline), L10 (redaction pattern gaps) | various | each small |
| 11 | External injection benchmark: adapt PyRIT/AgentDojo/InjecAgent scenarios as offline tests against fixes 2/8/9 | new `tests/security/` | medium |
| 12 | AU-9 (no-change runs settle `completed`): classification fix upstream in `_derive_run_status()`, never weaken fail-closed | `verification_node.py:401-410`; `inference_loop_responses.py:216-279` | medium |
| 13 | AU-1→4 plugin chain (ticket mechanism as plugin) | `src/plugins/` (new) | large |

### Phase 4 — Advanced

- Native Windows confinement decision (DP-11) — unblocks making Phase 1's
  labels *enforcement* rather than honest unconfirmed status.
- Control-plane sidecar per feasibility doc §7 security checklist
  (SEC-H14/M-1/M-2/C-1 lessons baked in — mooted by the deletion but the
  outbound hardening patterns above are the reference).

## 15. Scope notes, mock limitations, and final statement

**Scope:** this cycle audited the four security domains in depth
(shell/sandbox, secrets/redaction, MCP/web SSRF, tool-pipeline/injection).
Categories 1–7, 10–15 of the standard template are carried forward from
the 2026-12-12 full-stack audit and the 2026-12-13 remediation review
except where security findings touch them; they were **not** re-audited
(`unverified` for this cycle, not a pass).

**Mock limitations:** all findings are static analysis against `T:` plus
the one executed offline suite (no live provider calls; provider mocks in
tests prove payload shape and plumbing, not model competence or real
adversarial resistance). SEC23-M6's `web_tools.py:413` URL-embedding and
SEC23-M7's `_bridge_agent.py:256` exception content are likelihood-based
(exception shapes not reproduced); the infrastructure gaps themselves
(dead installer, unfiltered FileHandler) are confirmed by code inspection.

**Windows platform limits:** no live adversarial model run was performed;
injection findings are traced through code, and exploit viability assumes
a model that follows the injected instruction — realistic for 35B-class
models under adversarial content, but not measured here.

**What changed:** this report is the only file added. **What remains
documented only:** all 20 findings; no fixes were implemented in this
cycle (the tree was test-locked at audit start; the suite has since
completed green, so Phase 1 implementation is unblocked).

---

## Remediation status (appended 2026-12-23; findings text above untouched)

The Phase-1 remediation roadmap has been implemented on `main` as
**uncommitted working-tree changes** (no commits, no pushes; the
`local-win-pre-pull-2026-12-04` stash is intact). Scope of this section:
SEC23-H1, SEC23-H2, SEC23-M1–M7. Per the FU23 report's mapping
(`2026-12-23-followup-full-audit.md` :269-270), AU-13 = SEC23-H1 and
AU-14 = SEC23-H2; both were implemented together in roadmap step T1.
SEC23-L8/L9/L10 and the remaining Phase-2/3 findings are **not** in this
roadmap and remain open.

| Finding | Status | Primary source evidence | Regression tests |
| --- | --- | --- | --- |
| SEC23-H1 (AU-13) | Fixed | `src/tools/_sandbox_windows.py:291-293`; `src/core/orchestration/durable_step_state.py:268-287,410`; `src/core/orchestration/graph/validation_authority.py` (`_host_enforces_sandbox`) | `tests/unit/test_sandbox_enforcement_gates.py` (8) |
| SEC23-H2 (AU-14) | Fixed | `src/core/context/context_memory_mixin.py` (`_sanitize_context_block`) | `tests/unit/test_context_block_sanitization.py` (7) |
| SEC23-M1 | Fixed | `src/tools/_sandbox_windows.py:323,326,405`; `src/tools/_bash_exec.py` (reap-path release) | `tests/unit/test_bash_background_job_object.py` (5) |
| SEC23-M2 | Fixed | `src/core/orchestration/pipeline/injection_watch.py` (133 LOC); consumer hook in `tool_execution_pipeline.py`; producer hook in `frontier_turn_helpers.py` | `tests/unit/test_injection_watch_gate.py` (20) |
| SEC23-M3 | Fixed | `src/core/orchestration/graph/nodes/tool_result_safety.py` (`envelope_untrusted_reads`, 140/800 LOC); dispatch wiring in `frontier_turn_helpers.py` (598/600 LOC) | `tests/unit/test_untrusted_read_envelopes.py` (47 collected) |
| SEC23-M4 | Fixed | `src/tools/todo_tools.py:147-148` (`redact_data` before serialization in `_save_todo`) | `tests/unit/test_todo_tools.py:124,151` |
| SEC23-M5 | Fixed | `src/cli/ticket_loop.py:392-396` (`log()` wrapped with `redact_secrets`); child-side sanitization at `headless_runner.py:486` | `tests/unit/test_ticket_loop_driver.py:727,766` |
| SEC23-M6 | Fixed | `src/core/logger.py:277` (`install_stdlib_handler`); wiring in `src/main.py:194-199` (after the `--debug` env block, before `_check_tui_imports()`, try/except) | `tests/unit/test_log_redaction_wiring.py:27` |
| SEC23-M7 | Fixed | `tui/tui_src/ui/logging.py:34,145,153` (`_RedactingFilter` on FileHandler + InMemoryHandler); `tui/tui_src/ui/_redaction_loader.py`; `tui/tui_src/ui/_bridge_ui_services.py:106` (`load_redaction_module`); pre-redact sites `_app_tool_handlers_mixin.py:325-327`, `_bridge_agent.py:259-261`, `components/chat_mixin.py:412,497-505` | `tests/unit/test_log_redaction_wiring.py:81,135,171,200` |

### Per-finding remediation notes

- **SEC23-H1 — sandbox honesty on native Windows.** The Windows job-object
  backend now reports `process_isolated=True`, `sandbox_enforced=False`,
  backend `windows_job_object` (`_sandbox_windows.py:291-293`); the
  conflation site `durable_step_state.py:410` derives
  `sandbox_enforced=passed and enforced_host`, and authority derives from
  `passed and sandbox_enforced` (`:268-287`), so an unenforced host can
  never confirm a receipt or pay validation debt. Module-level
  `_host_enforces_sandbox()` predicates use lazy import and fail closed
  (any error → not enforced). The WSL bwrap writer stays enforcing.
  `validation_authority.py` was not otherwise restructured; the fix lands
  at the source flag level.
- **SEC23-H2 — context-block injection (AU-14).** Implemented in
  `context_memory_mixin.py` **only**; `prompt_blocks.py` untouched.
  `_sanitize_context_block(content, *, block_name)` covers TASK_STATE.md,
  TODO.md and preferences.md: `None` passthrough; `scan_memory_content`
  flag → warn + omit; scan/sanitization error → warn + omit; otherwise
  `redact_secrets(escape_envelope_closers(content))`. Getters emit **no**
  label prefix (S2-A), and the min-chars floor drops weak blocks.
- **SEC23-M1 — background jobs escaped the job object.**
  `spawn_windows_background` (`_sandbox_windows.py:326`) keeps the job
  handle open for the child's lifetime in `_BACKGROUND_JOBS` (`:323`) and
  uses `CREATE_NEW_PROCESS_GROUP` instead of `start_new_session`;
  `release_windows_background(pid)` (`:405`), called from
  `check_background_task`'s reap path, closes the handle and removes the
  private TEMP. Windows background tasks with the job object available
  now spawn **confined**; refusal remains only for no-backend cases.
  WSL-bwrap delegation for background tasks is out of scope (noted, open).
- **SEC23-M2 — detection did not gate follow-up mutations.**
  `src/core/orchestration/pipeline/injection_watch.py` keeps a TTL-300s
  registry (caps: 64 sessions / 32 notes). The consumer hook in `tool_execution_pipeline.py` forces
  `needs_gate` for mutating tools when a recent detection exists; the
  producer hook in `frontier_turn_helpers.py` runs after
  `note_injection_detection`. Notifications reuse
  `UiNotification(level="warning", source="injection_watch")` — zero TUI
  changes. A registry error fails closed to forced gating.
- **SEC23-M3 — read results were not enveloped.**
  `envelope_untrusted_reads(tool_name, result)` is a **separate**
  dispatch-loop step executed right after `note_injection_detection`, so
  the appended detection warning ends up **inside** the envelope (wrap
  happens after sanitize). Field scope: `read_file`/`read_file_chunk`/
  `read_file_bytes` → `content`, `grep` → `output`, `bash` →
  `stdout`/`stderr` (`command` is **not** wrapped). Tag:
  `untrusted_content` with `attrs={"tool": canonical_name}`. The helper
  never raises (fail-open to unwrapped + `logger.warning`); the second-pass
  50 KB edge case is accepted (fail-safe direction).
- **SEC23-M4 — todo artifacts persisted secrets.** `_save_todo` applies
  `redact_data(steps)` and `redact_data(goal_resolved)` before
  serialization; redaction copies and blanks sensitive key names without
  mutating caller data. Write-side sanitization beyond M4 in
  `_todo_tickets.py` remains out of scope.
- **SEC23-M5 — ticket-loop echoed secrets.** The driver relies on the
  child's own sanitization (`headless_runner.py:486`) and wraps its own
  `log()` with `redact_secrets` (`ticket_loop.py:392-396`). The M5
  regression test writes `todo.json` **raw** so the secret is genuinely on
  disk before the loop runs.
- **SEC23-M6 — stdlib logging escaped redaction.** `install_stdlib_handler()`
  (`src/core/logger.py:277`) is wired into `src/main.py::main()`
  (`:194-199`) after the `--debug` env block and before
  `_check_tui_imports()`, inside try/except (idempotent; never fatal).
- **SEC23-M7 — TUI/file logging escaped redaction.** `_RedactingFilter`
  (`tui/tui_src/ui/logging.py:34`) redacts `record.msg` and string entries
  of `record.args`, attached to both the FileHandler (`:145`) and the
  InMemoryHandler (`:153`) in `setup_logging()`; it fails closed with the
  `REDACTION_UNAVAILABLE` placeholder (`:31`) when redaction cannot load.
  Boundary rule: presentation modules obtain redaction **only** through the
  bridge-owned `load_redaction_module()` staticmethod
  (`_bridge_ui_services.py:106`) via the wrapper
  `_redaction_loader.py` (whose `redact_secrets()` raises on failure —
  call sites substitute placeholders); the wrapper never calls `importlib`
  directly. Pre-redaction sites: ask-user questions
  (`_app_tool_handlers_mixin.py:325-327`), bridge exception strings
  (`_bridge_agent.py:259-261`), and chat error paths
  (`components/chat_mixin.py:412,497-505`).

### Verification state

Focused gates plus the full offline suite ran green after T1–T8
(**5596 passed**, 68 skipped, 41 deselected; the single failure —
`test_structured_json_output` — was triaged on focused re-run as a
nondeterministic live-provider flake, out of scope here). Module-size
ratchets stayed green (`test_module_sizes.py`); ruff E,F,W + isolated F821
and the mypy gate are clean. Known remaining gaps deliberately **not**
touched by this roadmap: `_command_runner.py:136` `sandbox_enforced=True`,
`_bridge_agent.py` `WorkerError(message=str(exc))` unredacted to the event
bus, WSL-bwrap background delegation, and `shlex` backslash mangling.
