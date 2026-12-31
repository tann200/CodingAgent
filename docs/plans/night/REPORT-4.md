# Night 4 report

Night shift on `feat/night-4` (from `origin/main` at `d0fe71f8`), tickets
D2–D7 of `docs/plans/night/NIGHT-4.md`. D1 is done elsewhere (its script is
not on `main`); it is skipped. One entry per ticket, at most one page.
Pushed after every ticket.

## D2 — Only what the agent has seen counts as known — DONE

**Done.** Commit `fe190ff4`, pushed to `origin/feat/night-4`.
The hole tried on `cd313c7` is closed: a command's touch of a file (a
formatter, a generator, `git checkout`) is no longer knowledge. The new
`_session_authored_files` set (on `SessionManager`, reached through the
ARCH-1 property shim on the orchestrator, cleared with the read set in
`task_lifecycle.py` and `inference_loop.py`, restored by
`restore_continue_state_impl` — a state without the new key knows only
what was read) holds only what a **successful file tool** wrote. It is
recorded at the one place the ticket names: `remember_file_version(...,
written=True)` in `guardrails.py`, which only the write branch of
`pipeline/post_hooks.py` calls — `post_hooks.py` itself stays at its 400-line
ratchet, no split needed. `session_written`
(`pipeline/read_before_write.py`), `known_in_session` and
`check_read_before_write` (`guardrails.py`) read the authored set; an
orchestrator without the attribute (old state, stubs) falls back to
`_session_modified_files`, so every done-when suite stays green without a
change. `_session_modified_files` keeps every changed file for the checks,
the receipt and `/undo`. Item 5: when the turns ran out, the budget message
comes first and the last tool error after it (`frontier_exit.py`) — an old
tool error no longer hides the exhaustion.

**Proof.**
- `tests/unit/test_authored_content_credit.py` → 13 tests (test-first: the
  red run failed the six hole tests for the right reason — the write was
  allowed, the budget message hidden, the restored set ignored).
- Changed area (the nine suites: the new one, the three done-when suites,
  frontier exit/loop, run stop reason, registry+pipeline, folder delete):
  `109 passed, 1 skipped in 7.56s` (the skip is `test_turn_undo.py:136`,
  "needs a link and rights" — pre-existing on Windows).
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts / hygiene invariants →
  `42 passed`.
- Done-when met: `test_session_write_read_before_write.py`,
  `test_mutating_tool_guardrails.py`, `test_turn_undo.py` green without a
  change.
- `git status --short --ignored tests/` → only `__pycache__`.

**Open.** None for D2. One honest note: the ticket's item 5 contradicts two
assertions `tests/unit/test_frontier_exit.py` pinned (`test_budget_exit_does_not_burn_a_recovery_attempt`,
`test_honest_failure_message_is_not_overwritten` — "an honest earlier
failure message is never overwritten"). The ticket mandates the new
behaviour, so those two assertions and the module docstring are updated to
"kept after the budget message, never lost" — the only existing tests
touched all night, and here is why. The by_text trap holds: a file the
model wrote and a formatter then changed is refused for the whole file and
allowed for an exact-text edit, as today (tested).

## D3 — Is a new test stable? — DONE

**Done.** Commits `802b9550` (the ticket) and `832891eb` (follow-up below),
pushed to `origin/feat/night-4`.

The mechanism lives in `src/core/quality/stable.py`: when the proof has run
and its tests pass with the change, the same tests run three times — five
when the task names flakiness — in a fresh copy, and every run differs:
`PYTHONHASHSEED` 0/1/2, test-file order as it is/turned round/as it is,
`TZ` UTC/Asia-Tokyo/America-Los_Angeles. What a run leaves behind (the
pytest cache, files a test drops) is removed between the runs; the link
into `node_modules` is never touched — verified empirically that `os.walk`
follows a Windows junction by default, so the cleanup is guarded by path
prefix. Results that differ are the `stable` step: it names the file, the
run it failed in (order, time zone, hash seed), shows at most 20 lines of
that run with secrets removed, and asks for the cause — not a longer wait
or a retry. The first run is measured: over 60 seconds nothing more starts
and the notes say so. Always-failing and network-needing tests are not
unstable. Cancelled: the check stops after the current run. The copy
machinery — limits, skipped folders, linked `node_modules`, removal however
the check ends — moved out of `proof.py` into `src/core/quality/project_copy.py`,
which both checks use; `proof.py` keeps `import tempfile` for its tests'
patches and its `_run` signature. Wiring: `quality_steps.py` (`_MOST_REQUESTS`,
`_FACTS`, `_missing` after the proof block), `goes_on.py` (`WORDS["stable"]`,
so the e2e pin `set(_MOST_REQUESTS) <= set(WORDS)` stays green untouched),
`test_notes.py` (stable → "ran 3 times, always the same"; not checked →
why). `stable_step` never raises and is cached once per run and per set of
facts.

**Proof.**
- `tests/unit/test_quality_stable.py` → 15 tests (test-first: the red run
  failed for the right reason — `ImportError: cannot import name
  'project_copy'`).
- Changed area (the new suite plus every suite importing the touched
  modules, incl. the e2e pin): `227 passed, 2 skipped in 35.36s` — the two
  skips are pre-existing Windows link rights
  (`test_review_of_the_quality_branch.py`).
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts / hygiene invariants →
  `42 passed`. `ARCHITECTURE.md` updated: the copy mechanism and the new
  stability check are described where `proof.py` already was.
- Done-when met: 20 random `tests/unit` files through the real stability
  check — **0 alarms, 0 not checked**; all 20 stable (each file = three
  real runs over a fresh copy of the whole repository).
- `git status --short --ignored tests/` → only `__pycache__`.

**Existing tests touched (the only two all night, and why).**
1. `test_quality_proof.py::test_a_csharp_test_that_proves_nothing_is_named`:
   run count 2 → 5. The ticket's stability check adds three real runs after
   a proved-nothing result; the comment now says so.
2. `test_programs_of_the_project.py`: `proof._junction` →
   `project_copy._junction` — the function moved with the copy machinery;
   the test body is unchanged. Found by a wider sweep of every suite that
   imports `src.core.quality`; fixed in follow-up commit `832891eb`.

**Open.** None for D3. Found on the way, not fixed here:
`test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`
fails consistently on this machine — 3/3 alone, and at `origin/main`
(`d0fe71f8`) — a pre-existing race, not a night-4 regression: it reads
`harness.app.permissions` right after `say` while its sibling tests wait
with `_wait_until`. Left for the ACP/TUI ticket.

## D4 — Repair what only the linter complains about — DONE

**Done.** Commits `49979f97` (move, no behaviour change) and `b390f72a`
(the mechanism), pushed to `origin/feat/night-4`. The move: the
`Failed command or failed mutation` block out of `verification_node.py`
into `verification_helpers.py` as `apply_forced_failure(...)` — node
584→589 lines, helper 577/600, the node file stays under 600.

`src/core/orchestration/graph/nodes/lint_repair.py` (299/600) owns the
mechanism: `repair_lint_only(...)` runs once per verification, after all
results are in. It repairs only when the linter is the **only** failed
check (a string `results["error"]` or any other failure disqualifies),
security is `ok` with nothing left unread, the run is not cancelled, and
`.py` targets exist. Files the user changed by hand since the session saw
them are left alone (`version_matches`, raw and resolved form).
`ruff check --fix` — safe fixes only, never `--unsafe-fixes`, 45s, same
subprocess path as `run_targeted_ruff`, with the program-visibility and
returncode guards. Every changed file's bytes are snapshotted first.
Afterwards all checks run again and only the new results count: when a
check that was green (or absent-but-run) is now red, the repaired files
are put back byte for byte and the results stand as before. Green:
results updated, repaired files known to the model
(`remember_file_version(..., written=True)`), receipt
`lint_repair: ruff repaired N file(s)` on the terminal receipt. Item 5
applies even when nothing was repaired: leftover findings demote to a
note only when every leftover file was run-made (`preimage_texts` → None)
and the task does not name it; in a pre-existing file it still fails.

**Proof.**
- `tests/unit/test_lint_only_repair_gate.py` → 7 tests through the real
  verification node over a real project with the real ruff (test-first:
  the red run failed because no repair existed — `verification_passed
  is False` on the import test).
- Changed area (the new suite + every suite driving `verification_node`
  + the four pinned keep/undo suites + the five invariant suites):
  `208 passed, 2 skipped in 23.49s` (skips pre-existing Windows link
  rights). Re-run after the lint fix: `83 passed, 1 skipped`.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts / hygiene invariants
  → green.
- Done-when met: `test_unfinished_work.py`, `test_kept_work_review.py`,
  `test_dp7a_rollback_revision.py`, `test_turn_undo.py` green without a
  change.
- `git status --short --ignored tests/` → only `__pycache__`.

**Design note (scenario 3).** The ticket's trap — a fix that removes an
import the tests need — was first built with `eval("json.dumps(...)")`;
`eval` fails the security scan, so the gate never opened. Verified
empirically and rebuilt as the honest side-effect case: a test relies on
`app.os` existing, ruff removes the "unused" import, the test breaks, the
repair is undone byte for byte. CRLF verified empirically: ruff leaves
line endings alone.

**Open.** None for D4.

## D5 — ACP: project settings and sessions — DONE

**Done.** Commit `51dc9e22`, pushed to `origin/feat/night-4`.

`apply_project_settings(workdir, trusted, permission_mode=None)` in
`project_settings.py` is the CP-13/CP-8 block as one call; `main.py` calls it
(and is shorter), `new_session` calls it with the window's trust, and a yes to
the folder question calls it with `trusted=True` (`tool_events.py`). An
**untrusted** folder holds nothing of the project (`_ACTIVE_SETTINGS = None`;
both consumers verified None-safe). The D5 trap: `load_project_settings`
strips `permissionMode` when untrusted, so a **stricter** mode is read raw from
the settings files and still counts (`PERM_ORDER` compared against the mode in
force); a more permissive one counts only when trusted. The CLI mode is never
overridden. `load_project_settings` itself is unchanged (its pinned tests stay
green). `src/acp_server/sessions.py` (283/800) owns the session mechanism:
save after **every** run (`prompt()`'s finally — success, error, cancel) as the
terminal does it, named from the first words of the first prompt;
`list_sessions` — this project only (resolved `working_dir`), newest first, 50
at a time, cursor a number as text, nothing when private; `load_session` — the
terminal's `saved_messages` rules: same folder ("Open the saved workspace
first"), valid id checked **before any path is built** (`..` refused), run
stopped first, then messages into the engine (`start_new_task`,
`_current_task_id`, `msg_mgr`) and out to the app with secrets removed — user
words and answers only, never a tool result. A loaded session starts without
approvals (`session_approvals.forget()`), mode `build`. `initialize` announces
`load_session` + the session list capability (snake_case fields; the wire stays
camelCase — verified `by_alias=True` serialization).

**Proof.**
- `tests/unit/test_acp_sessions.py` → **12 tests** (test-first: the red run
  failed for the right reason — `ImportError: cannot import name
  'apply_project_settings'`). Real-client tests through `spawn_agent_process`
  (the `test_acp_talk.py` pattern, copied not imported).
- Done-when met: `test_a_session_the_app_ran_shows_in_session_list` — a real
  app run, then `python -m src.main session list --json` as a subprocess with
  the same env shows the session named from the prompt.
- Changed area (the new suite + the four ACP suites + the settings/audit/
  timeout suites + the five invariant suites): `216 passed, 1 skipped in
  56.09s` — the skip is the pre-existing Windows symlink privilege
  (`test_audit_phase0_security.py:32`).
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates passed`
  (after switching the constructors to the declared snake_case field names —
  mypy checks names, the wire uses aliases); module sizes / dead code / doc
  contracts / hygiene invariants → green.
- `git status --short --ignored tests/` → only `__pycache__`.

**The concurrency trap, tried and recorded.** Two writers on one session (the
terminal's store and the app's, separate processes/objects on one SQLite
file): `test_two_writers_on_one_session_do_not_lose_messages` — both messages
survive. `SqliteSessionStore.add_message` is an append-only INSERT under
`self._lock`, so there is no last-writer-wins loss; only the row order can
interleave. No change needed; the test pins it.

**Open.** None for D5. The pre-existing flake list is unchanged
(`test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`
— left for the ACP/TUI ticket per the D3 entry).

## D6 — Scanners that are installed — DONE

**Done.** Commit `1cd4ba3a`, pushed to `origin/feat/night-4`.

`src/core/quality/scanners.py` (773/800) owns the step: one table line for
each of the seven scanners — program, files it is for, network, sends, how
to read the answer. The installed ones run over the files the run changed
through `run_sandboxed` with `trusted_program` (SEC-4), and the same
scanners run over the texts before — a temporary folder written from the
`files_of_the_run` texts. Only new findings count, compared by rule and text
without numbers as `new_findings._key`; the old are one number in the notes.
New high/medium findings are the `scanners` step: asked once, at most five,
worst first. The user's `scanners` setting (`local` default, `online`,
`off`; the key is privileged in `config_loader.py` on an existing line)
decides which run — local never starts what sends the package list away.
120 seconds for all together; a scanner not finished, not readable or not
there is "not checked: …" in the notes, never "no findings". An exit code
other than 0 is read as the JSON says (Bandit 1, npm 1). An untrusted
project brings no Semgrep rules of its own (never `--config auto`); tests
are left out, so a test file with `assert` is no finding. Scanner answers
are outside text: cut to 200 chars, control characters stripped, secrets
redacted. `scanners_step` never raises, cached once per run and per set of
facts. Wiring: `quality_steps.py` (`_MOST_REQUESTS`, `_FACTS`, `_missing`),
`goes_on.py` (`WORDS["scanners"]`, the e2e pin stays green untouched),
`test_notes.py` (ran → counts; not checked → why). `ARCHITECTURE.md`
describes the step where `stable.py` already was.

**Proof.**
- `tests/unit/test_scanners.py` → 18 tests (test-first: the red run failed
  for the right reason — `ImportError: cannot import name 'scanners'`).
- Changed area (the new suite + every suite importing the touched modules,
  incl. the e2e pin + the five invariant suites): `499 passed, 7 skipped` —
  the skips are pre-existing (Windows link/symlink rights ×3, macOS/Linux
  script ×3, needs Go ×1).
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts / hygiene invariants →
  green. No existing test was changed for D6.
- `git status --short --ignored tests/` → only `__pycache__`.

**Done-when: real runs over this repository.** bandit and pip-audit were
installed (`pip install bandit pip-audit`); the run's "before" texts are the
files at `origin/main`, the step ran over the files this branch changed.

| scanner | seconds | findings | of the first five new, real |
|---|---|---|---|
| bandit | 1.0 | 77 over 22 files — 8 new, 69 old, all LOW | 5 of 5 |
| pip-audit | 2.2 | 322 vulnerabilities over 268 dependencies — 0 new | none new |
| npm audit | 0.7 | ENOLOCK — no lockfile at the root | none |

The whole step took 7.2 s. The 8 new bandit findings were each checked
against the current files and are real patterns: `try/except/continue` in
`project_settings.py` (D5 code), the `subprocess` import in the new
`stable.py` (D3), and `try/except/pass` gained by `agent.py` (+3),
`tool_events.py` (+1) and the new `sessions.py` (+2). One honest note on
reading the output: `_key` is rule+message **without the file**, so when a
rule repeats across files the comparison's iteration order decides which
instance is shown — the six B110s appear next to `main.py`, whose own B110
count did not change; the ones genuinely gained are the three files named.
None of the eight is high or medium, so the ask is correctly empty. Not
installed or not applicable, each said rather than hidden: osv-scanner not
installed; semgrep (no `.semgrep` rules in the project), trivy (no database
on this computer) and govulncheck (no `go.mod`) do not apply to this change.

**Found and fixed on the way.** `npm audit` without a lockfile answers
`{"error": {...}}` with exit code 1 — the first parser read that as "ran,
zero findings". Fixed: the error object is an answer that could not be
read, and the test pins it (`test_npm_without_a_lockfile_says_not_checked`).

**Open.** None for D6.

## D7 — Small mistakes on purpose — DONE

**Done.** Commit `4fca27e5`, pushed to `origin/feat/night-4`.

`src/core/quality/mistakes.py` (561/800) owns the step: the lines the run
added (`added_lines`, source files only — not tests, comments or texts),
conditions first (`find_conditions`), at most two per line and eight in all,
each offering one sign turned into its neighbour (`>=`↔`>`, `<=`↔`<`,
`==`↔`!=`, `+`↔`-`, `and`↔`or`, `&&`↔`||`, `true`↔`false`, `return x` →
`return None`). Python signs are read with `ast` and `tokenize`, so a sign
in a text is not changed and a `+` between texts is left out; other
languages leave out lines with a quote or a comment sign; a Python file that
no longer compiles throws the mistake away. One mistake at a time in a
`project_copy`: every earlier mistake is put back first, each attempt begins
with the original text byte for byte, stale `.pyc` removed as `proof._restore`
does. The tests of the run (`proof_target`) and the tests that ran green in
this run (`run_tests` args + green shell test commands, via `proof._pairs`)
run with the mistake; all pass → nobody notices. The step `mistakes`, asked
once (cached, never raises): at most three places,
`src/pay.py:14: with > instead of >= every test still passes`, asking for a
test that notices it or one sentence why it makes no difference. Only with
`"effort": "thorough"`; 300 s total, 60 s per run — over, the check stops
and the notes say how many were tried; an endless loop is killed by the
limit (`TimeoutExpired`) and counts as noticed. No runner found is
"not checked", never "noticed". Wiring: `quality_steps.py` (`_MOST_REQUESTS`,
`_FACTS`, `_missing` after the scanners block), `goes_on.py`
(`WORDS["mistakes"]`, the e2e pin stays green untouched), `test_notes.py`
(tried → counts; not checked → why). `ARCHITECTURE.md` describes the step
where `stable.py` and `scanners.py` already are.

**Proof.**
- `tests/unit/test_quality_mistakes.py` → 9 tests through real pytest runs
  over real copies (test-first: the red run failed for the right reason —
  `ImportError: cannot import name 'mistakes'`). The ticket's six: a border
  no test tries is named; with a test for it, nobody is asked; a sign in a
  text stays; an endless loop ends and counts as noticed; normal effort is
  not asked; the project folder is byte for byte the same afterwards. Plus
  the leak regression below, the graph wiring, and the notes block.
- Changed area (the new suite + `test_quality_stable`, `test_quality_steps`,
  `test_test_notes`, `test_scanners`, `test_quality_proof`, the e2e pin, and
  the five invariant suites): `162 passed in 42.14s`. No existing test was
  changed.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed` (after fixing one `ast.end_col_offset` is `int | None`); module
  sizes / dead code / doc contracts / hygiene invariants → green.
- `git status --short --ignored tests/` → only `__pycache__`.

**Done-when: the mechanism over three changes of this repository** (detached
worktrees at the commit, fabricated snapshots from `git diff --name-status`,
a fabricated green history over the commit's own test files, real pytest in
real copies). Baseline first: every run's tests pass on a clean copy without
a mistake (`fe190ff4`: 13+10; `802b9550`: 22+15, `test_notes.py` collects
nothing; `1cd4ba3a`: 18).

| commit | ran | noticed | named | the named mistake is real? |
|---|---|---|---|---|
| `fe190ff4` (D2) | 8 | 7 | 1 | **yes** |
| `802b9550` (D3) | 8 | 8 | 0 | — |
| `1cd4ba3a` (D6) | 8 | 8 | 0 | — |

The one named mistake, `fe190ff4`: `src/core/orchestration/orchestrator.py:323:
returning None instead of self.__dict__.get("_session_authored_files_fallback",
set())` — real: the `_session_authored_files` property reaches that line only
when `session_mgr.authored_files` raises `AttributeError`; the commit's own
tests use a `SimpleNamespace` stub that bypasses the property, and the real
`Orchestrator` tests always have a `session_mgr` with the attribute, so no
test tries the fallback branch. The other two commits: every one of the
eight candidate signs broke a real test — their own suites pin those exact
behaviours.

**Found and fixed on the way — by the done-when itself.** The first run of
the mechanism over `fe190ff4` said "noticed 8, named none", but an isolated
check of the eighth candidate said both tests pass. The cause was in
`check_mistakes`, not in the ticket: when a candidate moved to another file,
the copy still held the **previous file's mistake** — one attempt tested two
mistakes, and a line no test tries could be called noticed by the neighbour's
mistake. Fixed: every earlier mistake is put back before the next attempt.
The regression test was red for the right reason before the fix
(`noticed=4, unnoticed=()` with the put-back disabled) and green after.

**Open.** None for D7. The pre-existing flake list is unchanged
(`test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`
— left for the ACP/TUI ticket per the D3 entry).

## The full runs, the one regression they caught, and the tickets sent

**Full runs.** The canonical command
(`python -m pytest tests/unit tests/integration tests/acceptance tests/e2e
-q -n auto --dist loadfile -p no:cacheprovider -p no:logging --timeout=180
-m "not real_llm and not strata and not basalt and not quarantine"`) ran
twice during the night. On `b906fca0`: six failures — the pre-existing
`test_review_of_night_3` race plus five more. On `bc47007e`: three —
`test_review_of_night_3`, `test_bash_relative_executable_resolution`, and
`test_tui_says_what_is_true`. Three of the six passed in the second run:
parallel-only flakes. The three persistent ones were run alone three times
each, per the rule:

- `test_bash_relative_executable_resolution.py::test_real_spawn_relative_…`:
  **3/3 pass alone** (0.34 s, 0.28 s, 0.39 s); failed in parallel in both
  runs — a parallel-only flake, both results recorded.
- `test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`:
  **3/3 fail alone** (4.56 s, 4.54 s, 4.52 s) — pre-existing: the D3 entry
  recorded 3/3 alone at `origin/main` too. Sent as N1.
- `test_tui_says_what_is_true.py::test_a_question_after_a_change_did_not_change_anything`:
  **3/3 fail alone** (40.16 s, 40.04 s, 39.94 s — always the 30 s wait),
  but **passes at `origin/main`** (14.33 s, and 12.20 s on a clean
  worktree re-check) — a night-4 regression. Night 4 touched neither
  `tui/` nor `tests/e2e/`, so the cause is in `src/`.

**The regression: the knowledge set lived per message, not per task — found
by the full run, fixed in `4502f598`.** A bisect over clean worktrees:
`d0fe71f8` passes (12.20 s); `fe190ff4` fails (41.33 s); every branch
commit after fails the same (802b9550, 49979f97, 51dc9e22, 1cd4ba3a,
4fca27e5 — 40.5–41.3 s each). The mechanism: `run_agent_once_impl` runs
per message; its F16 reset clears `_session_read_files`, and D2 added
`_session_authored_files = set()` beside it — but the set the knowledge
replaced, `_session_modified_files`, is cleared **per task** only
(`task_lifecycle.py`). The TUI-20 journey (write `notes.txt` in message 1,
rewrite it in message 3 of the same conversation) then found the file
neither read nor written in the new message: `write_file` on an existing
file is never a surgical preview edit, so the pipeline refused it ("must
read before writing"), the tool errored, the scripted answer ended the
run — and the receipt showed `files: []` with `checks_passed:
['security']` (the call count kept the checks), exactly the failing
receipt. The fix: the per-run reset clears the read set only; the
knowledge set lives as long as the task — like the set it replaced — and
is restored with the session. `version_matches` still refuses a file the
project changed between the two messages, so D2's trap holds; the
regression test pins both halves.

**The ticket's wording versus the pinned journey — the deviation, stated.**
D2 item 4 said: "Clear the new set wherever `_session_read_files` is
cleared (`inference_loop.py`, `task_lifecycle.py`)." Implemented
literally, that broke the later-message rewrite, which
`tests/e2e/test_tui_says_what_is_true.py` pins (Claude's window, not
changeable from here). When a set replaces another set, it inherits the
replaced set's lifetime unless a test says otherwise; no test did. The
behaviour wins, the deviation is recorded here, and the lifetime is now
pinned by `test_write_knowledge_outlives_one_message`.

**Proof of the fix.** The regression test was red before the fix for the
right reason ("the per-run reset cleared the knowledge set: a file written
in one message is unknown in the next message of the same task") and green
after. The e2e journey passes alone (10.71 s) and its whole file passes
(3 passed). D2's done-when suites — `test_session_write_read_before_write`,
`test_mutating_tool_guardrails`, `test_turn_undo` — are green without a
change (32 passed, 1 skipped: the known Windows link-rights skip at
`test_turn_undo.py:136`). The callers of `run_agent_once_impl`
(`test_deferred_init`, `test_hook_registry`) pass: 32 passed, 1 skipped.
Changed area and the four invariant suites: 42 passed. `scripts/gates.py
lint` and `types`: all gates passed. `git status --short --ignored tests/`
after the commit: only `__pycache__`.

**The lesson, for the review's list.** "The usual case was not tried":
rewriting your own file in a later message was not among D2's five
test-first inputs, and the per-ticket gates never run `tests/e2e/` (only
the one-answer pin) — so only the full run caught it. This is exactly
night 3's finding: the full run catches what the per-ticket gates do not
cover. The review of night 3 also said a cache must record everything
that can make it wrong; the same belongs to a set that replaces another:
its lifetime is part of its contract.

**The tickets sent** (the owner's request, 2026-12-31):
`docs/plans/night/NIGHT-5.md` (commit `de43afb5`) — N1 the long-command
race, deferred twice (P1); N2 FA26-F8, the diff before formatting (P3,
TASKLIST entry); N3 the SM sequence in its documented working order (P0
then P1), with the note that SM-1's first step (D1) was done elsewhere and
never landed on `main`; N4 the parallel-full-run flake list (P2). What is
not a ticket: the regression (fixed, `4502f598`) and the TASKLIST
statuses (set by the review of night 4, which is pending — the owner will
review later with behaviour).

**Closing note — the final canonical run.** The command above ran on
`94cb77ba` with nothing else running (this note is appended in a docs-only
commit after it; the code state is identical). **Two failed**, and the
run's captured output ends at the short summary listing exactly those two:

1. `test_review_of_night_3.py::test_a_long_command_is_shown_whole_before_the_yes`
   — the pre-existing race: 3/3 alone, and at `origin/main` too (the D3
   entry). Sent as N1; not a night-4 failure.
2. `tests/e2e/test_tui_every_option.py::test_the_context_limit_reaches_the_agent_and_the_window`
   — passed in both earlier full runs; failed here at the 5 s wait for the
   settings screen to close after Save; **3/3 pass alone** (13.99 s, 13.84 s,
   13.86 s) — a parallel-only flake, both results recorded per the rule.
   Added to the N4 flake list in this commit.

The regression the runs caught is gone from the final run: the fix
(`4502f598`) holds in the parallel context, not only alone. The night ends
with the branch pushed: D2–D7 done and reported, the one regression the
full run caught fixed and pinned, work order 5 sent. The review of night 4
— with behaviour — is the owner's, and pending.

# Review of night 4 — 2026-12-31

At the owner's direction: review the work codingagent did (D2–D7 of
`feat/night-4`) and codingagent itself, fix any bugs, compare the
sandboxing and dangerous-command handling with opencode, and use the
basalt logs. Method: read every mechanism in full, run its tests, verify
each claim empirically before writing it down. Every fix is test-first
with the per-commit gates (`scripts/gates.py lint` + `types`, the four
invariant suites, the pre-commit hooks). Nothing in `tui/`, `.github/`,
`README.md`, `install.*` or `tests/e2e/` was touched — the other agent's
window; where a fix would have needed it, the need is recorded here.

Five commits, all on `feat/night-4`, pushed together with the docs entry
that records them:

| commit | what it fixes |
|---|---|
| `314a9d0e` | N1 — the long-command test pins the environment it needs (root cause below) |
| `45e4c8ea` | the junction test pins that the removal never goes through the link |
| `e12d6d64` | the unenforced-sandbox warning is platform-honest on Windows |
| `f71c5107` | mistakes.py — the put-back restores the text read at apply time; `===`/`!==` are signs of their own |
| `562646e3` | the F16 comment says what the code does |

## The comparison the owner asked for — opencode vs CodingAgent

**OpenCode** (docs fetched 2026-12-31, https://opencode.ai/docs/permissions/):
no OS sandbox at all. Its shell scanner decomposes compound commands
(Bash/Zsh/sh/PowerShell) and checks each subcommand against ordered
allow/deny/ask rules — last match wins; the default is allow-all except
`.env`; a command it cannot analyse goes to the user as one ask of the
whole command; approvals are once/always/reject with durable
project-scoped patterns. The docs state plainly that the shell runs with
the host user's filesystem, process and network authority.

**CodingAgent** is sandbox-first — the opposite polarity. bwrap/SBPL
enforce filesystem and network on Linux/macOS; on Windows the Job Object
backend (`src/tools/_sandbox_windows.py`) confines the process tree but
**not** filesystem or network — verified on this machine: backend
available, WSL not requested, `sandbox_enforces_fs_and_network()` False,
`sandbox_available()` True, level "workspace". Where nothing is enforced,
an unquoted operator is refused before any question (fail-closed) unless
command chains are on; chains (FA26-19) decompose the command and run each
step without a shell — the same decompose-and-check-each design as
OpenCode's scanner.

**Verdict.** Both designs are coherent; CodingAgent's is the stricter one:
enforcement where the platform has it, refusal where it does not, and a
question only for the decomposition it can actually perform. The
comparison found one real bug — recorded below: the warning that told
Windows users the Linux truth.

**The basalt logs, honestly characterised.**
`~/.cache/basalt/2b6e2668d86e1b56/engine.log` is serving metrics only —
zero conversation content. The `.bcs` blobs are BASALTCV v2 binary,
tokenized: no text extraction. `.codingAgent/session.db` holds only Dec
24–29 runs. The comparison therefore rests on code and docs, not on log
content; recorded so the claim is not overstated.

## N1 — NIGHT-5's diagnosis was wrong; the fix pins the environment (`314a9d0e`)

N1 said: a race between `say` and the permissions read. The investigation
proved otherwise. On this machine — no enforced OS sandbox — preflight
refuses an unquoted `&&` **before any question occurs**, which is by
design (fail-closed; see the comparison above). The test read
`harness.app.permissions` after `say`; the question it waited for never
occurred, so no wait could ever have fixed it.

Why the race hypothesis survived: the test file was added by the night-3
merge (`cea2191f`) and **never ran in a green full run** — nobody had seen
it pass, so its failure looked like an old race rather than a precondition
that does not hold on this machine.

The fix: the test pins `CODINGAGENT_COMMAND_CHAINS=1` via monkeypatch —
the environment it needs for the question to occur — and its assertions
are unchanged (a test strengthened to state its precondition, not
weakened). Proof: 3/3 pass alone; its whole file plus `test_acp_approvals`
pass in parallel (38 passed). NIGHT-5.md's N1 is marked fixed.

**Lesson for the list.** Before believing a race, check that the
behaviour's precondition holds on the machine; a test that has never run
green cannot diagnose — the full run's marker filter and file selection
decide which preconditions are ever exercised.

## The sandbox warning was platform-blind (`e12d6d64`)

The import-time "sandbox not enforced" warning named only the Linux/macOS
backends, advised "install bwrap", and claimed FULL USER PRIVILEGES — on
Windows, where the Job Object backend does confine the process tree (it
just does not confine filesystem or network). A Windows user was told to
install a program that cannot run there, and was more frightened than the
truth requires.

The fix: new `src/tools/_sandbox_warning.py` with
`unenforced_sandbox_warning()` — Windows-with-Job-Object text that names
what IS and is NOT confined and points at WSL2 for full enforcement;
Windows-no-backend text; quiet (`None`) when WSL bwrap is requested and
runnable, because then the warning would be false; the Linux text unchanged
verbatim. The `sandbox.py` block calls it; the module stays net-zero at
its 870 ceiling (the warning block was replaced, not appended to).

Proof: `tests/unit/test_sandbox_warning_truth.py` — 4 tests, red for the
right reason before the fix, green after; five real-user inputs verified
against the text each platform path produces.

## The junction test now pins what the ticket promises (`45e4c8ea`)

D3's copy machinery promises the removal never touches the real project
through the `node_modules` junction. The test now pins exactly that: the
real project's `node_modules` survives the block. Empirically verified
first — Python 3.11's `shutil.rmtree` handles Windows junctions correctly
(removes the link, not the target) — so the pin documents a platform
behaviour that a future Python or platform change could silently break.

## mistakes.py — four findings; two fixed (`f71c5107`), two recorded

1. **Fixed — `===` was `==` with a stray.** `==(?!=)` matched the second
   `=` of `===` (and `!=(?!=)` the second `!` of `!==`), offering a broken
   swap (`=!=`) and misstating the line. Now `(?<![=!])==(?!=)` and
   `(?<!!)!=(?!=)`: `===` and `!==` offer nothing; a standalone `==`/`!=`
   still offers its neighbour. The test
   `test_a_triple_equals_is_not_a_double_equals_with_a_stray` pins both
   halves — the night-3 lesson applied: the similar-right case stays. A
   realistic TypeScript snippet verified: `===`, `!==` quiet; `==`, `!=`,
   `>=`, `&&` still offered.

2. **Fixed — a failed put-back read broke the one-mistake promise.** The
   put-back loop re-read each touched file from the real project; on
   `OSError` it `continue`d — leaving the previous file's last mistake in
   the copy, so the file judged afterwards still carried it, and a failed
   read of the file being given its next mistake silently skipped the
   attempt. This is the same invariant D7's leak fix built, broken by a
   second path through it. The put-back now writes the text read when that
   file was given its mistake (an `originals` dict captured at apply
   time), so however the read ends, every other file is the original text.
   Regression `test_a_file_that_cannot_be_read_back_is_still_put_back`:
   red before the fix (ran=3, noticed=3, unnoticed empty — one attempt
   silently skipped, the next file judged with two mistakes at once),
   green after (ran=4, noticed=2 for the file whose test exists, unnoticed
   = both items of `other.py`, which no test calls). The D7 leak test
   (`test_a_mistake_in_one_file_does_not_leak_into_another`) passes
   unchanged — the fix must not break the case it was built for.

3. **Recorded, not fixed — the unused `lines` parameter.**
   `_python_mistakes` takes `lines` and never uses it (its body reads
   `tokens` and `lineno`; the sibling `_other_mistakes` uses
   `lines[lineno - 1]`). Left because the dispatch passes the same
   positional shape to both language handlers; removing it from one makes
   the two branches heterogeneous for no behaviour. A note, not a bug.

4. **Recorded, not fixed — quoted paths with spaces.** `_green_tests`
   splits a test command with `command.split()`, so
   `pytest "my tests/test_x.py"` loses the path — `my` is not a test file
   and `tests/test_x.py` is not on disk. The consequence is a green test
   not credited: a possible false "nobody notices", never a wrong
   "noticed". `shlex` was tried and rejected — posix mode eats Windows
   backslashes, non-posix mode mishandles the quotes. The honest fix is a
   quoting-aware splitter with tests over Windows paths: a later ticket,
   not a night-4 bug — no command in the suite has a spaced path.

## D4 — two fail-safe notes, recorded not fixed

- **ruff exit 2 with partial modification.** `ruff check --fix` can modify
  some files and still exit non-zero. The mechanism's own guards end this
  defensibly: every changed file's bytes are snapshotted before the
  repair, all checks run again afterwards, and only the new results count
  — a previously-green check now red puts the bytes back. Recorded because
  the exit code alone does not tell the whole story; the snapshot does.
- **Cancellation during the re-run.** A cancel between the repair and the
  completion of the re-run leaves the repaired files in place and reports
  the run as cancelled, not as passed — the put-back path is never
  reached, but nothing is claimed either. Fail-safe by design; recorded
  for the record.

## The F16 comment said what the code does not (`562646e3`)

The F16 comment in `inference_loop.py` said the read-set reset is per
task. The code resets per run (each message); the task boundary is
`task_lifecycle.py`'s, and the knowledge set's lifetime is the regression
the full run caught (`4502f598`). Comment-only fix: the comment now names
both lifetimes and the pinning test. Two different resets, two different
lifetimes — the prose had collapsed them.

## What the review verified and left alone

- D5's ACP settings/session mechanism, D6's scanner table and its "not
  checked, never no findings" rule, and the D2/D3 wiring were read in
  full; no bug found beyond what is recorded above. D6's seven-scanner
  table matches the ticket's modes, and `scanners.py` runs every program
  through `run_sandboxed` with `trusted_program` (SEC-4).
- Night-3's lessons were applied to every fix: the ordinary case tried
  first (the standalone `==`/`!=`, the leak test, the Linux warning text);
  false alarms get the similar-right case pinned in the same test; caches
  and sets record everything that can make them wrong (the `originals`
  dict); what a user decides is never cut off (no assertion was weakened
  anywhere).
- SEC-3/SEC-4 hold everywhere: no new raw subprocess, no program by name
  outside `trusted_program` or the sandbox.

## TASKLIST statuses set by this review

- FA26-F2 → done (`fe190ff4`, `4502f598`; on `feat/night-4`, unmerged).
- FA26-F3 → done (`49979f97`, `b390f72a`; on `feat/night-4`, unmerged).
- SM-1 … SM-8 stay open (NIGHT-5's N3); FA26-F8 stays open (N2);
  NIGHT-5's N1 is marked fixed above.

## The final canonical runs (the review's)

The canonical command ran **twice** on the review's final code commit
(`562646e3`), nothing else running; this review's docs edits (TASKLIST,
NIGHT-5, this report) were applied to the working tree during the runs,
and the documentation-contract suites passed in both.

- **Run 1** — one failure listed:
  `tests/unit/test_bash_relative_executable_resolution.py::test_real_spawn_relative_resolves_against_parent_cwd_absolute_does_not`.
  The captured output truncated right after that FAILED line — the count
  line was lost, as in night 4's final run — so "exactly one" is not
  provable from it, and any further failure would have been lost to the
  truncation. That is why run 2 was made. Alone after run 1: **3/3 pass**
  (0.36 s, 0.28 s, 0.28 s).
- **Run 2 — the verdict: two failed**, and the captured output ends at
  the short summary listing exactly those two (the same truncation
  pattern the closing note above records for night 4's final run; the
  summary is the failure list; the count line was not captured, as
  there). No other failure.
  1. The same bash-resolution flake — **3/3 pass alone** (0.38 s,
     0.28 s, 0.28 s), failed in parallel. Both results recorded per the
     rule. Fourth consecutive full-run failure on this machine (night 4's
     two runs plus these two) — recorded as a data point in NIGHT-5's N4.
  2. `tests/e2e/test_tui_one_question.py::test_one_question_and_one_line[alt+n-Denied-size0]`
     — on N4's list ("flaked in one of night 4's full runs"). **Not a
     parallel-only flake**: alone it failed 1 of 3 (7.49 s fail; 7.63 s,
     7.50 s pass), and a diagnostic loop passed 3 then failed the 4th on
     the same assertion — after "Done." is visible,
     `visible_text(app).count("Denied:")` is 0: the one-line denial is
     not in the visible window (scrolled out or render lag). Both results
     recorded per the rule. It is in `tests/e2e/` — the other agent's
     window — so it is recorded for N4 ("wait on the event, not the
     clock"), not fixed here.

The review ends with the branch pushed: five fix commits, the docs entry,
the TASKLIST statuses set, NIGHT-5 updated (N1 fixed; the N4 data points
added), and this report complete. The owner's own review with behaviour
remains the owner's.

# Second review of night 4 (Claude, 2026-12-31)

Merged into `review/night`. Good: the honest report, the one full run at the end, the cause of N1. What
the tests of the tickets did not try is in `tests/unit/test_review_of_night_4.py`, each red first.

| Ticket | Found | Now |
|---|---|---|
| D5 | `load_session` for another folder took the trust of the first folder along, and `new_session` for another folder used its settings before it refused | one window, one project, before anything of the folder counts |
| D5 | an app that starts with a saved session never read the project settings (`read_only` did not count) | read as in `new_session` |
| D4 | `ruff --fix` repaired the old code of the file too: imports that were there for years | a repair that touches a line of somebody else is put back |
| D6 | the readers of `osv-scanner` and `govulncheck` expected a form that these programs do not print: always "no findings" | read from the source of the programs, `osv-scanner` tried |
| D6 | `osv-scanner` without a network prints an empty list and ends with 127: "no findings" | "not checked" |
| D6 | `pip-audit` looked at the packages of CodingAgent itself, not at the project (the 322 findings above) | the pinned requirements files that changed |
| D6 | one changed manifest: the others were missing in "before", so every old finding was new | all manifests are there |
| D6 | "before" could not be scanned: every finding was asked as new | said, not asked |
| D6 | the cache did not see the repair | the files as they are now belong to it |
| D6 | on Linux the sandbox hides `~/.local/bin`, `pipx`, `~/go/bin`: "not installed"; 12 of its own tests failed there | only the folders of the program are shown, read-only |
| D7 | `Array<string>`, `=>`, `->`, `<Panel>` were "compared": it does not compile, so it counted as noticed | a comparison has a space on both sides |
| D7 | a comment over several lines was changed and asked about | left out |
| D7 | tests that fail in the copy anyway "noticed" everything | first one run without a mistake |

**For the list.** An answer of a program is copied from a real run or from its source, not from memory.
"Before" has to hold everything that "now" holds. A check with a sandbox is tried on Linux too.

Trivy is not asked for container files: with `--scanners vuln` it reads packages only.
Changed tests of the ticket: the log of the invented program is inside the project (the sandbox of Linux
lets nobody write beside it), and the endless loop is endless only with the mistake.
