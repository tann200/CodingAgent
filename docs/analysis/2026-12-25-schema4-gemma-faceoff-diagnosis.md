# Schema-4 gemma faceoff: results, failure taxonomy, and the bash-python fix

Date: 2026-12-25 · Scope: the 8-cell gemma-4-12b faceoff re-run on schema-4
tooling (`scripts/bench_agent_faceoff.py` @ bff478e), both harnesses on the
same server/model (`basalt/gemma-4-12b`, ctx 98304, MCP disabled globally).

## 1. Results

| task | codingagent | opencode | winner |
|---|---|---|---|
| creation (wordfreq CLI) | 0.00 · exit 1 · 296.5s | 0.00 · exit 0 · 251.5s | tie (both 0, different reasons) |
| analysis (5 planted defects) | **1.00** · exit 0 · 40.8s | 0.00 · exit 0 · 22.3s | CA |
| documentation (calc README+API) | 0.00 · exit 1 · 239.6s | 0.00 · exit 0 · 39.0s | tie (both 0) |
| bugfix (textstats vs SPEC) | 0.17 · exit 1 · 264.4s | **1.00** · exit 0 · 48.0s | OC |

Harness health: schema-4 validated end-to-end — zero hangs (the 5.4 h
pipe-EOF class is dead), zero compaction spirals (OC isolated prompt ~6.8k
tokens / 10 tools, 0 compactions per forensics), per-cell stdout/stderr
artifacts + atomic incremental results persisted for all 8 cells.

## 2. codingagent failure taxonomy (gemma-4-12b, three distinct classes)

### 2.1 creation — the bash-python trap + lint-only blanket rollback

Chain (full evidence in `faceoff_cell_artifacts/creation_codingagent_run1/`):

1. Model wrote all 4 files cleanly (2 read-before-write denials recovered,
   2 out-of-allowlist bash denials recovered). Gates worked as designed.
2. **Trap**: CA runs from `.venv` (uv-based). A uv venv's
   `Scripts\python.exe` is a trampoline that re-execs the BASE interpreter
   (uv CPython 3.13.11), so the loaded image directory is the uv dir.
   Windows CreateProcess searches the parent's app dir *before* PATH, so the
   bash tool's bare `python` silently resolved to uv-base WITHOUT venv
   packages: every `python -m pytest tests` died `No module named pytest`
   (rc=1) across 7 attempts (loop-breaker blocked identical repeats #1/#2).
   `shutil.which("python")` reported an unrelated system python (Python311),
   so the old `python -> sys.executable` rewrite (conditioned on which()
   being None) never fired; the sandbox PATH prepend (active bin dir) also
   loses to app-dir precedence. Reproduced byte-identically outside the
   bench.
3. CA's own verification ran pytest through the full venv path: the model's
   6 tests **PASSED** (receipt `checks_passed: [security, tests]`; pytest
   nodeids cache proves collection).
4. `run_targeted_ruff` (verification_helpers.py) flagged the test file:
   **exactly 3 F401 unused imports** (`pytest`, `io`,
   `contextlib.redirect_stdout`) — all auto-fixable, all in the test file;
   the package code was clean. Replay from the envelope-reconstructed files
   (ruff 0.15.1, same invocation) confirms.
5. Lint-only failure → fail-closed settlement → **all 4 files rolled back**
   (`receipt.settlement: rolled_back`, `reason: settlement_deferred`,
   outcome blocked, exit 1). Grader saw an empty workspace → 0.00.

Fix (commit 8a1544e): `_rewrite_bare_python()` in `src/tools/_bash_exec.py`
pins bare `python`/`python3` to `sys.executable` whenever CA itself runs
inside a venv (after all validation/approval gates, before both spawn
paths); the which()-None fallback is preserved. Named regression tests:
`tests/unit/test_bash_venv_python_resolution.py`; two pre-existing
pass-through-argv tests pinned to deterministic non-venv state.
Real-spawn proof (unmocked, post-fix): `bash("python -m pytest --version")`
→ rc=0 `pytest 9.0.3` (pre-fix: rc=1 no-pytest on the uv base); a spawned
script reports `venv_active=True` with
`executable=.venv\Scripts\python.exe`.

Re-run verification (2026-12-25, post-fix, same flags): the creation cell
flipped **0.00 → 1.00** — envelope `status: completed`, receipt `outcome:
success`, checks tests/linter/security all passed, settlement
`commit_requested`, all 6 grader checks true (22 turns / 373.5s; the model
self-verified with real pytest runs through the fixed resolution). The
lint-only rollback path was not exercised in this sample (linter passed);
§2.1's AU-10 argument stands on the pre-fix receipt alone.

**AU-10/TG-34 evidence**: tests passed, one ruff rule class (auto-fixable
F401) zeroed the run via blanket rollback. For the 12B tier, lint noise is
expected; the completion contract should auto-fix trivial lint or downgrade
lint-only failures to warnings instead of deleting verified-good work.

### 2.2 documentation — edit-precision loop → turn budget exhausted

`error: "Turn budget exhausted before task completion."` (24/24 turns,
checks empty, rolled back). Timeline from the envelope:

- Model wrote README.md, then its content contained a literal
  `[REDACTED]` token (gemma training-data artifact) where it meant
  "arithmetic".
- 2× `edit_file_atomic` failures: `old_string not found` after all five
  matching passes, closest match similarity 90% — the model edited against
  a misremembered version of its own file.
- Then 12 full README rewrites, the last 3 `no_change` (identical content)
  — the loop burned the remaining budget.

### 2.3 bugfix — trap + dead ends + edit loop → turn budget exhausted

`error: "Turn budget exhausted before task completion."` (24/24, rolled
back; score 0.17 = grader baseline partial after restore). Timeline:

- The same bash-python trap hit an *approved* command
  (`python -m pytest tests -q` → uv-base rc=1, twice).
- The model tried `pip install ...` to fix pytest → preflight blocked as
  dangerous (policy correct; with the fix in, the dead end is gone).
- 5× `edit_file_atomic` failures on `textstats/core.py` (old_string not
  found, similarity 96%) interleaved with 8 full rewrites; one write
  contained literal `\n` sequences → caught by sandbox validation
  (`Sandbox validation error: ... unexpected character after line
  continuation character`, with an actionable hint) — gates working.
- No verified completion within budget → blocked → rollback.

Cross-cutting: all three CA failures are the 12B model's precision/consistency
limits colliding with strict surfaces (verbatim old_string matching, exact
bash allowlists, lint gates). OC's more forgiving write-first flow let the
same model finish runs (at lower quality — see §3). This is the core
AU-10/TG-34 signal: tier-differentiated enforcement should repair (retry
edits with closer matches, auto-fix trivial lint, budget-aware nudge)
rather than nuke.

## 3. opencode findings (gemma-4-12b under isolation)

- creation 0.00 = clean model-capability failure: wrote `get_frequency`
  instead of the spec'd `count_words`, no `tests/` dir, `wordfreq/core.py`
  0 bytes, `Write /pyproject.toml` failed (`FileSystem.writeFile` error),
  exit 0. 24 calls / 0 compactions.
- analysis 0.00 (22.3s, 6 calls): bad glob (`[app,db,utils].py` → 0
  matches), audited 3 of 4 files, shallow findings — real but too fast.
- documentation 0.00 (39.0s, 12 calls): wrote only README.md, no API
  reference deliverable.
- bugfix **1.00** (48.0s, 16 calls): the genuine OC win of the suite.
- creation re-sample post-fix (78.4s, 7 calls, 0.00): OC's file tools
  failed on NEW paths in the empty workspace — `FileSystem.makeDirectory`
  errors ×3 (×2 on `wordfreq/__init__.py`, a dir bash `mkdir` had just
  created; ×1 on the workspace root for `pyproject.toml`), while bash
  mkdir/touch/heredoc on the same paths all succeeded. The first-run
  sample showed the sibling variant `FileSystem.writeFile` on
  `pyproject.toml`. In both samples the model claimed success despite the
  failed writes. The bugfix cell (existing fixture files) had no such
  failures (1.00) — flakiness clusters around creating new dirs/files on
  Windows. Saved as a potential upstream bug report:
  `2026-12-25-opencode-file-tool-flakiness-bug-report.md` (OC-side
  reliability observation, harness measurement, not a CA defect).

## 4. Fairness notes (post-fix)

- CA bash `python`/`python3` → active venv interpreter (3.13.11, pytest
  9.0.3 + project deps). OC bash → PATH python (3.11, pytest 9.0.2).
  Both harnesses can now self-verify with bare `python -m pytest`.
- Residual asymmetries (documented, not defects): CA runs read-before-write
  + exact-allowlist bash + lint gates; OC's tool policy differs. That is a
  harness property, part of what the faceoff measures.
- `py` launcher and versioned interpreters (`python3.11`) are deliberately
  NOT rewritten (only bare `python`/`python3`).

## 5. Python runtime note (owner question, 2026-12-25)

"Does CA's python need updating to a more modern mainstream version?"

- Not for this bug, and it would not have prevented it: the trap is
  distro/version-independent — every Windows venv (uv or stdlib `venv`)
  re-execs the base image through a launcher, so app-dir precedence
  hijacks bare `python` the same way. The code fix pins resolution
  deterministically on any Python.
- The venv base (uv-managed CPython 3.13.11) is already NEWER than the
  machine's mainstream PATH pythons (3.11 / 3.10).
- Legitimate hygiene gap: the CI unit matrix covers 3.11/3.12 while the
  local venv is 3.13.11 — local runs ahead of the CI-tested range.
  Candidate task (TASKLIST): add 3.13 (and evaluate 3.14) to the CI unit
  matrix; optionally rebase the dev venv onto an official CPython build.
  Not a prerequisite for the bash-python fix.

## 6. Next steps

1. ~~Re-run the creation cell~~ DONE (2026-12-25): CA creation **0.00 →
   1.00** post-fix; OC re-sample 0.00 (FileSystem flakiness — §3).
2. Queued: Phase-2 f2p/p2p verification (`verify_instances.py`) → LCB
   slice → real-issues pack port → real-instance bench → TG-33 replay →
   TG-34 implementation → AU-9.
3. AU-10/TG-34 input: §2.1 (lint-only rollback), §2.2/2.3 (edit-precision
   loops, budget exhaustion) are concrete receipts for tier-differentiated
   enforcement design.
