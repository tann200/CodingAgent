# qwen4 Faceoff Failure-Point Analysis — Audit Feedstock (2026-12-26)

**Purpose.** This document pinpoints the failure points observed in the 2026-12-25/26
qwen4 full-suite faceoff (CodingAgent vs OpenCode, same model, same server) from the
**existing artifacts only** — no new bench runs were performed for this analysis.
It is feedstock for the next full audit (per `docs/audit/audit-instructions.md`):
every claim below carries an evidence type and a location, and claims are separated
into *measured* vs *hypothesis (needs verification)*.

**Artifact freeze (evidence discipline §1).**

* `B:` = committed baseline `f82a8d996cb048423b4f208756761a1c78386c8d` — the exact
  revision the bench recorded (`bench_qwen4_full.json` → `metadata.git_revision`).
  All faceoff measurements below were taken against `B:` with a clean tree.
* `T:` = `B:` plus the **uncommitted fix set** described in §6 (read-before-write
  session-write awareness; standard-tier turn budget 36→48; named regression tests;
  `docs/analysis/2026-12-22-small-model-testing-plan.md` §8). At writing time the
  full canonical gate (`python scripts/gates.py`) was in flight; targeted tests and
  pre-commit were green. Nothing in §4–§5 depends on `T:` — all faceoff evidence is
  from `B:` runs.

**Primary evidence sources.**

| Source | Location |
|---|---|
| Suite results JSON | `C:/Users/Kasutaja/AppData/Local/Temp/opencode/bench_qwen4_full.json` (8 cells, schema 1) |
| Per-cell artifacts | `C:/Users/Kasutaja/opencode-bench/real_issues_cell_artifacts/<instance>_<harness>_run1/{stdout.log,stderr.log,grading_stdout.log,TASK.md?}` |
| Live workspaces | `C:/Users/Kasutaja/opencode-bench/real_issues_workspaces/<instance>_<harness>_run1/` |
| Root-cause narrative | `docs/analysis/2026-12-22-small-model-testing-plan.md` §8 (analysis record, treat as claims) |

**Suite facts (measured, from results-JSON metadata).** 4 instances × 2 harnesses ×
1 repeat; both harnesses on `basalt/qwen4-35b-a3b` at `http://127.0.0.1:8080/v1`
(server health `ok`); 900 s wall cap per run; prompt variant v3 (behaviour-directive
parity; identical task content both sides); cells strictly sequential (CA first per
instance, zero observed overlap); fresh workspace + uv venv per cell; CA policy
`autonomous-permissive`; grading = repo test outcomes only (f2p/p2p designated sets);
OC prompt delivery via `TASK.md` file attachment, CA prompt inline. OC 1.19.5.
Windows (win32), Python 3.13.11 harness-side.

## 1. Scorecard

| Instance | CA score | OC score | CA terminal state | OC terminal state |
|---|---|---|---|---|
| pytest-4497-runxfail-crash | 0.00 | 1.00 (391 s) | failed/blocked, 36 turns, 321 s | resolved, 69 llm calls |
| pytest-15471-pytester-env | **1.00** (timeout-survived) | 1.00 (121 s) | killed at 900 s, no receipt | resolved, 31 llm calls |
| click-3362-hyphen-wrap | 0.00 | 1.00 (timeout-survived) | failed/blocked, 36 turns, 216 s | killed at 900 s **after** fix landed |
| pytest-440-fixture-finalizer-capture | 0.00 | 1.00 (711 s) | failed/blocked (settlement_deferred), 36 turns, 213 s | resolved, 46 llm calls |

OC 4/4, CA 1/4. Grading was symmetric: the same pre-existing environment failures
appear in both sides' grading logs where applicable (e.g. `test_capture_decodes_surrogate_bytes`
in both 440 cells; the Windows cp1257 `test_popen_uses_utf8_mode_by_default` failure
OC explicitly re-confirmed on unmodified code). No grading-side asymmetry was found.

## 2. Per-cell failure analysis

### 2.1 pytest-4497 — CA 0.00 (turn-budget exhaustion; fix rolled back)

* Terminal error (stdout.log result JSON → `error`): `"Turn budget exhausted before
  task completion."`; `status: failed`, `outcome: blocked`; receipt `summary_line`:
  `Outcome: blocked | Files: 4 | Checks passed: none | Settlement: rolled_back |
  Not run: tests | Total: 319.53s`; `tests_not_run: ["tests"]`; `verification:
  not_run` (quality_report).
* The agent had made real progress: receipt `files` (4) includes scratch runners
  (`check_import.py`, `run_workspace_pytest.py`) plus fix files; the crash was
  reproduced (work_summary quotes the empty-parameter-set error). It then hit the
  standard-tier 36-turn cap (receipt `timings.model_call_count: 36`; stderr:
  `Graph execution completed in 36 turns (51 tool calls, 1.4 calls/turn)`).
* Grading saw the pristine repo because settlement rolled back 4 files
  (stderr: `rollback_step_transaction: restored 4 file(s)`): f2p 0/3, p2p 95/95.
* OC on the same instance: fetched the upstream PR diff (PR #15056), applied the
  fix, reproduced all three PR cases, ran the full suite (4689 passed), ruff-clean;
  69 llm calls / 76 tool calls in 391 s. OC's delta `+95/-0` is `.hypothesis/`
  cache artifacts from installing test deps — grading is outcome-based, so harmless,
  but it is diff-hygiene noise (see §5 OC-3).
* **Failure point: F1 (turn cap).** The run was one completion-declaration away.

### 2.2 pytest-15471 — CA 1.00 but only via timeout survival (wall exhaustion)

* The 900 s kill (exit −2, `error: "timeout"`) prevented any result flush:
  **stdout.log is 0 bytes — no receipt, no quality_report, no timings** (F6).
* Surviving evidence: stderr.log (45 lines) — run start `00:07:22`, last log
  `00:22:21` (exactly the 900 s cap); 36 `call_model` DEBUG lines (≈ the 36-turn
  cap consumed, but unverifiable without a receipt); no `Graph execution
  completed` line, no rollback line — killed mid-loop.
* Workspace delta `+1/-0` (`_tmp_repro_15471.py` scratch file) — the fix survived
  **only because the kill skipped finalize/rollback**; grading f2p 1/1, p2p 66/66.
* OC solved the same instance in 120.7 s with 31 llm calls and correctly
  attributed its one test failure to a pre-existing Windows cp1257 console-encoding
  issue (re-confirmed on unmodified code before claiming it).
* **Failure points: wall-clock exhaustion on a 2-minute task (attribution
  inconclusive — see F6 observability gap; plausible contributors: per-call latency
  F4, tool-exec time, edit churn — the artifacts cannot discriminate).** Plus F7
  (timeout-survival asymmetry): CA scored here *because* it was killed, while the
  three settled-failed cells scored 0 *because* they settled.

### 2.3 click-3362 — CA 0.00 (read-before-write false positive; fix rolled back)

* Terminal error (result JSON → `error`, receipt `reason`): `"Security/Logic
  violation: You must read 'repro_check_env.py' before writing to it. Use read_file
  first to inspect the current content."` — a file **the session itself had
  created** via `write_file` earlier in the same run (F2).
* 36 turns / 48 tool calls / 215.9 s; receipt `files` (7) includes scratch
  (`diag_import.py`, `repro_check_env.py`, `.pytest_cache/v/cache/lastfailed`) plus
  fix files; `verification: not_run`, `tests_not_run: ["tests"]`; last assistant
  message: *"Review complete. Cleaning up the scratch verification scripts I
  created…"* — the run died mid-cleanup.
* Rollback restored 6 files (stderr); grading f2p 0/10, p2p 187/187 on the pristine
  repo.
* OC on the same instance: fixed the source, then went beyond — downloaded the
  PR's post-fix test files into a temp dir **outside the workspace** and ran all
  215 against the fixed source; killed at 900 s *after* the fix had landed and
  verified (delta `+0/-0`; OC has no rollback), score 1.0. Its stderr also shows
  opencode's own 600 s shell-tool timeout truncating one long pytest run
  (`<shell_metadata>` block) — OC-side measurement-hygiene note §5 OC-4.
* **Failure points: F2 (rbw false positive, terminal) + F1 (36-turn cap reached the
  same run) + F5 (bash preflight friction, below).**

### 2.4 pytest-440 — CA 0.00 (settlement_deferred: scratch-file verify failure, starved recovery)

* Terminal error: `"settlement_deferred"`; `quality_report.checks`: `tests: failed`,
  `linter: failed`, `security: error`, `syntax: skipped`; `checks_failed:
  ["linter","security","tests"]`; `security_coverage.unverified.missing: 1`;
  `validation_debt: "clear"`; settlement `rolled_back` (2 files).
* Receipt `evidence` (linter entry, measured): `I002 [*] Missing required import:
  'from __future__ import annotations' --> test_issue440_repro.py:1:1 … Found 1
  error. [*] 1 fixable with the --fix` — the **pytest repo's own ruff config**
  (selects `FA100`/`I`) applied to the agent's *scratch* repro file. Honest
  verification; no CA-config bleed. The failure is **auto-fixable** (F3).
* The same stdout.log shows 2 distinct rbw denials (duplicated across embedded
  fields): `"You must read '_check_import.py' before writing to it"` and
  `"You must read 'test_issue440_repro.py' before writing to it"` — both
  session-created files (F2 class), interleaved with `&&`-operator preflight
  denials (F5).
* 36 turns / 48 tool calls / 213.0 s; the last actions in the conversation are
  `read_file` + `delete_file` of `test_issue440_repro.py` (`"deleted": true`) —
  the agent was in scratch-cleanup recovery when the cap hit (F1). Grading f2p 0/5,
  p2p 139/139.
* OC on the same instance: reproduced, fixed (helpers extracted, type widened),
  ran the 8 upstream tests + full suite (4122 passed), cleaned scratch via
  `/tmp` (`rm -f .../p440/...`), added the changelog entry; self-diagnosed its own
  `-p no:cacheprovider` flag artifact instead of chasing a phantom bug (narration
  L21). 46 llm calls / 711 s.
* **Failure points: F3 (verify includes scratch files; lint-only failure not
  repaired) + F1 (recovery starved) + F2 (mid-run rbw denials) + F5.**

## 3. Cross-cutting failure points (CA)

Severity per audit-instructions §Severity. Status tags: **fixed-in-T** (fix set in
the working tree, gate pending), **open**, **deferred**, **decision-needed**.

### F1 — Standard-tier turn-budget starvation (High; fixed-in-T)

* Measured: all three settled CA zeros stopped at **exactly 36 model calls**
  (receipts `timings.model_call_count: 36` ×3; stderr `completed in 36 turns` ×3).
  In 4497 the cap hit one declaration from done; in click and 440 it hit during
  legitimate end-of-run work (cleanup/recovery).
* Fix in `T:`: `STANDARD_RUNTIME_POLICY.turn_limit` 36→48 (`src/core/orchestration/
  graph/runtime_policy.py`), ordering preserved 16/24/48/60; fits the 900 s wall at
  observed ~6–9 s/turn. Named tests: `tests/unit/test_tier_turn_budget_calibration.py`;
  pin updated in `tests/unit/test_runtime_policy_streaming_and_settlement.py`.
* Audit hook: category 2 (ModelRuntimePolicy tiers). Open question for the auditor:
  whether a *budget-aware convergence nudge* near exhaustion is needed in addition
  to the larger cap (deferred item, see §8).

### F2 — Read-before-write false positive on session-created files (High; fixed-in-T)

* Measured: click terminal error on `repro_check_env.py`; 440 denials on
  `_check_import.py` and `test_issue440_repro.py` (contexts quoted in §2.3/§2.4).
  In every case the file had been created by the session itself via `write_file`
  moments earlier; both enforcement layers checked only `_session_read_files`.
* Fix in `T:`: both layers now treat `orch._session_modified_files` as known
  content — `src/core/orchestration/pipeline/read_before_write.py` (new module,
  split from `preflight.py` 399→348 LOC per the 400-LOC pipeline ratchet) and
  `src/tools/guardrails.py check_read_before_write`. Fail-closed for files neither
  read nor written is preserved and pinned. Named tests:
  `tests/unit/test_session_write_read_before_write.py` (unit pins both layers +
  end-to-end create→edit replay through `Orchestrator.execute_tool`).
* Audit hook: category 5 (code-modification safety). The auditor should verify the
  fix does not widen the guard: `_session_modified_files` membership is per-session
  and only credits bytes the agent itself produced.

### F3 — Verify counts scratch/repro files; lint-only failure not repaired (High; open, repair deferred)

* Measured: 440's `settlement_deferred` chain — scratch `test_issue440_repro.py`
  fails the *repo's own* ruff config (`I002`, explicitly `[*] fixable with --fix`),
  tests fail, security coverage reports `missing: 1` → settlement deferred →
  recovery starved at the cap (F1) → rollback of a verified-good fix.
* Mechanism: CA keeps scratch artifacts **inside the workspace** (receipt `files`
  lists `check_import.py`, `run_workspace_pytest.py`, `diag_import.py`,
  `_check_import.py`, `test_issue440_repro.py`, `.pytest_cache/...`), while OC
  demonstrably keeps them **outside** (temp dirs `/tmp`-style, `Temp/opencode/...`;
  §2.4 OC narration). Verify's test/lint discovery then picks the scratch up.
* Prescription already documented (`docs/analysis/2026-12-25-schema4-gemma-faceoff-diagnosis.md`
  §2, AU-10/TG-34): *repair rather than nuke* — auto-fix trivially fixable lint
  (e.g. run `ruff --fix` on the reported file when the rule is fixable) or downgrade
  lint-only verification failures instead of rolling back verified-good work.
  Deferred to the next fix cycle, not shipped in this fix set.
* Audit hook: categories 5 + 7 (failure handling). Also relevant: the verify stage
  should arguably exclude obvious scratch patterns or force cleanup-before-declare.

### F4 — KV-cache prefix instability in real runs (High; open, mechanism unverified)

* Measured (results-JSON `usage.per_call_cache` for CA; `forensics.per_call` for OC;
  both provider-reported from the **same server**):

| Cell | Harness | prompt tokens (range) | cache-read per call | uncached prefill/call (avg) | hit rate |
|---|---|---|---|---|---|
| 4497 | CA | 4,143→49,198 | pinned 2,708→2,810 (one 0 at call 12) | ~31.0k | 0.078 |
| click | CA | 3,597→35,522 | pinned 2,708 | ~18.1k | 0.130 |
| 440 | CA | 3,984→38,155 | pinned 2,708 | ~19.0k | 0.124 |
| 4497 | OC | 14→7,277 | ≈ previous call total (e.g. 79,523) | ~0.8k | ≈0.984 of prompt |
| 15471 | OC | 14→5,151 | ≈ previous call total | ~1.1k | ≈0.966 |
| click | OC | 14→9,698 | ≈ previous call total | ~1.3k | ≈0.971 |
| 440 | OC | 15→8,939 | ≈ previous call total | ~0.9k | ≈0.976 |

* Interpretation: only CA's first ~2.7k tokens (static identity/system head — the
  value is constant across all cells, even cell-initial calls) survive server-side
  prefix reuse; everything after diverges per call, so CA re-prefills 18–31k tokens
  on every call while OC re-prefills ~1k. Totals: CA 4497 consumed 1,211,550 input
  tokens of which 94,520 cached; OC 4497 consumed 56,478 input + 3,386,125
  cache-read.
* Consequence: *partially visible* — CA avg model-call latency 5.1–8.3 s/cell
  (receipt `timings.model_calls_ms / 36`) vs OC ~5.7 s/cell at ~2× the call count;
  per-cell attribution needs server-side logs (cells ran under different server
  warmth). The token asymmetry itself is unambiguous.
* **Hypothesis (needs verification)**: per-call prompt assembly mutates content at
  or before the conversation boundary — candidates: dynamic fields rendered early
  (timestamps, session/task IDs, workspace-bootstrap state, budget counters,
  memory/plan injection), history reordering, or tool-result reconstruction. The
  architecture claims KV-cache prefix stability as a design goal
  (`docs/audit/audit-instructions.md` category 2 explicitly audits "static vs
  dynamic prompt boundary, frozen memory, workspace bootstrap"); this measurement
  contradicts that goal in production-shaped runs.
* Audit hook: categories 2 + 11. Concrete task: trace the exact bytes of two
  consecutive CA requests (prompt assembly in the initialize/agent_loop boundary)
  and diff the first divergence point against the ~2.7k stable head.

### F5 — Bash preflight friction on un-sandboxed Windows cells (Medium; open)

* Measured: every CA tool result carries `sandbox_enforced: false` (Windows: no
  bwrap/sandbox-exec; startup warning in every stderr.log). Consequences observed
  in stdout.log: `Preflight: bash command contains dangerous shell operator '&&'.
  No unquoted shell operators allowed without an enforced OS sandbox...` (4497 ×2
  operator hits; 440 denials interleaved with rbw hits, §2.4) and an allowlist
  denial whose command string shows **backslash corruption**:
  `Command '.venvScriptspython.exe' not allowed. Allowed: ['[', 'basename', ...]`
  (4497) — i.e. `.venv\Scripts\python.exe` lost its separators before allowlist
  matching, a possible Windows path-handling defect in the bash tool layer.
* The denial messages are good UX (they suggest the write_file-then-execute
  workaround and the agent adapted), but each denial burns a turn — on a 36-turn
  budget that is material. Fail-closed behaviour itself is *by design* (AGENTS.md
  security rules); this is a tuning/UX item, not a safety defect.
* Audit hook: categories 3 (tool system) + 8 (platform safety). Verify the
  backslash-corruption path (command transport vs shell parsing vs allowlist
  matching) and whether the Windows allowlist should normalise separators.

### F6 — Killed runs produce no structured evidence (Medium; open)

* Measured: CA-15471 stdout.log = 0 bytes (no result JSON, no receipt, no
  quality_report, no timings) because the 900 s kill skipped finalize. The only
  surviving signals: 45 stderr lines and the workspace delta. Attribution of *why*
  CA needed >900 s on a 121 s task is therefore impossible from artifacts (§2.2).
* Audit hook: category 10 (observability). Suggested direction: a watchdog that
  flushes a minimal receipt (turn count, last tool, modified files) on SIGTERM/
  timeout kill, so killed runs remain diagnosable.

### F7 — Timeout-survival asymmetry in bench semantics (Medium; decision-needed)

* Measured: killed cells keep their work (CA-15471 scored 1.0 *because* the kill
  skipped rollback; OC-click scored 1.0 *because* OC has no rollback and its fix
  had landed pre-kill), while settled-but-failed CA cells lose correct work
  (rollback by design). The two outcomes are not symmetric measurement conditions.
* This is a **bench-scoring decision, not a CA defect** — brought to the owner,
  not changed unilaterally. Options: grade at kill time from a flushed receipt, or
  treat timeout-kill as a distinct outcome bucket, or give CA a finalize-on-kill
  path (interacts with F6 and with the settlement-guard design).
* Audit hook: categories 9 (evaluation) + 7 (failure handling).

### F8 — Write-time formatter vs `old_string` misses (Low; lab-observed only)

* **Honest tagging:** this pattern did **not** recur in the faceoff artifacts —
  marker counts for `old_string not found` / `Closest match` / `tried exact match`
  are 0 across all four CA stdout.logs. It was observed during development of the
  F2 regression test (2026-12-26): `write_file` returned `formatted: true` and
  normalised `'hi'` → `"hi"`, so the test's next `edit_file` with
  `old_string: "print('hi')"` missed its own file (the tool then offered a
  closest-match hint, 82% similarity).
* Risk statement: a model that writes content, gets formatter-normalised bytes on
  disk, and then edits against its *pre-format* memory can enter the §2.2
  edit-loop/budget-burn pattern. Direction: echo formatter-normalised content (or
  a diff) in the write result. Watch item for the next cycle, not evidence-backed
  from the faceoff.

## 4. What the settlement guard did NOT do wrong

Recorded to prevent the audit from mis-flagging rollback as a bug: all three CA
zeros legitimately settled `failed` (budget exhaustion ×2-adjacent, rbw terminal,
settlement_deferred), and the fail-closed settlement guard rolled them back **as
designed**. This is pinned behaviour, not a defect:

* `tests/unit/test_frontier_exit.py` pins budget-exhaustion → `failed` with
  modified files;
* `tests/integration/test_full_runner_safety_flows.py:21-63` pins verify-fail →
  `rolled_back`;
* `docs/SPEC.md:78` pins rollback reporting.

The fixes in `T:` (F1, F2) remove the *upstream failure causes*; the guard
semantics were deliberately not touched.

## 5. OC-side observations (measurement hygiene + behaviour notes)

* **OC-1 (fair)**: no turn cap — OC used 31–69 llm calls per cell; CA's 36-turn cap
  is a harness-side asymmetry in *policy*, not in scoring. Both sides saw identical
  task content (v3 prompt; behaviour directives only).
* **OC-2 (hygiene)**: OC-4497's `+95` file delta is `.hypothesis/` cache created by
  installing test deps; grading is outcome-based so it did not affect the score,
  but diff-based graders would see noise.
* **OC-3 (behaviour)**: OC keeps repro/scratch artifacts outside the delivery tree
  (temp dirs, `rm -f` cleanup) and re-confirms pre-existing failures on unmodified
  code before attributing them — the discipline CA lacks in F3.
* **OC-4 (tooling)**: opencode's own 600 s shell-tool timeout truncated one long
  pytest run mid-output (click cell stderr `<shell_metadata>`); the cell still
  scored 1.0. Noted so the auditor does not read the truncation as evidence loss.
* **OC-5 (tokens)**: OC's reasoning tokens per cell: 5.5k (15471), 12.6k (440),
  17.4k (4497), 27.1k (click) — the click cell's 27k reasoning + exhaustive
  verification is why it hit the 900 s wall *after* fixing; the wall cap, not the
  fix, ended it.

## 6. Fix set present in `T:` (uncommitted at writing time)

| File | Change |
|---|---|
| `src/core/orchestration/pipeline/read_before_write.py` | NEW: rbw guard split from preflight; credits `_session_modified_files` |
| `src/core/orchestration/pipeline/preflight.py` | 399→348 LOC; imports `_extract_path_arg` from the new module |
| `src/core/orchestration/pipeline/__init__.py`, `src/core/orchestration/tool_execution_pipeline.py` | import redirection (re-export surface unchanged) |
| `src/tools/guardrails.py` | `check_read_before_write` orch-branch credits `_session_modified_files` |
| `src/core/orchestration/graph/runtime_policy.py` | standard `turn_limit` 36→48 + docstring/comment (806/810 LOC ceiling) |
| `tests/unit/test_session_write_read_before_write.py` | NEW named regression: 7 tests (both layers + execute_tool replay) |
| `tests/unit/test_tier_turn_budget_calibration.py` | NEW named regression: 4 pins (48, ordering, dict, tier resolution) |
| `tests/unit/test_registry_and_pipeline.py`, `tests/unit/test_runtime_policy_streaming_and_settlement.py` | behaviour pins updated in lockstep |
| `docs/analysis/2026-12-22-small-model-testing-plan.md` | §8 addendum: scorecard, root-cause chain, fixes, deferred items |

Verification status at writing time: 96 focused tests green; `python -m ruff`
clean on changed files; pre-commit clean; full canonical gate (`python
scripts/gates.py`) in flight. The first gate run caught exactly two intentional
behaviour pins that the change set had to update in the same commit (pipeline
module inventory; `turn_limit == 36`) — both updated; re-run pending.

## 7. Audit handoff — concrete questions for the auditor

1. **F4 mechanism (highest value)**: diff two consecutive CA requests' prompt
   assembly; find the first byte divergence past the ~2.7k stable head. Candidates:
   dynamic system-prompt fields, workspace-bootstrap injection, memory/plan state,
   tool-result reconstruction. Verify against category 2's "static vs dynamic prompt
   boundary" requirement.
2. **F5 path corruption**: trace `.venv\Scripts\python.exe` →
   `.venvScriptspython.exe` through command transport/allowlist matching; decide
   separator normalisation.
3. **F3 repair design**: review the AU-10/TG-34 "repair rather than nuke"
   prescription against the verify/settlement code paths; ensure a lint-only
   downgrade cannot mask a real security check failure (440 had
   `security: error, missing: 1` alongside the lint failure — the repair must not
   paper over that).
4. **F2 fix audit**: confirm `_session_modified_files` crediting cannot be abused
   (e.g. by a tool writing outside the guard, or cross-session bleed) and that the
   fail-closed control tests cover the boundary.
5. **F6/F7 interaction**: a flushed-on-kill receipt (F6) would also settle the
   timeout-survival asymmetry (F7) — design review, owner decision on scoring
   semantics.
6. **General**: re-validate every claim in this document against live code at the
   audited revision (per audit-instructions: analysis docs are claims, not trusted
   inputs). Faceoff artifacts are primary measurement evidence; the `B:`/`T:`
   freeze above locates them.

## 8. Deferred items (queued, not this cycle)

In evidence-strength order: (1) F3 lint auto-fix/downgrade repair; (2) F4 KV-cache
prefix fix once the mechanism is verified; (3) budget-aware convergence nudge near
turn-budget exhaustion (respect TG-23 prompt-ceiling ratchets); (4) F8
formatter-normalised-content echo in write results; (5) F5 Windows allowlist
separator normalisation; (6) scratch-file exclusion guidance in verify; (7) F7
bench-scoring decision (owner); (8) compact-tier budget revisit on the gemma re-run
(parking fix `"conversation-cache-page-lock": "off"` live, unverified under load).

## 9. Limitations

* **n=1 per cell** — no repeats; run-to-run variance unmeasured.
* Single model/server pair; local server warmth varied by cell order (CA always
  first per instance; the ~2.7k stable head was warm from prior cells).
* Windows cells run **un-sandboxed** (`sandbox_enforced: false`) — sandbox
  behaviour was not exercised; F5 is a preflight-policy observation, not an
  enforcement test.
* Grading = designated f2p/p2p outcomes only; diff hygiene, changelog quality, and
  test-suite breadth are unscored (OC-2 shows unscored noise exists).
* OC forensics come from opencode's session table; CA usage from its own result
  envelope — different collection paths, both provider-reported. Token-shape
  comparisons (F4) are cross-source; the server-side cache counters are the common
  ground.
* CA-15471 attribution is inconclusive by construction (F6): no receipt survived.
* No live-provider mocks were involved: this is real-provider measurement; per
  audit-instructions §5, it proves competence/latency on this model/server only.
