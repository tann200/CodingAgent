# Claude Audit Handoff — qwen4 Faceoff Review, Fix Offers, Audit & Bench Runbook

**Date:** 2026-12-26 · **Repo:** `C:\Users\Kasutaja\repositories\CodingAgent` ·
**State at handoff:** `main` = `075df2a` (pushed), tree clean.

You are reviewing the CodingAgent system after a CodingAgent-vs-OpenCode faceoff
bench and a fix cycle. This document is your instruction set: (1) review the
recorded findings, (2) offer fixes, (3) run the full audit, (4) run the benchmark
rerun. Read the four documents named in §1 before doing anything else.

---

## 1. Required reading (in order)

1. `docs/audit/audit-instructions.md` — the binding audit spec: 15 categories,
   required output format, severity levels, and the **Evidence Discipline** rules
   (§1–§7: artifact freeze, baseline isolation, evidence ordering, mandatory
   reason tags, evidence type/location, mock limits, deliverables).
2. `docs/audit/2026-12-26-qwen4-faceoff-failure-analysis.md` — the faceoff
   failure-point feedstock (findings F1–F8, per-cell evidence chains). **Treat its
   claims as hypotheses to validate against live code, never as trusted inputs**
   (audit-instructions rule; analysis/audit docs are claims).
3. `docs/analysis/2026-12-22-small-model-testing-plan.md` §8 — the root-cause
   narrative and the fix record for the just-shipped changes.
4. `AGENTS.md` — architecture, security, module-size, and documentation rules that
   any fix you propose must respect.

Primary measurement evidence (read-only, outside the repo):

* Results JSON: `C:/Users/Kasutaja/AppData/Local/Temp/opencode/bench_qwen4_full.json`
  (8 cells; per-cell `score`, `checks`, `grading`, `outcome`, `timed_out`, `turns`,
  `workspace_delta`, `harness.{exit_code,elapsed_s,forensics|usage}`; CA cells carry
  `usage.per_call_cache` + the full result envelope).
* Cell artifacts: `C:/Users/Kasutaja/opencode-bench/real_issues_cell_artifacts/
  <instance>_<harness>_run1/{stdout.log,stderr.log,grading_stdout.log,TASK.md?}`.
* Live workspaces (post-run state): `C:/Users/Kasutaja/opencode-bench/real_issues_workspaces/`.

---

## 2. Task 1 — Review the findings (verify, then offer fixes)

For each finding below: confirm or refute against live code at the audited
revision, assign a severity per audit-instructions, and **offer a concrete fix
proposal** (description, file locations, named regression test, complexity,
impact). The audit deliverable is review + proposals — **do not implement fixes
during the audit** unless the owner separately asks.

Priority order (evidence strength; from the feedstock §7/§8):

1. **F4 — KV-cache prefix instability (highest value).** Measured: CA re-prefills
   ~18–31k *uncached* tokens per model call (cache-hit rates 0.078/0.130/0.124;
   `cache_read_tokens` pinned at ~2,708 = only the static system head reuses),
   while OpenCode on the **same server** reuses ~97–98% of its prefix (~1k
   uncached/call). The architecture claims prefix stability as a design goal
   (audit-instructions category 2: "static vs dynamic prompt boundary, frozen
   memory, workspace bootstrap"). **Verification task:** trace prompt assembly for
   two consecutive CA requests (initialize/agent_loop boundary, system-prompt
   rendering, memory/plan/workspace-bootstrap injection, tool-result
   reconstruction); find the first byte divergence past the ~2.7k stable head.
   Evidence pointers: `usage.per_call_cache` arrays in the results JSON; the
   `src/core/orchestration/graph/` prompt-building path. The mechanism is
   currently *hypothesis* — your job is to make it fact or kill it.
2. **F3 — scratch-file verify contamination (High, open).** pytest-440 cell: the
   agent's scratch `test_issue440_repro.py` failed the *repo's own* ruff config
   (`I002`, explicitly auto-fixable) → `settlement_deferred` → recovery starved →
   rollback of a verified-good fix. Prescription on record
   (`docs/analysis/2026-12-25-schema4-gemma-faceoff-diagnosis.md` §2, AU-10/TG-34):
   *repair rather than nuke* — auto-fix trivially fixable lint or downgrade
   lint-only verification failures. **Verification task:** review the
   verify/settlement aggregation path; design the repair so it can never paper
   over a real security-check failure (the 440 receipt had
   `security: error, unverified.missing: 1` alongside the lint failure). Also
   assess scratch-exclusion or cleanup-before-declare guidance for verify's test
   discovery.
3. **F2 fix audit (the just-shipped change).** Read-before-write now credits
   `orch._session_modified_files` in both layers
   (`src/core/orchestration/pipeline/read_before_write.py`,
   `src/tools/guardrails.py`). **Verify:** where `_session_modified_files` is
   populated (which tools), that crediting cannot be abused (cross-session
   bleed, writes outside the guard), that the fail-closed control tests in
   `tests/unit/test_session_write_read_before_write.py` cover the boundary, and
   that the `dispatch.py` `_ACTIVE_ORCHESTRATOR_VAR` window covers the real
   dispatch flow.
4. **F5 — Windows bash friction (Medium).** Two measured phenomena: `&&`/operator
   preflight denials (by-design fail-closed, but turn-burning on a capped
   budget), and an allowlist denial whose command string shows backslash
   corruption (`'.venvScriptspython.exe' not allowed` for
   `.venv\Scripts\python.exe`). **Verification task:** trace command transport →
   shell parsing → allowlist matching in the bash tool path
   (`src/tools/_bash_safety.py` and friends); determine where separators are
   lost; offer separator-normalisation or an allowlist fix.
5. **F6 — killed runs leave no structured receipt (Medium).** CA-15471's
   stdout.log is 0 bytes (the 900 s kill skipped finalize); attribution of the
   >900 s wall consumption is impossible from artifacts. **Offer:** a watchdog
   that flushes a minimal receipt (turn count, last tool, modified files) on
   timeout kill.
6. **F7 — timeout-survival asymmetry (decision-needed, not a defect).** Killed
   cells keep work; settled-but-failed cells roll back by design (pinned). Bench
   scoring options (grade-at-kill from a flushed receipt / distinct outcome
   bucket / finalize-on-kill path) — **present options; the owner decides.** Do
   not change bench semantics unilaterally.
7. **F1 verification (shipped).** Standard-tier `turn_limit` 36→48
   (`src/core/orchestration/graph/runtime_policy.py`). Verify ordering
   16/24/48/60, the wall-fit arithmetic, and the pins
   (`tests/unit/test_tier_turn_budget_calibration.py`,
   `tests/unit/test_runtime_policy_streaming_and_settlement.py`). Consider
   offering the deferred *budget-aware convergence nudge* (near-exhaustion
   converge-and-declare guidance; respect TG-23 prompt-ceiling ratchets).
8. **F8 — formatter/`old_string` miss (Low, lab-observed only).** `write_file`
   normalises content (`formatted: true`; `'hi'` → `"hi"`) so a subsequent
   `edit_file` against pre-format memory can miss. Did **not** recur in faceoff
   artifacts (0 marker hits). Offer: echo formatter-normalised content/diff in
   the write result.

**Do not touch (pinned by design):** settlement-guard semantics — failed/cancelled
runs roll back (`tests/unit/test_frontier_exit.py`,
`tests/integration/test_full_runner_safety_flows.py:21-63`, `docs/SPEC.md:78`).
The faceoff zeros were *upstream* failures; the guard behaved correctly. Do not
raise module-size ceilings, widen ruff `per-file-ignores`, or relax fail-closed
defaults in any proposal.

---

## 3. Task 2 — Fix-offer discipline (for every proposed fix)

* One **named regression test** per fix (test file name in the proposal).
* Frozen verification gate: `python scripts/gates.py` (canonical command table in
  `scripts/gates.py`, pinned by `tests/unit/test_quality_gate_pins.py` — changing
  a gate is a deliberate two-file edit). Full gate must be green before any
  implementation commit.
* Repo rules from `AGENTS.md`: model-controlled calls only via
  `Orchestrator.execute_tool()` + `tool_execution_pipeline.py`; mutating tools need
  permission metadata + workspace confinement + audit/rollback contracts; shell
  paths via shared bash security facilities (no raw `subprocess` for model input);
  module-size ratchets are one-way (pipeline ≤400 LOC, graph nodes ≤600, rest ≤800
  with per-file legacy ceilings); `pipeline/`+`messaging/`+`redaction` are the
  strict-mypy island (no untyped defs, no `Any` returns, no implicit re-exports);
  typed events in `src/core/messaging/` for cross-component communication.
* Documentation per AGENTS.md: README (install/commands/safety changes),
  ARCHITECTURE (runtime paths/boundaries/trust changes), latest audit report
  (resolving/reassessing an audit item), keep docs factual.
* Commit + push after each implemented task; pre-commit clean
  (`pre-commit run --all-files` before pushing).

---

## 4. Task 3 — How to run the audit

Follow `docs/audit/audit-instructions.md` **in full**. Operational summary:

1. **Freeze the artifact first** (evidence discipline §1): `git rev-parse HEAD`,
   `git status --short`, `git rev-list --left-right --count <prev-baseline>...HEAD`,
   `git branch -vv`, `git log --oneline --decorate --all --not --remotes`. Name
   `B:` (committed baseline at recorded HEAD) and `T:` (working tree) explicitly;
   a dirty tree is never described as a clean commit. At handoff: `B:` =
   `075df2a`, `T:` = identical (clean).
2. **Evidence ordering** (§3): static comparison → focused tests for changed
   modules → offline suites (`python scripts/gates.py pytest` covers unit,
   integration, integration_real, acceptance, e2e with CI marker filters) →
   benchmarks only as synthetic measurements → live providers only with explicit
   owner permission. Every check is PASS/FAIL with exactly one reason tag:
   `defect` / `unverified` / `blocked`.
3. **Evidence type + location mandatory** (§4): `static analysis` / `executed
   test` / `measurement`, with file+line or test node ID, command+result, and
   `B:`/`T:` provenance. "Fixed" requires current source **and** a passing test.
4. **Mock limits** (§5): state what each mocked boundary proves and does not
   prove. The faceoff data is *real-provider measurement* on one local
   model/server pair — it proves competence/latency there, nothing broader.
5. **Doc/test freshness** (§6): compare README/ARCHITECTURE/SPEC/TASKLIST against
   live code; flag stale tests exercising dead paths.
6. **Deliverable** (§7 + Required Output Format): executive decisions (supervised
   local / unattended / server use); PASS/FAIL check table with reason tags;
   findings grouped Critical/High/Medium/Low; dependency-ordered remediation plan
   (description, file locations, prerequisites, complexity, impact); mock-limits +
   live-provider section; final statement of what changed vs documented-only.
   14-section structure per audit-instructions; roadmap phases 1–4.
7. **Save the report** in `docs/audit/` following the naming pattern
   `YYYY-MM-DD-<scope>.md` (latest full audit: `2026-12-24-full-engineering-audit.md`);
   English text. The audit itself is **read-only on code** — fixes are offered in
   the report, not implemented.
8. When an audit item is resolved/reassessed, update the latest audit report with
   source evidence and tests (AGENTS.md documentation rules).

---

## 5. Task 4 — How to run the benchmark (rerun on the fixed tree)

**Hard rules (owner directives):**

* **Do not run the suite while fixing is actively in flight.** No tree edits, no
  gates, no CPU-heavy work during a run. Launch in the background with **no
  explicit timeout**.
* **CA and OC must never run simultaneously** — the harness is strictly sequential
  by design (zero concurrency primitives; verified 2026-12-26: CA first per
  instance, zero observed overlap). Do not add concurrency.
* **Identical model/server both sides**: CA `basalt/qwen4-35b-a3b`, OC
  `basalt/qwen4-35b-a3b`, server `http://127.0.0.1:8080/v1` (all harness
  defaults — do not override unless deliberately testing a different pair).
* **Fresh project dir per cell** (harness default: rmtree + tarball extraction +
  uv venv + editable install per run — verified true 2026-12-26).
* **Prompt parity**: variant v3 is byte-identical for both harnesses; behaviour
  directives only, never fix-strategy leaks; test files hidden from agents
  (SWE-bench convention). Do not edit `PROMPT_VARIANT` mid-comparison.

**Owner decisions (2026-12-26, recorded while Phase 1 fixing was in flight):**

* **Timing:** rerun only after Phase 1 (FA26-1..FA26-5) is committed and the
  owner gives the final go. This rerun uses **headline scoring only** — the
  FA26-F7 two-score machinery (pre-rollback export) is deferred to Phase 4,
  i.e. after this rerun.  *Resolved 2026-12-31 (`050d0de0` on `feat/night-5`):
  the machinery shipped — `src/core/orchestration/pre_rollback_export.py`,
  the bench's `attempted_score`; pinned by the new cases in
  `tests/unit/test_bench_real_issues.py`.  The owner's next benchmark is the
  first run that produces the second score.*
* **Trust env:** the CA-cell env gains `CODINGAGENT_TRUSTED=1` (small dedicated
  commit to `scripts/bench_real_issues.py::run_ca_cell` right before the rerun,
  defaulting via `os.environ.get("CODINGAGENT_TRUSTED", "1")` so it stays
  overridable). Rationale: bench cells are untrusted by default, and FA26-2's
  workspace-venv verification is trust-gated per its task card — without this
  the fix would be a no-op in every bench cell. OC cells are unaffected.

**Prerequisites:**

1. Tree clean and quiescent (`git status --short` empty; no gate running).
2. Server healthy: `curl http://127.0.0.1:8080/v1/models` lists
   `qwen4-35b-a3b` (engine on GPU0). If engine config changes are needed, restart
   via `C:/Users/Kasutaja/AppData/Local/Temp/opencode/restart_basalt_facoff3.sh`
   **before** the run — never mid-run; do not disturb the shared qwen4 session
   (max-running 3; the agent stays idle while cells run).
3. Harness: `scripts/bench_real_issues.py` (+ `scripts/bench_real_issues_instances.json`
   pack: 4 instances vendored 2026-12-25, phase-2-verified f2p/p2p lists;
   schema-4 machinery imported from `scripts/bench_agent_faceoff.py`).

**Full-suite command** (defaults = the 2026-12-25/26 suite configuration):

```bash
.venv/Scripts/python.exe scripts/bench_real_issues.py \
  --output C:/Users/Kasutaja/AppData/Local/Temp/opencode/bench_qwen4_rerun.json
```

Defaults in effect: `--instances all` (pytest-4497, pytest-15471, click-3362,
pytest-440), `--harnesses codingagent,opencode`, `--timeout 900` (per run),
`--grade-timeout 300`, `--repeats 1`, `--server-url http://127.0.0.1:8080/v1`,
`--ca-provider basalt --ca-model qwen4-35b-a3b`,
`--opencode-model basalt/qwen4-35b-a3b`. Workspaces/artifacts land under
`C:/Users/Kasutaja/opencode-bench/` (defaults). Useful flags: `--dry-run`,
`--preflight-probes N` (OC FileSystem misdirection probe), `--repeats 2` (variance
measurement), `--instances <id>` (single-cell reruns).

**Harness-parity notes to respect when reading results** (from the script
docstring): CA runs `--autonomous-permissive` (operator-sanctioned unattended
policy; command-safety layers remain in force) vs OC `--auto`; the OC CLI
truncates newline-bearing argv positionals on Windows, so OC gets the prompt as a
`--file` attachment (byte-exact content); prompts steer agents to the workspace
venv interpreter (`.venv/Scripts/python.exe -m pytest ...`) because bare `python`
lacks the editable install.

**Scoring semantics:** `score` = f2p pass rate (primary graded contract);
`resolved` = all f2p AND all p2p pass. Grading overlays the merge-SHA test files
(discarding agent test edits) and runs them in the workspace venv. A 900 s
timeout kill skips CA finalize — the cell keeps its work (the F7 asymmetry; known
open issue, do not "fix" mid-run). Each run record carries an `outcome` bucket
(`resolved` / `timeout` / `completed_unresolved` / `harness_error`) plus
`timed_out`/`turns`/`workspace_delta` so zeros decompose instead of conflating.

**Baselines for comparison:**

| Tree | OC | CA | Notes |
|---|---|---|---|
| `f82a8d9` (pre-fix) | 4/4 | 1/4 | CA zeros: 4497 budget exhaustion, click rbw false positive, 440 scratch-lint + starved recovery; all three stopped at exactly 36 model calls |
| `075df2a` (post-fix) | — | — | **This is the rerun to execute.** Expectation: the three zero-cells either complete within 48 turns or fail for genuine reasons; rollback-destroyed zeros convert to real scores. OC baseline 4/4 unchanged. |

Per-cell evidence to collect after the run: results JSON (scores, `turns`,
`model_call_count` via CA receipts / OC `forensics.llm_calls`, `workspace_delta`),
cell artifacts (stdout/stderr/grading logs), CA `usage.per_call_cache` (F4
re-measurement: did prefix reuse improve? it should **not** have — the fix set did
not touch prompt assembly), and CA stderr `rollback_step_transaction` /
`Graph execution completed in N turns` lines.

---

## 6. Definition of done for this handoff

1. Audit report saved in `docs/audit/` per §4 (read-only on code).
2. Fix offers for every confirmed finding, each with a named regression test,
   per §2/§3 discipline — prioritised, with the F7 options table for the owner.
3. Benchmark rerun executed per §5 **only after the owner confirms fixing is not
   actively in flight** (owner directive 2026-12-26), with results compared
   against the `f82a8d9` baselines above.
4. If fixes are implemented afterwards: gate green → commit + push per task →
   docs updated → audit report item reassessed with evidence.
