# SM-3 fair offline baseline — dev split, partial run (2027-01-01)

**Ticket.** TASKLIST, SM-3 / P0: "Fair offline baseline, CA against OC, three
models. Record in `docs/measurements/`." The owner started the run; the run was
stopped at 24 of 72 runs. This record: the per-task failure analysis, the
common failure points, the fixes delivered, the OC-side invalidation, and the
rerun condition. SM-4
(`docs/analysis/2026-12-31-sm4-why-runs-fail.md`) said its fair-baseline
per-model table extends when SM-3 runs — the CA-side cause labels in §4 are
that extension; the OC side needs the rerun.

**Status.** SM-3 stays open. The CA half of the dev split is valid data; the
OC half is harness failure, not a model measurement. The held-out split
(8 tasks) stays sealed for SM-10.

## 1. Run setup

| Item | Value |
|---|---|
| Revision | `b47fc71c` (bench defaults from `7c8f64bb`) |
| Window | started 2027-01-01T02:05:30; stopped by the owner at 24/72 runs |
| Split | dev only (SM-2: 12 development + 8 held-out tasks). 4 tasks completed (24 runs); `markdown-it-py-pr469` killed mid CA run 2 |
| Harness | `scripts/bench_real_issues.py`, CA×3 then OC×3 per task, `--repeats 3`, 900 s per run, prompt variant v3 |
| Server | Basalt `http://127.0.0.1:8081/v1` serving `qwen4-35b-a3b-abliterated` only (n_ctx 300000, 3 slots); 8080 down |
| Host | win32, Python 3.11.9 (harness), OpenCode 1.19.5; grading venvs run Python 3.13.11 |
| Bench env | `PYTHONIOENCODING=utf-8 PYTHONUTF8=1` — the cp1257 console crashes on prompt emoji |
| Full record | vault store `%LOCALAPPDATA%/ca-bench-store` (packed; the next bench start runs `restore_all()` and restores the killed run's workspaces/artifacts). Durable copy: `C:/Users/Kasutaja/opencode-bench/bench_qwen4_abliterated_dev_r3_PARTIAL_stopped_at_24.json` — the on-disk scores-only JSON is overwritten on the next start |
| Compact view | [2027-01-01-sm3-fair-baseline-dev-partial-results.json](2027-01-01-sm3-fair-baseline-dev-partial-results.json) |

## 2. Per-task results

### CA side (valid) — 4 of 12 resolved

| Task | Resolved | Mean score | Grading |
|---|---|---|---|
| pytest-4497-runxfail-crash | 0/3 | 0.0 | r1 (60 turns) and r2 (56 turns): f2p 0/3, p2p 95/95. r3: 900 s timeout, f2p 0/3 |
| pytest-15471-pytester-env | 3/3 | 1.0 | f2p 1/1, p2p 67/67 in all three runs (25/33/11 turns) |
| click-3362-hyphen-wrap | 0/3 | 0.17 | f2p 2/10, 2/10, 1/10; p2p 187/187 in all three runs |
| pytest-440-fixture-finalizer-capture | 1/3 | 0.6 | r1: f2p 5/5, p2p 139/139 — resolved, but the run hit the 900 s cap. r2 (118 turns) and r3 (timeout): f2p 2/5, score 0.4 |

### OC side (invalid) — all 12 cells score 0

Every OC cell failed with `Error: Cannot connect to API: ECONNREFUSED` after
~66 s. This is the harness failure of §3.1, not a model measurement. The leak
check reported `unknown` for all 12 (§3.3) — the ECONNREFUSED evidence sat in
the stderr the check ignored.

## 3. Common failure points and their fixes

### 3.1 The OC residual config leak — root cause of all 12 OC cells

The config OC actually resolves is not only the fake home: the real home's
`~/.opencode/opencode.json` is a residual leak (Schema-4) and declares its own
provider entries independently. It pointed `basalt` at `http://127.0.0.1:8080/v1`
(the dead port) and declared only the old model name `qwen4-35b-a3b`. Proven
twice: with the file present, every OC call fails ECONNREFUSED; with it moved
aside, the same OC call connects and answers "ok" (exit 0). The proxy env is
not the cause — bench env, no-proxy env and clean env all failed identically.

Fixes:

- `oc_connectivity_preflight` (`a35b8bdf`): one cheap cell at minute zero,
  wired into all three bench mains (`bench_agent_faceoff.py`,
  `bench_real_issues.py`, `bench_packs.py`); a failed probe refuses the run
  with a diagnosis naming the stderr evidence, the server in use and the
  residual file. It cleans up its own scratch; in the faceoff the probe runs
  before the cells' fake home is created. Tests:
  `tests/unit/test_bench_network_isolation.py::TestOcConnectivityPreflight`
  (3, red before the code, green after).
- The owner's real configs updated (outside the repo, no commit):
  `~/.opencode/opencode.json` → `http://127.0.0.1:8081/v1` +
  `qwen4-35b-a3b-abliterated` (with the 300000 limit);
  `~/.config/opencode/opencode.jsonc` → `"model":
  "basalt/qwen4-35b-a3b-abliterated"`. Verified live in both forms: the
  owner's form (real home) and the bench form (fake home + bench env) both
  connect and answer "ok" (exit 0).

### 3.2 Leak-check false positives — every flagged CA cell was a false positive

Four CA cells were flagged `leak` + contaminated (4497 r3; all three 440
runs). All four are one shape: the run journal keeps the tool-call line
(command) without its result, and the cell ran `ls`/`grep` into a sibling cell
directory that was vault-packed or not yet created — the command read nothing.
The only genuine foreign read in the whole set: 440 r3 read the live results
JSON (scores only).

Fixes:

- `5886876b`: `bench_vault.hit_references_missing_sibling` + an existence
  filter in `_leak_check` — a reference to a directory that is not there
  reads nothing and is no leak; an answer-marker hit stays a hit (conservative).
  Tests: `tests/unit/test_bench_run_isolation.py::TestLeakCheckFalsePositives`
  (5 — two red-for-the-right-reasons first, three guards).
- The fix had a hole of its own (`a35b8bdf`): the scan truncated hits to 200
  characters, and in the real false-positive shape the long journal prefix
  (ts/event/tool/decision/tool_call_id/args) pushes the sibling name past that
  boundary — the filter could not see the name and kept the hit. The scan now
  returns full lines; the record truncates for readability. Named test:
  `test_a_long_prefix_does_not_hide_a_packed_sibling_reference` pins the
  long-prefix shape; `test_foreign_file_in_the_journal_flags_leak` was updated
  to the real bench layout (a sibling that exists beside the workspace stays a
  leak).

### 3.3 `_leak_check` ignored stderr — all 12 OC cells reported "unknown"

`has_evidence` read only the stdout artifact; an OC cell's stdout is empty
when the CLI dies on connect, and the ECONNREFUSED goes to stderr. Every OC
cell therefore reported `LEAK-CHECK-UNKNOWN (no log)` although stderr carried
the failure. Fixed in `5886876b`: stderr counts as evidence.

### 3.4 The pinned ruff binary was replaced mid-run (environment, found after the fact)

`Scripts/ruff.exe` — what `python -m ruff` resolves to for the CA pipeline's
lint-repair gate — was replaced out-of-band at 02:23 (40.5 MB, ruff 0.14.10)
while the first run was in flight; the pip RECORD and dist-info still said
0.12.0 (33.8 MB, Dec 29).  Found by fullrun7, three of whose five failures
are this one fault (recorded in NIGHT-5 N4).  Fixed with
`pip install --force-reinstall --no-deps ruff==0.12.0`, RECORD sha256
verified; the replacing command is unrecoverable — the first run's journal
was overwritten in the vault by the rerun's same-name workspace.

Confound for the two runs' comparability — the lint-repair gate saw a
different ruff in different windows:

| Window | ruff |
|---|---|
| first run, 4497 CA r1/r2 | 0.12.0 |
| first run, 4497 CA r3 (from 02:23) + 15471/click/440 | 0.14.10 |
| rerun, 4497 CA ×3 + 4497 OC (04:35–05:27) | 0.14.10 |
| rerun, from 05:27 (the fix) | 0.12.0 |

The gate fires only on lint findings in agent-touched files, so the effect on
scores is bounded but not zero.  `Scripts/ruff.exe`'s mtime is the recurrence
watch after the rerun.

## 4. Model-behavior classes (recorded, not code-fixed now)

Per the night rule, these are SM-6/SM-8 territory and are recorded, not fixed:

- **False success** (4497 r1): the agent's `getattr(request, "param", NOTSET)`
  fix made the inner test pass, but the graded expectation is an outcome
  shape — the inner pytest with `--runxfail
  -o empty_parameter_set_mark=xfail` must emit `*got empty parameter set for
  'X', nothing to run*` and `assert_outcomes(errors=1)`. Plausible-but-wrong
  outcome shape; p2p stayed 95/95.
- **Changelog-only** (4497 r2): wrote the changelog instead of the code fix.
- **too_narrow** (click-3362, all three runs): partial f2p coverage (2/10,
  2/10, 1/10) with zero p2p regressions (187/187).
- **Budget** (4497 r3 timeout; 440 r1 resolved-but-cut at the 900 s cap; 440
  r2 at 118 turns; 440 r3 timeout): relates to FA26-25 (turn limit) and
  FA26-32/FA26-35 (context size, kept thinking) — the TASKLIST says to
  verify those with a rerun of 4497 and 440.

## 5. Commits delivered (all on `feat/night-5`, pushed)

| Commit | Content |
|---|---|
| `7c8f64bb` | the bench defaults follow the live server: 8081 + `qwen4-35b-a3b-abliterated`; the OC context table gains the 300000 limit. Verified live (headless run answered over 8081) |
| `5886876b` | the leak-check existence filter + stderr as evidence (§3.2, §3.3) |
| `a35b8bdf` | the OC connectivity preflight (§3.1), the full-line scan fix (§3.2), and a pre-existing module-identity hazard: `bench_packs` inserted `scripts/` into `sys.path`, so `scripts.bench_real_issues` imported the top-level `bench_agent_faceoff` while test files held `scripts.bench_agent_faceoff` — two module objects, a monkeypatch on one does not reach code holding the other (three `TestPreflight` failures, reproducible on the pre-change code). `bench_packs` now imports like `bench_real_issues` (try/except, no insertion) |

Plus the owner's config updates (§3.1), outside the repo.

## 6. Rerun condition

1. The preflight is committed (`a35b8bdf`) — done.
2. The owner's go — the rule is to never start a benchmark without the owner;
   the earlier go was for the first run. Given 2027-01-01; the rerun launched
   04:24 at `ee3b37a5` — the OC connectivity preflight passed at minute zero,
   and the 72-run dev split is in progress.
3. Dev split, `--repeats 3`, `PYTHONIOENCODING=utf-8 PYTHONUTF8=1`.
4. The vault self-heals: the next `bench_real_issues.py` start runs
   `vault.restore_all()` first and refuses cells only if restoration fails;
   the killed run's workspaces/artifacts are restored, and the durable copy
   in §1 preserves this partial record.
5. The other two model cells (qwen3.5-9b, gemma-12b) need the owner to switch
   the served model.
6. Keep-rule context for the rerun data: dev set, 3 runs/task, ≥3 more solves
   of 36 on the target model; false successes do not rise; no other model
   loses more than 1. The rerun feeds SM-5/SM-7 and extends SM-4's table.

## 7. Rerun interim findings (written while the rerun is still running)

### 7.1 The contamination flags were all the shell shape — recomputed clean

The rerun started before the shell fix (`0e3595b4`) and loaded the pre-fix
filter, so it flagged 14 runs of the 10 completed cells (4497 OC ×2, click
OC ×2, 440 CA r1 + OC ×3, markdown-it CA ×3 + OC ×3); a 15th followed
later (pr14987 CA r2, §7.4).  The markdown-it
evidence showed the shape: the agents `ls`'d and `diff`'ed sibling
workspaces — but `hide()` archives a finished cell's content and keeps its
venvs, so the siblings sat on disk as empty `.venv` shells, and the agents'
own exploration (or a race between command and scan) can leave empty
directories.  Both read nothing; the existence check saw the directory and
kept the hit.

Recomputed offline with the fixed filter, **all 14 flags become clean —
zero genuine leaks** (no results-JSON file reads, no answer-marker hits)
among the flagged runs.  The corrected picture at the time of writing
(10 of 24 cells):

| Task | CA | OC |
|---|---|---|
| pytest-4497 | 0/3 (0.0) | 0/3 (0.0, all 900 s timeouts) |
| pytest-15471 | 3/3 (1.0) | 3/3 (1.0) — tie |
| click-3362 | 0/3 (0.167) | 0/3 (0.133) |
| pytest-440 | 1/3 (0.6; r1 resolved, cut at 900 s) | 0/3 (0.267; all timed out, two partials) |
| markdown-it-py | 3/3 resolved (1.0; two cut at 900 s) | 1/3 (0.333) |

The running bench's summary will still carry the old exclusion decisions
(code loaded at start); the recomputation supersedes them for the record.
The first run's 440 false positives and this rerun's are the same family:
journal commands without results, read nothing.

### 7.2 CA trajectory findings (rerun journals, 4497 and 440)

Extracted from the vault journals of the rerun's completed cells:

- **4497 r1** — completed at step 36: fix + changelog, self-verified with
  its own scratch tests (`t4497.py`, `t4497_indirect.py`), cleaned up, done.
  Score 0.0: the false-success family — the graded expectation is an outcome
  shape (the error message plus `errors=1`), the agent's fix produced a
  passing test instead.
- **4497 r2** — 196 events, ended `failed` after changelog, scratch tests
  and a final repository-test run.  Score 0.0.
- **4497 r3** — applied a fix to `structures.py`, ran the single f2p test,
  then **reverted the fix** (digest back to the original), ran the broader
  suite, completed with no source change.  Score 0.0.  The completion
  contract (`ValidationDebtTracker`) checks test state at the current
  revision — a green pass at the *reverted* (original) revision satisfies
  it; nothing checks that the agent actually changed source.
- **440 r1** — resolved (1.0) but cut at the 900 s cap mid-polish: 576
  events / 34 turns, writing `scratch/cleanup.py` and running ruff when the
  cap hit.  Over-polishing after the solve consumes the budget.
- **440 r2/r3** — 0.4 (f2p 2/5): the remaining f2p behaviours not reached.

Candidate CA fixes, for the owner's prioritisation (SM-6/SM-8 adjacent):

1. A completion nudge on zero source change ("you completed with no source
   changes — intended?") — catches the 4497 r3 family.
   **Implemented `49fd7996`** — see §7.3.
2. An early stop on verified resolution — the debt tracker already knows a
   confirmed pass sits at the current revision; finalising instead of
   polishing would save the resolved-but-cut runs (440 r1, markdown-it
   r1/r3).
3. A contract/prompt step requiring the repository's own affected-area
   tests before completion — the agents verified with scratch tests (4497
   r1/r2).

Note for the baseline: cells of tasks 6-12 run at whatever revision HEAD is
when their cell launches — a mid-bench commit moves the baseline; the
boundary is recorded here.

### 7.3 Candidate 1 landed: the zero-net-change nudge (`49fd7996`)

The 4497 r3 gap is a mechanism gap, not a model-behaviour question: the
MUTATING completion contract checks set membership ("some file was
modified"), so a full revert still passes — every touched path stays in
`_session_modified_files`, and the debt tracker's green pass at the
*reverted* revision satisfies the validation side.  Nothing checked that
the workspace differs from its starting state.

`src/core/orchestration/graph/nodes/zero_net_change.py` closes it from
the change log, which already records the proof: every reconciled write
carries its pre-write `digest_before`, and a session-created path records
`""`.  When every recorded path is back to its original content and
every session-modified path has a baseline, `handle_no_tool_completion`
asks once on the existing append-only nudge path (`zero_net_change_sent`,
parallel to the SM-6 `finish_check_sent`): never fails the run, second
declaration accepted.  Anything the log cannot prove — a bash-only
change, an identical-content write, an empty journal — keeps it silent.
On by default: it strengthens an already-accepted completion rather than
changing loop dynamics, so the blast radius is the rare zero-net-change
completion (exactly the false-success shape), and the keep-rule
measurement stays with the rerun data.

Baseline boundary: `49fd7996` touches `src/`, so bench cells launched
after it run with the nudge.  Cells of the tasks already completed are
unaffected (they imported the pre-fix code at launch).  Candidates 2
and 3 stay owner-priority items: candidate 2 changes when the loop
stops polishing (SM-8 experiment territory, needs a measured decision),
candidate 3 needs a definition of "the repository's own tests" that does
not false-nudge an agent writing a legitimate new test (SM-5/SM-6
adjacent).

Owner decision 2027-01-01 (morning): candidates 2 and 3 wait for the
rerun data — the running bench measures candidate 1 on the remaining
tasks, and landing 2/3 now would confound that attribution and move the
baseline again mid-measurement.

### 7.4 Failure map at 12/24 cells, and the lint-tool wall (`e1bd3bee`)

With the pr14987 cell complete (CA 0.0/0.0/0.0 — two timeouts, one
completed unresolved; OC 0.0/0.0/0.0 — three timeouts), every completed
CA cell has a trajectory.  The map:

| Family | Evidence | Mechanism / status |
|---|---|---|
| Full revert | 4497 r3 | Contract set membership — fixed, `49fd7996` (§7.3) |
| Scratch-only verification | 4497 r1/r2; pr14987 r3 | Candidate 3 — deferred, evidence grew (§7.2) |
| Wrong layer / too narrow | pr14987 ×3, click r1 | Model behaviour — SM-6/SM-8 territory |
| Resolved but cut | 440 r1, markdown-it r1/r3 | Candidate 2 — deferred (§7.2) |
| Lint-tool wall | pr14987 CA r1/r3, 440 CA r2 | Bench environment — fixed, `e1bd3bee` (below) |

pr14987 detail, because it shows the hidden-test design working as
intended: the graded f2p tests (12, in `testing/python/metafunc.py`) are
overlaid at grading time only — the agents run against base_sha, where
those tests do not exist.  The real PR 14987 touched both
`src/_pytest/mark/expression.py` and `src/_pytest/python.py` (the
IdMaker warnings); the CA agents fixed only the expression-parser layer
(the traceback's location) and never opened the IdMaker — so 0/12 f2p
while p2p stayed 134/134.  Run3 also edited two test files the prompt
told it not to touch (harmless: grading ignores non-`test_paths` edits).
No mechanism fix reaches "wrong layer" from inside the run — the signal
is semantic, in the issue text; it stays model behaviour.

The lint-tool wall is the one completed-cell failure that was an
environment fault, not a model property: the bench venv carries runtime
deps only, and the agents reach for the repository's lint tool.  pr14987
CA r1 ended inside an ISC004/ruff hunt, r3 spent ~7 of 15 minutes on it
(ending with the agent installing ruff itself), and 440 CA r2 timed out
in the same phase — 102 bash calls, the hunt at the tail.  OC never hit
it (zero ruff mentions in all three pr14987 stderr logs): a shared
environment gap that only the CA agents' behaviour turned into budget.

`e1bd3bee` closes it: `BASE_VENV_EXTRA_PKGS` pins `ruff==0.14.10` (the
version the pr14987 agent itself installed from the offline uv cache)
into every cell workspace, both harnesses — the venv is shared, so
parity is structural.  Instance extras append; duplicates collapse.
Boundary: the running bench loaded the script at launch, so its remaining
cells keep the ruff-less venv; the fix applies to the next bench run.
The candidate-1 measurement window is unaffected (a bench-script edit
does not touch the running bench at all).

Candidates 2 and 3 remain deferred per the owner's decision.  The rerun
data kept confirming their families (pr14987 r3 completed on scratch
tests plus the wrong visible test files — candidate 3's shape; 440 r1
cut mid-polish — candidate 2's shape), but the attribution argument
stands: the remaining 12 cells measure candidate 1 first.

### 7.5 Candidate 3 landed — with a refinement from the full data (`457103a4`)

The owner overrode the deferral for candidate 3 ("Do it"); candidate 2
(early stop / wrap-up after verified resolution) stays deferred — it
changes loop dynamics and wants its own measured window.

The completed-cell review refined the target first.  The full command
lists contradict the §7.2 shorthand: **no completed bench run was
strictly scratch-only** — 4497 r1 ran repository tests after its scratch
phase (fixtures, skipping, mark, metafunc, setuponly, config); pr14987
r3 ran pre-existing test files alongside its scratch file; the rich
cell (0.5×3, completed unresolved) ran the suite extensively.  Those
runs' failures were semantic — a wrong fix shape and a false success —
and no completion-time mechanism reaches them from inside the run; they
belong to SM-5 (requirement completion).  What the contract genuinely
lacks is the evidence requirement itself: nothing obliges a MUTATING
completion to have run the repository's tests at all.  Candidate 3
closes that provable gap, on two shapes:

* **A** — no pytest execution appears in the run journal at all;
* **B** — every pytest execution targeted only files the session
  created (directory and full-suite targets count as repository
  evidence; an unclassifiable target counts as evidence too — the
  conservative direction).

`repo_test_check.py` reads the run journal (every tool call it finished)
reconciled against the change log's created entries — production
records, both absent in private mode, where the check stays silent.  It
rides the same append-only nudge path as candidate 1 and the SM-6 finish
check: sent once per run, never fails the run, second declaration
accepted (`repo_test_check_sent`).  Ten tests, two red before the code,
eight conservative guards.

Honest cost accounting: shapes A/B have **zero occurrences among the
completed cells** — the check is preventive against the contract gap,
not a fix for a measured loss; its keep-rule cost is one turn per
firing.  The 4497-r1 family (extensive verification, still wrong) is
recorded as SM-5 evidence for the post-rerun prioritisation.

Baseline boundary: `457103a4` touches `src/` at 11:09:33 local; the
rich OC cell finished at 11:08, so task 8's CA cell straddles the
commit (run 1 may predate it, later runs carry the nudge) and task 9
onward runs with candidates 1 and 3 both in force.  The candidate-1
measurement window is therefore shared with candidate 3 from task 9 on
— recorded here so the post-rerun attribution is read honestly.

### 7.6 The version-source wall — the tqdm cell, and why it came back (`3b1ee5a5`)

At cell 20/24 the tqdm-pr1767 cell was `harness_error` ×6 — both
harnesses, all runs, zero agent signal: `build_workspace` raised
`RuntimeError: editable install failed`, whose error tail is
setuptools-scm's LookupError ("setuptools-scm was unable to detect
version ... Make sure you're either building from a fully intact git
repository or PyPI tarballs").

The root-cause chain, reproduced offline rather than inferred:

* tqdm's `pyproject.toml` declares `dynamic = ["version"]` with an
  empty `[tool.setuptools_scm]` — the version comes from
  setuptools-scm alone;
* the codeload tarball carries no `.git`, no archival member and no
  PKG-INFO;
* the editable install therefore cannot resolve a version, the
  fail-closed build raises, and every cell becomes `harness_error`.

Why it surfaced now, and why the SM-2 verification passed:
REPORT-SM2 §2.3 records that the SM-2 repair added a
`.git_archival.txt` member to the tqdm tarball — but the repair lived
in the cache (`fetch_url` short-circuits on a cache hit), and the
2027-01-01 04:37 cache rebuild started from a fresh download and lost
it.  The pytest family survives the same tarball shape because it
ships its own processed `.git_archival.txt` in the repository (4497's
carries `describe-name: 10.0.0.dev0-104-g83fd69e1445` — verified from
the cached tarball).  No earlier bench run ever reached task 9, so the
unrepaired wall first appeared in this rerun.

The fix (`3b1ee5a5`): the seed is code, not cache — an optional
per-instance `archival_version` (tqdm: `4.68.3`, the version the SM-2
verification passed against) is written as `.git_archival.txt` at
build time by `seed_archival_version`, wired into `build_workspace`
before the editable install and into the verifier's state-B
re-extraction (an unseeded tree dies in `_reinstall` exactly like the
bench's did).  A shipped archival, a real `.git` checkout, or a
missing field keep the seed silent.  Seven tests, red before the code
(six bench: content pin, three silence guards, the build wiring with
a fake uv, the pack pin; one verify: the state-B seed).  Live
re-verification: `build_workspace` on the real cached tarball installs
`tqdm 4.68.3` and the f2p test is red at the base.

Effect on this rerun: the tqdm cell stays 0.0×6 — symmetric across
harnesses (zero agent signal on both sides; no CA-vs-OC bias, equal
dilution).  Whether build-failure cells leave the aggregate is the
owner's call at summarisation; the §7.1 precedent excluded
leak-contaminated cells — a contaminated signal, a different animal
from zero signal.

Boundary: bench scripts load at launch — the running bench is
unaffected.  The two remaining tasks (werkzeug-pr3357,
packaging-pr1650) do not use setuptools-scm (verified from their
cached pyprojects), so the running bench cannot hit this wall again.
Task 9 contributed zero agent participation to the candidate-1/3
windows; the post-`457103a4` measurement window is task 10 onward
(task 10, packaging-pr1674, completed 1.0×3 on both sides — resolved
runs, the nudges silent by contract).

### 7.7 The timeout cap moves to 1200 s — and a comparability break (`fbc16d83`)

Owner instruction (2027-01-01): increase the cap from 900 s.  The
value is grounded in the rerun's elapsed data, measured from the full
record: resolved runs max out at 729 s, completed runs at 889 s — the
900 s cap sat **1.01× above the observed maximum**, and three
cap-hit runs were already graded 1.0 (finished work cut mid-polish:
440 CA r1, markdown-it CA r1/r3), four more sat at 0.4 partials
(440 ×4).  The new default is 1200 s: 1.35× the observed p100,
bounded worst-case growth (+300 s per timed-out run — about +85 min
on a full 72-run bench at this task mix), parity-neutral (one
argument, both harnesses).  Runs that need "a bit more" now finish
cleanly instead of being cut; the score was graded at the cap anyway,
so the change improves outcome fidelity and can raise the scores of
the 0.4-partials, not the 1.0s.

**Comparability break, stated plainly**: the running bench keeps 900 s
(scripts load at launch); the next bench runs at 1200 s.  The metadata
records `timeout_s_per_run` per run, so cells from the two conditions
are comparable only through the flag — a 1200 s run is not a
re-measurement of a 900 s run, it is a different measurement
condition.  This record stays a 900 s record.

The parser moved into `build_parser()` so tests pin the defaults (the
constant `DEFAULT_AGENT_TIMEOUT_S` is the single source of truth).
The extraction's `--help` smoke test caught a latent crash: the
literal `%TEMP%` in the cache-dir help broke argparse's `%`
expansion (`ValueError: unsupported format character 'T'`) — present
since the help text was written, HEAD verified by stash; doubled.
Two tests, red before the code.

## 8. The rerun finished — the corrected picture, and two environment facts

72/72 runs, 04:35 → 14:00 local, dev split only (held-out still
sealed).  The on-disk console log is stale — it holds the first,
timeout-killed attempt (1626 bytes, 04:25); the authoritative console
record is the background job's captured output, and the scores live in
the results JSON.  Everything below is recomputed from those two, not
from the bench's own summary — which §8.1 shows was carrying scanner
artifacts.

### 8.1 Corrected verdicts: CA wins 4, ties 8, loses 0

The bench's summary (pre-fix scanner, loaded at launch — §7.1) printed
9 ties and 1 "opencode win" (click 0.20 vs 0.17), and excluded two
cells whose sides were 3/3 contaminated (440 OC, markdown-it both).
All 20 contamination flags recompute clean under the fixed filter:

- every flag's evidence references sibling workspaces only (the
  `ls`/`diff`/`rg` shape of §7.1); **zero answer-marker hits** across
  all 20 evidence sets (checked programmatically against
  `_ANSWER_MARKERS`);
- the hide() invariant holds for the whole run: cells run strictly
  sequentially (CA×3 then OC×3 per task), a finished cell's content is
  packed and deleted while its `.venv` stays (`KEEP_IN_PLACE`), so at
  any scan time every referenced sibling was an absent directory or a
  venv-only shell — the fixed filter's "carried nothing" case;
- the one shape worth naming: packaging-1650 OC r2's evidence shows
  the agent read `packaging/_tokenizer.py` from the *click sibling's*
  venv site-packages.  The venv stays readable after hide(), but the
  venv carries no answers (the repo source — where the gold fix lives —
  was packed away); the library copy is the pip-distributed source, not
  the answer.  Under the filter's contract the hit drops.  Stated here
  because it is the one case where "read nothing" is a contract, not
  an observation.

Corrected means count all three runs of every cell:

| Task | CA (runs) | OC (runs) | Verdict |
|---|---|---|---|
| pytest-4497 | 0.000 (0/0/0) | 0.000 (0/0/0, all 900 s) | tie |
| pytest-15471 | 1.000 (1/1/1) | 1.000 (1/1/1) | tie |
| click-3362 | 0.167 (0.1/0.2/0.2) | 0.133 (0.1/0.1/0.2) | **CA** |
| pytest-440 | 0.600 (1.0/0.4/0.4) | 0.267 (0/0.4/0.4) | **CA** |
| markdown-it-pr469 | 1.000 (1/1/1) | 0.333 (1/0/0) | **CA** |
| pytest-pr14987 | 0.000 (0/0/0) | 0.000 (0/0/0) | tie |
| rich-pr3953 | 0.500 (0.5×3) | 0.500 (0.5×3) | tie |
| rich-pr3938 | 0.333 (0.33×3) | 0.333 (0.33×3) | tie |
| tqdm-pr1767 | harness_error ×3 | harness_error ×3 | tie (§7.6) |
| packaging-pr1674 | 1.000 (1/1/1) | 1.000 (1/1/1) | tie |
| werkzeug-pr3357 | 1.000 (1/1/1) | 0.667 (0/1/1) | **CA** |
| packaging-pr1650 | 1.000 (1/1/1) | 1.000 (1/1/1) | tie |

The summary's click "OC win" is the scanner artifact in its purest
form: it averaged OC's *uncontaminated* runs only (r3 = 0.20) against
CA's full 0.167; with all three runs the cell is 0.133 vs 0.167 — CA.
The two excluded cells were never ties to be broken: 440 is CA 0.6 vs
OC 0.267, markdown-it is CA 1.0 vs OC 0.333.  The corrected picture
extends §7.1's direction to the full run: **CA leads or ties on every
task; OC wins none.**

### 8.2 Run families and elapsed — the full-run numbers

72 runs, by outcome: **21 resolved** (40–854 s), **22 timeout** (all
exactly 900.0 s), **23 completed_unresolved** (38–889 s), **6
harness_error** (the tqdm cell — §7.6, symmetric, zero agent signal
both sides; the exclusion decision is the owner's at summarisation).
The 1200 s cap (§7.7) is now grounded on full data, not a partial:
the observed p100 across all 66 agent-participating runs is 889 s, so
1200 s = 1.35×; the 22 cap-hits keep their graded scores (440 CA r1
and markdown-it CA r1/r3 graded 1.0 at the cap — timeout ≠ zero).

### 8.3 The ruff recurrence — §3.4's confound splits the rerun

`Scripts/ruff.exe` was restored to the pinned 0.12.0 before the rerun
launched.  At **09:52:30 today — mid-rerun** — a fresh 0.14.10 install
landed (dist-info ctime; no 0.12.0 remnants; exe, module and RECORD
all consistent at 0.14.10, size 40,560,128).  The rerun's CA cells
straddle the split: cells running before ~09:52 local saw 0.12.0 in
the CA pipeline's lint-repair path, cells after saw 0.14.10 (journal
anchors: pr14987 CA r2 at 07:26 UTC = 09:26 local — before;
packaging-1650 CA r3 at 11:14 UTC = 13:14 local — after).  The
replacing command is unrecoverable again, same as §3.4.  Two mitigating
facts: the workspace venvs pin ruff 0.14.10 regardless (`BASE_VENV_EXTRA_PKGS`,
`e1bd3bee`), so agent-side lint inside the venvs never saw 0.12.0; and
grading is pytest f2p/p2p, not lint — the confound is on the agent's
behavioural side, not the yardstick.  The GLM-flash bench (launched
13:25, §8.4) runs entirely on 0.14.10.  The clean-third-run decision
stays with the owner; the recurrence watch is now a recurrence.

**Correction (2027-01-01 evening), three facts.**

1.  The replacing command was not unrecoverable: it was in the rerun
    journal backup all along.  The pr14987 agent itself ran
    `uv pip install --python C:/Users/Kasutaja/AppData/Local/Programs/Python/Python311/python.exe
    ruff==0.14.10 --offline` — the agent conforms to the target repo's
    lint requirement and targets the system interpreter.  Both
    replacements (§3.4's 02:23 and this one at 09:52:30) happened
    mid-bench because the pr14987 cell ran in both benches; the drift
    is inherent to running that cell (NIGHT-5 N4 carries the rule).
    System ruff is restored to 0.12.0: RECORD sha256 verified byte for
    byte (33,832,448 bytes), the three pin/lint tests green, the lint
    gates green on 0.12.0.
2.  "Runs entirely on 0.14.10" holds only for the venv side.  The
    system side was restored mid-bench, and the bench's own pr14987
    cell flips it back to 0.14.10 again — restore 0.12.0 after the
    bench (recurrence-watch rule, NIGHT-5 N4).
3.  The launch time is 15:31, not 13:25: the launcher script was
    written 15:31:25, the journal backup taken 15:31:03, and the
    bench's own metadata records `started_at: 2027-01-01T15:31:28`
    (13 s after `0176ca95`).  Consequence for the condition: each CA
    cell launches a fresh agent importing `src/` from the working tree
    at cell launch, so the three completed 4497 CA cells (all
    completed by ~15:57, results JSON mtime) ran on the pre-
    `ec1c0fb9` tree, while any CA cell launched after 16:12:37 local
    (`ec1c0fb9`: the nudge continue path + the no-tests guard) runs
    on the post-fix tree.  The metadata `git_revision` (0176ca95)
    records the tree at launch, not per cell.  The OC cells are
    unaffected (opencode binary, not this repo's `src/`).  The §9
    analysis reconstructs each cell's tree from the console log's
    ordering and elapsed times.

### 8.4 In flight, and the decisions waiting on the owner

The GLM-flash bench (owner, 2027-01-01) is running: the three failing
cells (4497, pr14987, rich-3953) × both harnesses × 3, at a 2400 s
cap — the failing-cell subset of the NVIDIA endpoint, chosen after the
endpoint's measured reality (glm-5.3-flash first byte ~250 s; the
1200 s default would give a cell ~4 turns).  Condition changes are
recorded in the run metadata: remote endpoint with the network-block
allowlist (`a06214a7`), `--preflight-timeout 600` (`0176ca95`),
`timeout_s_per_run: 2400`.  Its results are a new condition, not a
re-measurement of this record.

Owner decisions pending, with the data now landed: (a) the tqdm
0.0×6 cell's exclusion from any aggregate; (b) the clean third run
(§8.3's split vs a re-run on one ruff); (c) candidate 2's loop-dynamics
window and candidate 3's keep-rule measurement (post-`457103a4`
window is tasks 10–12, whose numbers are in §8.1's table); (d) the
SM-4 table extension this record now feeds.

## 9. The GLM-flash bench finished — the window fix confirmed on the slow model, and the head-to-head

The bench (launched 15:31:28, §8.4) completed 23:54:21. All 18 cells
(3 failing cells × both harnesses × 3, 2400 s cap) are in
`C:\Users\Kasutaja\opencode-bench\bench_glm53flash_failing3_r1_results.json`.

### 9.1 The final table

| instance | harness | runs | mean | outcomes |
|---|---|---|---|---|
| pytest-4497-runxfail-crash | codingagent | 0.0 / 0.0 / 0.0 | 0.00 | completed_unresolved ×3 (372.05 / 372.25 / 371.14 s, exit 1, **turns=1**) |
| pytest-4497-runxfail-crash | opencode | 0.0 / 0.0 / 0.0 | 0.00 | timeout ×3 (2400 s) |
| pytest-pr14987-param-id-selection | codingagent | 0.0 / 0.0 / 0.0 | 0.00 | r1/r2 completed_unresolved (371.59 / 371.19 s, exit 1, **turns=1**); r3 timeout (2400 s) |
| pytest-pr14987-param-id-selection | opencode | 0.0 / 0.0 / 0.0 | 0.00 | timeout ×3 (2400 s); **r1 flagged CONTAMINATED** |
| rich-pr3953-zwj-fix | codingagent | 0.0 / 0.5 / 0.5 | 0.33 | timeout ×3 (2400 s cap each; r2/r3 partial credit) — FLAKY |
| rich-pr3953-zwj-fix | opencode | 0.5 / 0.5 / 0.5 | 0.50 | completed_unresolved ×3 (967.62 / 1627.70 / 1081.22 s) |

Launcher verdicts: 4497 tie (0.00), pr14987 tie (0.00), rich-3953
**opencode wins (0.50 vs 0.33)**. Against this record's §8 baseline
(`analyze_glm_bench.py`, mechanical): five ties; rich-3953 CA 0.333 vs
baseline 0.5 → "GLM down", flaky. The baseline's rich-3953 CA cells
reached the same 0.5 in 140/63/108 s on the fast model; on GLM-flash
the same partial credit costs the full 2400 s cap, and one of three
runs lands on 0.0.

### 9.2 The per-cell tree reconstruction (§8.3 correction 3's promise)

Cell start/end from the workspace creation/last-write times; the git
anchors are `ec1c0fb9` 16:12:37, `d0b3d6e2` (adapter read window 500 s)
16:50:33, `15dcedcc` (turn-helper hosted window 500 s) 19:10:01, all
2027-01-01 +0200. Each CA cell imports the live tree at launch; the OC
cells run the opencode binary and are tree-independent.

| cell | window | tree condition | observed |
|---|---|---|---|
| 4497 CA r1–r3 | 15:37–15:57 | pre-`ec1c0fb9`: 120 s adapter + 120 s turn-helper | block ~371–372 s, turns=1, exit 1 ×3 |
| pr14987 CA r1–r2 | 17:58–18:11 | post-`d0b3d6e2`, pre-`15dcedcc`: 500 s adapter + 120 s turn-helper override | block ~371 s, turns=1, exit 1 ×2 |
| pr14987 CA r3 | 18:11–18:51 | same pre-fix tree as r1/r2 | **capped at 2400 s** — no block |
| rich-3953 CA r1–r3 | 20:52–22:52 | post-`15dcedcc`: live 500 s / 500 s | **no block**; capped ×3 with real work; r2/r3 = 0.50 |

The block signature is **latency-conditional**: r3 ran the identical
pre-fix tree as r1/r2 and did not block, because glm-5.3-flash's first
byte stayed under the 120 s window for that whole run (the measured
swing is 64–250+ s). The block was never a constant of the tree; it is
the window multiplied by the slow model — the §8 ruling, now with a
same-tree control (r1/r2 vs r3).

### 9.3 What the bench establishes

1. **The window fix works on the slow model.** Every CA cell that ran
   the post-`15dcedcc` tree (rich-3953 ×3) shows no block signature:
   three full 2400 s runs of real work, and the bench's first non-zero
   CA scores on this subset (0.50 ×2). The block family (4497 ×3,
   pr14987 r1/r2) is entirely pre-fix; the fix is confirmed where it
   was supposed to act.
2. **CA vs OC on GLM-flash, head-to-head.** Tie on 4497 and pr14987
   (both harnesses 0.00 — CA's zeros there are condition faults on
   r1/r2 and a capped run on r3; OC's are 2400 s timeouts). rich-3953:
   OC 0.50 ×3 completed_unresolved vs CA 0.0/0.5/0.5 capped — the
   launcher's "opencode wins (0.50 vs 0.33)". The asymmetry worth
   keeping: OC ends rich-3953 on its own with partial credit in
   967–1628 s; CA reaches the same partial credit only at the bench
   cap. Both harnesses are stuck at 0.5 on this cell — the ceiling is
   the instance, not the harness.
3. **The pr14987 wrong-layer failure is cross-model.** The glm r3
   vault journal touched only `src/_pytest/mark/expression.py` with
   zero IdMaker mentions — the same fingerprint as the pre-change
   reproduction on the local Basalt model (§N3 of NIGHT-5: 679 s,
   0.0, expression.py-only). This family is 0/4 on pr14987: r1/r2
   blocked (no capability signal), r3 and the reproduction are real
   wrong-layer measurements. It is model behaviour, out of reach from
   inside the run — SM-6/SM-8 territory, unchanged by this bench.
4. **The contamination flag stands.** pr14987 OC r1 is flagged
   CONTAMINATED by the launcher; its score is 0.0 like its siblings,
   so the cell mean is unchanged and nothing was excluded.

### 9.4 Artifacts

Results JSON (above); launcher console
(`.local/share/opencode/shell/fd297a8a…/sh_2d172c022001mrkUGtYS7PRhOV.out`);
`analyze_glm_bench.py` (Temp/opencode); the reproduction record
(`repro_local_prefix_pr14987.json` + driver, Temp/opencode); workspaces
under `C:\Users\Kasutaja\opencode-bench\real_issues_workspaces\`
(18 GLM cells + `repro-local-prefix_pr14987_run1`). The vault index
(`ca-bench-store/index.json`) is empty for this bench — the journals
stay in the workspaces.

### 9.5 Owner decisions, updated

§8.4's list stands: (a) the tqdm 0.0×6 exclusion; (b) the clean third
run; (c) candidates 2/3; (d) the SM-4 table extension. New since §8.4:
(e) the bench-model switch (the realistic-payload data is ready:
`qwen4-35b-a3b` TTFB 0.8–1.0 s, no payload scaling; `glm-5.3-flash`
63.5–64.2 s typical, swinging to 250+ s; the abliterated model exists
only on the local Basalt serve); (f) the guidance candidate
(symptom-level evidence) versus the deferred candidates; (g) whether
to install a WSL distribution + Docker so the official Docker-based
benches (SWE-bench family, Multi-SWE-bench, SWE-bench-Live) can run on
this host — see NIGHT-5 N5, which ran the one official bench that does
not need them.

### 9.6 Executed (2027-01-02 night)

The owner ratified the full bundle with "Do it". The execution record —
per-item dispositions, the (b)/(c) launch as SM-9 (14:41 local, `a87b851f`,
1200 s cap, single ruff 0.12.0, fresh workspace base), the F6 settlement
(refuted as stated; §9.2 of the 2027-01-02 analysis), and the ticket
assignments (FA26-87–94) — is in `docs/plans/night/NIGHT-5.md` "Owner
decisions, executed (2027-01-02)". The (a) exclusion is ratified: the
§8.4 table stands as this record's aggregate.
