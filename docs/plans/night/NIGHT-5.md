# Work order 5, 2026-12-31

Written by the night-4 agent at the owner's request: the tasks left after
night 4, sent to be solved. The review of night 4 was done on 2026-12-31
(agent review at the owner's direction; its entry is in REPORT-4.md). The
TASKLIST statuses (FA26-F2 and FA26-F3 are done on `feat/night-4`,
unmerged) are set by that review. The owner's own review with behaviour
remains the owner's.

## Rules

1. Branch from `origin/main`, unless the review says to build on
   `feat/night-4` (night 4's work — D2–D7 and the regression fix `4502f598`
   — is pushed but unmerged). Push after every ticket. Never `main`.
2. The rules of `AGENTS.md`, SEC-3 and SEC-4 hold: a program is started by
   `trusted_program(name)` or in the sandbox. No file-size limit raised, no
   linter rule switched off, no existing test changed to make it pass, no
   timeout made longer, nothing skipped.
3. Test-first: the named test fails for the right reason, then the code,
   then five inputs of your own that a real user would type. A ticket that
   does not work after three honest tries, or 90 minutes without progress,
   is left with a note, and the next one starts.
4. Per commit: the tests of the changed area plus `python scripts/gates.py
   lint`, `types`, and the four invariant suites (module sizes, dead code,
   documentation and CI contracts, hygiene). One full run at the end,
   nothing else running:
   `python -m pytest tests/unit tests/integration tests/acceptance tests/e2e
   -q -n auto --dist loadfile -p no:cacheprovider -p no:logging
   --timeout=180 -m "not real_llm and not strata and not basalt and not
   quarantine"`. A test failing only in parallel runs alone three times and
   both results are written down.
5. Windows machine: `PYTHONIOENCODING=utf-8` for python output; the sandbox
   falls back to plain subprocess with a warning — tests tolerate it.

## N1 — The long command shown whole: the race deferred twice — P1 — FIXED (314a9d0e)

> **Fixed on 2026-12-31 by the review of night 4** (commit `314a9d0e` on
> `feat/night-4`). The diagnosis below — a race between `say` and the
> permissions read — was proven wrong: on a machine without an enforced OS
> sandbox, preflight refuses an unquoted `&&` before any question occurs,
> which is by design (fail-closed). The test now pins
> `CODINGAGENT_COMMAND_CHAINS=1`, the environment it needs; its assertions
> are unchanged. The test file was added by the night-3 merge (`cea2191f`)
> and had never run in a green full run. 3/3 pass alone; its whole file plus
> `test_acp_approvals` pass in parallel (38 passed). Proof in the review
> entry of REPORT-4.md.

`tests/unit/test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`
fails 3/3 alone on this machine — at `origin/main` (`d0fe71f8`, recorded in
the D3 entry of REPORT-4) and at `feat/night-4` (`4502f598`, ~4.5 s each
run). It is not a flake and not a night-4 regression. The D3 entry names
the cause: the test reads `harness.app.permissions` right after `say` while
its sibling tests wait with `_wait_until`. Decide which is wrong — the
test's race or the code's ordering — fix it so a long command is shown
whole before the yes, and the test is green on three consecutive runs. It
touches the TUI/ACP window (`tui/`, `tests/e2e/`) — coordinate with the
owner about who owns that window.

## N2 — FA26-F8: the write_file diff shows the text before formatting — P3

TASKLIST, FA26-F8 / P3 / open: the receipt's diff for a `write_file` shows
the text before the project's formatting ran. Test:
`tests/unit/test_write_receipt_matches_disk.py`. The TASKLIST entry holds
the implementation instructions and closure evidence; this work order only
sends it.

## N3 — The SM sequence — P0 then P1

The TASKLIST's "small-model goal" working order: SM-1 (P0), SM-2 (P0),
then SM-4 … SM-8 (P1). The work order is `docs/plans/tui/WORK-ORDERS.md`.
One note before SM-1: its first step — D1 of work order 4 — was done
elsewhere and never landed on `main`; re-land it or redo it before the
bench work. SM-3, SM-9 and SM-10 say "owner starts the run" — they are not
sendable without the owner.

SM-3 update (2027-01-01): the owner started the dev-split baseline; it was
stopped at 24/72 runs. All 12 OC cells died on the residual config leak — the
real home's `~/.opencode/opencode.json` pointed Basalt at the dead 8080 port
while the fake home said 8081. The OC half is invalid (harness failure, not a
model measurement); the CA half is valid (4 of 12 resolved). Three fixes
delivered and pushed (`7c8f64bb`, `5886876b`, `a35b8bdf`): the bench defaults
follow the live server, the leak check stops counting references that read
nothing and sees stderr, and an OC connectivity preflight refuses a run whose
OC side cannot connect. The owner's real OC configs were updated to 8081 +
the abliterated model and verified live in both forms. The record is
`docs/measurements/2027-01-01-sm3-fair-baseline-dev-partial.md`; the rerun
needs the owner's go (the earlier go was for the first run).

The owner gave the go the same night: the rerun launched 2027-01-01T04:24 at
`ee3b37a5`, its OC connectivity preflight passed at minute zero — the fix
verified — and the 72-run dev split is running (console log:
`C:/Users/Kasutaja/opencode-bench/sm3_rerun_console.log`).

Rerun interim work (2027-01-01, record §7 of the SM-3 doc): at 10 of 24
cells the leak check flagged 14 runs; the markdown-it evidence showed a
new false-positive shape — `hide()` keeps each finished cell's venv, so a
packed sibling sits on disk as an empty `.venv` shell, and the agents
`ls`'d/diffed those shells and read nothing.  The existence filter now
treats absent, empty and venv-only siblings alike (`0e3595b4`, red tests
first); recomputed offline, **all 14 flags become clean — zero genuine
leaks**.  The running bench kept the pre-fix verdicts (code loaded at
start); the record supersedes them.

The rerun journals of the completed CA cells also mapped three failure
shapes to mechanisms (§7.2): false success via scratch tests (4497
r1/r2), completion after reverting its own fix (4497 r3 — the contract
checks set membership, a full revert still passes), and
resolved-but-cut by over-polishing (440 r1).  Candidate 1 landed
(`49fd7996`): `zero_net_change.py` proves the difference from the change
log's pre-write fingerprints and nudges once, on the append-only path,
when a MUTATING run is about to complete with zero net change.  On by
default; candidates 2 (early stop on verified resolution) and 3
(repository tests before completion) stay owner-priority — they change
loop dynamics or need a "repository's own tests" definition (SM-8/SM-5
territory).  `49fd7996` touches `src/`: bench cells launched after it run
with the nudge (baseline boundary, §7.3).  The owner then deferred
candidates 2/3 until the rerun data lands (attribution: the remaining
cells measure candidate 1 first).

At 12/24 cells the failure map is complete (record §7.4): the pr14987
cell (CA 0/3 — two timeouts, one completed unresolved; OC 0/3 — all
timeouts) confirmed the hidden-test design (the graded tests are
overlaid at grading time only; the real PR touched the IdMaker layer the
agents never opened) and left one environment fault: the bench venv has
no ruff, and the CA agents' lint hunts cost 5-7 minutes in three runs,
two timeouts inside the hunt (OC never hit it).  Fixed in `e1bd3bee`: a
pinned `ruff==0.14.10` goes into every cell workspace for both harnesses;
the running bench is unaffected (bench scripts load at launch), the next
bench gets it.  A 15th leak flag (pr14987 CA r2) recomputes clean — the
shell shape again, zero genuine leaks overall.

The owner then ordered candidate 3 ("Do it"); candidate 2 stays
deferred.  The full-data review refined the target first: no completed
bench run was strictly scratch-only — every completed run DID run
repository tests, and their failures were semantic (SM-5 territory).
Candidate 3 (`457103a4`) closes the provable contract gap instead —
nothing obliges a MUTATING completion to have run the repository's
tests at all: `repo_test_check.py` nudges once when the run journal
shows no pytest execution, or pytest runs that targeted only
session-created files (append-only, second declaration accepted,
silent in private mode).  Preventive against the gap, zero occurrences
among completed cells so far — recorded honestly (record §7.5).
Boundary: `457103a4` (11:09:33) straddles task 8's CA cell; task 9
onward runs with candidates 1 and 3 in force.

The version-source wall followed (record §7.6): at cell 20/24 the
tqdm cell was harness_error ×6 — setuptools-scm has no version source
in the tarball, and SM-2's hand repair lived in the cache, lost by the
04:37 cache rebuild.  Fixed in `3b1ee5a5`: a per-instance
`archival_version` seeds `.git_archival.txt` at build time (runner and
verifier state B; seven red-first tests), live-verified (tqdm 4.68.3
installs, the f2p test is red at base).  The two remaining tasks do
not use setuptools-scm — the running bench is safe; the next bench
gets the fix.  The 0.0×6 cell's exclusion decision waits for the
owner; the post-candidate-3 measurement window is task 10 onward.

The owner then ordered the timeout cap raised (record §7.7): the
default moved 900 → 1200 s, grounded in the rerun's elapsed data
(resolved max 729 s, completed max 889 s — the cap sat 1.01× above
the observed maximum, and three cap-hit runs were already graded
1.0).  `fbc16d83`; the parser is pinned through `build_parser()`, and
the extraction's `--help` smoke test caught a latent `%TEMP%`
argparse crash (fixed, red-first).  Comparability break stated: the
running bench stays a 900 s record; the next bench is a new
condition.

Pending decision, owner 2027-01-01: the NVIDIA probe (OpenCode holds
the `nvapi-` key; catalog includes hosted `nvidia/qwen/qwen4-35b-a3b`
— the same-architecture ablation — and `nemotron-3-ultra-550b-a55b`,
the only capability jump on the machine) waits for the rerun
completion and the full analysis before its targets are chosen.
Wiring facts for whenever it runs: the CA path is flags plus key
supply (`--ca-provider nvidia`, `NVIDIA_API_KEY`/prefs — currently
unset); the OC bench path needs the fake home to carry the credential
and `integrate.api.nvidia.com` allowed through the network block.

The rerun finished (72/72, 04:35 → 14:00) and the analysis is record
§8: the corrected picture is **CA wins 4, ties 8, OC 0** — the bench's
own summary carried scanner artifacts (20 contamination flags, all the
shell family, recomputed clean: zero answer-marker hits; the summary's
click "OC win" was an exclude-the-flagged-runs average).  §8.3 records
the ruff recurrence: 0.14.10 reinstalled mid-rerun at 09:52:30, the
run's CA cells straddle 0.12.0 → 0.14.10; the clean-third-run decision
stays with the owner.

The owner then chose the GLM-flash path over the broader NVIDIA probe:
the failing-cell subset (4497, pr14987, rich-3953) × both harnesses ×
3 at a 2400 s cap, launched 15:31 (metadata `started_at`; the earlier
13:25 figure in the record was wrong, corrected in §8.3) — after
measuring the endpoint's
reality (glm-5.3-flash first byte ~250 s; the wiring first needed the
network-block allowlist `a06214a7` — the dead-end proxy blocked the
harnesses' own calls to the remote API, preflight-proven ECONNREFUSED —
and `--preflight-timeout 600` `0176ca95`, because the default 240 s
window is shorter than the model's own latency).  The probe's other
candidates (hosted qwen4 ablation, nemotron-ultra) remain undecided.

**The GLM bench's CA side hit a timeout fault, fixed mid-run
(2027-01-01).**  The three 4497 CA runs — each ~372 s
`completed_unresolved` — were not agent behaviour: the packed journals
show start → one `model_call` → end `llm_call_failed`; stderr shows
`NvidiaAdapter.chat` retrying three times at ~120 s intervals, all
`ReadTimeout`, then "the server cannot be reached" → outcome `blocked`.
The base adapter's 120 s read window is shorter than the endpoint's
measured first-byte latency (~250 s), so no CA-harness call can ever
succeed; the preflight and the OC side (opencode's own client) use
different windows — the OC journal shows a real trajectory (the
`SubRequest.param` repro, changelog grep, GitHub search).  The
"model not available or quota reached" reading was probed directly the
same night (streaming completion, bench active, same key): status 200,
148.5 s first byte, no rate-limit headers — available and not
quota-blocked; latency varies between ~149 s and ~250 s across
measurements, and 500 s covers both with 2×+ margin.  Fix:
`NvidiaAdapter.DEFAULT_TIMEOUT = 500.0` — the owner's value (2027-01-01,
after an opencode-parity pass: opencode's `headerTimeout` and
`chunkTimeout` both default to 300000 ms and its whole-request timeout
is unset, verified in the installed binary's `Rt` function and the
config schema; the owner chose 500 s, more headroom than parity).  The
value's history that night: 120 s base (broken) → 600 s interim (the
owner's preflight window) → 300 s (opencode parity) → 500 s (final).
CA's single requests read timeout is the analog of opencode's
header/chunk waits; the per-run cap plays the whole-request role.
Red-first pin `test_nvidia_read_window_clears_the_hosted_first_byte_latency`.
Each CA cell
launches a fresh agent importing `src/` at cell launch, so the fix
reaches every subsequent CA cell (pr14987 ×3, 3953 ×3); the three
4497 CA cells stay on the broken window — zero agent signal either
way.  The split is recorded beside the `ec1c0fb9` tree split (record
§8.3 correction 3): the bench's CA side has two conditions, and only
the post-fix cells carry agent signal.

The one full pytest suite ran with the GLM bench active and failed
five: two integration (dp6 crash recovery, parallel squash-merge) and
three e2e (the local-model smoke file).  Alone ×3: **0/3 each — real
failures, not flakes**, all first seen since candidate 3 (`457103a4`).
Root cause, two independent gaps in the nudge's interaction with the
loop, both traced by instrumenting the verdict path:

1. **Replay**: the loop stores a nudge's rejection as `last_result`;
   the next completion declaration re-evaluates the contract with it,
   and the `mutation_failed` path replays the nudge's own error —
   "sent once, the second declaration is accepted" collapsed (the e2e
   smoke saw six rejections from one nudge).  Fixed: a nudge rejection
   (`repo_test_check_sent`, `zero_net_change_sent`, `finish_check_sent`)
   is a keep-going signal, not a failed mutation —
   `_NUDGE_REJECTION_CODES` exempts it in `completion_contract.py`.
2. **Loop mechanics**: the two SM-3 nudge codes were absent from the
   loop's continue tuple (the one `finish_check_sent` already rode), so
   the rejection broke the loop with the error in the errors stream;
   the error persisted into settlement and the run settled blocked —
   "never fails the run" collapsed for every workspace that HAS tests.
   Fixed: the tuple carries all three nudge codes, and
   `build_incomplete_turn_nudge` passes their instruction through as-is
   (the generic wrapper would bury it).

A third shape surfaced while pinning the loop path: the e2e smoke
workspaces hold no test files, and an unsatisfiable nudge ("run the
repository's own tests") consumed turns they never budgeted.  The check
now stays silent when the workspace holds no `test_*.py`/`*_test.py`
(bounded, noise dirs skipped) — the same fail-open-on-evidence direction
as the private-mode silence; candidate 3's unit pins gained the test
file the nudge's ask presupposes.

The continue path also changed the scripted tests' turn economy, and
the second full run caught it: `test_tui_system_e2e` (0/3 alone, a real
failure, not a flake) scripts a three-turn scenario — read, edit,
declare — and its workspace holds `test_calc.py`, so the nudge fires
(inline verification is a per-write syntax check, not repository
evidence: the journal's verification event carries no pytest command).
The nudge's keep-going turn exhausted the scenario, the mock's
"Scenario completed." meta-response landed in the bridge history
instead of the declaration, and the test's history assertion failed.
The test passes pre-fix (`ceea9ce7`) because the nudge's break ended
the loop before the extra turn.  The fix is the mock's exhaustion
contract (`tests/integration/mocks/deterministic_adapter.py`): a last
step that was a declaration is re-said — the model repeats its
completion, the loop's second-declaration contract; a last step that
was a tool call has nothing to re-say and the meta-response ends the
loop as before (repeating a tool call would burn turns to the cap).
Pinned red-first (`tests/unit/test_deterministic_adapter.py`); the
e2e smoke's ScriptedLocalModelAdapter already uses the repeat-the-last
convention, so this unifies toward it.  `tests/e2e/` stays the other
agent's window: the test itself is untouched.

Red-first: two unit guard pins (shapes A and B), a contract-level
replay pin + control, a node-level replay pin, and a loop-mechanics
integration test (the nudge reaches the model's history; the run ends
clean — the quality-steps gate is switched off in it to isolate the
mechanism).  All five full-run failures green; 150 tests across the
changed areas green; lint/types/four-invariant-suites green.

- **The pr14987 CA side died the same death — and the real mechanism
  (2027-01-01 evening).**  After the adapter-side fix (`d0b3d6e2`),
  the pr14987 CA cells ran on the fixed tree (from 17:58) — and r1/r2
  still ended `completed_unresolved` at ~371 s, the exact signature of
  the pre-fix 4497 cells (r3 hit the 2400 s cap, graded 0.0 — the only
  pr14987 CA run not blocked by `llm_call_failed`; its journal is in
  the vault for the analysis).  The vault artifacts name the
  mechanism: the retry timestamps 18:00:16/18:02:18/18:04:23 are 120 s
  windows plus the 1 s/4 s backoff, and the journal's single
  `model_call` lasted 367 s — 3×~122 s.  The adapter's
  `DEFAULT_TIMEOUT = 500` was not the binding window:
  `frontier_turn_helpers.py` passes an explicit per-attempt timeout on
  every agent model call (TG-18), and an explicit value overrides the
  adapter default — the adapter only falls back to `DEFAULT_TIMEOUT`
  when no timeout is given.  The turn helper's hosted base was still
  120 s.  A live drive of `call_llm_for_turn_impl` on the fixed tree
  resolved `timeout=120` — the proof.  Fixed `15dcedcc`: the hosted
  base is the owner's 500 s, pinned end-to-end
  (`test_the_agent_path_per_attempt_window_is_the_owner_value`, red at
  120 < 250 first); the two TG-18 pins that encoded the 120 s base are
  updated deliberately, the module docstring records the history.  The
  turn net scales with it (`500 × 3 + 30`).  Side paths keeping a 120 s
  window are recorded, not changed: the turns-out summary
  (`frontier_exit.py`, swallowed on failure) and the compaction notes
  (`compaction_notes.py`).  Consequence for the bench: every CA cell so
  far ran under a 120 s per-attempt window (4497×3 on the pre-fix tree;
  pr14987×3 after it — the adapter fix alone could not reach the agent
  path).  The rich-3953 CA cells (starting after the pr14987 OC side)
  pick up `15dcedcc` — a condition split, recorded as such.

- **The NVIDIA model probe (2027-01-01, the owner's request).**  The
  full catalog (33 models) probed with a minimal chat request
  (streaming; the key read from OpenCode's auth.json, never logged).
  Answer within ~1-2 s: `qwen/qwen4-35b-a3b` (TTFB 1.0 s),
  `nvidia/nemotron-3-ultra-550b-a55b` (0.6 s),
  `poolside/laguna-xs-2.1` (0.9 s); the reasoning models
  (`nemotron-3-nano-omni-30b-a3b-reasoning`,
  `nemotron-3.5-super-vl-120b-a12b`, `inkling-2-mini`/`-small`,
  `nemotron-3.5-lightning-30b-a3b`) answer fast but eat a 32-token
  budget on reasoning — they need a larger `max_tokens` (at 256 all
  answer).  `z-ai/glm-5.3-flash` answers, but with first-byte latency
  in 66-250+ s (66.0 s in this probe under bench load; 148.5 s and
  ~250 s measured earlier; the agent's large prompts are likely
  slower still).  No answer within 280 s: `kimi-k3.1-pro`,
  `minimax-m3.1-flash`, `nemotron-3.5-bolt-e4b`,
  `riva-translate-4b-instruct-v2`, `step-5-preview`.  Not on the chat
  endpoint (404/400): `starcoder2-15b`, `ising-calibration-1.5-31b`,
  `gemma-3-4b-it`, `gemma-3-12b-it`, `cosmos-reason2-8b`,
  `nemotron-3.5-decision-8b`, `pplx-decider-v1.3` — the NVIDIA
  catalog lists the gemmas, its chat endpoint does not serve them.
  Caveat: minimal probes (short prompt, 256 tokens); a candidate
  switch should be re-probed with the bench's real payload before it
  becomes a condition.  Probe artifacts:
  `nvidia_model_probe.json`/`nvidia_model_probe2.json` (Temp/opencode).
  The recommendation is the owner's.

- **The realistic-payload probe and the serve check (2027-01-01
  evening, the owner's follow-ups).**  The candidate probe re-run with
  the bench's actual task text (2,006 chars, from the pr14987 journal)
  at 2/10/30 KB payload sizes: `qwen/qwen4-35b-a3b` TTFB 0.8-1.0 s,
  `nemotron-3-ultra-550b-a55b` 0.7-1.5 s, `poolside/laguna-xs-2.1`
  0.4-0.5 s (agent-tuned: it answers in agent voice) — no payload
  scaling from 0 to 30 KB.  `z-ai/glm-5.3-flash`: 63.5-64.2 s at every
  size — **below** the old 120 s window now.  That resolves the CA-side
  contradiction: the cells' failures (15:31-18:51) were the
  slow-latency era (148.5 s and ~250 s first bytes measured then);
  pr14987 CA r3 (18:11-18:51) reached the 2400 s cap instead of
  blocking — consistent with the latency having dropped under 120 s and
  the agent doing real work until the cap; its vault journal will
  confirm the trajectory in the analysis.  glm-5.3-flash first-byte
  latency swings 64-250+ s; the owner's 500 s window covers the whole
  observed range — the rich-3953 CA cells are the first with a live
  window.  Serve check (owner): Basalt 8081 serves exactly one model —
  `qwen4-35b-a3b-abliterated`, loaded, preset, 2 GPUs, int8 KV,
  n_ctx 300000 — and codingagent's selection matches it
  (`basalt_qwen4_abliterated_(local)` / `qwen4-35b-a3b-abliterated`),
  profiled in `model_capability_profile.py` (max_context 300000, the
  same shape).  The NVIDIA-hosted `qwen/qwen4-35b-a3b` is **not** the
  abliterated variant (no abliterated qwen in the 33-model catalog): a
  bench condition on the abliterated model exists only on the local
  Basalt serve.  Probe artifact: `nvidia_realistic_probe.json`
  (Temp/opencode).

- **The pre-change reproduction (2027-01-01 22:40-22:52, the
  owner's request: "try to reproduce with local model before
  changes").**  One CA cell, pr14987, on a worktree at `ceea9ce7`
  (the pre-change tree: adapter 120 s + turn-helper 120 s, before
  `ec1c0fb9`/`d0b3d6e2`/`15dcedcc` — `faceoff.REPO_ROOT` pointed at
  the worktree so the cell imports the pre-change src), the bench's
  own default provider/model (`basalt_qwen4_abliterated_(local)` →
  Basalt 8081; the pre-change tree's bundled catalog resolves that
  provider — verified), v3 prompt, 2400 s cap, fresh workspace, the
  `_ca_cell_env` basalt variant.  Result: 679 s, exit 1, 99 model
  calls / 103 tool calls / 37 file changes / 36 verifications —
  **zero `llm_call_failed` events: the ~371 s block signature did
  not reproduce.**  The 120 s windows never bound on the local
  model (the last call of the run lasted 4.3 s); two transient
  500/503 from the local server were absorbed by the adapter's
  retry (stderr: attempt 1/3 status 500, attempt 2/3 status 503 —
  the run survived).  Grading: 0.0, f2p 0/12, p2p 134/134 — the
  agent fixed `src/_pytest/mark/expression.py` (the expression-
  parser layer, the traceback's location), edited
  `testing/test_mark.py`, wrote changelog `6626.bugfix.rst`,
  manufactured scratch files (then deleted them), and never opened
  `src/_pytest/python.py` (the IdMaker) — the same wrong-layer
  fingerprint as the §8 pr14987 CA cell, including the test-file
  edit and the scratch-only-verification family.  The run ended
  with unfinished work noted (`.codingAgent/unfinished/1.md`).
  Artifacts: `repro_local_prefix_pr14987.json`, the run journal,
  the driver script (Temp/opencode); workspace
  `repro-local-prefix_pr14987_run1`.

  **The ruling the reproduction establishes.**  The two failure
  families of this bench are now cleanly separated: (1) the block
  signature (4497 ×3, pr14987 r1/r2) is a **condition fault** —
  glm-5.3-flash's first byte (148-250 s then) against the 120 s
  windows — fixed by the owner's 500 s window (`d0b3d6e2` +
  `15dcedcc`); the rich-3953 CA cells confirm the block is gone
  (real work to the cap, r2 scored 0.50).  (2) the semantic
  failure (wrong layer at pr14987) is **model behaviour** — it
  reproduces on a completely different model with the pre-change
  tree, so no window or loop change reaches it from inside the
  run; it stays SM-6/SM-8 territory.  The pre-change tree is
  exonerated for the block: on a healthy model it runs (679 s of
  real work, no window breach) — the block was the window × the
  slow model, nothing else.

## N4 — The parallel full run flakes — P2

The canonical parallel full run flakes tests that pass alone on this
machine (REPORT-3 and REPORT-4 record the practice):

- `tests/unit/test_bash_relative_executable_resolution.py::test_real_spawn_relative_resolves_against_parent_cwd_absolute_does_not`
  — failed in both of night 4's full runs, 3/3 pass alone in ~0.3 s. The
  review of night 4 flaked it twice more (2026-12-31, 3/3 pass alone each
  time: 0.36/0.28/0.28 s and 0.38/0.28/0.28 s): **four consecutive full
  runs** on this machine. The observed failure is `FileNotFoundError
  (WinError 2)` from `CreateProcess` on the relative spawn; the cause is
  not identified — the test's own copy-and-spawn is deterministic alone —
  so root-cause it before giving it a stable form, or record why it must
  stay a flake.

  > **Fixed 2026-12-31 on `feat/night-5`** (`a9813d7a`, at the owner's
  > direction): root-caused and given a stable form. `main()` sets
  > `NoDefaultCurrentDirectoryInExePath` with a bare `os.environ` write
  > and never restores it; under `--dist loadfile` a `main()`-calling
  > test runs earlier on the same worker in the full runs, the rule
  > leaks, and Windows stops resolving the relative executable against
  > the current folder — the exact `WinError 2`. A conftest isolation
  > fixture restores the session-start environment after every test, and
  > the test delenvs the rule so its premise holds whatever the session
  > started with. Red first: the named test failed with the exact
  > WinError 2 after a `main()`-calling test in the same process; the pin
  > test in `test_programs_of_the_project.py` reds `'1' == None` without
  > the fixture; the named test ran 3/3 alone after. The provider entry
  > in the third bullet below is closed by `e9da2891`: the mount race it
  > hit is the SM-2 flake, fixed in `answer_is_known`.
- `tests/e2e/test_tui_one_question.py::test_one_question_and_one_line[alt+n-Denied-size0]`
  (listed in the group below) — flaked again in the review of night 4's
  full run (2026-12-31), and **alone too**: 1 of 3 alone runs failed
  (7.49 s), 3 passes then a failure on a 4th diagnostic try — the same
  assertion each time: after "Done." is visible,
  `visible_text(app).count("Denied:")` is 0, so the one-line denial is
  not in the visible window (scrolled out or render lag). Not a
  parallel-only artifact: when its turn comes, wait on the event the
  denial renders, not the clock. `tests/e2e/` is the other agent's
  window.
- `tests/e2e/test_tui_served_model.py::test_the_saved_model_is_there_nothing_happens`
  and `tests/unit/test_provider_settings_retry.py::test_connect_dialog_keeps_draft_until_saved[True]`
  and `tests/e2e/test_tui_one_question.py::test_one_question_and_one_line[alt+n-Denied-size0]`
  — flaked in one of night 4's full runs, passed in the next. The
  served-model test flaked again 2026-12-31 in `feat/night-5`'s review
  full run (`assert server.hits == 1` saw `0`: the check's done flag
  defaults to False until the app's mount schedules it, so the wait can
  observe "done" around the mount/pool-worker race); 3/3 pass alone.
  None of the branch's commits touch the test's path: it never calls
  `write_file`, `answer_is_known` only guards the provider status
  widgets, and the exe-path fixture only affects Windows name-based
  program resolution.  The `[False]` param failed in fullrun8
  (2027-01-01): `assert {} == {'selected_model_provider': 'previous'}`
  — the retry-state dict empty, stderr `atomic_write_json: private
  atomic write failed`.  Alone ×3: 3/3 pass — same parallel-only
  family; the `[False]` param joins the list.
- `tests/e2e/test_tui_update_note.py::test_the_start_page_says_it` —
  both params failed in fullrun9 (2027-01-01, under bench load):
  `_wait_until` (line 23) saw `asked == []` within its 25 s timeout —
  the start page never rendered its update note.  The test never calls
  a model (it monkeypatches `_bridge_tools.update_words`); it is a
  pure start-page mount/render timing race.  Alone ×3 each param:
  3/3 + 3/3 — the parallel-only family under load; both params join
  the list.  `tests/e2e/` is the other agent's window.
- `tests/e2e/test_tui_every_option.py::test_the_context_limit_reaches_the_agent_and_the_window`
  — flaked in night 4's final full run at the 5 s wait for the settings
  screen to close after Save; 3/3 pass alone (~14 s). Flaked again
  2026-12-31 in `feat/night-5`'s N2 full run (the reopened settings
  screen showed `0` instead of `16000` after the first save had
  persisted); 3/3 pass alone. The N2 commit does not touch the test's
  save path: `UserPrefs.save` writes through `atomic_write_json`, not
  `write_file`.
- The two recorded CPU-contention tests:
  `test_display_settings_failure_keeps_dialog_open` and
  `test_hello_creates_no_project_and_asks_nothing`. The latter flaked
  again 2026-12-31 in `feat/night-5`'s fifth full run (after FA26-80,
  TUI-9 and FA26-86): failed in parallel, 3/3 pass alone.
- `tests/e2e/test_tui_message_during_work.py::test_a_message_during_the_last_call_is_the_next_prompt`
  — flaked in `feat/night-5`'s fifth full run (2026-12-31): the first
  scripted answer did not reach the fake server within the 20 s wait
  (`len(server.turns) > before` stayed false; a transient network retry
  is visible in the captured stderr). Not in the earlier lists: a
  parallel-only failure. 3/3 pass alone (~7 s each). The fifth full
  run's other failure is the CPU-contention test above; both results
  are recorded per the rule.
- `tests/unit/test_setup_question_gates.py::test_the_second_message_is_not_asked_again`
  — flaked in `feat/night-5`'s sixth full run (2027-01-01): the TUI
  status ticker (`_app_status_handlers_mixin.py:601`) raised
  `NoMatches: No nodes match '#sb_provider'` — it fired before the
  provider widget mounted (or after its screen left). Passed in the
  fifth full run and 3/3 pass alone; both results recorded per the rule.
  The run differed from the fifth in one environmental way: the Basalt
  server was up (8081), so the app's provider state — and the tick's
  `"not connected"` branch — was live. The stable-form fix (wait on the
  mount event, not the clock) sits in `tui/`, the other agent's window.
- fullrun7 (2027-01-01, `python scripts/gates.py pytest` at `1ed0a5be`, run
  in parallel with the SM-3 rerun): 5 failed, 8757 passed, 96 skipped
  (54:31).  Three of the five are one environment fault, not code:
  `Scripts/ruff.exe` — what `python -m ruff` resolves to — had been
  replaced out-of-band with 0.14.10 at 02:23 (40.5 MB) while the first
  bench run was in flight; the pip RECORD still says 0.12.0 at 33.8 MB and
  the dist-info is untouched.  So the pin test saw `v0.12.0 != v0.14.10`
  and the two lint tests ran the wrong version.  Fixed with
  `pip install --force-reinstall --no-deps ruff==0.12.0`; the RECORD
  sha256 matches byte for byte and all three pass.  The replacing command
  is unrecoverable — the first run's 4497 CA r3 journal was overwritten in
  the vault by the rerun's same-name workspace, and no orphan tar holds
  it.  Neither the rerun's cells nor fullrun7 itself reproduced it, so
  `Scripts/ruff.exe`'s mtime is the recurrence watch.
- The two e2e failures (`test_tui_update_note.py::test_the_start_page_says_it`,
  both params) are load flakes: `asked == []` inside the 25 s wait while the
  bench and the gate shared the machine.  3/3 pass alone, three runs in a
  row (6/6).
- **The replacement command, recovered (2027-01-01 evening).**  The second
  out-of-band replacement (09:52:30, mid-rerun) broke the final full run's
  three ruff tests (`test_precommit_config_pinned` saw `v0.12.0 !=
  v0.14.10`; the two lint tests ran 0.14.10's arrow-style default output,
  which `_parse_ruff_output` — a concise-format parser — silently
  discarded, so findings vanished and status flipped ok).  The culprit was
  in the rerun journal backup all along: the pr14987 agent itself ran
  `uv pip install --python C:/Users/Kasutaja/AppData/Local/Programs/Python/Python311/python.exe
  ruff==0.14.10 --offline` — the agent conforms to the target repo's lint
  requirements and targets the system interpreter directly.  Both
  replacements happened mid-bench because the pr14987 cell ran in both
  benches; the drift is inherent to running that cell, not a mystery
  process.  Fixed again with `pip install ruff==0.12.0` (RECORD sha256
  verified byte for byte, 33,832,448 bytes; the three tests green, the
  lint gates green on 0.12.0).  **Consequence: the running GLM bench
  re-breaks the system ruff when its pr14987 cell runs** — restore 0.12.0
  after the bench, and treat every pr14987 cell as a recurrence-watch
  event.  The bench's own condition is unaffected: the workspace venv
  carries ruff 0.14.10 via BASE_VENV_EXTRA_PKGS regardless.
- `tests/e2e/test_tui_every_option.py::test_no_option_without_an_effect`
  — failed in the 2027-01-01 final full run (the ruff-drift era), 3/3
  pass alone under the restored 0.12.0.  A parallel-only failure; it is
  not in the earlier lists.  The rerun (fullrun8, 2027-01-01) passed
  it — fullrun8's single failure was the `[False]` param above — so
  the parallel-only ruling stands.
  (`test_tui_system_e2e`'s failure in the same run was real, not a
  flake — 0/3 alone — and is the nudge turn-economy fix above.)
- **The capture lesson — mechanism found (2027-01-01).**  The count
  line (`N failed, N passed`) was missing from fullrun2/3/4/5/6/8.
  The first reading blamed the `| tee | tail` pipe, but fullrun8 (direct
  redirect, no pipe) lost it too.  The true mechanism: `pytest.ini` sets
  `addopts = -q` and the run commands passed `-q` as well — the
  resulting `-q -q` makes pytest omit the final count line (the short
  test summary and FAILED lines survive, so the failure lists are still
  complete).  fullrun7 carried the line because `scripts/gates.py`
  passes `-o addopts=` (clearing the ini addopts) with one `-q`;
  verified by re-running a small suite with `-o addopts=` (count line
  back).  fullrun8's verdict: 1 failure —
  `test_connect_dialog_keeps_draft_until_saved[False]`, alone ×3 3/3
  (flake, recorded above); zero other F/E.  The canonical verdict run
  is `python scripts/gates.py pytest`: authoritative scope (the five
  offline suites incl. integration_real), CI-parity timeout, count
  line intact.  fullrun9's verdict (2027-01-01): 3 failed, 8807
  passed, 96 skipped, 43 deselected in 53:14.  Two are
  `test_tui_update_note` params (3/3 each alone — the family above);
  the third is the restart artifact below.
- **fullrun9's third failure — the test encoded a restart artifact
  (2027-01-01).**
  `tests/integration_real/test_tool_chain_integration.py::
  test_behavioral_failure_drives_repair_and_evidence` saw `'implement'`
  where it expected `'repair'` at index 3 of the phase list.  Not a
  flake: reproduces alone, and bisects cleanly — passes at `ceea9ce7`,
  fails from `ec1c0fb9`.  The mechanism, probed in both revisions
  (spies on `entry_phase`, `accept_or_ask`, the nudge append):
  pre-fix the nudge rejection (`repo_test_check_sent`) fell through the
  keep-going tuple and failed the run — the orchestrator marked it
  `recovering` and re-entered the loop, and `entry_phase` labelled that
  restart `'repair'` (quality_phase.py, `run.status == "recovering"`).
  The expected `'repair'` was a restart artifact, not a failure-driven
  repair: the scripted scenario never observes a pytest failure (inline
  verification is a syntax check).  Post-fix (`ec1c0fb9`) the nudge
  rides the append-only continue path — one run, no restart, the
  keep-going turn keeps the ordinary phase card.  The expectation is
  corrected to `["scope", "implement", "review", "implement",
  "implement", "review"]` with the mechanism written down; the other
  assertions (completed, VALUE = 2, quality-report tests check
  passed) were verified unchanged at HEAD before the edit.  41 tests
  green across the file's net (the file itself, engineering_lifecycle,
  tool_results_for_the_model, repo_test_check, repo_test_check_loop).
  Test-first note: the named test failed for the right reason; the
  code was right and the expectation was wrong — the fix is the
  expectation, not the loop.

- `tests/e2e/test_tui_update_note.py::test_the_start_page_says_it`
  (both parameters) — failed in **both** 2027-01-02 full runs (the
  01:20 run: 3 failed / 8813 passed; the 02:06 confirmation rerun:
  2 failed / 8814 passed — the +1 is the dead-code baseline fix,
  commit `40d02b00`) with the **identical stderr** ("Provider
  unavailable: No adapter selected — no active provider found");
  **3/3 pass alone** (5.32 / 5.12 / 5.11 s, two tests per run, both
  results recorded per the rule). The identical stderr across two
  runs points at a shared-state mechanism under `-n auto` (provider
  discovery failing when the app starts under parallel load), not
  random contention — root-cause it in `tests/e2e/` / `tui/` (the
  other agent's window); recorded, not fixed here.
  **Refined 2027-01-02 (the definitive post-AU-10 run,
  `full_run_au10b`).**  The same two parameters failed again — 2 failed
  / 8902 passed — this time under the **serial** canonical gate
  invocation (`scripts/gates.py pytest`, no `-n auto`), so parallel
  load alone does not explain the family.  The identical stderr is
  **not** the discriminator: "Provider unavailable: No adapter selected
  — no active provider found" also appears in the stderr of alone runs
  that pass (a `-s` run showed it once per param; the matching run was
  2 passed).  The failure-specific signal is `asked == []` — the start
  page never rendered the update note inside the 25 s wait.  Alone 3/3
  (5.38 / 5.18 / 5.21 s, two tests per run, both results recorded per
  the rule).  The e2e-only serial rerun (gate invocation, `tests/e2e` scope)
  landed: **491 passed, 11 skipped, 18 deselected in 29:03 — zero
  failures**, both update_note params green.  The discriminator is
  therefore **cross-suite in-process state**, not parallel load and
  not within-e2e ordering: the family fails when the e2e suite runs in
  a process that also ran earlier suites (the full 5-suite serial run;
  the `-n auto` runs, where one worker runs files from several suites
  in the same process) and passes when e2e runs alone — the rerun
  passed even under concurrent load, ruling load out.  Earlier suites
  leave in-process state (module singletons, cached config,
  provider-adapter registry or env) that keeps the start page from
  calling `update_words` (`asked == []`).  Root-cause in `tests/e2e/` /
  `tui/` (the other agent's window); recorded, not fixed here.

Give the timing-sensitive waits a stable form (wait on the event, not the
clock) or record why each must stay a flake. Most are in `tests/e2e/` and
`tui/` — the other agent's window. (N1's test is a race, not a flake; it is
not in this list.)

## N5 — Official benches with the local Qwen (owner direction, 2027-01-01)

Owner direction: "Try some of the official benches with local qwen."

- **Environment assessment first.** No docker, no WSL distribution
  (`wsl -l -v`: none installed), no g++/clang/cl, no go/rustc/java;
  Node v20.19.6, npm 10.8.2, Python 3.11.9, uv 0.9.21 present. The
  Docker-based official harnesses (SWE-bench family, Multi-SWE-bench,
  SWE-bench-Live) need a WSL distribution + Docker — an owner
  decision. The one official bench runnable natively on this host is
  **Aider Polyglot**: official tasks, official harness, official
  scoring, no Docker.
- **Setup — all official components.** Shallow sparse clone of the
  aider repo (`benchmark/` only): the official runner
  `benchmark/benchmark.py` plus the per-language test scripts, run
  from inside the repo as the official README requires (the runner
  stamps the repo commit hash and refuses a non-repo cwd). The
  official exercise dataset `Aider-AI/polyglot-benchmark` cloned to
  `tmp.benchmarks/polyglot-benchmark` (layout
  `<lang>/exercises/practice/<exercise>`). A dedicated venv
  (`aider-bench-venv`) with `aider-chat==0.86.2` (the leaderboard
  version series) plus the harness dependencies (lox, prompts,
  pandas, typer, importlib_resources, python-dotenv, rich, gitpython,
  tqdm, matplotlib, imgcat). Model:
  `openai/qwen4-35b-a3b-abliterated` through Basalt 8081 — the same
  local serve the CA bench cells use.
- **Protocol (official).** Two tries per exercise: a failing first
  run is retried with the test output appended, and the pass on the
  second try is the reported outcome (`tests_outcomes` in each
  `.aider.results.json`); `--edit-format diff`; random exercise
  order; the per-language test runner; 180 s test timeout. Reference
  points on the same harness (leaderboard): Qwen3 32B 40.0%,
  Qwen2.5-Coder-32B 16.4%.
- **Subset reality.** 34 python + 49 javascript practice exercises =
  83 of the 225; the remaining 142 need C++/Go/Rust/Java toolchains
  that are not on the host.
- **Recorded deviations.** (1) `AIDER_DOCKER=1`: native run instead
  of the container (the harness's own warning about unvetted code
  stands; no Docker on the host). (2) The shared `node_modules` for
  the javascript tests is built from the Dockerfile's exact install
  list, with `jest` pinned to 29.7.0 — the image install is
  unpinned, the pin matches the exercises' own `jest ^29.7.0`; the
  host Node v20.19.6 matches the Dockerfile's Node 20.x. (3) One
  env-gated line in `benchmark.py`'s `.js` TEST_COMMANDS entry
  (default `/aider/benchmark/npm-test.sh`, unchanged) plus
  `benchmark/npm_test_native.py`, the native mirror of the official
  script. The mirror exists because `subprocess.run(["bash", ...])`
  from the benchmark resolved `bash` to the System32 WSL launcher
  (no distribution installed → banner, exit 1) instead of Git's
  bash; the helper attaches the shared `node_modules` with a Windows
  junction (`cmd /c mklink /J`, no admin rights), performs the
  official `xtest(` → `test(` sed step, and runs `npm run test`.
- **Smoke tests (protocol verification, before any subset run).**
  Python `sgf-parsing`: `tests_outcomes [False, True]` — first try
  failed, second try solved, zero malformed responses, zero user
  asks: the two-try protocol functions. JavaScript: the first smoke
  recorded only the WSL banner (the resolution trap above) → the
  helper fix → `parallel-letter-frequency` `[True]`, solved on the
  first try, 37.9 s/case.
- **Runs.** `local-qwen-abliterated-python` (34 exercises, started
  23:44, threads 2) and `local-qwen-abliterated-js` (49 exercises,
  started ~23:53, threads 2), both against Basalt 8081 while the
  GLM faceoff's last OC cell was finishing.

- **Python subset — final (2027-01-02 00:17).** All 34 complete.
  Official summary: **pass rate 1 = 8.8% (3/34), pass rate 2 = 50.0%
  (17/34)** — the reported score is the second-try rate; the retry
  with test output rescued 14 exercises. Well-formed 94.1%; 2
  malformed responses; 0 user asks; 0 syntax/indentation errors; 1
  test timeout; 110.8 s/case; aider 0.86.3.dev, harness commit
  5dc9490. Run directory
  `tmp.benchmarks/2027-01-01-23-44-04--local-qwen-abliterated-python`.
  Reference points on the same harness (official leaderboard, last
  updated 2025-11-20, full 225-exercise polyglot — no per-language
  split is published, so the subset comparison carries subset bias
  and is directional only): Qwen3 32B 40.0% (pass rate 1 14.2,
  well-formed 83.6%, 50 malformed, 12 exhausted contexts),
  Qwen2.5-Coder-32B 16.4%, gemini-2.5-flash 44.0%, gpt-oss-120b
  41.8%. The local model's 50.0% on the python-only subset sits
  above those full-polyglot numbers; the two facts worth keeping are
  the retry amplification (8.8 → 50.0, ×5.7, versus Qwen3 32B's
  14.2 → 40.0, ×2.8) and the cleaner format compliance (94.1%
  well-formed, 2 malformed, 0 exhausted, versus Qwen3 32B's
  83.6%/50/12).

- **JS subset — final (2027-01-02 00:52).** All 49 complete. Official
  summary: **pass rate 1 = 12.2% (6/49), pass rate 2 = 55.1% (27/49)**;
  well-formed 98.0%; 1 malformed response; 2 user asks; 0 syntax/
  indentation errors; 0 test timeouts; 99.1 s/case; the artifact
  carries `commit_hash: 5dc9490-dirty` — the recorded runner deviation
  is honest in the artifact itself. Run directory
  `tmp.benchmarks/2027-01-01-23-52-23--local-qwen-abliterated-js`.

- **Combined subset scorecard.** 83 of the 225 exercises (python 34 +
  javascript 49): **44 passed on the official second-try protocol
  (53.0%)**; first-try 9/83 (10.8%). The retry amplification is the
  dominant mechanism for this model class (python ×5.7, javascript
  ×4.5, versus Qwen3 32B's ×2.8 on the full polyglot). Format
  compliance is clean on both subsets (94.1%/98.0% well-formed; 3
  malformed responses total across 83; 0 exhausted contexts — versus
  the Qwen3 32B leaderboard row's 83.6%/50/12). The 50.0%/55.1%
  subset numbers sit above the official full-polyglot reference
  points with the subset bias stated in the python bullet; the
  javascript subset outscoring the python subset is itself a finding
  (the model's diff-format compliance is cleaner on the jest
  harness, 2 user asks across 49 exercises).

## What is not a ticket

- The D2 lifetime regression: found by the full run, fixed on
  `feat/night-4` (`4502f598`), pinned by
  `tests/unit/test_authored_content_credit.py::test_write_knowledge_outlives_one_message`.
  Nothing to send.
- The TASKLIST statuses: set by the review of night 4, not by this file.

## Owner decisions, 2027-01-02 (night-shift continuation)

- **Model switch**: "Syick to qwen35b now, the small models will br
  postponed." Basalt 8081 verified via `/v1/models`: serves
  `qwen4-35b-a3b-abliterated` (loaded, 300k ctx). Consequences: SM-3's
  qwen3.5-9b / gemma-12b cells and SM-8's 9B/12B tuning are postponed
  (decision (l) resolved); the served model for any future bench is the
  35B above.
- **Playwright MCP support requested** ("I want playwright mcp support"):
  the catalog's `browser` preset (`npx -y @playwright/mcp`, stdio,
  workspace scope) is the entry point — MCP-6's first real server.
  Constraint from the owner in the same breath: **CodingAgent must still
  have web search capability** — the Playwright-MCP work may not drop or
  shadow `web_search` (TG-7's deprecated-path risk is now load-bearing).
- AU chain resumed on this shift: AU-2 implemented and closed (TASKLIST);
  the next ticket is AU-3 (the optional import seam).

## AU-3 — the optional import seam (closed 2027-01-02)

`manage_todo`'s ticket vocabulary is now plugin-gated, at the config level:

- **The seam** (`src/tools/_todo_tickets.py`): `ticket_schema_module()`
  checks the `plugin_tools` config — the same key `build_registry` loads
  plugins through, so one config decides both — and returns the plugin
  schema module, or `None` for plain-string-only mode. The plugin import
  is function-level (a broken plugin degrades to plain mode instead of
  raising; at call time `src.tools` is fully initialised, so the plugin's
  own `from src.tools import ...` cannot deadlock). An unreadable config
  fails closed to plain mode.
- **Why the seam lives in `_todo_tickets`, not `todo_tools`**: the ticket
  is written for `todo_tools.py`, but that module sits at its 815-LOC
  ratchet cap (`test_module_sizes.py`, caps only lower). The three seam
  functions (`ticket_schema_module` / `normalize_todo_step` /
  `assign_todo_ids`) join the schema helpers they serve; `todo_tools`
  swaps its two schema imports line-for-line — net-zero LOC, still 815.
- **Mode behaviour** (both pinned, `tests/unit/test_todo_tools_plugin_seam.py`,
  12 named tests, red-first): without the plugin, plain strings work —
  a JSON-looking string stays verbatim, because parsing it needs the
  plugin's repair vocabulary — and ticket dicts error with `plugin_tools`
  guidance; with the plugin, the full schema including the lenient
  double-encoded parse. Ledger shape is identical across modes (stable
  `T-###` ids, `depends_on`), so the mode difference is input vocabulary
  only.
- **Test-world migration**: the six test files feeding ticket dicts to
  `manage_todo` (test_todo_tools, test_todo_tickets, test_ticket_loop_driver,
  test_ticket_loop_checks_work, test_ticket_loop_splits_work,
  test_headless_stop) got an autouse `ticketing_plugin_enabled` fixture
  wrapping the real `config_loader.get` (other config keys keep their real
  values). 254 changed-area + invariant tests green; lint + both mypy
  gates green.
- **Deliberately deferred**: the AU-2 shim stays for the CLI consumers
  (`ticket_loop.py`, `ticket_plan.py` — `validate_ticket_schema`) until
  AU-4 (driver migration + CLI gate); the driver's planning prompt still
  teaches the ticket-dict vocabulary, so a production run without the
  plugin configured gets the correction loop on dict planning — the CLI
  gate on plugin-loaded is AU-4's slice.

## AU-4 — driver migration + CLI gate (closed 2027-01-02)

The ticket-loop driver moved into the plugin; the CLI is a gated boundary:

- **The move**: `src/cli/ticket_loop.py` (798 LOC) →
  `src/plugins/ticketing/driver.py`.  The move's classic trap —
  `_repo_root()` computes the repo root from `__file__`, and the plugin
  package sits one directory deeper — caught and pinned
  (`parents[2]` → `parents[3]`, test asserts `src/main.py` resolves from
  the result).  The driver now imports only the public `src.tools`
  surface plus public CLI/core modules; the two stray `_load_todo_json`
  reads became `read_todo`, and `_planning_rejection`'s schema import
  comes from the plugin's own package.
- **The public read surface** (AU-4's "public `read_todo(workdir)`"):
  `read_todo` (best-effort), `load_todo_json_strict`, `read_goal_sidecar`,
  the four `TODO_ARTIFACT_*` statuses and `manage_todo` are exported from
  `src.tools` (with `__all__`).  `read_todo` lives in `_todo_tickets`
  (todo_tools sits at its 815-LOC cap) and wraps `_load_todo_json`
  through the existing lazy-import cycle.
- **The gate**: `src/cli/ticket_loop.py` is now the dispatch boundary —
  `ticketing_plugin_enabled()` (the AU-3 config-level check, named for
  the caller) decides: without the plugin, guidance + exit 1; with it,
  the driver runs as before.  The gate re-exports the historical import
  paths (including `ticket_loop.os` and the private test hooks) so
  callers and tests keep working, and forwards kwargs (`spawn_fn`) to
  the driver.  One config decides both the tool vocabulary (AU-3) and
  the driver (AU-4).
- **The rule, pinned**: AU-1's contract ("a plugin imports the public
  `src.tools` surface, never another subsystem's underscore modules —
  AU-4 pins this rule for the driver migration") is now an AST walk in
  `tests/unit/test_ticket_loop_driver_migration.py`: no `src.*` import
  path with an underscore segment, no underscore name pulled from a
  public module.  The walk found two stragglers during the migration
  itself (the `_read_goal` sidecar import and a missed `_load_todo_json`
  read) — the pin earns its keep on the first run.
- **Deferrals that moved**: the inherited S603/S607 scoped-ruff
  deferral followed the file (`src/cli/ticket_loop.py` →
  `src/plugins/ticketing/driver.py`) — a deliberate two-file edit
  (pyproject + the frozen pin in test_quality_gate_pins.py), per the
  DP-14 item 6 contract.
- **Records**: ARCHITECTURE.md's CLI section updated (component boundary
  changed); 241 changed-area + invariant tests green; lint + both mypy
  gates green.
- **Still open in the chain**: AU-6 (evidence-driven closure — plugin
  `evidence.py`; the driver rejects closure without an artifact) is the
  next ticket and builds on this surface.

## AU-6 — evidence-driven closure (closed 2027-01-02)

The plan's P2/P4 principle ("a ticket is done only when its verify
commands pass AND an evidence artifact exists; done is a claim backed by
evidence, not a model assertion") is now enforced:

- **The module**: `src/plugins/ticketing/evidence.py` — self-contained
  (stdlib only, offline).  `closure_error(workdir, step)` validates the
  declared `evidence` path at closure time (relative paths resolve
  against the workdir; a directory is not an artifact);
  `render_ticket_report` writes `docs/tickets/<ticket_id>-report.md`
  (what was done, the verify verdict, the evidence status) — re-rendered
  on every judged attempt so the report always reflects the latest
  verdict; `render_summary_report` writes `docs/tickets/summary.md` at
  run end, rendered before the completion check so both outcomes carry
  it.
- **Where the rejection lives**: the driver's decision function
  (`ticket_progress.judge_run`) calls the plugin module.  A ticket
  judged done while its declared evidence file is missing is rejected:
  `done=False` undoes the mark (the existing artifact write keeps
  "pending" — no separate un-mark step), the failure lands in the
  ledger, the retry prompt carries it, and the loop re-runs the ticket
  under the existing attempt budget.  This is the driver rejecting
  closure, with zero driver-LOC cost for the enforcement itself.
- **Declared-only enforcement** (design decision): the `evidence` field
  is a new optional scalar in the ticket schema; a ticket declaring no
  evidence closes as before, and its report says "not declared" instead
  of silently passing.  Rationale: the acceptance criteria's concrete
  failure mode is a ticket claiming done while its (declared) artifact
  is missing — that is caught exactly; the strict every-ticket reading
  would block every existing ledger with no migration path, and the
  planning-time norm that every ticket carries evidence is AU-7's
  intake slice (its prompt and validation own it).  Zero churn to the
  existing test suite followed from this (their tickets declare no
  evidence).
- **The vocabulary**: `_TICKET_SCHEMA` (the planning prompt) teaches the
  `evidence` field; the ticket-run prompt instructs the model to write
  the artifact before marking done (extending the existing "never
  fabricate evidence" rule in place).
- **Budget note**: the driver is at 798/800 LOC — zero headroom; the
  next driver addition must split something out (the module-size
  ratchet only lowers).
- **Records**: 247 changed-area + invariant tests green; 6 named tests
  in `tests/unit/test_ticketing_evidence.py` red-first; lint + both mypy
  gates green.  TASKLIST AU-6 closed.

## AU-7 — project-agnostic goal intake + planning (closed 2027-01-02)

The planning prompt is now domain-agnostic and lives in the plugin
(AU-7; the plan's intake contract: read supplied materials first,
self-determine the toolchain from goal + materials, quality-first
criteria, no mid-run questions):

- **The module**: `src/plugins/ticketing/planning.py` owns the
  planning-prompt vocabulary: `TICKET_SCHEMA` (moved from the driver's
  `_TICKET_SCHEMA`, now a public name — the split prompt consumes it
  through the plugin), `PLANNING_PROMPT_RULES` (the new domain-agnostic
  rules), and `build_planning_prompt` (moved from the driver; the
  rejection-correction path is preserved verbatim).
- **Where the old rules went**: the driver's planning prompt used
  `ticket_plan.PLANNING_RULES` (the split-vocabulary rules); the new
  `PLANNING_PROMPT_RULES` carries every phrase the existing
  driver/split tests pin ("look at the project", "Do not split a single
  fix", "must fail now") plus the intake contract.  `ticket_plan.py`
  keeps its own `PLANNING_RULES` for `build_split_prompt` — re-splitting
  a too-big ticket is a different prompt with a different job, and the
  domain-agnosticism acceptance criterion scopes the planning prompt.
- **Identity pin**: the driver imports `build_planning_prompt`/
  `TICKET_SCHEMA` from the plugin and the `ticket_loop` shim re-exports
  the driver's names, so `ticket_loop.build_planning_prompt is
  planning.build_planning_prompt` — pinned by test (the historical
  import paths keep working).
- **Domain-agnosticism pinned** by a forbidden-vocabulary walk over the
  rendered prompt (no pytest/npm/cargo/jest/pip install/game
  engine/typescript/webpack); the goal + materials decide the
  toolchain, not the prompt.
- **Budget**: the move took the driver from 798 to 755 LOC — the
  AU-6 zero-headroom note is reversed; the ratchet stays green with
  room for the next addition.
- **Records**: 9 named tests in `tests/unit/test_ticketing_planning.py`
  red-first (collection error against pre-implementation code — the
  module did not exist); 192 changed-area + invariant tests green;
  lint + both mypy gates green.  TASKLIST AU-7 closed.  The live half
  of the acceptance criteria (a QA-solution goal + docs and a game
  goal + spec actually producing the right tickets on qwen4) is the
  owner-gated AU-8 run, which AU-7 unblocks.

## Stash incident during AU-7 (resolved 2027-01-02)

A `git stash push -- <paths>` red-first check misfired on the untracked
`planning.py` and the follow-up `git stash pop` grabbed the stale
`stash@{0}` ("On main: local-win-pre-pull-2026-12-04") instead,
conflicting four files outside the ticket area (`AUDIT_2026-08-20.md`,
`src/tools/sandbox.py`, `tests/e2e/test_agent_scenarios.py`,
`tests/unit/test_sandbox.py`).  Verified the stale stash is superseded
before unwinding: HEAD's `src/tools/_sandbox_windows.py` carries the
Win32 Job Object code the stash added inline to `sandbox.py`; the
stashed e2e scenario file describes the pre-pull perception→analysis
pipeline; the audit file is a deleted historical doc.  All four
restored to HEAD; the stash entry is kept at `stash@{0}` (nothing
lost).  Red-first for AU-7 was then verified honestly by moving
`planning.py` aside: all 9 tests red at collection (module absent).

## MCP-6 Playwright slice — owner direction 2027-01-02

"I want playwright mcp support" + "And codong agent must still have web
search capability." Delivered on `feat/night-5`:

- **Support side (offline, pinned)**: `tests/unit/test_mcp_browser_support.py`
  — the catalog `browser` preset is the official Playwright MCP server
  (npm `@playwright/mcp` 0.0.88; catalog health checked ok 2027-01-02 with
  `scripts/check_mcp_catalog.py` — MCP-6 keeps only servers that pass);
  `mcp init browser` resolves the preset and renders the redacted plan;
  the add/remove round trip goes through the config surface.
- **The owner's constraint, pinned at the mechanism**: the registry rejects
  a plugin/MCP registration colliding with a builtin name (TASK-03/M-H7),
  so no MCP server can shadow `web_search`; the permission pin
  (`test_network_tool_permissions.py`) is unchanged. Web search stays.
- **Live side**: `tests/integration/test_mcp_servers_people_use.py`
  (MCP-6's named file; `integration` + the new `network` marker,
  skip-guarded on npx/registry) completes the real handshake through the
  production `McpStdioClient`: initialize + tools/list — 25 tools, the
  core three asserted. Passes in 5.3 s on a warm npx cache.
- **Production bug found and fixed** (MCP-6's "write down what failed" —
  fixed in the same commit): `McpStdioClient` scrubbed the spawn env to a
  whitelist missing the Windows node toolchain base — npm received the
  unexpanded `${APPDATA}` placeholder of its default config path and the
  server died before initialize (measured with an env-variant probe:
  whitelist-only dead with `lstat '...\${APPDATA}' enoent`; +profile set
  OK). `_SAFE_ENV_KEYS` lifted to module level and extended with
  APPDATA/LOCALAPPDATA/USERPROFILE/PROGRAMDATA/ALLUSERSPROFILE/PUBLIC/
  COMSPEC/PATHEXT — paths and metadata only, so SPEC-03 (no secret values
  to untrusted servers) is intact; pinned by `TestSafeEnvWhitelist`
  (red first).
- **Not done, owner-gated**: the one-real-task-on-qwen4 agent run per
  server (SM rules — the owner starts it) and MCP-6's remaining servers
  (GitHub, Context7, Blender, a database, Jenkins or Atlassian).

## SM-5 — numbered-requirement completion audit (closed 2027-01-02)

The 4497 false-success family (CA completed ×3 on f2p 0/3 — the
outcome-shape requirement never produced while the agent's mirror tests
carried the receipt) now has its contract-level fix, V1 of the
verifier-improvement plan (analysis 2027-01-02 §4; TG-34 owner decision
2026-12-25, option (c)):

- **The module**: `src/core/orchestration/graph/requirement_audit.py` —
  deterministic structural extraction only (no model calls).  Numbered
  (`1.`/`1)`) and bulleted (`-`/`*`) list items split deterministically;
  the numbered list wins when both are present; fewer than two items →
  the audit no-ops (the trap: "without a clear numbered list, do
  nothing").  File surfaces ride the existing `_FILENAME_TOKEN_RE` +
  `_KNOWN_FILE_EXTENSIONS` whitelist (O-C3: `self.cache`, `os.environ`
  never flagged); `<task_background>` is stripped before extraction (a
  background mention is not a requirement).
- **The judgment**: an item is open when none of its files were modified
  AND at least one of its files exists on disk — the never-created case
  stays `missing_named_deliverable`'s (the audit runs after it inside
  `evaluate_completion_contract`; the ordering is pinned by test).
  Symbol-only surfaces are recorded as a v2 follow-up
  (`symbol_only_requirements` evidence), never a block.  Behavioral
  satisfaction stays with the verifier.
- **The rollout** (the SM-5 first step): log-only by default — open
  items land on the success evidence as `open_numbered_requirements`
  and never block.  The hard block ships behind
  `CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1`, after the dev-set
  false-alarm check (the TG-34 benchmark replay — owner-gated; SM rules
  say no benchmark without the owner).
- **The error code**: `numbered_requirement_unaddressed`, naming item +
  file in the failure reason (TG-34), registered in
  `_TRANSIENT_CONTRACT_ERRORS`, `goes_on.WORDS` (plain words for the
  window) and the frontier nudge retry list — recoverable through the
  existing budgets, per the design.
- **Ratchet note**: `frontier_loop_node.py` sits at exactly 600/600
  (the node-file ceiling); the nudge-list registration was made
  line-neutral to stay green.  The ratchet only lowers.
- **Records**: 12 named tests in
  `tests/unit/test_requirement_completion_audit.py` red-first (module
  absent at collection); 232 changed-area + invariant tests green;
  lint + both mypy gates green (one arg-type fix: `Collection` not
  `Sequence` — the audit does membership only).  TASKLIST SM-5 closed.
  Still open under TG-34: option (b) phase-card wording, the benchmark
  replay measuring the false-positive rate before the hard block, and
  the symbol-only v2 follow-up.

## SM-7 — write less output (closed 2027-01-02)

Measured first on the SM-3 rerun data, as the card requires
(`docs/measurements/2027-01-02-sm7-output-split.md` — the numbers):

- **The split** (22 of 25 CA cells with traces, 555,832 output
  tokens): full-file writes 4.0%, edits 4.7%, other tool args 4.9%,
  **prose+reasoning residual 86.3%**.  The residual cannot be split
  further in these artifacts (no Basalt log for the rerun window;
  `per_call_cache` is prompt-side only; `session.db` messages hold
  session-boundary only), but per-turn arithmetic (~725 output
  tokens/turn vs ~100 tokens/turn of arguments) says reasoning
  dominates.
- **The ratio**: CA mean 26,115 vs OC 11,367 output tokens ≈ 2.3× —
  improved from the 5.7× of the schema-3 era; the schema-3 attribution
  ("full-file write payloads and prose") no longer holds.
- **The change** (the card's "work only on the largest part", one at a
  time): the final report — `operational.md` (the MEDIUM-tier role the
  bench model receives; qwen4-35b classifies MEDIUM and takes the base
  role) Completion section now caps the final answer at eight lines,
  replacing the soft "reply concisely" sentence; the duplicated "say in
  your answer what you ran" goes with the cap owning it.  421 → 418
  words (word-for-word; MEDIUM has no TG-23 ceiling pin — the ratchet
  covers compact/small/frontier only — and the role/prompt batch stays
  green).
- **Not done, recorded as next levers**: the reasoning share (thinking
  budget — FA26-30/SM-8, owner decides); the write/edit-hint candidates
  (measured smallest parts); the frontier role variant (later ticket);
  the effect measurement on a dev-set run (owner-gated benchmark).
- **Records**: 4 named tests in `tests/unit/test_sm7_output_discipline.py`
  (3 red-first; the word-ratchet pin is green by baseline definition);
  85 role/prompt tests + 79 invariant tests green; lint + both mypy
  gates green.  TASKLIST SM-7 closed.

## AU-9 — no-change completion classification (closed 2027-01-02)

The F-1 replay (E2E 2026-12-23): a ticket whose acceptance criteria were
already met by existing artifacts settled `status=failed` /
`outcome=blocked` / `settlement=rolled_back` although the model correctly
concluded "already done" and checked the step.  The mechanism, traced
through the live tree: the contract's O-C4 evidence check rejected the
already-satisfied declaration (`unverified_mutation_missing` — the last
tool call was a shell command), the nudges ran out, the exit settled
failed, and finalize rolled back the open snapshot the step check itself
had opened (`begin_step_transaction` fires on any `_MODIFYING_TOOL_NAMES`
call, `manage_todo` included) — while the driver's artifact-based
judgment correctly marked the ticket done.  The child's rc/receipt lied.

The fix (the card: settle `completed` with evidence; classify upstream,
never weaken fail-closed):

- `completion_contract.py`: when nothing was modified and every named
  deliverable already exists on disk (`_find_missing_deliverables` empty,
  computed once with the existing missing-hint block), the O-C4 failure
  path accepts the declaration and falls through the remaining checks
  (REM-02, SM-5 audit, debt — all still apply).  The acceptance records
  `already_satisfied_by_existing_artifacts` on the verdict evidence.  A
  never-created file keeps the missing-hint rejection; an unnamed task,
  a missing working dir, a text-only answer, and unpaid debt all still
  reject — the pins are in the test file.
- `frontier_completion.py`: the accept return carries the verdict
  evidence as `completion_evidence` (587/600 — under the node cap).
- `task_receipt.py`: a `success` receipt with no other evidence and an
  `already_satisfied_by_existing_artifacts` payload carries an
  `existing_artifacts` evidence item — the settlement says why a
  zero-change run is complete instead of reading like an empty success.

With the contract accepting, the existing machinery settles honestly
without further changes: the exit classifies `completed/complete` (the
declared-completion branch), finalize's `untouched` path commits the
empty snapshot to `no_open_snapshot`, `_derive_run_status` reports
completed, and the receipt classifies `success` — all three layers are
pinned in the test file.  The driver's judgment is untouched (the card:
it stays regardless).

- **Records**: 10 named tests in `tests/unit/test_au9_no_change_completion.py`
  (6 red-first: contract accept, evidence on both call orders, entry-point
  accept, debt-still-blocks, exit/status, receipt; 4 fail-closed pins
  green throughout); 211 changed-area + invariant tests green; lint +
  both mypy gates green; module sizes 561/800, 587/600, 776/800.
- **Owner-gated**: the live ticket-loop E2E (a ticket whose artifacts
  already exist does not consume a retry) needs the qwen4 provider and
  the no-benchmark-without-owner rule; the unit-level proxy (the child's
  first attempt settles `completed` with `outcome=success`) is pinned.
- **Recorded interaction (TG-34 territory)**: under
  `CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1`, an already-done run whose
  criteria bullets name existing-but-unmodified files can still be
  blocked by the SM-5 audit's open items — the audit's hard-block
  false-alarm check on the dev set decides that wording; the default
  log-only path (the F-1 shape) is fixed by this ticket.

## AU-10 — tier-differentiated grill + churn-away contract (closed 2027-01-02)

**Delivered** on `feat/night-5` (owner decision 2026-12-25; Phase B lands
first per owner ordering). The grill is now a three-part contract:

1. **`requirements_grill` skill** (`src/config/agent-brain/skills/`): the
   full grill discipline — CONTRA-filtered behavior-changing questions one
   at a time with recommended answers (interactive); unattended mode
   pre-answers every qualifying question into documented assumptions (the
   ticket `assumptions` field + `acceptance_criteria`/`verify`), records
   each decision in `.codingAgent/decisions.json`, and churns away on small
   focused tickets with no mid-run stalls. Tier differentiation: SMALL
   exhaustive front-load, MEDIUM leaner verbal clarification (leanness
   preserved).
2. **Small-tier deterministic trigger** (TG-27 lesson — catalog-only
   under-fires on small tiers because the bundled catalog collapses to one
   line there): `select_grill_trigger` in `turn_state_reminder.py` detects
   multi-part task text (2+ numbered/bulleted list items, or 2+
   change-verb occurrences) and injects a compact, self-contained grill
   contract. It fires only on the SMALL tier and rides the trailing
   `<turn_state>` route (TG-9): never the system message, so the TG-23
   ceilings stay green (the ceilings-test tasks are single-focus and never
   fire anyway); the text is turn-invariant for FA26-F4 keep_sent_notes.
   Registered in `_STRUCTURAL_PROMPT_TAGS` so forged closers are escaped.
3. **Grill decision schema** (REDACTION-PINNED): `add_grill_decision` on
   the session store records question/answer/rationale/assumed-defaults/
   open-risks; every field is redacted at the sink before it reaches the DB
   or the sidecar. Storage: schema v6 — the `decisions` table gains a
   `details_json` column (new DDL + `_migrate_v6` PRAGMA-checked ALTER;
   version bumped 5→6; the four DP-6 version pins updated to v6 with the
   column pinned in the fresh-store and v4-migration tests). The legacy
   `decision` column carries the chosen answer, so `get_decisions`, the
   sidecar projection, and old readers stay backward-compatible
   (`test_legacy_decisions_keep_their_shape_after_grill_schema`). The JSONL
   export/import round-trips the five fields through the production facade
   (`test_grill_decision_jsonl_export_import_roundtrip`).

**Test-first**: 14 named tests in `tests/unit/test_au10_requirements_grill.py`
(red first — collection ImportError on the missing named surface; green
after implementation): trigger fires/no-ops/tier-gating/stability, TG-9
route pins (trigger in the trailing reminder, never msg[0]), decisions
schema + redaction pins (the raw `SECRET` fixture never reaches the
sidecar or the DB row), the v5→v6 migration path, the export/import
round-trip, skill front matter, and the unattended-never-asks contract
phrases. `submit_plan_for_review` stays reserved — grill output lands in
ticket `acceptance_criteria` + `verify` as the card requires.

**Gates**: 380 changed-area + invariant tests green; lint + both mypy
gates green; sizes context_builder 793/800, sqlite_session_store
858/875, collaborators 719/800. Gitleaks: the reused `SECRET` fixture
required the two-file edit (`.gitleaks.toml` path-and-shape entry +
frozen inventory pin) per the synthetic-secret rule.

**Recorded, not solved**: the live unattended grill E2E (a real qwen4 run
with a multi-part goal) stays owner-gated (AU-8 family — no benchmark or
provider run without the owner). The SM-5 audit interaction under the
hard block remains TG-34 territory (AU-9 recorded the same boundary).

**Full-run bookkeeping**: the definitive full-suite run started on
`20cc117e` was killed at 50% (AU-9 edits landed mid-run — mixed tree, the
AU-9 tests uncollected); the restart on `4d52ed2d` was killed at 4% (the
tree would not be stable until AU-10 lands). The definitive run restarts
after the AU-10 commit on the stable post-AU-10 tree.
The first post-AU-10 attempt (`full_run_au10.log`) was killed at 38% by
the harness's own 600 s background timeout (SIGTERM/143 — a harness
parameter, not a tree fault; the tree was stable at `c2f723f8`).  The
restart without a timeout (`full_run_au10b.log`) ran to natural
completion on the stable post-AU-10 tree: **2 failed, 8902 passed, 96
skipped, 43 deselected in 47:56** — both failures are the
`test_tui_update_note` parameters (the N4 flake entry; refined there
with the alone runs and the serial-run evidence).  No other failure.

## AU-11 — shim-consumer migration (closed 2027-01-02)

AU-2 kept a PEP 562 deprecation shim in `_todo_tickets` for the CLI
consumers "until AU-4 (driver migration + CLI gate)".  AU-4 closed; the
last remaining production consumer was `src/cli/ticket_plan.py`'s
`validate_ticket_schema` import (`ticket_loop.py` and `ticket_progress.py`
import native names only — the deferral note's ticket_loop mention was
already stale).  This slice closes the promise:

- `ticket_plan.py` imports `validate_ticket_schema` from
  `src.plugins.ticketing.schema` — the shim's own warning message
  ("import from the plugin surface instead").  Identity-preserving: the
  shim resolves to the same plugin function, so behavior is unchanged.
- The incidental shim import in `test_ticket_loop_driver.py`
  (`test_validate_ticket_schema_flags_missing_fields` — its subject is the
  validator, not the shim) migrates with it.
- The shim itself stays for its intended purpose (external/test
  consumers), still pinned by AU-2's `pytest.warns` identity/deprecation
  tests (`test_plugins_ticketing_schema.py`).

**Test-first**: `tests/unit/test_au11_shim_consumer_migration.py` (red
first — the warning-capture reload caught the DeprecationWarning and the
AST scan named `ticket_plan.py` as the sole offender; both green after
the swap).  The reload pin records *why* identity alone cannot
discriminate: the shim and the plugin surface resolve to the same object.
142 changed-area + invariant tests green (the whole shim/tooling family:
ticket-loop driver, plugin schema, todo tools, evidence, migration);
lint + both mypy gates green; ticket_plan.py 231 lines (800 cap).

## DP-10i — Oct 9 SPEC family revalidation (closed 2027-01-02)

With the FA26/SM/AU queue exhausted and the owner-decision list
waiting, the next offline ticket came from the crosswalk: the Oct 9
full audit `SPEC-01`–`SPEC-20` family — its oldest "remains required"
row, under DP-10, the highest-priority open row that is not
owner-gated.  The audit's own 2026-10-19 addendum ("all 20
specifications ... verified") was not accepted from the addendum alone
(authority rule).

**Verification**: every SPEC's mechanism checked against current
source, every cited test file checked for existence, and 35 pinning
files run as a focused gate — **364 passed / 7 skipped** (two runs;
the skips are macOS-only guards on this Windows host).  Dispositions:
13 fixed + pinned by current named tests; 4 fixed with current source
receipts (SPEC-02 SBPL moved to `_sandbox_macos.py`; SPEC-13
restructured into `repo_context.py`/`symbol_graph.py`; SPEC-17
instruction unification + `reload_provider_manager_sync`; SPEC-18
role wiring + user-prefs credentials); 3 stale-retired with their
subsystems (SPEC-11 batch/subagent removed in `4072c98e`; SPEC-15/16
server removed in `3207028` — `src/server/` holds only gitignored
`__pycache__`); two vector_store sub-items stale-retired (same
commit).  Residuals recorded: SPEC-02 `(allow default)` base (DP-10h,
DP-11 scope, unchanged) and the SPEC-18 end-to-end role-wiring named
test (source receipts cited).  Docs + verification slice — no
production code changed.

**Records**: the DP-10i evidence block, the DP-10 row, the crosswalk
Oct 9 row and the preamble are updated in TASKLIST.  The remaining
open crosswalk families (Nov 3 / Nov 9 audits, leftover Nov 16/28
HIGH/med/low, Dec 7 unsampled IDs) stay open under DP-10 for later
slices.

## DP-10j — Nov 3 / Nov 9 audit families revalidation (closed 2027-01-02)

With the Oct 9 family closed (DP-10i) and the e2e-rerun verdict recorded
(`2e7841fe`), the next DP-10 slice came from the crosswalk: the Nov 3 +
Nov 9 tools/TUI audits and consolidated remediation roadmaps — the next
"remains required" rows.  Six audit files (1118 lines); the Nov 9
roadmap's "Implemented & Verified in CI (Run `42895238948`)" status line
was not accepted as closure evidence (authority rule).

**Verification**: every roadmap item (`SPEC-P1.*`–`SPEC-P4.*` in both
roadmaps), every Nov 9 audit ID (`TOOL-C1/C2`, `TOOL-H1/H2`,
`TUI-C1/C2`, `TUI-H1/H2`) and the Nov 3 tools/TUI audit additions checked
against current source and tests; 38 pinning files run as a focused
gate — **245 passed / 7 skipped** (platform-conditional skips).
Dispositions: 31 mechanisms pinned (28 by existing current tests — the
Nov 3 audits cited *proposed* test names that the implementations
replaced, the same pattern as the Oct 9 family; 3 by new in-slice named
tests below), 4 fixed with current source receipts and recorded as
residuals (worktree rebind, role-tool fallback, undo surface superseded
by `_SlashUndoMixin`, revert safety partial), 2 scoped residuals (TS
end-to-end suite → DP-5; revert safety-branch → DP-9).  Prose-section
observations superseded/absorbed by later architecture (vector_store /
batch / subagent retirements, `analysis_node` restructure, the P1.4
replacement-decode fix).

**In-slice test-only fixes (3)**, per the DP-10e/h precedent (mechanism
carried an explicit source tag but no dedicated regression test):
1. SPEC-P2.4 denial-feedback routing (`# SPEC-P2.4` tag) →
   `test_denial_feedback_reaches_model_context_and_injection_buffer`
   (`test_approval_gate_event_binding.py`).
2. Dispatch running-loop protection (TASK-21 + fresh-pool branch) →
   `test_dispatch_awaitable_tool_preserves_running_thread_loop`
   (`test_registry_and_pipeline.py`).
3. TOOL-H1 bwrap mount isolation (`/opt`, `sys.prefix`/`base_prefix`,
   `--dir`-before-`--bind`) → `tests/unit/test_sandbox_bwrap_mounts.py`
   (3 pins; the ordering pin is POSIX-gated).

**Records**: the DP-10j evidence block, the DP-10 row, the crosswalk
Nov 3/Nov 9 rows and the preamble are updated in TASKLIST.  Test-only
slice — no production code changed.  The remaining open crosswalk
families (leftover Nov 16/28 HIGH/med/low, Dec 7 unsampled IDs) stay
open under DP-10 for later slices.

## Owner decisions, executed (2027-01-02 — "Do it" on the full bundle)

The owner ratified the complete pending bundle (SM-3 record §8.4/§9.5 +
the 2027-01-02 analysis §7) with "Do it".  The runs are owner-gated by
definition; the ratification is the gate.  Per-item dispositions:

- **(a) tqdm exclusion — RATIFIED as recommended** (analysis §8.4): the
  six tqdm `harness_error` runs leave the CA-vs-OC aggregate (zero
  signal, symmetric — neither harness was measured); the head-to-head
  stands over the 30 agent-participating runs per harness — CA mean
  0.600, 16/33 resolved; OC 0.476, 12/33; CA wins 4, ties 7, loses 0;
  the tqdm cell reports separately as a build-infrastructure metric.
  Scoped to the 2027-01-01 record; `3b1ee5a5` means the next bench
  measures tqdm properly.
- **(b) Clean third run — LAUNCHED** (= SM-9 started; the working
  order's "owner starts SM-9 when wanted" is this ratification).
  Command (launched 14:41:13 local, `a87b851f`, tree clean):
  `PYTHONIOENCODING=utf-8 PYTHONUTF8=1 python scripts/bench_real_issues.py
  --split development --repeats 3 --workdir-base
  .../real_issues_workspaces_clean3rd --output
  .../bench_qwen4_abliterated_dev_r3_clean3rd_results.json`.  Conditions:
  1200 s cap (the `fbc16d83` default — decision (e)); system ruff
  0.12.0 verified at launch (single ruff — the §8.3 split cannot recur
  at launch; the pr14987 cell's inherent mid-bench flip remains, N4
  rule: restore 0.12.0 after the bench).  The rerun's workspace tree
  stays intact under `real_issues_workspaces` (1.2 GB — the F6
  evidence); the new bench builds a fresh tree (disk 13 GB free,
  verified).  Preflight ok; first cell building at record time.
- **(c) Candidates 2/3 — the (b) bench is the measurement.**  The
  keep-rule (candidate 3, `457103a4`) is in every cell of the (b)
  bench; its 72-run record is the dev-set false-alarm check (≥3
  runs/task).  SM-5's hard-block gate (`CODINGAGENT_REQUIREMENT_AUDIT_BLOCK=1`)
  and TG-34's benchmark replay wait on its results.  Candidate 2
  (loop-dynamics window, SM-8 territory) stays deferred until the (b)
  data lands.
- **(d) SM-4 table extension — DONE**: the SM-4 §2 cause table gains
  the `1ed0a5be` rerun subsection (SM-4 labels over the analysis §2
  families; unassigned runs keep `unclear` per the trap rule; the F6
  re-attribution per (j) below).
- **(e) Bench condition — CONFIRMED**: 1200 s default cap; served
  model qwen4-35b-a3b-abliterated (Basalt 8081, verified loaded at
  launch).
- **(f) Guidance candidate — LANDED NOW as FA26-87** (owner direction
  2026-12-27 + this ratification): short atomic guidance the harness
  brings in step by step — first step the fixed bug-fix path
  (reproduce, cause, fix, check, clean up), one card per step, tested
  against the baseline before it ships; 100k context the smallest
  usable plan; the TG-23 SMALL ceiling (977 tok) stays green or is
  raised deliberately in the same change.  SM-6's off-by-default check
  (`07c1c5a7`) is the adjacent cheap F3 experiment (analysis §5 O1).
- **(g) WSL + Docker — IN PROGRESS**: `wsl --install -d Ubuntu` exit
  0; the appx (`CanonicalGroupLimited.Ubuntu 2604.1.75.0`) installed
  but the inbox-WSL distro list stays empty (inbox WSL — `wsl
  --version` unsupported); first-run registration attempted via the
  appx launcher.  Docker not installed (no docker on PATH; Docker
  Desktop via winget is the next step — elevation may be needed).
  Residual: the owner's interactive first-boot (UNIX user creation) if
  silent registration does not complete.
- **(h) V2–V5 ticketed — FA26-88** (V2 revert/mutation check),
  **FA26-89** (V3 shape-matched evidence), **FA26-90** (V4
  repo-visible-tests at finalize), **FA26-91** (V5 completion-claim
  binding).  V1 stays with SM-5/TG-34 (done; log-only pending the (b)
  false-alarm data).  The loop-dynamics measurement these checks feed
  is the (b) bench (c).
- **(i) O2–O4 ticketed — FA26-92** (O2 progress-aware exploration
  budget), **FA26-93** (O3 time-budget awareness), **FA26-94** (O4
  finalize hygiene).
- **(j) F6 re-grade — EXECUTED; HYPOTHESIS REFUTED AS STATED.**  The
  re-grade test named in analysis §2 F6 ran with the grading's exact
  invocation (workspace venv, `pytest testing/test_capture.py -v
  --tb=no -p no:cacheprovider`, cwd=workspace) under two conditions
  plus as-is reproductions of both clean runs:
  1. **Reproduction is exact** — all three original gradings reproduce
     offline: r1 f2p 0/5 + p2p 139/139; r2 f2p 2/5 + p2p 139/139;
     r3 f2p 2/5 + **p2p 138/139**; 174 outcomes in all three.  The
     grading layer is deterministic and faithful to the record.
  2. **Scratch-invariance** — as-is vs `scratch/` moved aside:
     identical outcome sets (empty diff on f2p and p2p).  The failing
     p2p test (`TestPerTestCapturing::test_parametrized_fixture_finalizer_keeps_indirect_user_alive`)
     fails with and without the scratch directory.
  3. **Mechanism** — `scratch*/conftest.py` sits beside `testing/`,
     not on the collection path of `testing/test_capture.py`; a
     sibling-directory conftest cannot alter the grading run.  The F6
     mechanism could not have fired at grading time either.
  4. **Re-attribution** — the regression is deterministic with the r3
     patch state: the agent's fix broke `keeps_indirect_user_alive`
     and its own verification never ran it.  The "dirty delta risks
     the grading collection" reading (O4's F6 link) is dead; the
     cell's lesson belongs to V4/FA26-90 (run the repo's visible tests
     at finalize) and the F1 verification-trust family.  The SM-4
     extension records it as a `broke_other` overlay on the cell's
     `gave_up`.
  Evidence: `%TEMP%/opencode/f6_regrade/` (regrade_a/b/run1/run2.txt,
  f6_verdict.txt, summary.txt; settlement script `f6_settle.py`
  beside them).
- **(k) Failing-cell run at 2400 s — QUEUED behind (b)**: the
  GLM-flash failing-cell condition (4497, pr14987, rich-3953 × both
  harnesses ×3) replays on qwen4 at the 2400 s cap when (b) completes;
  own workdir base; the tqdm fix measures tqdm properly there too.

**Bench-running discipline**: the (b) bench runs for hours; tonight's
commits are docs-only (records + tickets) — no `src/` changes until
(b) completes, per the working order's code-freeze intent for SM-9.
The open FA26 queue (incl. FA26-87–94) is worked after the bench.

### DP-10k executed (2027-01-02, during (b))

Self-directed queue item DP-10k (Nov 16 full-audit prose observations,
§5–§13, 47 items) revalidated item-by-item against current source.

- Method: all cited modules located first (11 MOVED by the graph /
  inference / context restructurings; subsystem retirements receipted
  at `32070289`, `4072c98e`, `4f467a9e`, `8b177f97`, `24e1c169`,
  `02c5a0f4`), then mechanisms verified in source and test pins
  swept. The §9.2/§9.4 caution from triage resolved cleanly: the JSONL
  store was unified into SQLite (`8b177f97` TASK-24) and `memory_tools`
  retired at `24e1c169` — superseded, not lost.
- Code surface: tests + docs only (code-freeze respected). Two named
  pins added in `tests/unit/test_canonical_graph.py`:
  `test_replan_required_flag_routes_like_recover` (§6.1 bounded
  replan routing incl. `use_replan=False` opt-out) and the
  cancelled-verification assertions inside `test_route_after_verify`
  (§6.2 cancelled outcome/status → finalize). Both green at pin time;
  focused suite 16 passed.
- Dispositions recorded in the DP-10k evidence block (TASKLIST):
  26 fixed, 10 stale-retired with deletion receipts, 5 superseded,
  6 partially fixed with recorded residuals, 6 other-agent TUI-window
  halves. Open residuals scoped under DP-10: §8.2 indexer trio,
  §8.3 unused graph queries, §6.3 batch-suspend alignment, §9.4 cwd
  log path, §11.2 status overrides, §12.2 overhead constant, §12.4
  governor calibration, §6.9 adapter edge cases, §10.2 grading
  details.
- Crosswalk corrected: the Nov 16/28 row and the DP-10 tracker row
  now carry the DP-10k disposition.
- Bench status at write time: (b) cell 1/3 completed
  (pytest-4497-runxfail-crash / codingagent run 1/3,
  `score=0.00 resolved=False outcome=completed_unresolved exit=0
  elapsed=734.92s`); run 2 in progress. Log healthy.

### DP-10l executed (2027-01-02, during (b))

Self-directed queue item DP-10l (Dec 7 orchestration/tools/prompts
audit, frozen on `df79080`) revalidated: its 28 ID-tagged critical
findings (§3 A + B: `R-C*`, `S-C*`, `M-C*`, `V-C*`, `O-C*`, `T-C*`,
`P-C*`).

- Method: every cited location re-located (several modules moved into
  `graph/` and `context/` subpackages since Dec 7), mechanisms
  verified in source, per-family test-pin sweep. The audit document
  stays frozen; dispositions live in the DP-10l evidence block.
- Dispositions: 26 of 28 fixed; 2 partially fixed with recorded
  residuals (P-C2 dynamic-extras schema-prefix shift; P-C3
  `messages[1]` bootstrap drop leg unverified). Nothing
  stale-retired — every finding targeted a still-existing subsystem.
  The audit's un-IDed prose sections (§4–§13) were not revalidated in
  this slice and remain open under DP-10.
- Code surface: docs only (no test or `src/` changes needed — the pin
  sweep confirmed existing named-test coverage per family). New
  crosswalk section "December 7 audit" added; DP-10 tracker row
  updated.
- Gates: TASKLIST doc tests + invariants re-run at commit (see below).

### DP-10m executed (2027-01-02, during (b))

Self-directed queue item DP-10m: the Dec 7 audit's remaining
ID-tagged findings — §4 deep red-team families (40 IDs), §5
capability cross-references (7), §6 `O-*`/`O-M*` (11), §7 `T-*` (9),
§8–§13 `P-*` remainder (11) — 71 IDs plus 7 cross-references.

- Method: every cited module re-located (adapters into
  `inference/adapters/`, verification helpers into `graph/nodes/`,
  pruning/assembly into `context/`, skills into
  `config/agent-brain/skills/`, etc.), mechanisms verified in
  source, pins swept. Audit document stays frozen; docs-only slice
  (code freeze respected).
- Dispositions recorded in the DP-10m evidence block: 44 fixed
  (incl. three fixed-with-recorded-leg items), 15 partially fixed
  with recorded residuals, 8 left open under DP-10 (R-H9, R-H10,
  R-H12, O-M1, O-M2, O-M5, O-M7, P-M3), 2 moot/superseded, 2
  addressed/metrics; §5 cross-references 5 resolved / 2 residual
  (DP-11 platform, P-H2).
- Crosswalk: the December 7 audit now has two rows (DP-10l IDs,
  DP-10m red-team/prose); the DP-10 tracker row carries both.
- The self-directed DP-10 revalidation queue is now fully exhausted
  (DP-10a–m all recorded). Background jobs checked mid-slice:
  `wsl --update` and the Docker Desktop installer were both still
  running (WSL: default version 2, no registered distributions yet;
  Docker: not yet installed); (g) remains in progress.

Queue state after DP-10m: nothing self-directed remains. Next:
(g)/(k) outcomes as the background jobs report; when (b) completes —
launch (k), restore ruff 0.12.0 (N4 rule), one full gate run; then
the FA26 queue (FA26-87–94).

### FA26 test-first slice + bench observations (2027-01-02, ~16:10)

Owner direction: proceed with tickets. The src/ freeze holds while
(b) runs, so the FA26 queue was advanced test-first: the P1 verifier
tickets' named tests were written, verified red for the right reason,
and red-landed (tests-only commit):

- **FA26-88 (V2)** — `tests/unit/test_fa26_88_revert_check.py::
  test_mirror_test_receipt_fails_the_revert_check`. Red for the right
  reason: `src/core/orchestration/graph/revert_check.py` does not exist
  yet (ModuleNotFoundError under `--runxfail`). Pins the decision rule:
  a receipt passing with AND without the patch is rejected as
  tautological; the genuine case (pass→fail) is accepted; a patch that
  fails its own tests is a plain mutation failure, not a tautology.
- **FA26-89 (V3)** — `tests/unit/test_fa26_89_shape_evidence.py::
  test_4497_shape_is_checked_not_the_mirror_test`. Red for the right
  reason: `shape_evidence.py` does not exist yet. Pins the 4497 shape
  (quoted error message + `errors=1`): parsed from the requirement
  text, matched evidence accepted, mirror-test evidence rejected.
- **FA26-91 (V5)** — `tests/unit/test_fa26_91_claim_debt_binding.py::
  test_4497_claim_downgrades_to_debt_not_success`. Behavioral red
  against the existing API: the 4497 scenario (right file modified,
  scratch-test receipt ok, outcome-shape requirements undemonstrated)
  currently returns a bare `is_complete=True` MUTATING verdict — the
  false-success shape itself. V5 must downgrade it to explicit debt.

All three are `xfail(strict=True)`-pinned (0 xfails in use before this
slice, budget ceiling 10): the offline baseline stays green, and the
marker must be removed in the same commit as the code (an unexpected
XPASS fails). Gates for the tests-only commit: 42 invariant/doc
tests, ruff E,F,W + F821 + scoped gates, mypy both gates — all green.
TASKLIST named-test cells now point at the landed files.

Bench observations (SM-9, cell 1 `pytest-4497-runxfail-crash` complete
on the CA side, OC side in progress):

- CA runs 1–3: `score=0.00 resolved=False outcome=completed_unresolved
  exit=0` at 734.92 s / 1125.55 s / 659.97 s — all inside the 1200 s
  cap. The F1 family reproduces on the 1200 s condition too: claimed
  completion, graded zero.
- OC run 1: **timeout at the 1200 s cap** (`exit=-2`, 1200.0 s) — the
  F2 timeout-burn family appearing on the OC side of this cell. OC
  run 2 in progress at slice time.
- **Ruff drift (recorded)**: system ruff flipped 0.12.0 → 0.14.10 at
  15:19:50, mid-task-1 (during CA run 3; earlier than the expected
  pr14987-cell flip, source not attributable from the host log).
  Restored to 0.12.0 at ~16:10 per the N4 rule (mid-bench this time,
  to keep the remaining cells on the frozen condition). The drift
  window touches the tail of 4497 CA-r3, OC-r1, and the start of
  OC-r2; grading is outcome-based (pytest), so the recorded scores are
  unaffected. Re-verify `python -m ruff --version` at every status
  check; the pr14987 cell may flip it again (expected — restore after
  (b) per N4).

Queue state: FA26-88/89/91 named tests landed (red, pinned). Code for
those three + the remaining FA26 tickets waits for (b). (g) install
jobs still running at slice time.
