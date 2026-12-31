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
