# Report D1 — Fair counting (SM-1), 2026-12-31

## Done

- **New files only, as the ticket says:** `scripts/bench_summary.py` and
  `tests/unit/test_bench_summary_metrics.py`. No other file changed. Nothing
  committed, nothing pushed. No benchmark started, no model server touched.
- `python scripts/bench_summary.py FILE [FILE ...] [--json] [--pack FILE]`
  reads the three known result forms (`bench_real_issues`, `bench_packs`, the
  old face-off form); an unknown form is refused with one sentence on stderr,
  exit code 2, never read half. One record per run; a missing value is
  `None`, never 0. Left-out (contaminated) runs are in no number except
  "left out"; a timeout counts as not solved and stays in the total. The
  same run in two files is counted once by `(task, agent, model, run)`; a
  conflict stops with one sentence. Model names are compared after the last
  "/" in small letters. The table says under itself that `claimed` is a
  different measure per agent, and a tie is called a tie; no winner is named
  and no percentage is shown at all (so the "no percentages under ten runs"
  rule holds by construction).

## Proof (last lines, copied)

```
python -m pytest tests/unit/test_bench_summary_metrics.py -q -p no:cacheprovider
...................                                                      [100%]

python scripts/gates.py lint
all gates passed

python -m pytest tests/unit/test_module_sizes.py tests/unit/test_dead_code.py tests/unit/test_documentation_and_ci_contracts.py -q -p no:cacheprovider
......................................                                   [100%]
```

After the review, two fixes went in with a failing test each first:
a per-model table now counts only that model's runs on its task lines
(`test_two_models_each_count_only_their_own_runs`), and a face-off entry
whose score is not a number keeps `solved` as `None` instead of raising
(`test_faceoff_entry_without_a_usable_score_is_not_solved`).  A face-off
entry with `checks: {}` and no score was already `None`: the empty dict is
guarded, so the reviewer's `all(...)` case could not fire.  `.codingAgent/
TODO.md` is the agent's own git-ignored checklist, not a repo file: `git
status` shows no tracked file changed, only the three new files untracked.

The A08 follow-up added two more tests, failing first: a result file nested
beyond the JSON parser's recursion is refused with one sentence (it was a
raw `RecursionError` traceback; `_read_json` now answers `BenchSummaryError`),
and a large flat file with 2000 runs counts every run.  Names that walk up
(`../../escape` as an instance, `../holdout` as a split, `..` in the file
path) were already data, never paths: that test passed before the repair and
the code was left as it was.

The last open question (sign-in, session, token at `median_tokens`) is a
keyword false positive: the "tokens" here are the model's output-token
counts from the result file.  `test_median_tokens_is_usage_data_only` shows
it and passed before any repair, so the code was left as it was: a run
without a token count is `None`, never 0, and no record carries a secret,
credential or session key.

## The hand count (the Done-when): 12 invented runs

The test file `test_twelve_invented_runs_hand_counted` builds one invented
`bench_real_issues` file with 12 runs (alpha ×6, beta ×4, delta ×2; models
`basalt/Qwen-X-30B` and `qwen-x-30b` are one model). Counted by hand:

- **codingagent** — 6 records, 1 left out (alpha run 3, contaminated), so
  5 counted. Solved: alpha 1, alpha 2, delta 1 → **3/5**. Claimed-but-wrong:
  beta 1 (alpha 3 claimed but is left out) → **1**. Median seconds of the
  solved runs: median(40, 45, 60) = **45.0**. Median output tokens of the
  counted runs: median(100, 500, 1000, 2000, 2500) = **1000**. Timeouts:
  **1**. Left out: **1**.
- **opencode** — 6 records, none left out, 6 counted. Solved: alpha 1,
  alpha 2, beta 1 → **3/6**. Claimed-but-wrong: alpha 3 (exit 0, not solved;
  delta 1 exited 1, so not claimed) → **1**. Median seconds of the solved
  runs: median(50, 60, 65) = **60.0**. Median tokens: median(700, 1200,
  1500, 2500, 3000) = **1500**. Timeouts: **0**. Left out: **0**.
- **Task lines** (counted runs, codingagent : opencode): alpha **2/2 :
  2/3**, beta **0/2 : 1/2**, delta **1/1 : 0/1**.

The test asserts exactly these numbers, both in the JSON and in the rendered
table, and it passed.

## Where the ticket is not clear, and what I did (no guessing, recorded)

- The "Do" line names `--json` only, but rule 5 needs `--pack FILE`; I read
  `--pack` as an additional optional flag and implemented both.
- A `bench_packs` run carries no `result_outcome`, so the CodingAgent claim
  is **not known** from that form: `claimed` is `None` there, and
  `false_success` with it. OpenCode's claim is read from `status == "exit 0"`
  (the file's own record of the exit code). The table's footnote covers this.
- The old face-off form has one run per task and agent: `solved` is derived
  from its `checks`/`score`, `seconds` from `elapsed_s`; tokens, timeouts and
  contamination are not in that form, so they stay `None`/absent.

## Open

- Nothing has run against a **real** result file yet: the ticket forbade
  starting a benchmark, and the only real file on disk is the old face-off
  one; a first real run of the script over the 2026-12 output files is left
  to the owner.
- `claimed` for CodingAgent from pack files stays `None` until `bench_packs`
  records `result_outcome` (owner's file, not touched per the ticket).

## The review (Claude, 2026-12-31)

Written by CodingAgent with qwen4 without a window: 8.6 minutes, 74 turns, no help. Taken over with two repairs, each with a test:

- A run that timed out counted as solved when the files on disk passed. A timeout is never solved now.
- What a file does not say was printed as 0 ("claimed-wrong" of CodingAgent in pack files, timeouts of the old form). It is a dash now.

What the run showed about CodingAgent itself: HL-9, HL-10 and HL-11 in the [task list](../../TASKLIST.md).

## Re-landed on `feat/night-5` (2026-12-31)

NIGHT-5's N3 named this commit as SM-1's prerequisite — "re-land it or redo
it before the bench work". Re-landed as `0b98c4ff`: `git cherry-pick -x
1d05d088` from `origin/review/night` onto `origin/main` (`d0fe71f8`). It
applied clean — the intervening `75fe6d4d` touches only
`tests/e2e/test_tui_menu_focus.py`, which this commit does not touch.

Verified on the new branch, nothing else running:

- `test_bench_summary_metrics.py`, `test_unfinished_closing_words.py`,
  `test_change_areas.py`: **67 passed**.
- `test_change_questions.py`, `test_change_scenarios.py` (the change-review
  patterns, including the `median_tokens` fix): **46 passed**.
- `scripts/gates.py lint` and `types`: all gates passed. Module sizes, dead
  code, documentation and CI contracts, hygiene invariants: **42 passed**.

The TASKLIST lines that landed with the commit were accurate on the branch
at the time: SM-1 done (written by CodingAgent with qwen4 as D1, reviewed
by Claude, re-landed here), and HL-9, HL-10, HL-11 open.

Update (2026-12-31, later the same day): `main` was fast-forwarded to
`origin/review/night` (`4b1c6d20`) once its GitHub checks went green — the
owner directed the update. SM-1 (`1d05d088`) is on main natively now, so
the re-land cherry-pick is no longer needed: `feat/night-5` was reset to
the new main and carries only this record. HL-9, HL-10 and HL-11 were
closed on `review/night` by `f8dca6fd` and are done on main. The one full
run of the branch follows at the end of its next ticket batch, per the
night rules.
