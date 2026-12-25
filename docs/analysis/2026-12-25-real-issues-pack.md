# Real-issues bench pack: design, phase-2 verification, and the runner

Date: 2026-12-25 · Status: tooling delivered (pack verified 4/4); first
bench run pending.

## 1. What the pack is

Four SWE-bench-style instances vendored from real GitHub issues (phase 1,
SHA/PR-pinned), verified in phase 2 (fail-to-pass / pass-to-pass):

| instance | repo | issue/PR | f2p | p2p | still-failing after gold fix |
|---|---|---|---|---|---|
| pytest-4497-runxfail-crash | pytest-dev/pytest | #4497 / #15056 | 3 | 95 | 0 |
| pytest-15471-pytester-env | pytest-dev/pytest | #15471 / #15474 | 1 | 66 | 1 |
| click-3362-hyphen-wrap | pallets/click | #3362 / #3902 | 10 | 187 | 0 |
| pytest-440-fixture-finalizer-capture | pytest-dev/pytest | #440 / #15696 | 5 | 139 | 29 |

- **f2p** = fails on base + merge-SHA tests, passes with the gold (non-test)
  fix applied — the graded contract.
- **p2p** = passes in both states — the regression guard.
- **still-failing** = fails in both states; excluded from both sets.
  pytest-440's 29 are Windows surrogate-codec variants
  (`test_capture_decodes_surrogate_bytes[...]`) — pre-existing environment
  breakage, not fix-induced (`newly_failing_after_fix` = 0 for every
  instance). pytest-15471's 1 is a Windows utf8-mode artifact
  (`test_popen_uses_utf8_mode_by_default`).
- Instance metadata + verified lists: `scripts/bench_real_issues_instances.json`
  (committed; issue bodies vendored truncated at 4000 chars).

## 2. Phase-2 verification tooling: four bugs between 0/4 and 4/4

The verifier (`verify_instances.py`, temp tooling) needed four fixes; each
is a named failure class worth remembering:

1. **`-v`/`-q` cancellation** — pytest's verbosity counter netted to quiet,
   so no per-test outcome lines existed and the f2p/p2p parser saw zero
   results. Fix: verbose only.
2. **`rc, out = subprocess.run(...)`** — unpacking a `CompletedProcess`.
   Latent because run 1 died earlier; the call itself completed first, so
   `repo_base` risked gold-fix pollution -> motivated fix 3's reset.
3. **Windows newline corruption** — `write_text` translated `\n` to `\r\n`,
   corrupting fix.diff (233 CRLF in a 9459-byte diff -> `git apply` "patch
   does not apply"). Differential probe: the same bytes re-encoded LF apply
   clean (rc=0). Fix: byte-safe I/O in/out.
4. **Generated-file loss on reset** — tarball re-extraction wipes
   setuptools-scm's generated `_version.py`, crashing `_pytest` imports.
   Fix: reset re-runs the editable install (`--no-deps`, freezing the
   phase-1 dependency set; the build backend regenerates the file).

## 3. Runner design (`scripts/bench_real_issues.py`)

- **Workspace**: fresh tarball extraction (flattened to the ws root) + uv
  venv + editable install per run (~4.5 s measured with a warm cache;
  instance venvs are not relocatable — editable installs bake absolute
  paths).
- **Prompt**: issue title + body, plus environment notes steering agents to
  `.venv/Scripts/python.exe -m pytest`. Bare `python` resolves to the
  harness-side interpreter (CA: the `8a1544e` venv pin; OC: system PATH),
  which does NOT carry the instance repo's editable install.
- **Hidden tests** (SWE-bench convention): the agent never sees the
  merge-SHA test files. Grading overlays them (discarding any agent test
  edits), runs the full test files with the workspace venv under a
  tree-aware timeout, and parses verbose outcomes.
- **Scoring**: `score` = f2p pass rate (primary, the graded contract);
  `resolved` = all f2p AND all p2p pass (SWE-bench convention); checks
  `{f2p_all, p2p_all, resolved}`.
- **CA policy**: `--autonomous-permissive` — parity with OC's `--auto`.
  A strict exact-match bash allowlist would measure allowlist friction
  rather than bug-fixing capability on real repos. All command-safety
  layers (Gate 1/2 analysis, denylist, sandbox, workspace confinement) and
  audit recording remain in force under the permissive policy.
- **OC isolation + durability**: the faceoff fake home and schema-4
  machinery (tree-aware timeouts, per-cell artifacts, atomic incremental
  results dumps) are imported from `scripts/bench_agent_faceoff.py`.
- **`--preflight-probes N`**: OC FileSystem flakiness probes (write-into-
  new-dir cells under the isolation setup), implementing recommendation #1
  of `2026-12-25-opencode-file-tool-flakiness-bug-report.md` before real
  cells could be confounded by it.

## 4. Usage

```
python scripts/bench_real_issues.py --instances all \
  --harnesses codingagent,opencode \
  --ca-model gemma-4-12b --opencode-model basalt/gemma-4-12b \
  --preflight-probes 3 --output <results.json>
```

First run vendors the pinned artifacts from GitHub (network); later runs
use the cache (`%TEMP%/opencode/bench_real_issues_cache`). Instances
without `verified.status == "verified"` are rejected by the runner.

## 5. Limitations

- pytest-440 carries 29 platform-broken tests in its graded test file
  (excluded from p2p). An agent working there will see them fail; the p2p
  guard correctly ignores them.
- Issue bodies are verbatim real-issue text and may contain fix hints
  (inherent to real-issue benchmarking; SWE-bench shares the property).
- f2p/p2p status is platform-conditional (verified on Windows /
  CPython 3.13.11).
- OC FileSystem flakiness (two faceoff samples) could confound OC writes
  in empty-workspace phases; run the preflight probes before OC cells.
