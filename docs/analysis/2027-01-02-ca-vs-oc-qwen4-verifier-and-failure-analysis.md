# CA vs OC on qwen4 — the results record, verifier accuracy, and the failure analysis (2027-01-02)

**Owner direction (2027-01-02).** "Document the results. Analyse how to make
the verificator more accurate and other failure points to improve. Consider
that you are same model on oc." The three parts are kept apart below: the
results record (§1), the failure taxonomy and the same-model position (§2–§3),
and the improvement analysis (§4–§5).

**The same-model position, stated plainly.** The OpenCode cells in the rerun
and the pre-change reproduction were driven by the same model this analysis is
written with — `qwen4-35b-a3b-abliterated` on the local Basalt serve. The
journals are the authoritative record of what that model did; the introspection
in §3 supplements it with what the model knows about its own behaviour on hard
cells, and is labelled as such wherever it appears.

**Sources.** The rerun results JSON
(`C:/Users/Kasutaja/opencode-bench/bench_qwen4_abliterated_dev_r3_rerun_results.json`,
72/72 runs, dev split, 900 s cap, 04:35→14:00); SM-3 record §8 (the corrected
verdicts, recomputed offline); SM-4 (`2026-12-31-sm4-why-runs-fail.md`, the
cause taxonomy this analysis extends); the reproduction record
(`repro_local_prefix_pr14987.json` + driver, Temp/opencode); the GLM bench
record (SM-3 §9, the 2400 s slow-model condition). All per-run numbers below
were re-verified directly from the results JSON, not quoted from the bench
summary (which §8.1 showed carries scanner artifacts).

## 1. The results record

### 1.1 The head-to-head (qwen4, dev split, 900 s cap)

| | CA | OC |
|---|---|---|
| mean score | **0.550** | 0.436 |
| resolved | **16/36** | 12/36 |
| head-to-head | **wins 4, ties 8, loses 0** | wins 0 |

Per task (mean over three runs; full outcome detail in SM-3 §8.1):

| Task | CA | OC | Verdict |
|---|---|---|---|
| pytest-4497 | 0.000 (0/0/0) | 0.000 (0/0/0, all 900 s) | tie |
| pytest-15471 | 1.000 (1/1/1) | 1.000 (1/1/1) | tie |
| click-3362 | 0.167 | 0.133 | CA |
| pytest-440 | 0.600 | 0.267 | CA |
| markdown-it-pr469 | 1.000 | 0.333 | CA |
| pytest-pr14987 | 0.000 | 0.000 | tie |
| rich-pr3953 | 0.500 | 0.500 | tie |
| rich-pr3938 | 0.333 | 0.333 | tie |
| tqdm-pr1767 | harness_error ×3 | harness_error ×3 | tie (§7.6, symmetric) |
| packaging-pr1674 | 1.000 | 1.000 | tie |
| werkzeug-pr3357 | 1.000 | 0.667 | CA |
| packaging-pr1650 | 1.000 | 1.000 | tie |

CA reaches partial credit where OC times out empty (440: 0.600 vs 0.267), and
CA's cap-hits keep graded credit (440 r1 and markdown-it r1/r3 graded 1.0 at
the 900 s cap — timeout ≠ zero). OC solves the clean cells outright (15471,
pr1674, pr1650) but burns the full window on the hard pytest cells.

### 1.2 The condition-dependence caveat

The rich-3953 verdict is model-condition-dependent, not harness-intrinsic: on
qwen4 both harnesses tie at 0.5×3; on GLM-flash (SM-3 §9, 2400 s cap) OC won
that cell (0.50 completed early vs CA 0.33 capped, CA flaky 0.0/0.5/0.5). Any
"CA vs OC" claim must carry its model and cap. The 900 s and 2400 s conditions
are not cross-comparable.

### 1.3 The usability verdict (the owner's question)

On the measured axis CA is not behind the mainstream harness — it is ahead
(4/8/0, higher mean, more resolved). "Usable" as a harness on this benchmark:
yes, conditionally. What stands between that and an unconditional verdict is
not the benchmark score — it is (1) the verification-trust problem (§4: the
agent says "done" on false evidence), (2) stability and conditioning hygiene
(the ruff recurrence, the N4 flakes, the window defaults — all ticketed), and
(3) ecosystem maturity (the AU plugin chain is one skeleton old; AU-1 landed
2027-01-01). The held-out split (8 tasks, sealed for SM-10) is the next
confirmation gate: the dev-split result could be task-family luck.

## 2. The failure taxonomy — one family per failure mode

Every failed or partial run in the rerun falls into one of these families.
Evidence is the results JSON (grading, workspace delta, outcome) and the
journals where cited.

### F1 — False success / outcome-shape mismatch

pytest-4497, CA ×3: completed_unresolved ×3 (36/73/52 turns), f2p **0/3**,
p2p 95/95, delta shows only the changelog addition (r1/r2) and modified
source. The journal (§7.2) carries the mechanism: the agent fixed
`src/_pytest/mark/expression.py`, wrote changelog `4497.bugfix.rst`,
self-verified with its own scratch tests (`t4497.py`, `t4497_indirect.py`),
cleaned up, and declared done at step 36. The graded expectation is an
outcome shape (the error message plus `errors=1`); the agent's fix produced a
passing test instead. click-3362, both harnesses: 0.1–0.2 (f2p 1–2/10) — the
same shape: the fix is real but misses the graded requirement's exact shape
(SM-4 §1's eight failed wrap tests).

**The verifier let the agent's own tests stand as the receipt.** That is the
whole family: the receipt was tautological — written to mirror the fix, it
passes because it matches the fix, not the requirement.

### F2 — Timeout burn

pytest-440 both harnesses (CA 1.0/0.4/0.4, OC 0.0/0.4/0.4 — every run hit
the 900 s cap), pytest-pr14987 both (all timeout except CA r3, completed at
74 turns), pytest-4497 OC ×3. The agent makes partial progress and does not
converge inside the window. On OC the burn leaves residue (F4); on CA it
leaves graded partials (timeout ≠ zero).

### F3 — Wrong layer

pytest-pr14987, every cell, every model: f2p **0/12**, p2p 134/134. The
agent edits the layer the traceback points at (`expression.py`, the
expression-parser layer) instead of the layer that produces the wrong value
(the IdMaker in `src/_pytest/python.py`). Cross-harness (CA and OC both 0.0),
cross-model (qwen4, GLM-flash r3, and the reproduction on the pre-change
tree): the reproduction journal records 99 model calls / 103 tool calls /
37 file changes with **zero IdMaker mentions** — the agent never opened the
right file. This is model behaviour plus loop guidance, not a harness code
defect: no window, loop or verifier change reaches it from inside the run
(SM-3 §9's ruling; SM-6/SM-8 territory).

### F4 — Scratch pollution

CA pr14987 r1/r2: `_fix_pyproject.py`, `_review/run_checks.py` left in the
delta. OC 440 r3: `scratch/conftest.py` + 12 more scratch files; 4497 r2:
`repro/t2.py`; 440 r1: 7 added files including one literally named
`C\uf03aUsersKasutajaAppDataLoc…` — a Windows path used as a filename, the
colon mangled to the private-use code point `\uf03a`. Both harnesses pollute
the workspace; the mangled-name case is an input-validation gap (O4).

### F5 — The hypothesis spiral

OC 4497 r3: **311 added files** (`.hypothesis/constants/…`) — the agent went
down the property-testing rabbit hole and never came back. OC pr14987 r1:
96 added files, same shape. The spiral consumed the whole 900 s window. This
is the model's exploration behaviour under a bare harness (OC has no
loop-budget policy); CA's loop carries loop-limit behaviour, but the budget
is not progress-aware (O2).

### F6 — p2p regression under pollution (hypothesis, not settled)

440 OC r3: p2p **138/139** — the only p2p failure anywhere in the cell
family. The workspace carried `scratch/conftest.py`; a scratch conftest can
alter pytest collection during grading. Unproven — the grading log is needed
to confirm whether the scratch file caused the regression. Recorded as a
hypothesis with a concrete test (re-grade the cell with and without the
scratch directory). **Settled 2027-01-02 (owner decision (j)): refuted
as stated — the re-grade is scratch-invariant and reproduces all three
original gradings exactly; §9.2.**

## 3. The same-model position — what the journals show about this model

The OC cells and the reproduction were this model's work. Read against the
taxonomy, the journals describe a consistent behaviour profile on hard cells:

- **Exploration first, hypothesis generously.** The `.hypothesis` constants
  (F5) are this model's property-testing instinct; on a bare harness with a
  900 s window it becomes a spiral (311 files on 4497 r3).
- **Self-verification with mirror tests.** The 4497 scratch tests (F1) mirror
  the fix — this model writes tests that confirm its own edit rather than
  tests that could refute it. The verifier's job is to demand the refuting
  kind; on CA the verify stage accepted the mirroring kind.
- **Traceback-following.** On pr14987 (F3) this model — and the GLM model,
  and OC with either — edits where the traceback points. The wrong-layer
  attractor is a property of the model family, which is why no harness change
  converts it alone.
- **The harness difference is the whole story of §1.** Same model, two
  failure shapes: under OC (bare loop — no completion-contract stage; the run
  ends on self-exit or the bench cap) the model **burns** (F2/F5, timeout
  families, pollution). Under CA (structured loop: initialize → agent_loop →
  verify → finalize) the same model **terminates and over-claims** (F1,
  completed ×3 on f2p 0/3). OC never says "done" on false evidence because
  it has no done gate at all; CA says "done" — and that gate is exactly what
  failed.

**The implication, and it is the central one of this analysis:** the verifier
is where CA can beat the bare harness rather than merely match it. OC's
timeout is honest (it ran out of window); CA's false success is the one
failure shape a user trusts less than a timeout. A more accurate verifier
converts CA's termination advantage into accuracy — catch the false success,
keep the loop running or downgrade the claim, and the 4497 family becomes
solved-or-honest instead of completed-and-wrong.

## 4. Verifier accuracy — the improvement plan, ranked

Current state: the evidence-based completion contract and the
revision-bound `ValidationDebtTracker` guard completion; the verify stage
accepts agent-produced receipts. F1 shows the gap: the receipt was the
agent's own scratch tests.

- **V1 — numbered-requirement completion audit (SM-5, TG-34; already
  ticketed, open).** Block success when a numbered requirement from the issue
  was not done. The 4497 issue carries an outcome-shape requirement (the
  error message plus `errors=1`); the audit checks each numbered requirement
  against evidence rather than against "tests pass". This analysis hands
  SM-5 its first concrete failure family: F1 is what an un-audited
  completion looks like.
- **V2 — revert/mutation check on agent-authored tests (new; candidate).**
  Apply the agent's patch → run the agent's tests → expect pass. Revert the
  patch → re-run → expect fail. A test that passes both ways proves nothing;
  reject the receipt. Deterministic, cheap, in-run, and it catches exactly
  the tautology F1 exposes — the mirror test passes with or without the fix.
  Not yet ticketed; the natural companion to SM-5.
- **V3 — shape-matched evidence for outcome-shape requirements (new;
  candidate).** Parse the expected outcome shape from the requirement text
  (exception type/message, output shape, error count) and have the verifier
  re-run the scenario and check the shape — not merely test pass/fail. F1's
  graded expectation is invisible to a pass/fail check: the agent's fix made
  a test pass while the graded shape (error message + `errors=1`) was never
  produced.
- **V4 — run the repo's visible tests against the final patch at finalize
  (extension of the verify stage).** Catches p2p regressions (the F6 family)
  and pollution effects; the repo suite is in the workspace at finalize.
  Cheap, and it binds the completion claim to the repo's own yardstick rather
  than the agent's.
- **V5 — completion-claim binding through the debt tracker.** Bind the
  finalize claim to the receipts: a high-risk claim without a matching
  receipt must surface as an explicit debt in the completion message rather
  than a success claim. The 4497 runs claimed done on f2p 0/3; with V5 the
  user would have received "done, with three unverified outcome-shape
  requirements outstanding" — honest partial credit instead of a false
  success.

Ranking rationale: V1 is ticketed and is the contract-level fix — it is what
catches the 4497 family (the outcome-shape requirement was never produced,
however real the agent's tests were). V3 is the generalisation of that check
to any outcome-shape requirement. V2 catches the *tautological-receipt*
variant of F1 — note that the 4497 scratch tests were probably not
tautological (they test the fix's wrong behaviour and would fail on
revert); V2 and V3 are complementary, not redundant: V2 rejects receipts
that prove nothing, V3 rejects receipts that prove the wrong thing. V4/V5
are hardening of what exists. V1+V3 together would have caught all three
4497 CA runs.

## 5. Other failure points — ranked improvements

- **O1 — root-cause guidance (F3).** The traceback location is a symptom;
  the wrong layer is the value-producing one. The guidance candidate
  (symptom-level evidence — owner decision (f)) is the lever; SM-6 ("what
  else does this affect?", done at `07c1c5a7`, off by default) is adjacent —
  enabling it as an experiment is a cheap test of whether a root-cause check
  converts any F3 runs. The cross-model evidence means prompt/loop work, not
  harness code: OC fails F3 identically.
- **O2 — progress-aware exploration budget (F5).** N tool calls with no diff
  toward the requirement → force convergence. The loop carries loop-limit
  behaviour; the missing piece is a progress signal (diff-toward-requirement)
  that makes the budget aware of spirals. The 311-file `.hypothesis` delta is
  the cost signal that should have tripped it.
- **O3 — time-budget awareness (F2).** The agent should know the remaining
  window and prioritise a minimal complete fix over exploration. The GLM
  condition (SM-3 §9) showed CA works real work to the 2400 s cap on a slow
  model; budget awareness is the loop feature that converts cap time into
  graded credit on the 900 s condition too.
- **O4 — finalize hygiene (F4/F6).** Scratch files added during the run
  (`scratch/`, `repro/`, `_review/`, `.hypothesis/`) should be cleaned or
  flagged in the delta before finalize; Windows path validation for the
  `\uf03a` family (a path used as a filename). A dirty delta risks the
  grading collection (F6) — the 440 OC r3 p2p 138/139 is the one observed
  candidate where pollution touched the grade.
- **O5 — conditioning hygiene (the fixed families, recorded for
  completeness).** The window family (GLM block signature — fixed by the
  owner's 500 s window, SM-3 §9); the ruff recurrence (0.12.0→0.14.10 twice
  mid-bench — the restore/verify rule, system ruff verified 0.12.0 on
  2027-01-02); the N4 flakes (the other agent's window). None of these are
  open verifier problems; all three are the "stability" column of §1.3.

## 6. What this analysis does not settle

- **n=3 per cell, dev split only.** Twelve tasks of Python library bug-fixes;
  the held-out eight tasks stay sealed (SM-10). The §1.1 verdict is
  conditional on the task family and the model.
- **The model-behaviour / harness-attributable split is partial.** F3 is
  model behaviour (cross-model, cross-harness evidence). F1 is the harness's
  verifier gap — the same model's behaviour that a better receipt catches.
  F2/F5 are behaviour plus budget policy. The split matters because it tells
  which improvements belong to the harness (V1–V5, O2–O4) and which to the
  model/guidance track (O1, SM-6/SM-8).
- **The keep-rule measurement is pending** (≥3 more solves of 36 on the
  target model; SM rules), as are the qwen3.5-9b / gemma-12b cells (blocked
  on the served-model switch — the owner's call).
- **F6 is a hypothesis.** The scratch-conftest→p2p-regression link needs the
  grading log; the re-grade test is named in §2 F6.

## 7. Ticket mapping

- **Verifier accuracy** → SM-5 (open, TG-34) carries V1; V2/V3 are new
  candidates for the same ticket or a companion; V4/V5 are verify/finalize
  hardening. The candidates-2/3 decision (owner) gates the loop-dynamics
  measurement these checks feed.
- **O1** → the guidance decision (f, owner) + the SM-6 experiment.
- **O2/O3/O4** → loop-policy and finalize-hygiene tickets (candidates; the
  TASKLIST chain does not yet carry them).
- **F6** → a re-grade check on the 440 OC r3 cell (cheap, settles the
  hypothesis).

## 8. Harness errors — the tqdm wall, the two failed-status runs, and the exclusion decision

Owner direction 2027-01-02: "Analyse harness errors." The rerun's
`harness_error` family is six runs, but the scan of the full results JSON
surfaced a second, different anomaly; both are analysed here, and the
exclusion decision (item (a) of the bundle) gets a recommendation.

### 8.1 The harness_error family is exactly six runs — all tqdm, all symmetric

A full scan of the rerun results JSON: `harness_error` appears on exactly
6 runs — tqdm-pr1767, codingagent ×3 and opencode ×3, all scored 0.0. No
other cell in the 72-run record carries it, and **zero runs carry a
non-null `grade_error`** — the grading layer itself never errored.

The mechanism (SM-3 §7.6, reproduced offline rather than inferred): tqdm's
`pyproject.toml` declares `dynamic = ["version"]` with an empty
`[tool.setuptools_scm]` — the version comes from setuptools-scm alone; the
codeload tarball carries no `.git`, no archival member and no PKG-INFO; the
editable install cannot resolve a version, the fail-closed build raises
`RuntimeError: editable install failed`, and every cell becomes
`harness_error` **before the agent runs**. Zero agent signal on both sides:
neither harness was measured. Symmetric by construction — equal dilution,
no CA-vs-OC bias.

Why it surfaced in this rerun and not earlier: the SM-2 repair (a
`.git_archival.txt` member in the tqdm tarball) lived in the cache, and
`fetch_url` short-circuits on a cache hit — the 2027-01-01 04:37 cache
rebuild started from a fresh download and lost the repair. The pytest
family survives the same tarball shape because it ships its own processed
`.git_archival.txt` in the repository. **The lesson is the fix's shape:**
a repair that lives in the cache is fragile — cache hits hide it, rebuilds
lose it. The seed belongs in the build code.

The fix (`3b1ee5a5`, verified an ancestor of HEAD): the seed is code — an
optional per-instance `archival_version` (tqdm: `4.68.3`) written as
`.git_archival.txt` at build time by `seed_archival_version`, wired into
`build_workspace` before the editable install (line 301) and into the
verifier's state-B re-extraction (`verify_instances.py:139` — verified).
Seven tests, red before the code. A shipped archival, a real `.git`
checkout, or a missing field keep the seed silent. Live re-verification
(SM-3 §7.6): `build_workspace` on the real cached tarball installs
tqdm 4.68.3 and the f2p test is red at the base.

### 8.2 The two failed-status runs — a different animal, not harness_error

`result_status` is read from the agent's own final result event
(`bench_agent_faceoff.py:1167` takes `status`/`outcome` from the last
`type=result` JSON line on stdout). Two of the 72 runs report
`result_status: failed`:

- **pytest-4497 CA r2** — consistent: `completed_unresolved`, score 0.0.
  The agent said failed; the grading agrees. No anomaly.
- **markdown-it-pr469 CA r2** — the anomaly: `outcome=resolved`,
  `resolved=True`, score 1.0 — **the agent self-reported failed while the
  grader says resolved**. Grading is workspace-state-based (f2p/p2p), not
  process-status-based, so the 1.0 is real regardless of the self-reported
  status.

This is the claim/status layer being noisy in the *understating* direction
— the opposite of F1, where the claim overstated. It is not a harness_error
(the agent ran, the work was graded); it is evidence for V5 (completion-
claim binding): the status/claim layer cannot be trusted in either
direction, and the grading layer is the ground truth. Recorded; no action
beyond V5.

### 8.3 Forward-looking exposure — the held-out split

The bench cache holds only the 12 dev instances (verified: the cache
directory lists exactly the dev twelve; the held-out eight are sealed and
never fetched). Their version sources are unknown until unsealing. The fix
is generic — any instance can declare `archival_version` — but only tqdm
declares it (verified: the instances JSON, 20 instances, one
`archival_version`).

The failure mode is loud, not silent: an unseeded setuptools-scm task dies
at the editable install (`RuntimeError` → a visible `harness_error` cell,
or a visible `verify_instances` failure) — it cannot produce a wrong score
quietly. The unsealing procedure (SM-10) should therefore run
`verify_instances` over the held-out set first — its state-B path already
seeds the archival version — so version-source problems surface before the
bench, not during it.

### 8.4 The exclusion decision (a) — recommendation

`harness_error` is **zero signal**: neither harness was measured on those
six runs. Counting them as 0.0 says "both harnesses scored zero" —
misleading, they never played. Excluding them says "this task was not
measured under this condition" — honest. The §7.1 precedent excluded
leak-contaminated cells (a *false* signal); harness_error is a *zero*
signal — a different animal, as SM-3 §7.6 itself notes, but both support
exclusion on their respective grounds.

**Recommendation:** exclude the six tqdm runs from the CA-vs-OC aggregate;
report the head-to-head over the 30 agent-participating runs per harness
and report the tqdm cell separately as a build-infrastructure metric (it
measured the bench, not the agents). The excluded aggregates, computed
from the results JSON:

| | CA | OC |
|---|---|---|
| mean (11 tasks, 33 runs) | **0.600** | 0.476 |
| resolved | **16/33** | 12/33 |
| head-to-head | **wins 4, ties 7, loses 0** | wins 0 |

The exclusion is scoped to this record: the fix (`3b1ee5a5`) means the next
bench (the 1200 s condition, decisions (e)/(k)) measures tqdm properly.
The decision is the owner's at summarisation; the recommendation above is
what the data supports. **Ratified 2027-01-02 (decision (a)): the table
stands as the record's aggregate; the exclusion is scoped to this record.**

## 9. Owner decisions executed (2027-01-02) and the F6 settlement

### 9.1 The bundle

The owner ratified the full pending bundle with "Do it" (the canonical
list: SM-3 record §8.4/§9.5). Dispositions: (a) ratified as recommended
above; (b) the clean third run launched as SM-9 (dev split, both
harnesses ×3, 1200 s cap, single ruff 0.12.0, fresh workspace base —
NIGHT-5 "Owner decisions, executed"); (c) the launch is the keep-rule
measurement (SM-5's hard-block gate and TG-34's replay wait on it);
(d) the SM-4 §2 table extended with this rerun; (e) confirmed (1200 s,
qwen4 served); (f) the guidance candidate ticketed (FA26-87); (g) WSL
Ubuntu installed, first-run registration and Docker in progress; (h)
V2–V5 ticketed (FA26-88–91); (i) O2–O4 ticketed (FA26-92–94); (j)
executed below; (k) queued behind (b).

### 9.2 F6 settled — refuted as stated

The re-grade test named in §2 F6 ran with the grading's exact invocation
(workspace venv, `pytest testing/test_capture.py -v --tb=no -p
no:cacheprovider`, cwd=workspace) under two conditions plus the
reproduction of both clean runs:

- **Reproduction is exact.** All three original gradings reproduce
  offline: r1 f2p 0/5 + p2p 139/139; r2 f2p 2/5 + p2p 139/139;
  r3 f2p 2/5 + **p2p 138/139** — 174 outcomes in all three. The grading
  layer is deterministic and faithful to the record.
- **Scratch-invariance.** As-is vs `scratch/` moved aside: identical
  outcome sets (empty diff on f2p and p2p). The failing p2p test
  (`TestPerTestCapturing::test_parametrized_fixture_finalizer_keeps_indirect_user_alive`)
  fails with and without the scratch directory.
- **Mechanism.** `scratch*/conftest.py` sits beside `testing/`, not on
  the collection path of `testing/test_capture.py`; a sibling-directory
  conftest cannot alter the grading run. The F6 mechanism could not have
  fired at grading time either.
- **Re-attribution.** The regression is deterministic with the r3 patch
  state: the agent's fix broke `keeps_indirect_user_alive` and its own
  verification never ran it. The "dirty delta risks the grading
  collection" reading (O4's F6 link) is dead; the cell's lesson belongs
  to V4/FA26-90 (run the repo's visible tests at finalize) and the F1
  verification-trust family. The SM-4 extension records it as a
  `broke_other` overlay on the cell's `gave_up`.

Evidence: `%TEMP%/opencode/f6_regrade/` (the four condition logs,
`f6_verdict.txt`, `summary.txt`); the settlement script `f6_settle.py`
beside them.
