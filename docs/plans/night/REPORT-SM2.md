# SM-2 report — the real-issues benchmark pack, 4 → 20 verified tasks

Ticket: `docs/TASKLIST.md` SM-2 (P0). Date: 2026-12-31 (night shift).
Branch: `feat/night-5`. Verifier: `scripts/verify_instances.py` (stage 1,
commit `915a847d`), extended during this ticket with a per-test timeout for
hang-class instances and UTF-8-safe subprocess decoding on Windows.

## 1. What changed

- `scripts/bench_real_issues_instances.json`: 4 → 20 instances. Every
  instance now carries `split` (development / held_out) and `size`
  (small / medium / large); every `venv_extra_pkgs` entry is pinned with
  `==`; every `verified` block is the output of the permanent verifier at
  two passes from fresh workspaces.
- `scripts/bench_real_issues.py`: `--split` option (pure
  `select_by_split`), `split`/`size` in `_REQUIRED_FIELDS`, per-test
  timeout parity with the verifier, UTF-8/replace decoding of all
  subprocess output (the Windows cp1252 locale codec broke tqdm install
  output during candidate verification: `UnicodeDecodeError: 'charmap'`).
- `scripts/verify_instances.py`: per-test timeout passthrough
  (`pytest_timeout_seconds`), UTF-8/replace decoding.
- Tests: `tests/unit/test_bench_instance_pack.py` (new — the named test,
  written red first), `tests/unit/test_bench_real_issues.py` (count pin
  4 → 20 with the pack, split-selection tests), `tests/unit/test_verify_instances.py`
  (+1: a hang-class invented project gets a per-test timeout).

## 2. Candidate pool and eligibility

42 candidates were discovered from 12 repositories (shallow clones under
`%TEMP%/opencode/sm2_repos`, vendor cache pre-seeded from `git diff
base..merge` — the merged truth), then filtered:

1. **Issue resolved**: the reference must be an *issue*, not a PR. Evidence
   per instance: a closing keyword in the PR body, "Fixes <url>" in the PR
   body, a same-day close with an exact title match via the search API, or
   (once) an upstream issue for a port. Dropped for this reason:
   attrs-pr1692 (#1603 is a PR), click-pr3764 (#3739 is a PR),
   markdown-it-py-pr511 (#510 is a PR); weak and left out:
   markdown-it-py-pr484 (upstream #1213, same-day close without a body
   reference), pytest-pr15637 (#15684, same-day close, no body reference).
2. **One-pass verification with a non-empty f2p** (fresh workspace, state A
   = base + merge-SHA tests, state B = A + gold non-test fix):
   markdown-it-py-pr482 and requests-pr7502 were dropped for no f2p.
3. **Environment repairs discovered while verifying** (all recorded in the
   pack's `venv_extra_pkgs`, pinned): attrs conftest needs `hypothesis`;
   werkzeug conftest needs `ephemeral-port-reserve`; werkzeug
   `test_debug.py` uses `@pytest.mark.timeout` → `pytest-timeout`;
   packaging-pr1638 needs `pretend`; click-pr3582 needs `pytest<9`
   (click's `filterwarnings = ["error"]` plus pytest 9's
   `PytestRemovedIn10Warning`) → pinned `pytest==8.4.2`, the version it
   verified against; tqdm needs `pytest-asyncio` + `pytest-timeout`
   (addopts `--asyncio-mode=strict`); the rich/tqdm/pygments tarballs were
   re-seeded with prefix `{repo}-{merge_sha8}/` (the top-level directory
   name equalled the prefix name and broke the flatten step); tqdm tarballs
   got a `.git_archival.txt` member (setuptools-scm has no version source
   in a tarball; the probe installed tqdm 4.68.3). tqdm-pr1658 was renamed
   **tqdm-pr1767**: the "(#1658)" in the squash subject was the issue; the
   merged PR is 1767.
4. **Hang-class instances**: rich-pr4006's bug is an infinite loop — state A
   hung past the 900 s state timeout with no parseable outcomes. The
   verifier and runner now carry `pytest_timeout_seconds` (per-test
   `--timeout` via pytest-timeout); rich-pr4006 verifies with a 20 s
   per-test timeout (f2p 27, p2p 33). The invented-project test
   `test_a_hang_class_instance_gets_a_per_test_timeout` pins the mechanism;
   the 2026-12-31 C2/C3 artifacts are the red evidence on the real instance.

The resolved, verified pool at draw time: 7 small / 9 medium / 3 large
(19 candidates; the eligible pool is marked `_draw_eligible` in
`%TEMP%/opencode/sm2_candidates.json`).

## 3. The size rule (composite, faithful to the ticket's words)

The ticket asks for "~6 small (one place) / 7 medium (several places) / 3
large (several files)". File count alone gave 35/3/0 on this pool (too
small-heavy), so the recorded rule is composite:

- **small** = 1 source file AND < 3 source hunks ("one place")
- **medium** = 2–3 source files OR ≥ 3 source hunks ("several places")
- **large** = ≥ 4 source files ("several files")

Source portion = changed `.py` files outside test dirs
(`tests/`, `testing/`) and the `docs/`, `doc/`, `benchmarks/`,
`typing-examples/`, `scripts/`, `examples/`, `wiki/` trees; hunks are
counted in that portion only. Measured from the clones with
`git diff base..merge`.

## 4. The draw

Recorded seed: **20261231**. Quotas: large 3 / medium 7 / small 6. Project
cap: ≤ 5 tasks per project in total, counting the 4 existing development
instances (pytest ×3, click ×1 → new pytest ≤ 2, new click ≤ 4). Deal
order: scarcest stratum first (large, medium, small); within a stratum the
candidates are shuffled with the seeded RNG and taken while the project cap
allows. Overflow (a stratum running short of quota) would be filled from the
untouched pool in one further shuffled pass; it did not trigger. Split
assignment interleaves within each stratum: each item goes to the side with
the smaller running total, keeping 8 development / 8 held_out overall and
the per-size balance within 1.

Result (`%TEMP%/opencode/sm2_draw_result.json`): 16 tasks, exactly
6 small / 7 medium / 3 large, 8/8 split, per-size balance
large 2/1, medium 3/4, small 3/3. Skipped: pytest-pr15283 and
pytest-pr15559 (project cap), attrs-pr1593 (quota met).

The existing 4 stay in **development** (the ticket's reason: they are the
studied tasks).

## 5. The 20 tasks

The 4 original instances stay in development. The 16 new tasks are the
seed-20261231 draw; f2p/p2p counts are the definitive two-pass results
(§7).

| # | instance | issue | split | size | f2p | p2p |
|---|---|---|---|---|---|---|
| 1 | pytest-4497-runxfail-crash | pytest-dev/pytest#4497 | development | large | 3 | 95 |
| 2 | pytest-15471-pytester-env | pytest-dev/pytest#15471 | development | small | 1 | 67 |
| 3 | click-3362-hyphen-wrap | pallets/click#3362 | development | medium | 10 | 187 |
| 4 | pytest-440-fixture-finalizer-capture | pytest-dev/pytest#440 | development | large | 5 | 139 |
| 5 | markdown-it-py-pr469-nonascii-whitespace | markdown-it/markdown-it#1067 | development | large | 3 | 15 |
| 6 | pytest-pr14987-param-id-selection | pytest-dev/pytest#6626 | development | large | 12 | 134 |
| 7 | rich-pr3953-zwj-fix | Textualize/rich#3947 | development | medium | 2 | 47 |
| 8 | rich-pr3938-background-style | Textualize/rich#3838 | development | medium | 3 | 158 |
| 9 | tqdm-pr1767-disp-trim-paths | tqdm/tqdm#1658 | development | medium | 1 | 68 |
| 10 | packaging-pr1674-marker-pickle-extras | pypa/packaging#1673 | development | small | 2 | 186 |
| 11 | werkzeug-pr3357-null-in-request-args | pallets/werkzeug#3356 | development | small | 1 | 68 |
| 12 | packaging-pr1650-trailing-underscore | pypa/packaging#1644 | development | small | 2 | 1890 |
| 13 | pytest-pr14931-shared-warning-tracebacks | pytest-dev/pytest#14912 | held_out | large | 1 | 27 |
| 14 | markdown-it-py-pr480-multiline-ref-title | executablebooks/markdown-it-py#479 | held_out | medium | 2 | 1 |
| 15 | rich-pr3935-table-padding | Textualize/rich#3871 | held_out | medium | 2 | 14 |
| 16 | requests-pr7671-bytes-filename-guess | psf/requests#7662 | held_out | medium | 1 | 214 |
| 17 | click-pr3582-package-name-resolution | pallets/click#2331 | held_out | medium | 2 | 85 |
| 18 | werkzeug-pr3078-debugger-pin-init | pallets/werkzeug#3075 | held_out | small | 1 | 22 |
| 19 | werkzeug-pr3129-bearer-trailing-whitespace | pallets/werkzeug#3127 | held_out | small | 1 | 90 |
| 20 | rich-pr4006-grapheme-stuck | Textualize/rich#3975 | held_out | small | 27 | 33 |

Project counts (cap 5, at least 6 projects): pytest 5, rich 4, werkzeug 3,
click 2, markdown-it-py 2, packaging 2, requests 1, tqdm 1 — 8 projects,
20 tasks.

## 6. Issue-resolution evidence (the 16 new)

Every reference below is an issue, not a PR (each fetched record's
`pull_request` key is absent); 15 are closed, 1 open (recorded deviation).

| instance | issue | title | evidence |
|---|---|---|---|
| markdown-it-py-pr469 | markdown-it/markdown-it#1067 | Don't trim non-ASCII whitespaces | PR body: "Port of markdown-it #1074" which "Fixes #1067" — upstream issue (cross-repo, §9.1) |
| pytest-pr14931 | pytest-dev/pytest#14912 | Shared PytestWarning instances in deprecated.py accumulate tracebacks under -W error | search: title matches the merge commit's bug exactly; same-day close (2026-10-05) |
| pytest-pr14987 | pytest-dev/pytest#6626 | Test case selection cannot work if parametrised id generation contains | merge branch "fix-6626"; issue IS-ISSUE, closed 2026-12-28, title matches |
| markdown-it-py-pr480 | executablebooks/markdown-it-py#479 | Multiline link reference titles are accepted without a separator | PR body: closing keyword on #479 |
| rich-pr3953 | Textualize/rich#3947 | [BUG] If the text contains '\u200d', console.print may throw a RuntimeError | search: #3947 is the ZWJ RuntimeError report the PR fixes |
| rich-pr3935 | Textualize/rich#3871 | [BUG] Table padding is miscalculated in first column | PR body: "Fixes https://github.com/Textualize/rich/issues/3871" |
| rich-pr3938 | Textualize/rich#3838 | [BUG] Background color carries over onto the following line | PR body: "Fixes https://github.com/Textualize/rich/issues/3838" |
| requests-pr7671 | psf/requests#7662 | guess_filename() fails to ignore <...> pseudo-filenames when obj.name is bytes | search: title equals the PR's bug exactly; closed 2026-12-26 |
| tqdm-pr1767 | tqdm/tqdm#1658 | disp_trim is not called for all return values of format_meter | PR title carries "(#1658)"; #1658 is the bug report (the squash subject's number was the ISSUE) |
| click-pr3582 | pallets/click#2331 | version_option module name and package name are not equivalent | PR body: "#2331 is a report that @version_option is producing a RuntimeError" |
| packaging-pr1674 | pypa/packaging#1673 | A nested extra comparison can change after loading a Marker pickled with | PR body: closing keyword on #1673; closed 2026-12-30 |
| werkzeug-pr3078 | pallets/werkzeug#3075 | DebugApplication(..., pin_security=False) no longer works | PR body: closing keyword on #3075 |
| werkzeug-pr3357 | pallets/werkzeug#3356 | UnicodeDecodeError when null in request.args | search: #3356 title equals the PR's bug, adjacent numbers |
| werkzeug-pr3129 | pallets/werkzeug#3127 | WWW-Authenticate trailing white-space with empty parameters | PR body: closing keyword on #3127 |
| packaging-pr1650 | pypa/packaging#1644 | Requirement accepts several invalid ... | PR body: "Partial fix for #1644 (the identifier case)"; issue still open (§9.2) |
| rich-pr4006 | Textualize/rich#3975 | [BUG] split_graphemes infinite loop when string starts with zero-width | search: #3975 title matches the PR's bug exactly |

**Issue bodies that carried a patch were cut at the patch section** (the
ticket requires the issue text not to contain the fix; the cuts keep the
complete bug report — description, reproduction, traceback — and drop only
the patch):

- requests-pr7671 (#7662): cut at "### Suggested Fix" (the reporter's full
  diff): 1131 of 2235 chars kept.
- werkzeug-pr3129 (#3127): cut at "We are doing the following patch" (the
  reporter's own wsgi-server mitigation diff): 2315 of 2784 chars kept.

All other bodies are plain bug reports: no diff markers, no code fences
with patches (reproduction snippets only), and the four bodies longer than
4000 chars (rich-pr3953 39634, rich-pr3938 7235, rich-pr3935 6257) carry no
fix content in their first 4000 chars — the vendoring cap truncates them
without losing the report. pytest-dev/pytest#14912's body contains a prose
fix suggestion ("build a fresh instance per warn() ... or store text") but
no patch; recorded as the most prescriptive body in the pack (§9.5).

## 7. Verification record

- Re-verification of the existing 4 with the permanent verifier
  (2026-12-31, one pass, regression evidence): all 4 verify; the only delta
  against the 2026-12-25 phase-2 lists is pytest-15471-pytester-env gaining
  `testing/test_pytester.py::test_popen_uses_utf8_mode_by_default` in p2p
  (environment difference, recorded here). Their committed `verified` blocks
  are replaced by the two-pass runs below (uniform evidence).
- Candidate screening: one pass per instance (artifacts
  `%TEMP%/opencode/sm2_verified_[a-g2,c2,c3,c4].json` and the `sm2_c*_log`
  files); rich-pr3953/3938/3935 verified twice (C2 and C3, identical
  lists). No agent ran on any candidate (the ticket's trap): every
  verification here is the verifier's own state A/B machinery.
- **Definitive two-pass verification** (the pack's committed evidence),
  2026-12-31, four parallel batches from fresh workspaces, one shared
  pre-seeded cache (46 entries: 42 candidates + the existing 4 copied from
  the phase-2 cache):

  ```
  python scripts/verify_instances.py --pack scripts/bench_real_issues_instances.json \
    --instances <batch ids> --passes 2 \
    --cache-dir %TEMP%/opencode/bench_real_issues_cache_sm2 \
    --workdir-base %TEMP%/opencode/sm2_final_ws<N> --timeout 900 \
    --out %TEMP%/opencode/sm2_final_verified_<N>.json
  ```

  Batch 1: packaging ×2, markdown-it-py ×2, tqdm. Batch 2: requests,
  click ×2, werkzeug ×2. Batch 3: werkzeug, pytest ×3. Batch 4: pytest-15471,
  rich ×4. The four `--out` copies are merged into the committed pack
  (`sm2_merge_verified.py`); every instance's two passes gave identical
  lists.

  Per-instance results (f2p / p2p / unstable-left-out):

  | instance | f2p | p2p | still-failing | newly-failing | unstable |
  |---|---|---|---|---|---|
  | pytest-4497-runxfail-crash | 3 | 95 | 0 | 0 | — |
  | pytest-15471-pytester-env | 1 | 67 | 1 | 0 | — |
  | click-3362-hyphen-wrap | 10 | 187 | 0 | 0 | — |
  | pytest-440-fixture-finalizer-capture | 5 | 139 | 30 | 0 | — |
  | markdown-it-py-pr469-nonascii-whitespace | 3 | 15 | 0 | 0 | — |
  | pytest-pr14987-param-id-selection | 12 | 134 | 0 | 0 | — |
  | rich-pr3953-zwj-fix | 2 | 47 | 0 | 0 | — |
  | rich-pr3938-background-style | 3 | 158 | 0 | 0 | — |
  | tqdm-pr1767-disp-trim-paths | 1 | 68 | 0 | 0 | — |
  | packaging-pr1674-marker-pickle-extras | 2 | 186 | 0 | 0 | — |
  | werkzeug-pr3357-null-in-request-args | 1 | 68 | 0 | 0 | — |
  | packaging-pr1650-trailing-underscore | 2 | 1890 | 0 | 0 | — |
  | pytest-pr14931-shared-warning-tracebacks | 1 | 27 | 0 | 0 | — |
  | markdown-it-py-pr480-multiline-ref-title | 2 | 1 | 3 | 0 | — |
  | rich-pr3935-table-padding | 2 | 14 | 0 | 0 | — |
  | requests-pr7671-bytes-filename-guess | 1 | 214 | 0 | 0 | — |
  | click-pr3582-package-name-resolution | 2 | 85 | 0 | 0 | — |
  | werkzeug-pr3078-debugger-pin-init | 1 | 22 | 0 | 0 | — |
  | werkzeug-pr3129-bearer-trailing-whitespace | 1 | 90 | 0 | 0 | — |
  | rich-pr4006-grapheme-stuck | 27 | 33 | 0 | 0 | — |

  No instance had an unstable test (no list was left out anywhere); the
  still-failing counts are tests that fail in both states (never graded as
  f2p or p2p).  Every two-pass list is identical to the one-pass candidate
  screening evidence — the ticket's "both runs must give the same lists"
  holds for all 20.

## 8. Linux → Windows adaptations

- All subprocess decoding is UTF-8/replace (cp1252 broke install output).
- Instance venvs are built with `uv` (Python 3.13.11); the harness
  interpreter is 3.11.9.
- Per-test timeouts via pytest-timeout for hang-class instances.
- Workspaces are `%TEMP%`-based; tests that need Windows-unavailable
  facilities were left to the instances' own suites (no exclusion lists
  were needed — every drawn instance's test files run clean on Windows,
  recorded per instance in the verification record).

## 9. Deviations

1. **markdown-it-py-pr469's issue is cross-repo**: the local PR ports the
   upstream fix; the issue it fixes is `markdown-it/markdown-it#1067`
   (closed by upstream PR #1074), not an issue in
   `executablebooks/markdown-it-py`. The vendored issue text is the
   upstream issue's; the pack's `issue` field is 1067 with the upstream
   repo recorded in the report. The bench prompt quotes the vendored text,
   so the agent never needs the upstream repo.
2. **packaging-pr1650's issue (#1644) is open**: the merged PR says
   "Partial fix for #1644 (the identifier case)" — the fix is merged (the
   ticket's requirement) and its tests are the grading truth, but the issue
   itself was not closed by it. Recorded here; the instance stays.
3. **tqdm-pr1767's issue reference** comes from the squash-commit subject
   "(#1658)"; issue #1658 is the bug report the PR fixes (confirmed by
   title/body).
4. The size rule is composite (§3), not the ticket's bare file counts; the
   6/7/3 mix is achieved exactly under it.
5. **pytest-dev/pytest#14912's body is prescriptive**: it states the fix
   direction in prose ("fold the 11 into UnformattedWarning ... or store
   text and pass warnings.warn(TEXT, Category)") without any patch. It is
   kept: the implementation across the source files, the docstring
   mandate, and the f2p tests are still the task. Flagged here because it
   is the most solution-revealing body in the pack.
6. **Two issue bodies carried a patch and were cut at the patch section**
   (§6): requests-pr7671 and werkzeug-pr3129. The cuts are vendoring
   decisions, recorded with the kept lengths; the upstream issue text is
   unchanged on GitHub.

## 10. Stop condition

The task list is shown to the owner before SM-3 begins.

## 11. Full-run record (2026-12-31, end of the ticket batch)

Command (the night convention, NIGHT-4.md):
`python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -q
-n auto --dist loadfile -p no:cacheprovider -p no:logging --timeout=180
-m "not real_llm and not strata and not basalt and not quarantine"` —
nothing else running. Result: two failures, both pre-existing flakes, both
run alone per the flake rule (results recorded below):

1. `test_bash_relative_executable_resolution.py::test_real_spawn_relative_resolves_against_parent_cwd_absolute_does_not`
   — `FileNotFoundError: [WinError 2]` from `_winapi.CreateProcess` (a real
   spawn under `-n auto` contention). Alone: 3/3 passed. Known N4 flake.
2. `test_provider_settings_retry.py::test_connect_dialog_keeps_draft_until_saved[True]`
   — reproduced alone as a race, not the CreateProcess error (that one
   belongs to the test above): a background `ProviderStatusChangeEvent`
   reaches `answer_is_known` (`tui/tui_src/ui/calm_view.py:72`) before
   `#sb_provider` is mounted — `NoMatches`. The sibling `is_in_use` swallows
   the same race with a broad except; `answer_is_known` does not. Alone on
   HEAD (`ff28dfab`): 3 failures / 16 runs; alone on the base
   (`915a847d`): 2 failures / 15 runs — pre-existing and timing-dependent,
   with no causal path from this ticket (the test imports only `src/` and
   `tui/`; both commits touch `scripts/`, `tests/unit/`, `docs/` and the
   pack). The fix site is `tui/` (out of tonight's scope); the test is left
   untouched rather than weakened.

Everything else in the four offline suites passed. The full-run verdict for
SM-2: green modulo the two recorded pre-existing flakes.

## 12. The two flakes: fixed (2026-12-31, `feat/night-5`)

At the owner's direction ("fix the found issues"), both pre-existing
flakes of §11 are fixed on `feat/night-5`:

1. Provider-settings mount race — `e9da2891`: `answer_is_known`
   (`tui/tui_src/ui/calm_view.py`) guards its `#sb_provider` read like its
   sibling `is_in_use` and returns `False` while the bar is not mounted.
   Regression test in `tests/unit/test_provider_settings_retry.py` (a real
   empty-screen App raises the exact recorded `NoMatches`; `is_in_use`
   stays quiet, pinning the sibling pattern).
   `test_connect_dialog_keeps_draft_until_saved` ran 20/20 stable after
   the fix.
2. Bash relative-executable flake — `a9813d7a`: root-caused as N4 asked
   before a stable form. `main()` leaks `NoDefaultCurrentDirectoryInExePath`
   into the worker process with a bare `os.environ` write and never
   restores it; under `--dist loadfile` a `main()`-calling test runs
   earlier on the same worker in the full runs, and Windows then stops
   resolving the relative executable against the current folder — the
   recorded `WinError 2`. Fix: a conftest isolation fixture restores the
   session-start environment after every test; the test delenvs the rule
   so its premise (the default Windows rule) holds whatever the session
   started with. Pin test in `test_programs_of_the_project.py` reds
   `'1' == None` without the fixture. The named test: red for the right
   reason after a `main()`-calling test in the same process, 3/3 pass
   alone after.

Final full run (the night command, nothing else running) on `a9813d7a`:
`EXIT=0`, every suite at 100%, no failure or error in the progress output;
the count line was lost to the same capture truncation the previous runs
recorded. Neither §11 flake recurred.
