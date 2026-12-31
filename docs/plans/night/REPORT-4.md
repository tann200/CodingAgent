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
