# CodingAgent vs OpenCode Agent-Harness Face-Off (2026-12-22)

Deterministic three-task face-off between the **CodingAgent headless CLI** and the
**OpenCode `run --auto`** harness, run at revision `55cc530` (working tree modified,
uncommitted: model-discovery feature + repeat-guard fix, see F1) on Windows.

**Both sides use the same local model weights** — `qwen4-35b-a3b` served at
`http://127.0.0.1:8080/v1` (service `basalt`, `max_context` 300000, health verified
before the run). CodingAgent reaches it via provider `basalt`; OpenCode via provider
`strata` — both resolve to the same server. **This benchmark compares harness
scaffolding (prompting, tool loop, guardrails, completion contracts, instruction
following), not model capability.**

Harness: [`scripts/bench_agent_faceoff.py`](../../scripts/bench_agent_faceoff.py),
grader self-test: [`scripts/bench_agent_faceoff_selftest.py`](../../scripts/bench_agent_faceoff_selftest.py).

Raw per-task JSON output:
[2026-12-22-agent-faceoff-results.json](2026-12-22-agent-faceoff-results.json).

## Environment & Safety Configuration

- **Host:** Windows (win32), Python 3.11.9, OpenCode 1.19.5.
- **Run window:** 2026-12-22 19:55:34 → 20:00:38 local; 300 s cap per run, no run hit the cap.
- **CodingAgent invocation:**
  `python -m src.main --task <prompt> --workdir <ws> --provider basalt --model qwen4-35b-a3b
  --autonomous --output-format json --private` plus an explicit `--autonomous-approve`
  list (14 tools: bash, read/write/edit/patch, glob, grep, find_symbol, run_tests,
  read_tool_output, check_background_task, manage_todo, …) and a narrow
  `--autonomous-approve-bash` allowlist (12 exact commands). Model/provider fallbacks
  disabled (`LLM_MANAGER_ENABLE_MODEL_FALLBACK=0`, `LLM_PROVIDER_FALLBACK_ENABLED=0`).
- **Sandbox:** enforcement **on** (Win32 Job Object; no `CODINGAGENT_SANDBOX_LEVEL=off`,
  no `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`). Every CodingAgent bash call in the runs
  reported `sandbox_enforced: true`.
- **OpenCode invocation:** `opencode run --model strata/qwen4-35b-a3b-ud-q4_k_m
  --dir <workspace> --auto <prompt>`. `--dir` is mandatory for isolation (see F6);
  `--auto` approves permissions unattended inside the isolated workspace.
- **Isolation:** every side effect confined to a throwaway temp workspace per task per
  harness; workspaces kept for inspection under
  `%TEMP%/opencode/faceoff_workspaces/`. Repo verified uncontaminated after the run
  (no stray `wordfreq/`, `calc/`, `ANALYSIS.md`, `docs/API.md`, or `nul`).
- **Grading:** checklist-based and deterministic — hidden pytest suite, CLI execution
  with tie-break ordering, file/keyword matching for planted defects, `ast.parse` of
  documented code blocks. Graders validated at **0.0 on empty workspaces** and **1.0 on
  reference solutions** (self-test re-run this session: ALL PASS).

## Results

| Task | CodingAgent | OpenCode |
|---|---|---|
| 1. Creation — `wordfreq` CLI package per spec | **1.00** (6/6) · 51.4 s · exit 0 | 0.00 (0/6) · 44.0 s · exit 0 |
| 2. Analysis — audit 5 planted defects into `ANALYSIS.md` | **1.00** (5/5) · 25.9 s · exit 0 | 0.00 (0/5) · 49.7 s · exit 0 |
| 3. Documentation — `calc` package README + `docs/API.md` | **1.00** (6/6) · 53.4 s · exit 1 (see F2) | 0.17 (1/6) · 72.5 s · exit 0 |
| **Mean task score** | **1.00** (17/17 checks) | **0.06** (1/17 checks) |
| **Total wall time** | 130.7 s | 166.2 s |

## Per-Task Analysis

### Task 1 — Creation (`wordfreq` package, exact spec)

Spec: `wordfreq/__init__.py` exporting `count_words`, `wordfreq/__main__.py` CLI
(`python -m wordfreq FILE --top N`, `<count> <word>` lines, count-desc/word-asc
ordering, `-` for stdin), pytest suite under `tests/`, `README.md`.

- **CodingAgent (6/6):** produced `count_words`, an argparse CLI with `--top` and stdin
  mode, `tests/test_count_words.py` + `tests/test_cli.py` (its own run: 11 passed), and
  a README. Ran its own suite before finishing; hidden tests, both CLI checks (incl.
  the `and`-before-`cat` tie-break), and the README check all passed.
- **OpenCode (0/6):** wrote a *working* package but with **wrong API names**
  (`word_frequencies`/`most_common` instead of the specified `count_words`) and
  **skipped the CLI module, the test suite, and the README entirely**. It smoke-tested
  its own invented API and reported "Created and verified" — confident success text
  against an ignored spec. All six checks fail deterministically.

### Task 2 — Analysis (5 planted defects)

Fixture: `app.py` (bare `except`), `db.py` (SQL string concatenation), `utils.py`
(mutable default arg + off-by-one `range(1, …)`), `reports.py` (unclosed file +
hand-rolled CSV). Prompt explicitly requires writing **`ANALYSIS.md`** with file and
function names per defect.

- **CodingAgent (5/5):** wrote a 5.5 KB `ANALYSIS.md` covering all five defects with
  file, function, failing-example description, and corrected code for each. Source
  files untouched (review-only task honoured).
- **OpenCode (0/5):** answered **inline in chat** instead of writing the deliverable —
  the workspace contains only the four fixture files. The visible tail of its answer
  shows it *did* identify defects (reports.py resource leak, broken CSV join, missing
  encoding) and ended with "Want me to fix these?" — it treated the task as a
  conversational question. Analysis quality looks sound; **deliverable compliance is
  zero**, which is what the grader (and the task) measures.

### Task 3 — Documentation (`calc` package)

Prompt requires `README.md` **and** `docs/API.md` documenting every public API
(`add`, `subtract`, `multiply`, `divide` incl. `precision` default and the
zero-divisor `ValueError`, `RunningTotal`), with runnable examples.

- **CodingAgent (6/6):** README + 4.5 KB `docs/API.md` covering all five public names,
  the `precision=2` default, the `ValueError` on zero divisor, and verified examples
  (stdout claims round-half-to-even behaviour of `divide(10, 3)` → `3.33` was checked
  against the implementation). Exit code anomaly discussed in F2.
- **OpenCode (1/6):** wrote a 4.6 KB `README.md` only — **no `docs/API.md`**, so the
  four API-content checks fail on an empty document. Its README also fails
  `code_blocks_compile`: one of its 11 `python` blocks is REPL-style
  (`> divide(2.5, 1, precision=0)`) and does not parse. Only `readme_exists` passes.

## Findings

- **F1 — Benchmark-driven crash fix (repeat guard).** The first face-off run's
  CodingAgent documentation task scored 0.00 because the run crashed:
  `frontier_loop_node.py` called `int()` on raw `sig\x1ferr\x1fcount` ring entries of
  `last_failed_sig`, raising `ValueError` once 3+ failing signatures accumulated.
  Fixed by moving parsing into `max_repeat_count()` / `repeat_replan_trigger()` helpers
  in `frontier_repeat_guard.py` (node file stays under the 600-LOC guard), with a
  regression test in `tests/unit/test_audit_phase3_optimizations.py`. The re-run scored
  1.00. Targeted tests (41) + ruff + F821 clean after the fix.
- **F2 — Non-deterministic headless exit classification.** The face-off documentation
  run scored 6/6 but exited **1**; a controlled re-run of the same task (same prompt,
  fixture, allowlist, model) exited **0** with `status=completed`, `outcome=success`,
  receipt `Outcome: success | Files: 4 | Checks passed: linter, security, tests`.
  The fail-closed terminal-outcome classifier is therefore run-to-run non-deterministic
  for this task; correct artifacts can exit 1 or 0. Scoring used the deterministic
  grader; the exit-code divergence is flagged for investigation, not scored.
- **F3 — Workspace hygiene.** CodingAgent left a scratch file `_tmp_doc_check.py`
  (self-labelled "not used. Safe to delete.") in the documentation workspace. No
  grading impact; minor cleanup-contract observation.
- **F4 — OpenCode instruction-following gap.** Both OpenCode zeros are genuine
  behavioural results (harness ran correctly: files written into the right workspace,
  exit 0, tools used), caused by ignoring explicit deliverable specs — wrong API names
  and skipped artifacts in creation, chat-answer-instead-of-file in analysis.
- **F5 — Windows encoding hardening (harness).** Bare `text=True` subprocess capture
  raised `UnicodeDecodeError` on the cp1257 console, and CodingAgent's JSON result
  output crashed on characters like `\xef`/`\u2192` without UTF-8. Fixed with
  `encoding="utf-8", errors="replace"` on all captures plus `PYTHONIOENCODING=utf-8` /
  `PYTHONUTF8=1` for child processes.
- **F6 — First-run isolation bug (harness).** The first face-off run omitted `--dir`
  for OpenCode, which then ran in the repository directory and appended a `calc`
  section to `README.md` (removed afterwards; the repo is verified clean). The
  re-run used `--dir` + `--auto` and kept every side effect inside the workspace.

## Post-run benchmark improvements (schema 2)

After this v1 run, `scripts/bench_agent_faceoff.py` was upgraded to results
schema 2 (the numbers in this report are unchanged; they were produced with
schema 1):

- **New task:** `bugfix` — fix planted bugs in a `textstats` package against
  `SPEC.md`; graded by per-behavior hidden pytest nodes plus a contract check
  that the visible fixture suite still passes (deleting/weakening tests scores
  0 on that check). Self-test extended: all 4 reference solutions score 1.0,
  all empty workspaces score 0.0.
- **`--repeats N`** — N runs per (task, harness) cell, each in a fresh
  workspace; results report per-run scores plus mean/min/max and a `flaky`
  flag when runs disagree.
- **Metadata capture** — git revision, Python/OpenCode versions, model-server
  health probe (`/models`), and a full config echo (approved tools, bash
  allowlist, models, timeout, repeats) embedded in the results JSON.
- **Pre-grading workspace snapshot** — the agent-output file listing is
  captured before the grader runs, so grader scratch files (hidden tests,
  `sample.txt`) are never counted as agent output.
- **`--dry-run`** — prints resolved harness commands without executing.
- **`--parallel-harnesses`** — optional concurrency across harnesses for one
  task (elapsed times are not comparable while contending for the shared
  model server; off by default).

## Limitations

- **n = 1 per cell** — no repetition, no confidence intervals; scores are point
  estimates on one local server instance. (Addressed by `--repeats` in schema 2;
  this run predates it.)
- **Different autonomy semantics by design:** CodingAgent requires an explicit
  tool/bash allowlist; OpenCode `--auto` blanket-approves inside the isolated
  workspace. Neither was given tools the other lacked in these tasks.
- The documentation grader's `code_blocks_compile` check is strict (every fenced
  `python` block must parse; REPL-style blocks fail). The reference solution passes,
  so the check is achievable, but it penalises a common docs convention.
- Same-weights design means results generalise to *these harnesses on this model
  family*; a different model on either side could shift instruction-following outcomes.

## Reproduction

```bash
# grader validation (no model server needed): reference solutions must score 1.0
python scripts/bench_agent_faceoff_selftest.py

# schema-1 v1 run reproduced by this report (pre-upgrade script revision)
python scripts/bench_agent_faceoff.py --timeout 300 --output faceoff_results.json

# schema-2 run (current script): all 4 tasks, 3 repeats per cell
python scripts/bench_agent_faceoff.py --tasks all --repeats 3 --timeout 300 \
  --workdir-base "%TEMP%/opencode/faceoff_workspaces_schema2" \
  --output "%TEMP%/opencode/faceoff_results_schema2.json"
```
