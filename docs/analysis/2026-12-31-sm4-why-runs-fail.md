# SM-4 — Why runs fail: causes from the existing data (2026-12-31)

**Ticket.** TASKLIST, SM-4 / P0: "Give every failed baseline run one cause;
rank the causes. Record in `docs/analysis/`." Start with the known case:
click-3362. One main cause per run, evidence (file and line) for every
label, `unclear` where unsure (the ticket's trap rule).

**Scope.** SM-4 depends on SM-3 (the fair baseline, three models), and the
owner has not started SM-3: `docs/measurements/` holds nothing after the
2026-12-26 faceoff, and SM-3's record is not there. This record therefore
analyzes **every failed CA-vs-OC run that exists today** and the known
case; the per-model table on the fair baseline extends when SM-3 runs —
**extended 2027-01-02** (owner decision (d)): the SM-3 dev-split rerun
subsection is in §2 below; the original nine-run scope is historical.
The nine runs covered at writing:

| Source | Revision | Cells | Where |
|---|---|---|---|
| qwen4-35b-a3b faceoff | `f82a8d99` (B) | 4 instances × CA/OC, n=1 | `docs/audit/2026-12-26-qwen4-faceoff-failure-analysis.md` |
| qwen4-35b-a3b partial rerun | `f378dc95` | 3 of 8 cells | full audit §15 (`docs/audit/2026-12-26-qwen4-faceoff-full-audit.md`) |
| qwen4-35b-a3b rerun2 | `2a60116` | 4 instances × CA/OC, n=1 | `%LOCALAPPDATA%/Temp`-free: `C:/Users/Kasutaja/opencode-bench/bench_qwen4_rerun2_results.json` + `real_issues_cell_artifacts/` |
| gemma-4-12b schema4 faceoff | — | 4 tasks × CA/OC, n=1 | `docs/analysis/2026-12-25-schema4-gemma-faceoff-diagnosis.md` |

qwen3.5-9b: **no runs exist** — SM-3 will be its first data.

All cells are n=1; run-to-run variance is unmeasured (the faceoff analysis
§9 says so). SM-3's `--repeats 3` is the fix.

## 1. The known case: click-3362, 0.2 after 12 calls

The rerun2 cell (`bench_qwen4_rerun2_results.json`, instance
`click-3362-hyphen-wrap`, harness `codingagent`, run 1): score 0.2 —
`f2p_passed: 2` of 10, `p2p_passed: 187` of 187; `turns: 12`;
`result_status: completed`, `result_outcome: success` — it settled
normally and **claimed success**; workspace delta: three scratch files
(`parity_3362.py`, `repro_3362.py`, `review_3362.py`). The partial rerun
of the same instance reached the same score and the audit's verdict
(full audit §15, line 550): *"Settled and committed normally. 2 of 10
target tests passed, 187 of 187 others passed. A real miss."*

**The 8 tests that failed** (grading log,
`real_issues_cell_artifacts/click-3362-hyphen-wrap_codingagent_run1/
grading_stdout.log` — the 0.2 rerun's grading; 8 failed, 207 passed):

1. `tests/test_formatting.py::test_wrap_text_keeps_words_whole[long-word]`
2. `tests/test_formatting.py::test_wrap_text_keeps_words_whole[styled-long-word]`
3. `tests/test_formatting.py::test_wrap_under_indent_wider_than_width_returns[wrap_text]`
4. `tests/test_formatting.py::test_help_formatter_write_usage_keeps_arguments_whole[argument-wider-than-line]`
5. `tests/test_formatting.py::test_help_formatter_write_usage_keeps_arguments_whole[arguments-below-program-name]`
6. `tests/test_formatting.py::test_help_formatter_keeps_words_whole[write_usage]`
7. `tests/test_formatting.py::test_help_formatter_keeps_words_whole[write_text]`
8. `tests/test_formatting.py::test_help_formatter_keeps_words_whole[write_dl]`

All eight are the "keeps words/arguments whole" family — the related
paths of PR 3902's change, not the reported case itself.

**Cause: `too_narrow`** — "fixed the reported case, missed related ones".
The fix handled the direct hyphen-wrap case (2 of 10 passed) and missed
every sibling path: the other formatter entry points (`write_usage`,
`write_text`, `write_dl`), the styled variant, and the wider-indent
variant. It was not `wrong_place`: the code it changed was in the right
area — two target tests pass through it.

**What would have revealed it.** The grader applied the PR's updated test
file — the 10 target tests — and 8 failed: the miss was revealed at
grading, not before. The pre-grading equivalent the run did not have:
testing the related paths. The agent's own scratch tests
(`repro_3362.py`, `parity_3362.py`, `review_3362.py`) covered the
reported case only; it never exercised the sibling formatter paths the
same change touches. This is exactly SM-6's target scenario: "small
models often fix the reported case and stop" (TASKLIST, SM-6).

## 2. Cause table — one main cause per failed run

Labels: `harness_lost` (a working fix was rolled back or blocked),
`wrong_place`, `too_narrow`, `broke_other`, `edit_failed`, `gave_up` (ran
out of turns or time, or looped), `no_attempt`, `unclear`.

### qwen4-35b-a3b — faceoff, baseline `f82a8d99` (failure analysis §2)

| Run | Score | Cause | Evidence |
|---|---|---|---|
| pytest-4497 | 0.00 | `gave_up` | 36-turn cap hit during end-of-run work; real progress rolled back by design. Failure analysis §2.1, §3 F1 ("all three settled CA zeros stopped at exactly 36 model calls"); audit §14 corrects "one completion-declaration away" (receipt: one source file, three scratch). |
| pytest-15471 | 1.00 | solved via timeout survival; attribution `unclear` | killed at 900 s, stdout.log 0 bytes — no receipt (F6). §2.2: attribution impossible by construction. |
| click-3362 | 0.00 | `harness_lost` | terminal error: rbw false positive on `repro_check_env.py`, a file the session created itself (F2); 36 turns; died mid-cleanup; rollback of 6 files. §2.3, §3 F2. |
| pytest-440 | 0.00 | `harness_lost` | `settlement_deferred`: scratch `test_issue440_repro.py` failed the repo's own ruff config (auto-fixable `I002`) + tests + `security: error, missing: 1` → rollback of a verified-good fix, recovery starved at the cap (F3+F1). §2.4, §3 F3. |

### qwen4-35b-a3b — partial rerun, `f378dc95` (full audit §15, lines 546–550)

| Run | Score | Cause | Evidence |
|---|---|---|---|
| pytest-4497 | 0.0 | `harness_lost` | FA26-11 stale "last failed" entry; fix rolled back. Audit §15 line 548. |
| pytest-15471 | 0.0 | `harness_lost` | FA26-11 + FA26-13: blocked by an `eval()` already in pytest; fix rolled back. Audit §15 line 549. |
| click-3362 | 0.2 | `too_narrow` | the known case, §1 above. Audit §15 line 550. |

### qwen4-35b-a3b — rerun2, `2a60116` (rerun2 results JSON + artifacts)

`2a60116` is the tasklist commit "FA26-13 done @ 6625b69"; FA26-25
(`aa5ddccc`, the 120-turn raise) is **not** in it — the cap was 48.

| Run | Score | Cause | Evidence |
|---|---|---|---|
| pytest-4497 | 0.0 | `gave_up` | 900 s wall timeout, no receipt (F6 class); delta: `t_repro.py`. OC timed out on the same cell (0.0) — the instance was slow for both agents at this revision. |
| pytest-15471 | 0.0 | `harness_lost` | blocked at 15 turns — not the budget; the agent's own final message reports its verification passing (174 passed) and only `src/_pytest/pytester.py` modified (a `# nosec B307` suppression on the pre-existing `eval()`), yet settlement said `failed`/`blocked`, grading f2p 0/1, delta empty. Exact chain **`unclear`** — the result JSON carries no error text; the closest attribution is audit §15 (same instance: blocked by the pre-existing eval, FA26-13 class). Needs a receipt-level trace (FA26-21 journal / SM-3). |
| click-3362 | 0.2 | `too_narrow` | the known case, §1 above. |
| pytest-440 | 0.0 | `gave_up` | 48 turns — the cap of this revision (FA26-25 not in `2a60116`); `failed`/`blocked`; f2p 0/5, p2p 139/139; delta: `suite_out.txt`. Raising 36→48 did not save this instance. |

### gemma-4-12b — schema4 faceoff, 2026-12-25 (diagnosis §1–§3)

| Run | Score | Cause | Evidence |
|---|---|---|---|
| creation (wordfreq CLI) | 0.00 | `harness_lost` | a working fix rolled back: the model's 6 tests PASSED (receipt `checks_passed: [security, tests]`), then `run_targeted_ruff` flagged exactly 3 auto-fixable `F401`s in the test file → lint-only failure → fail-closed settlement rolled back all 4 files. "One ruff rule class (auto-fixable F401) zeroed the run via blanket rollback." Diagnosis §2.1. Post-fix re-run flipped 0.00 → 1.00 (§2.1). |
| documentation (calc) | 0.00 | `gave_up` | edit-precision loop: literal `[REDACTED]` token in its own README, 2× `edit_file_atomic` failures (`old_string not found`, closest match 90%), then 12 full rewrites, the last 3 `no_change` — 24/24 turns exhausted, rolled back. Diagnosis §2.2. |
| bugfix (textstats vs SPEC) | 0.17 | `gave_up` | bash-python trap on an approved command (twice), `pip install` blocked as dangerous (policy correct), 5× edit failures (96% similarity) interleaved with 8 full rewrites, one sandbox-validation catch; no verified completion in budget → blocked → rollback; 0.17 = grader baseline partial after restore. Diagnosis §2.3. |
| analysis (5 defects) | 1.00 | solved | 40.8 s. Diagnosis §1. |

The gemma taxonomy's own summary (diagnosis §2, cross-cutting): "all
three CA failures are the 12B model's precision/consistency limits
colliding with strict surfaces (verbatim old_string matching, exact bash
allowlists, lint gates). OC's more forgiving write-first flow let the
same model finish runs (at lower quality)."

### qwen4-35b-a3b — SM-3 dev-split rerun, `1ed0a5be` (2027-01-01, n=3; analysis §1–§2 + the 2027-01-02 re-grade)

One main cause per failed run (SM-4 labels), from the corrected verdicts
(analysis §1.1) and the family taxonomy (analysis §2). The rerun's own
per-run detail stays in SM-3 §8.1; runs the analysis does not assign a
family keep `unclear` (the ticket's trap rule). The tqdm cell carries no
cause row — six `harness_error` runs before the agent ran, zero signal,
excluded by owner ratification 2027-01-02 (decision (a)). Solved cells
(15471, pr1674, pr1650 both harnesses; werkzeug CA; markdown-it CA;
440 CA r1 at the cap) carry no row.

| Runs | Score | Cause | Evidence |
|---|---|---|---|
| pytest-4497 CA r1–r3 | 0.0×3 | `too_narrow` | F1: completed_unresolved ×3 on f2p 0/3, p2p 95/95 — the fix produced a passing mirror test, not the graded outcome shape (error message + `errors=1`); r2 overlay: `repro/t2.py` left in the delta (F4). Analysis §2 F1. |
| pytest-4497 OC r1–r2 | 0.0×2 | `gave_up` | F2: 900 s cap, no convergence. Analysis §2 F2. |
| pytest-4497 OC r3 | 0.0 | `gave_up` | F5: the 311-file `.hypothesis` spiral consumed the window. Analysis §2 F5. |
| click-3362 CA r1–r3, OC r1–r3 | 0.1–0.2 | `too_narrow` | F1: f2p 1–2/10 — the real fix misses the graded requirement's exact shape; §1's known case. Analysis §2 F1. |
| pytest-440 CA r2–r3 | 0.4×2 | `gave_up` | F2: 900 s cap (r1 graded 1.0 at the cap — timeout ≠ zero, not a failure). Analysis §2 F2. |
| pytest-440 OC r1–r2 | 0.0/0.4 | `gave_up` | F2: cap burn; r1 overlay: 7 added files including the `\uf03a` Windows-path filename (F4). Analysis §2 F2/F4. |
| pytest-440 OC r3 | 0.4 | `gave_up` + `broke_other` overlay | F2 cap burn; the p2p 138/139 (`keeps_indirect_user_alive`) was F6's hypothesis — **refuted as stated by the 2027-01-02 re-grade** (scratch-invariant; deterministic with the patch state; NIGHT-5 decision (j)) — the regression belongs to the fix, re-attributed here as a `broke_other` overlay. |
| pytest-pr14987 CA r1–r3, OC r1–r3 | 0.0×6 | `wrong_place` | F3: f2p 0/12, p2p 134/134 — every cell edits the traceback's layer (`expression.py`) instead of the value-producing IdMaker (`src/_pytest/python.py`); CA r1/r2 overlays: `_fix_pyproject.py`, `_review/run_checks.py` (F4); OC r1 overlay: the 96-file spiral (F5). Analysis §2 F3. |
| markdown-it-pr469 OC (2 of 3) | 0.0×2 (mean 0.333) | `unclear` | No family assigned; per-run detail SM-3 §8.1. The CA side resolved 1.0×3 (r2 self-reported failed while graded resolved — the V5 evidence, analysis §8.2, not a grading failure). |
| rich-pr3953 CA r1–r3, OC r1–r3 | 0.5×6 | `unclear` | Partial credit; no family assigned; condition-dependent verdict (analysis §1.2). SM-3 §8.1. |
| rich-pr3938 CA r1–r3, OC r1–r3 | 0.333×6 | `unclear` | Partial credit; no family assigned. SM-3 §8.1. |
| werkzeug-pr3357 OC (1 of 3) | 0.0 (mean 0.667) | `unclear` | No family assigned. SM-3 §8.1. |

The rerun's "turns after the last useful edit" gap stays open — the
(b) bench's journals (SM-9) will carry per-run traces (FA26-21 class).

### Counts the artifacts support (the ticket's "also count")

| Model | Failed edits | Blocked commands | Turns |
|---|---|---|---|
| qwen4-35b (faceoff) | 0 recorded | rbw ×3 (click ×1 terminal, 440 ×2), `&&` preflight ×3+ (4497, 440), allowlist backslash corruption ×1 (4497) | 36/36 per settled cell; 51/48/48 tool calls |
| qwen4-35b (rerun2) | 0 recorded | 15471 blocked at 15 turns (settlement) | 12 / 15 / 48 |
| gemma-4-12b | 7 (2 documentation at 90%, 5 bugfix at 96%) | creation: rbw ×2 + allowlist ×2 (recovered); bugfix: `pip install` ×1 + sandbox-validation ×1 | 24/24 documentation and bugfix; creation post-fix 22 |

"Turns after the last useful edit" is **not recoverable** from these
artifacts — they carry no per-turn trace. The weakest proxy: gemma
documentation burned its last 3 turns on `no_change` rewrites. FA26-53's
`.codingAgent/run_log.jsonl` and the FA26-21 journal will give it per
run; SM-3 extends this table (extended 2027-01-02 — §2's rerun
subsection; per-run turn traces stay with the SM-9 journals).

## 3. What OC did differently

- **No turn cap** (OC-1, failure analysis §5): OC used 31–69 llm calls on
  the faceoff; CA's 36-turn cap is a policy asymmetry, not scoring.
- **Scratch outside the delivery tree** (OC-3, §5): OC keeps repro
  artifacts in temp dirs and `rm -f`s them, and re-confirms
  pre-existing failures on unmodified code before attributing them —
  the discipline CA lacked in F3/440.
- **No rollback** (F7, §3): OC-click scored 1.0 because its fix had
  landed before the 900 s wall and OC has no rollback; settled-failed CA
  cells lose correct work by design. CA-15471 scored 1.0 *because* the
  kill skipped rollback. The two outcomes are not symmetric measurement
  conditions — the owner's F7 decision (audit §8) covers the scoring.
- **Leaked answers** (FA26-12, full audit §15): OC fetched the fix PR on
  4497 and 15471; the benchmark leaked on OC's side, not CA's.
- **gemma under OC** (diagnosis §3): OC's more forgiving write-first
  flow let the same model finish (bugfix 1.00 in 48 s / 16 calls), but
  at lower quality — creation was a clean capability failure (wrong
  function name, 0-byte core file, exit 0 = claimed success), analysis
  audited 3 of 4 files in 22 s, documentation wrote only the README. OC's
  own file tools were flaky on NEW Windows paths (the saved upstream bug
  report, `docs/analysis/2026-12-25-opencode-file-tool-flakiness-bug-report.md`).
- **rerun2**: OC timed out on 4497, click and 440 (0.0 each) — at that
  revision the instances were hard for both agents; only 15471 separated
  them.

## 4. Ranking, and the proposed order for SM-5 to SM-8

Cause counts over the failed runs of this record: `gave_up` 5,
`harness_lost` 6, `too_narrow` 2, `wrong_place` 0, `broke_other` 0,
`edit_failed` 0 as main, `no_attempt` 0, `unclear` 1 (a solved cell).

**harness_lost first, as the ticket says — but its causes are mostly
already fixed.** Of the six: F2 rbw false positive (landed, in `T:` and
on main); FA26-11 (`cd30f87`, landed); FA26-13 (`6625b69` + live
`380fdd6`, landed); the two lint-only rollbacks (faceoff 440, gemma
creation) and the scratch-scope chain — FA26-F3's lint-only repair
(`49979f97`, `b390f72a`) is **done but unmerged on `feat/night-4`**;
rerun2-15471 is `unclear` pending a receipt-level trace. The remaining
new task this record proposes:

- **Scratch files stay in the verification scope.** FA26-F3 repairs the
  lint-only *failure*, but F3's mechanism (verify's test/lint discovery
  picks up scratch/repro files inside the workspace — failure analysis
  §3 F3, deferred item 6 "scratch-file exclusion guidance in verify") is
  not closed by it: a scratch file that fails *tests* (not lint) still
  settles the run down. New task: exclude obvious scratch patterns from
  verify's scope, or force cleanup-before-declare. (Not filed yet — it
  needs the owner's yes as a new TASKLIST row.)

The ranking that follows from the data:

1. **SM-6 first** — `too_narrow` is the only cause class with **no fix
   in flight**, and the click known case (twice) is exactly its target
   scenario: "fix the reported case and stop … ask once, with facts,
   before accepting 'done'." Its dependencies are met by this record
   (SM-4) and FA26-F1 (done). It is an experiment, off by default
   (`CODINGAGENT_FINISH_CHECK=1`) — cheap to try, and the keep-rule
   decides.
2. **SM-3 (owner)** — the fair baseline validates the harness_lost fixes
   (four landed, one unmerged on `feat/night-4`, one unclear) and gives
   the 9B tier its first data.
3. **SM-8 experiment 1 (turns 24 → 32, compact tier)** — `gave_up` is
   the dominant terminal cause on the compact tier: both gemma
   exhausted 24/24. The 35B raise (FA26-25, 120) landed after rerun2;
   9B/12B are still at 24. Prepare the command; the owner runs it on the
   SM-3 baseline (rule: never start a benchmark).
4. **SM-7 (write less)** — the rewrites burned budget and tokens (gemma
   documentation: 12 full rewrites; TG-35: CA wrote 5.7× OC's output
   tokens). SM-7's own instruction: measure first on the SM-3 data, work
   on the largest part.
5. **SM-5 last** — the weakest evidence in the current data: no failed
   run here failed because a numbered requirement was left undone (the
   gemma documentation miss was OC's; CA's documentation failure was the
   `[REDACTED]` edit loop). Its dependency (SM-3) also puts it last
   naturally.

## 5. What this record does not settle

- SM-3's fair-baseline table (three models, `--repeats 3`) — the owner
  starts the run; this record extends it.
- The rerun2-15471 blocked chain (`unclear`): needs a receipt-level
  trace — the FA26-21 journal is the tool for it.
- "Turns after the last useful edit" per run: needs per-turn data
  (run_log / journal), as above.
- Variance: every cell here is n=1.

**Evidence discipline.** Every label above cites its source: the failure
analysis (`docs/audit/2026-12-26-qwen4-faceoff-failure-analysis.md`,
sections named), the full audit (§15 lines quoted), the rerun2 results
JSON and the cell artifact directory named per run, the gemma diagnosis
(§§1–3). Where the artifacts cannot decide, the label is `unclear`
(rerun2-15471's chain, faceoff-15471's attribution).
