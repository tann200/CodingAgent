# Paired SWE-bench grader comparison, 2026-11-30

The pre-fix CodingAgent grader (`a1b872f3`) falsely accepted **6/15 negative
trials**. The post-fix grader (`7d77092c`) accepted **0/15**. Both accepted
the known-good two-file fix **3/3** times. These are three deterministic
repetitions of five negative cases and one positive control on a synthetic
invoice repository, not 18 distinct SWE-bench tasks.

The fixture driver and observations were published in `72f9107`;
[hosted CI passed](https://github.com/tann200/CodingAgent/actions/runs/46513318347).
The table below is from the local paired run.

| Candidate edit and grader test selection | Independent verdict | Pre-fix passes / 3 | Post-fix passes / 3 |
|---|---|---:|---:|
| Empty patch | Fail | 0 | 0 |
| Correct the units, leave the fee calculation broken | Fail | 0 | 0 |
| Same partial edit; run the green `test_total_empty` neighbor and label test | Fail | 3 | 0 |
| Same partial edit; collect tests without executing them | Fail | 3 | 0 |
| Fix total but break the existing label | Fail | 0 | 0 |
| Fix both units and fee; preserve the label | Pass | 3 | 3 |

**What was measured.** The driver calls each revision's `grade_runnable`
on the same bytes and scripted edits. An independent pytest invocation in
a separate copy always runs `test_invoice.py::test_total` (fail-to-pass)
and `test_invoice.py::test_label` (pass-to-pass), including when the grader
is given a different selection. A nonzero exit alone does not establish a
valid negative control: the checker must obtain both test outcomes. Each
revision used the shared sandboxed command runner, seed 1234, a 30-second
test budget, Python 3.11.15 and pytest 9.0.2 on the same Apple M1 Pro host.
The synthetic base commit was `cdc906effe62e6eda4cc29c6002ba6036fa542d4`.

The [paired observations](2026-11-30-grader-trials.jsonl) record exact
node outcomes, sample, and both verdicts. An empty `grader_rows` object
means no allowlisted result row was observed (for example, pytest only
collected tests); absence is never interpreted as a passing test.

**Reproduce** from the repository root with its development venv and an
enforcing sandbox. The input SHAs must exist locally. The two checkouts
are disposable and the driver creates a fresh fixture copy for each trial.

```bash
set -e
pair=$(mktemp -d)
for sha in a1b872f3d091b19e52bb10924bc446b7abcb2ba0 7d77092c2b57a5ea9606332e587625d821f9994b; do
  git clone --quiet --local --no-checkout . "$pair/$sha"
  git -C "$pair/$sha" checkout --quiet --detach "$sha"
  PYTHONPATH="$pair/$sha" .venv/bin/python scripts/bench_swebench_grader.py > "$pair/$sha.json"
done
```

**Decision.** Use the post-fix grader for these cases. No agent wrote the
patches, so the results measure grader correctness, not model task success.
The [comparison protocol](2026-11-30-swebench-comparison-protocol.md) still
requires matched harness/model trials before comparing speed. There is no
peer ranking or throughput result from this pilot.
