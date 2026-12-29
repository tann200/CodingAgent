# Night summary — 2026-12-29, branch `feat/night-2`

One-page summary of the night's work. Full evidence, per-ticket done-when
verification and every copied command line: `docs/plans/night/REPORT.md`
(commit `16ffb65d`).

## Mission

Land tickets N1–N6 of `docs/plans/night/PLAN.md` in order on `feat/night-2`
(base `origin/review/night` @ `67143460`), each test-first with its own
commit and push, ending with `REPORT.md` per rule 9. Work only in
`CodingAgent-gpt`; never on `main`; no benchmarks; no package installs.

## Result — all six tickets done

| # | Ticket | Result | Commit |
|---|---|---|---|
| N1 | read a test report (CI-1) | done — 11 new tests | `eb26ef2b` |
| N2 | group failures by cause (CI-2) | done — 11 new tests | `ae6e37c0` |
| N3 | API keys encrypted on Windows (TUI-8) | done — 11 new tests + 3 e2e assertions updated | `423d7b01` |
| N4 | pack knowledge for the project (PK-22 part) | done — 22 new tests | `cd0912ec` |
| N5 | the TUI on Windows | done — no code change needed | none |
| N6 | MCP suggestions right (MCP-1 part) | done — 8 new tests + checker script | `04d895b0` |
| — | REPORT.md per rule 9 | written | `16ffb65d` |

Key numbers:

- 63 new tests, all passing; every ticket red-first, then green.
- N5: all nine named TUI e2e files pass alone on Windows — 90 tests, two
  full sweeps, zero failures, zero skips, so no repair commit was needed.
- `python scripts/gates.py lint` and `... types` green on the final branch
  state; pre-commit hooks passed on every commit.
- Branch `feat/night-2` is in sync with origin; `main` was never touched.

## Needs owner review (morning list)

1. **N3 changed an existing test** — the only existing-test change of the
   night. Three assertions in `tests/e2e/test_tui_user_journeys.py` encoded
   the pre-N3 plain-text `prefs.json`; the ticket's own done-when lines
   contradict each other on Windows. Changed to
   `key_store.reveal(stored) == secret`. See REPORT.md, N3 section.
2. **N3 DPAPI deviations** — two measured facts contradict the ticket's
   implication: `LocalFree` is a kernel32 export (not crypt32), and the
   flags argument of CryptProtectData/CryptUnprotectData sits in slot 6
   (slot 5 faults with an access violation). Documented in the commit.
3. **`sqlite` MCP preset is stale** — PyPI `mcp-server-sqlite` latest is
   612 days old; the new `scripts/check_mcp_catalog.py` flags it (exit 1).
   Not fixed: the ticket only named `time` and `github-read`.
4. **Eight interpretations** are listed under "Consolidated uncertainties"
   in REPORT.md (JUnit unstable/tries, N2 trace-line refinement, N4 skip
   set and sort order, the namespace-package caveat, etc.). None blocks a
   ticket; all are reversible readings.

## Open items after the night

- FA26 queue stays paused behind the night plan; owner-decision items
  FA26-33, FA26-F7, FA26-30, FA26-20, FA26-21/FA26-16 remain unanswered.
- `scripts/check_mcp_catalog.py` is not wired into CI; run it by hand or
  from CI when the MCP catalog changes (tests use no network).
- The N5 sweep scripts and logs live in
  `%TEMP%\opencode\n5_sweep\` and `n5_sweep2\` (temporary, not committed).
