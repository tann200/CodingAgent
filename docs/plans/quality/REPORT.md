# Quality report — the quality plan, ticket by ticket

Written after each ticket (quality shift, same rules as the day shift). One page
per ticket at most. Every command below was run in
`C:\Users\Kasutaja\repositories\CodingAgent`; the last lines are copied, not
retyped. Work is on `feat/quality-1`, created from `origin/review/night`
(`e1265a6b`). The day report (`docs/plans/day/REPORT.md`) keeps the day
history; its open points (owner decisions on folders, the Jenkins/Allure
confirmations — "No jenkins or allure yet") carry over unchanged.

## Baseline — what `tests/unit` looked like before the first ticket

Run at `e1265a6b` plus the first Q1 edits (the Q1 code is inert for every
other test): `python -m pytest tests/unit -q -p no:logging --timeout=600
-o addopts= --tb=line`. Two findings, both recorded, neither hidden:

- **Environment failures, present at any commit on this machine: 23.** Ten
  in `test_basalt_local_provider.py` and ten in
  `test_strata_local_provider.py` (`TestBasaltLiveProvider`,
  `TestBasaltComplexTasks` and their strata twins) need a live local
  provider at `127.0.0.1:8080`, which is not running (`WinError 10061`,
  connection refused). Three need the `C:\Users\R5\` profile path that
  exists only on the R5 machine, all with the same denial
  (`sandbox: Windows Job Object backend failed ([WinError 1920] …
  'C:\Users\R5\AppData\Local\Microsoft\WindowsApps\python.exe')`):
  `test_bash_background_job_object.py::TestLiveBackgroundJobObject::test_live_bash_bg_spawn_reports_job_object_and_reaps`,
  `test_bash_fixes_regression.py::TestBashInterruptedFlag::test_timeout_sets_interrupted_true`
  (the interrupted flag is never set when the job object cannot start) and
  `test_ticket_loop_checks_work.py::test_real_commands_run_and_only_the_listed_ones`
  (the real command it runs is denied by the same backend; reproduced
  alone, outside any change of this branch). The partial baseline saw the
  first twelve of them (the provider and bash files come before the 28 %
  mark); the strata file and the ticket-loop test sit after it. None is a
  regression of this branch.
- **One test kills the whole run under load.**
  `test_compaction_keeps_findings.py::test_notes_call_is_bounded` spends
  87.5 s inside tiktoken on a `"y" * 400_000` input — the pre-tokeniser is
  quadratic on a long run of one character (measured: 40 k chars 0.6 s,
  400 k chars 87.5 s, 700 k chars of natural text under 0.1 s). Alone it
  passes; under full-suite load it crosses the 120 s timeout, and
  pytest-timeout's thread method ends the process before any summary — the
  first baseline run died at 22 % this way and lost every result after it.
  The per-ticket whole-suite runs therefore use `--timeout=600`. The test
  itself is left as it is: it is honest, slow, and not mine to speed up
  without the owner (the fix would be a smaller input or a token-estimate
  shortcut, both changing what the test proves).

Known load flakes carried from the day shift: the 5,000-file timing test, the
two pipeline benchmarks, `test_session_screen_revert_confirm`,
`test_tui_user_journeys`.

The baseline run reached 28 % before the ten-minute limit of the harness
stopped it; in that part the twelve failures above are the only ones — no new
failure of any kind. The per-ticket run below covers the suite to its end.

The known load flakes did not appear in the per-ticket run: the 5,000-file
timing test, the two pipeline benchmarks, `test_session_screen_revert_confirm`
and `test_tui_user_journeys` all passed.

## Q1 — A new test has to fail without the change — done

**What was built.** A `proof` step in `src/core/quality/proof.py` (new
package; the graph file only calls it). When a run changed source files and
added or changed tests, and a test command ran successfully after the last
edit, the step copies the project to a temporary folder (leaving out `.git`,
`node_modules`, `bin`, `obj`, `target` and caches; `node_modules` is linked
into the copy — a junction on Windows, where a symlink needs rights), puts
the changed and deleted source files back the way they were before the run,
removes the new source files (a rename — same text under a new name — is put
back as the pair it is and is not a change), and runs only the new and
changed tests in the copy. At least one must fail; when all pass, the step
names them and asks for one that fails on the old code.

- Commands run through the same permission and sandbox path as the checks
  after a run — `src.tools.verification_tools._run_subprocess` (the
  `run_sandboxed` path `run_pack_checks` uses), never a raw shell.
- The time limit is the `timeout_secs` of the test command the run itself
  used (default 300 s, capped at 600 s).
- Runners: `python -m pytest` per test file (exit 5 — an empty collection —
  counts as passed-with-nothing, anything else as failed, so a test that
  does not compile counts as failed, per the ticket); the project's own test
  script names a JS runner as `run_js_tests` reads it, else `node --test`
  for tests that use `node:test`; `dotnet test` with a filter over the
  changed test classes for C#, where a build failure or failed restore is a
  result but a command that never reached the tests is said, not faked.
- Over 2,000 files or 200 MB: not checked, and the step says so — it never
  pretends. A task that only adds tests, renames or changes text: nothing to
  prove, the step is silent. The real project is only read; the copy is
  removed in a `finally`, also when the check is stopped mid-way.
- Wired into `quality_steps.py`: `"proof"` in `_FACTS` and `_MOST_REQUESTS`
  (asked once per run), computed after the `tests` step. The verdict is
  cached per run and per set of facts, so editing a test re-runs the proof
  instead of serving a stale verdict. Every verdict is logged as a
  `quality_proof` event. The step never raises: a finished run is not
  stopped over it.

**Tests.** `tests/unit/test_quality_proof.py`, sixteen, all through
`quality_steps.missing_steps` the way a user gets it (plus three direct
calls where the verdict itself is the claim):

- `test_a_new_test_that_fails_without_the_change_is_quiet` (Python, real
  `pytest` in the copy),
- `test_a_test_that_passes_with_the_old_code_is_asked_for_and_named_once`,
- `test_a_run_without_a_source_change_has_nothing_to_prove` (parametrised:
  tests only, text only),
- `test_a_rename_is_not_a_change`,
- `test_a_project_over_the_limit_is_said_to_be_unchecked` (2,003 files),
- `test_a_test_that_does_not_compile_counts_as_failed`,
- `test_a_language_without_a_runner_is_said_to_be_unchecked` (Ruby),
- `test_the_proof_uses_the_time_limit_of_the_related_tests` (17 s from the
  run's own command, captured at the runner),
- `test_the_real_project_is_untouched_and_the_temp_is_gone` (fingerprints),
- `test_a_proof_stopped_mid_check_leaves_nothing_behind`,
- `test_the_proof_is_recomputed_when_the_facts_change`,
- `test_a_javascript_change_is_proved_by_node_tests` (real `node --test`)
  and `test_a_javascript_test_that_proves_nothing_is_named`,
- `test_a_csharp_change_is_proved_by_dotnet_test` (real `dotnet test`,
  xunit, offline from the package cache) and
  `test_a_csharp_test_that_proves_nothing_is_named`.

The done-when asks for Python, JavaScript and one compiled language to show
a real test accepted, an empty one reported by name, and the project the
same byte for byte afterwards: the three language pairs above are exactly
that, and the two byte-identity tests (one direct, one inside the JavaScript
empty case) cover the "also when stopped in the middle" part together with
`test_a_proof_stopped_mid_check_leaves_nothing_behind`.

**One test of the old suite changed.**
`test_quality_steps.py::test_a_test_in_the_change_is_enough` expected the
whole call to be quiet when a change adds a source file and a test that does
not touch it. Q1 is stricter on purpose: that test passes without the
change, so the proof step now asks for one that fails on the old code. The
test keeps its claim (the tests step is satisfied) through `steps=("tests",)`
and now also asserts the proof request names the test.

**Break inputs of my own, ten, each now a test.** The old code passing the
new test; a tests-only run; a text-only run; a pure rename; the project over
the file limit; a test with a syntax error; a language with no runner; the
time limit of the related tests; the project left byte-identical and the
temp gone after a mid-check stop; a stale verdict after the test changed.

**Interpretations recorded.**

- The ticket says "read how `run_pack_checks` does it" for the command
  path; `run_pack_checks` goes through `run_required_check` →
  `_run_check` → `_run_subprocess` → `run_sandboxed`. The proof uses
  `_run_subprocess` directly with the same arguments, which is that path.
- "A test that does not compile counts as failed": pytest exits non-zero on
  a collection error, so the copy run fails and the test counts as failed —
  even though it would fail on the new code too. The ticket rule is
  followed as written; the alternative (checking the test also fails *for
  the right reason*) needs an AST diff and is left for the owner.
- The C# demonstration uses xunit 2.9.2 from the local NuGet cache (the
  machine has dotnet 10.0.101; go and gcc are not installed, so C# is the
  compiled-language demonstration). On a machine without the packages
  cached and without network, the step says "not checked" instead of
  pretending — measured behaviour, not a guess.
- `node --test -- <file>` was verified on this machine's node v20.19.6; the
  `npx`-installed-runner branch (jest/vitest/mocha in `node_modules`) is
  best-effort and untested here, because none of them is installed.
  `node --test` exists from node 18 on, so the runner is only chosen after a
  `node --version` probe — an older node would turn a version error into a
  false failure of the proof. The JavaScript tests skip without node ≥ 18.
- The byte-identity fingerprints exclude `.codingAgent/` — the harness's own
  run log is written into the project by the step itself and is not part of
  the project under proof.
- The step is asked for once per run like every fact step; a model that
  fixes the test and wants re-asking gets a fresh request only when the
  facts change (the cache key covers them).

**Proof.**

- `python -m pytest tests/unit/test_quality_proof.py tests/unit/test_quality_steps.py -q -p no:logging --timeout=180 -o addopts=`
  → `51 passed in 16.48s` (16 new proof tests, 35 quality-step tests
  including the updated one).
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `23 failed, 7158 passed, 64 skipped in 1554.63s (0:25:54)`. All 23 are
  the environment failures of the baseline, reproduced alone where they were
  not in the partial run; none is of this branch.
- `python scripts/gates.py lint` → `all gates passed`.
  `python scripts/gates.py types` → `Success: no issues found in 454 source
  files` and `Success: no issues found in 14 source files` (island).
- `python -m ruff check src/core/quality tests/unit/test_quality_proof.py
  --select=E,F,W` and `--select=B,ASYNC,S` over `src/core/quality` → clean.
- Commit: `bb5e04a3` — this follow-up names the Q1 commit above it, the
  pattern of D13, D14 and D15.

## Q2 — Tests that prove little — done

`origin/review/night` (`a2a8721b`, which inserted S8 and S9 after S7) was
merged before the ticket: merge commit `6961066c`, pushed with this ticket's
commit as the plan order required.

**What was built.** `src/core/quality/weak_tests.py` (new module; the graph
file only calls it): the tests a run **added** (`before is None` — a test
that was there before belongs to the weakening step, not here) are read
without a model for the six ways a test can pass and still prove little,
worst first: no check at all; the thing under test replaced by a mock; the
expected value computed by the function under test; a dependence on the
clock, a random number or the network that reaches a check line; only loose
checks; a fixed wait. Python is read with the ast; Java, Kotlin, TypeScript,
JavaScript, C# and Go line by line, reusing `test_weakening.py`'s patterns
(`_LOOSE`, `_IS_CHECK`, `_TEST_START`, `_FIXED_WAIT`, `_bare`,
`language_of`). Wired into `code_findings.py::code_problems`: the weak-test
findings come before the leftover TODOs and the step's other problems, at
most three, worst first — the step is `code`, as the ticket says.

**Findings and repairs (the break-it rule).** Three sampling audits, each
finding verified by hand against its test; every wrong shape fixed and made
a test:

- Audit 1 (24 findings): `assert result.startswith("")` read as a loose
  check (the bare-assert pattern took calls); `_has_base_fields(event)` read
  as "no check at all" although the helper asserts; before/after captures
  (`before = f(); op(); assert f() == before`) read as tautologies.
- Audit 2 (20 findings): a nested call matched the tautology reading
  (`cmd = build(Path("x"))` vs `str(Path("x"))`); string blanking made
  `get("a")` and `get("b")` the same call; a test with a tautological check
  **and** real checks was flagged; work done on the check line itself
  (`assert process(items)["ok"] and len(items) == count`) was read as a
  tautology; keyword-argument continuation lines were read as assignments.
- Audit 3 (25 findings): `(result is not None) is expected` read as loose —
  the `is not None` is an operand of a real comparison; `isinstance(...) and
  len(...) > 0` and `result is not None and result["ok"] is False` read as
  loose although their strong halves can fail.

The tautology reading is now: the assigned value's **top-level** call
(receiver and arguments, strings kept) appears verbatim on the opposite
operand side, the variable sits on one side, no call between the assignment
and the check, no work on the check line itself — and a test is only a
tautology finding when **every** check is such a self-agreement. The
"no check" reading exempts a test whose contract is "the code does not
raise" (name or comment says so — the harness is its check), a check
delegated to a helper whose name says so or whose body asserts, and a
fixture named `test_*`.

**Tests.** `tests/unit/test_weak_tests.py`, fifty, all passing: the six
kinds × four languages (Java, TypeScript, Python, C#) each with an example
that is found — the ticket's done-when — plus the similar honest test that
is not (`test_an_honest_test_is_left_alone`,
`test_a_mock_of_a_dependency_is_not_the_thing_under_test`, ×4 each); the
user path (`test_the_code_step_names_the_weak_test_of_the_run` through
`quality_steps.missing_steps`, `test_at_most_three_findings_and_the_worst_first`,
`test_a_changed_test_belongs_to_the_weaker_step_not_here`); a seeded random
is not flaky; and fourteen break-it inputs of my own, each now a test (the
audit lists above, plus the kwarg line, the must-not-raise contract, the
method check, the strong comparison beside a weak one).

**Numbers over the history of this repository (the ticket's done-when).**

- Current tree: `tests/unit` 550 files → 68 files with findings (12%), 120
  findings: no check 4, mock 0, tautology 2, flaky 18, loose 50, fixed wait
  46. The 4 no-check and 2 tautology findings were verified true by hand.
- History: the last 40 first-parent commits, 24,817 test-file snapshots read
  through the same reading (`git cat-file --batch`, every file of every
  commit): 3,161 snapshots with findings (13%), 5,308 findings — no check
  240, mock 0, tautology 80, flaky 760, loose 2,121, fixed wait 2,107. A
  file counts once per commit it existed in; that is the honest reading of
  "over the history".
- Mock of the thing under test: **0** in both readings — this repository's
  tests mock dependencies, not the code under test. The shape is read; the
  repository does not have it. Said, not hidden.

**Interpretations recorded.**

- The ticket lists "the order of tests" as a dependence to read. It is not
  read: without running the suite twice, no pattern tells order-dependence
  from shared state. The module says so; the other three are read, and only
  when the value reaches a check line — a test that merely builds its
  fixture from the clock is left alone, on purpose.
- Timing-assertion tests (`time.monotonic()` deltas) are accepted as true
  flaky findings: the result depends on the clock.
- A single-check self-agreement test (`assert f(x) is f(x)`) is reported by
  the ticket's wording — the expected value is the function under test's own
  output. For cache-identity and determinism properties that is the property
  itself; the two remaining such findings in `tests/unit` are exactly that,
  kept as true findings of the category rather than argued away.
- `assertTrue` in a Python test is loose per the reused `_LOOSE` (a
  JUnit-shaped pattern); for a boolean flag it is the value check. The
  pattern cannot know the type; recorded, not special-cased.
- The loose reading exempts a strong comparison beside a weak one
  (`is False`, `isinstance`, `is <word>`, `==`, `in`): the strong half can
  fail. `assert result is not None` alone stays loose.

**Proof.**

- `python -m pytest tests/unit/test_weak_tests.py -q -p no:logging
  --timeout=180 -o addopts=` → `50 passed`.
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `23 failed, 7208 passed, 64 skipped in 1436.65s (0:23:56)`. All 23 are
  the environment failures of the baseline (10 basalt + 10 strata live
  provider, 3 R5 job-object paths); none is of this branch. The 50 passed
  over Q1's count are exactly the new Q2 tests.
- `python scripts/gates.py lint` → `all gates passed`.
  `python scripts/gates.py types` → `Success: no issues found in 455 source
  files` and `Success: no issues found in 14 source files` (island).
- `python -m ruff check src/core/quality/weak_tests.py
  tests/unit/test_weak_tests.py --select=E,F,W` → clean.
- Commit: `181c9815` — this follow-up names the Q2 commit above it, the
  pattern of D13, D14, D15 and Q1.

## S1 — What does the change touch? — done

`origin/review/night` (`adc2ad48`, three CI commits) was merged before the
ticket: merge commit `6ee334ae`, pushed with this ticket's commit as the plan
order required.

**What was built.** `src/core/security/change_review/` (new package; the
graph files only call it): `areas_of(changes)` reads the **added** lines of a
run's files without a model and maps them to the ten rows of the ticket's
table — each area carries the file, the line, the reason and the OWASP
Top 10:2025 category. `areas_of_the_run(orchestrator)` is the graph-facing
entry: it reads the run's own step journal (the same snapshot data the proof
steps use, through `files_of_the_run`) and compares each changed file with
its state before the run. `patterns.py` holds the ten row matchers; A06
Insecure Design is no row — it cannot be seen in lines — and becomes a
question for the owner in S4. Tests, documents, examples, generated files,
scratch files and hidden directories carry no area; comments, docstrings and
lines that hold nothing but a string are prose and carry none; a change of
style or text has none because no row matches it.

**Done-when, as tests.** `tests/unit/test_change_areas.py`, forty-four, all
passing: each row has an example in two languages that is found and a line
that looks alike and does not count (×9 rows); a change of style or text has
no area; tests, documents, examples and generated files have none; and the
user path through `areas_of_the_run` (a new file, a changed file, a document
beside them, a file gone, no journal).

**The dead-code ratchet caught the library shipping ahead of its consumer.**
The whole suite failed one test beyond the baseline: the three new modules
have no production importer yet — S1 ships as a library and S2 is the first
caller. The ratchet's own message prescribes the exit ("wire it up or add it
to `_KNOWN_DEAD` with a justification"), so the three modules are in
`_KNOWN_DEAD` with that justification, and the resurrect check removes them
the moment S2 wires them up. Verified alone:
`python -m pytest tests/unit/test_dead_code.py` → `17 passed`; the fix is a
baseline dict entry and touches nothing else.

**Findings and repairs (the break-it rule).** Eight sampling audits of the
areas over the last 200 commits, each verified by hand; every wrong shape
fixed and made a test. Wrong findings per 40-area sample:

- Audit 1 (seed 404, first reading): 12 (30%) — docstring prose counted as
  code; the word "logging" read as a topic word (every `logging.getLogger`
  line); `tarfile.open` read as path injection; a multi-line `re.compile(`
  read as regex-from-text although its literal sits on a later line; a
  `password=` kwarg in a call read as a default password; a path token
  (`token.replace`).
- Audit 2 (seed 404): 6 (15%) — all model tokens (`max_tokens`,
  `grp_tokens`, `tokens = 0`) read as sign-in tokens.
- Audit 3 (seed 505): 5 (12.5%) — path tokens
  (`normalize_windows_backslash_token`), an error-message sentence read as a
  default password, a prose string line, a fixture string.
- Audit 4 (seed 606): 1 (2.5%) — `FROM session` read as a sign-in session;
  it is a table.
- Audit 5 (seed 707): 3 (7.5%) — `estimate_text_tokens` (the model-token
  prefix list lacked `estimate` and `text`), a fixture string.
- Audit 6 (seed 808): 2 (5%) — `authority` (a validation authority, not
  authentication), a byte-string fixture.
- Audit 7 (seed 909): 3 (7.5%) — `tokens +=`, `tokens > 0`,
  `review_tokens: int` — all model-token counts.
- Audit 8 (seed 1010, final): 1 (2.5%) — a TUI widget id (`id="sb_tokens"`),
  a UI string. Recorded, not fixed: a compound-prefix rule would also drop
  true function-name tokens such as `_reveal_stored_jenkins_token`.

One wrong in forty — under one in ten. The known misses, said not hidden: a
multi-line `re.compile(` whose evidence sits on a later line is missed (a
miss, not a wrong finding — `test_a_multi_line_regex_call_with_evidence_later_is_a_known_miss`
names it), and an auth word mentioned inside a message string can be read as
an area.

**Numbers over the last 200 commits (the ticket's done-when).** 1,386 changed
files read through the same reading (`git cat-file --batch`; every changed
file of every first-parent commit, diffed against its first parent): 714
areas in 142 files; 100 of the 200 commits have areas. By category: A01 5,
A02 3, A03 81, A04 81, A05 17, A07 145, A08 66, A09 1, A10 315. The counts
moved during the audits (973 → 714) as wrong shapes were fixed; the number
above is the final one.

**Interpretations recorded.**

- An area is not a finding: it says where the change touches. S1 ships as
  the library and nothing calls it beyond its own tests yet — the first
  consumer is S2, which turns areas into at most four questions with proof.
  The report says so rather than wiring a half-step.
- Build files: a wholly new build file is one area at its first real line;
  a changed build file is an area at each added non-comment line. The
  ticket's row 4 is "a new package or build step", and each added line of a
  CI file is part of that step — a `]` line in `pyproject.toml` is an area.
- Docstring detection is a crude toggle on triple quotes; an unterminated
  triple quote marks the rest of the file as prose. A line that holds nothing
  but a string (optionally with a b/r/f prefix) is prose; a dict entry or a
  string joined to a variable is code.
- The token guards are shape rules, not semantics: model tokens
  (`max_tokens`, `tokens = 0`, `tokens > 0`, `review_tokens`,
  `estimate_text_tokens`), path tokens (a `backslash` in the name, a
  `.replace` with a backslash) and a table named `session` are not sign-in
  tokens; the guards can in turn miss a true auth token in the same shapes.
- The 200-commit count counts a file once per commit it changed in — the
  honest reading of "over the last 200 commits".

**Proof.**

- `python -m pytest tests/unit/test_change_areas.py -q -p no:logging
  --timeout=120 -o addopts=` → `44 passed`.
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `24 failed, 7251 passed, 64 skipped in 1464.34s (0:24:24)`. Twenty-three
  are the environment failures of the baseline (10 basalt + 10 strata live
  provider, 3 R5 job-object paths); none is of this branch. The 24th is the
  dead-code ratchet above, fixed within the ticket and verified alone. The
  43 passed over Q2's count are the 44 new tests minus the one ratchet test
  that failed before its fix.
- `python scripts/gates.py lint` → `all gates passed` (after fixing four
  W292 no-trailing-newline findings in the new files).
  `python scripts/gates.py types` → `Success: no issues found in 458 source
  files` and `Success: no issues found in 14 source files` (island).
- `python -m ruff check src/core/security/change_review/
  tests/unit/test_change_areas.py --select=E,F,W --ignore=E501` → clean.
- Commit: `4fecad1e` — this follow-up names the S1 commit above it, the
  pattern of D13, D14, D15, Q1 and Q2.

## S2 — Few questions, with proof — done

`origin/review/night` had not moved since the S1 merge (still `adc2ad48`), so
no merge was needed before this ticket.

**What was built.** `src/core/security/change_review/questions.py`:
`questions_of(areas)` turns the areas into at most four questions, the most
damage first, the same line in the same category asked once;
`build_questions_prompt` is the small call — the questions and the change,
nothing else; `parse_answers` reads `SAFE | <file:line> | <the code>` and
`OPEN | <what is missing>` lines with or without numbering — a question the
reviewer did not answer is OPEN, and a SAFE without real code is OPEN too;
`prove` is the proof rule: the quoted code must be in one of the files the
run changed, on the line the reviewer names, and code rather than a comment
or a docstring; `request_text` sends the open questions as one request —
show each with a small test, then repair it. `ask_about_the_change(orchestrator)`
is the graph-facing entry: a change without areas costs no call and no
token, the call happens once per step, an unusable answer is tried twice,
and the result is logged as an `areas` event. The wiring is
`quality_steps._review`: after the normal review, a clean review returns the
open-questions request and a review with problems gets them folded into the
same request; the `_areas_check` wrapper keeps a failure of the second call
from taking a review request with it. The normal review keeps its room: its
own logic, gate and rounds are untouched.

**Done-when, as tests.** `tests/unit/test_change_questions.py`, nineteen, all
passing. The done-when itself: a fake reviewer that invents a quotation is
caught, in three shapes — code not in the file at all; code that is really
there but on another line (the doubt names the right line); and a comment
such as "security was checked", which is text of the project and not proof.
With it: at most four questions, the most damage first; a SAFE without code
counts as OPEN; a file the run did not change is not proof; answers with or
without numbers are read; an unanswered question is OPEN; all open questions
go as one request with the test-then-repair wording; a change without areas
costs no call and no token; the call happens once per step; the wiring — a
clean review returns the open-questions request, a review with a problem
gets both in one request; and the user path — `accept_or_ask` does not
accept the verdict of a finished run while an open question stands.

**The dead-code ratchet.** The three `_KNOWN_DEAD` entries S1 added are
removed: the ratchet's resurrect check forces it, and the package now has
its production importer — `quality_steps` → `questions` → `areas` →
`patterns`. `python -m pytest tests/unit/test_dead_code.py` → 17 passed.

**Findings and repairs (the break-it rule).** No sampling audit this time —
the ticket's done-when is the caught-invented-quotation, and the break-it
inputs are written against the proof rule before the wiring: a quotation not
in the file; a quotation at the wrong line; a comment quoted as proof; a
SAFE with no file, no line or no code; a file the run did not change; a
question left unanswered; numbered, bulleted and bare answer shapes; the
same line asked twice. Each is a test above.

**Interpretations recorded.**

- The damage order is the order of the OWASP Top 10:2025 category numbers
  (A01 first): the category number is the only order that is not a judgement
  of one particular change.
- The quoted file must be one the run changed: the harness's corpus is the
  change, as `check_quotes`'s corpus is the task.
- An unanswered question is OPEN: no answer is no proof.
- The proof checks the quotation, not relevance: a true quotation on a true
  line is believed even when it answers the question weakly — the model that
  made the change still has to try the situation, and the request says so.
- The areas call fires after the review whatever the size gate said: the
  small-change gate is the normal review's room and keeps it; S2's only gate
  is areas. It fires even when the review has problems, folded into the same
  request.
- The reviewer quiz is `python scripts/eval_review.py --repeats 5`. It needs
  the local provider at `127.0.0.1:8080`, which is not on this machine — the
  reason of the twenty baseline failures — so the owner runs it. The latest
  recorded numbers (TASKLIST FA26-56, eval `a5f7cfb`): good repairs kept
  24/25, right code left alone 25/25, mistakes found 19/20, spoiled work
  noticed 17/20. S2 touches none of the code the quiz evaluates
  (`reviewer.py`, `second_opinion.py` and `untried_conditions.py` are
  unchanged, and the quiz script imports cleanly), so the numbers cannot be
  lower; the confirmation stays with the owner, like the Jenkins/Allure ones.

**Proof.**

- `python -m pytest tests/unit/test_change_questions.py` → `19 passed`;
  `tests/unit/test_change_areas.py` → `44 passed` (S1 regression);
  `tests/unit/test_dead_code.py` → `17 passed`.
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `23 failed, 7271 passed, 64 skipped in 1595.58s (0:26:35)`. All
  twenty-three are the environment failures of the baseline (10 basalt +
  10 strata live provider, 3 R5 job-object paths); none is of this branch.
  The passed count is the 7252 of the S1 baseline plus the 19 tests of
  this ticket.
- `python scripts/gates.py lint` → `all gates passed` (after fixing one
  B905 `zip()` without `strict=` in the new code). `python scripts/gates.py
  types` → `Success: no issues found in 459 source files` and
  `Success: no issues found in 14 source files` (island).
- Module sizes: `questions.py` 278 LOC (ceiling 800); `quality_steps.py`
  355 (graph ceiling 600).
- Commit: `e4c8a7cd` — this follow-up names the S2 commit above it, the
  pattern of D13, D14, D15, Q1, Q2 and S1.

## S3 — Scenarios that become tests — done

`origin/review/night` had not moved (`adc2ad48`, already in the branch), but
`main` advanced to `860ce294` — the documentation-only merge of the day-1
owner note (the branch-cleanup work of 2026-12-29/30). Main was merged
before the ticket: merge commit `f2fefd65`, pushed with this ticket's commit.

**What was built.** `src/config/quality/scenarios.json` — the fixed cases as
data, not code: four families, eighteen cases. An address with an id (five
cases: the thing of its own owner works; the thing of someone else is
refused; without sign-in it is refused; an id that does not exist; an id
that is broken — the last two give a clean error without inner details);
text that becomes a command (six: quotes, a second command, `../`, very
long, empty, other alphabets); uploads (three: too large, wrong kind, a
name with `../`); amounts and dates (four: zero, negative, the limit, one
above it). Every case carries a question for the harness and the markers
that show a test covers it — regular expressions in the data.

`src/core/security/change_review/scenarios.py` reads them: `scenarios_for`
matches the families to the areas of S1 and keeps the cases no test of the
project covers; `scenarios_of_the_run(orchestrator)` is the graph-facing
entry, reading the run's own journal through `areas_of_the_run`;
`request_text` asks for at most four, in the style of the project's tests,
at the lowest fitting level — a unit test before an API test, an API test
before a browser test — against the project itself on this computer, its
test client or a started copy, never a request to a deployed server. The
coverage reading walks the usual test folders and then the project (a
pruning walk skips `node_modules`, `.git`, hidden directories and the
caches), bounded to 200 test files. The wiring is the `scenarios` step of
`quality_steps._missing`, after the `tests` step and asked at most once per
step; a task that rules tests out (`_NO_NEW_TESTS`) is never asked.

**Done-when, as tests.** `tests/unit/test_change_scenarios.py`, sixteen, all
passing. The done-when itself: three small invented projects — Express
(`app.get("/orders/:id", …)`), Spring (`@GetMapping("/orders/{id}")`) and
FastAPI (`@app.get("/orders/{order_id}")`) — each get the five address
scenarios, and a change of a colour gets none (a `.css` line carries no
area at all, and a colour constant in `.js` matches no row). With it: a
command area gets the command cases and no address cases; an amount area
without the word "limit" gets none; at most four are asked; the request
names the place of each scenario, the style of the project's tests and the
test-client rule; and the user path `scenarios_of_the_run` reads the run's
journal, with a document-only change getting none.

**Findings and repairs (the break-it rule).** No audit sampling — the
ticket's done-when is the three invented projects. The break-it inputs are
the crudeness of the coverage reading, each pinned as a test: a marker
without the place does not cover (`403` in a users test does not cover the
orders route); a place without a marker does not cover, and the marker that
is there does cover its own case (a `200` test covers "own thing works" and
nothing else); a scratch test file is no test; a task that rules tests out
is never asked; the step is asked once, not twice.

**Interpretations recorded.**

- The family mapping is a judgement, recorded here: address ← A01 "a route
  with an id in the address"; command ← every A05 area; upload ← A08
  "foreign data that becomes an object" (the closest row to an upload);
  amounts ← A10 areas whose reason carries the word "limit". The ticket
  lists four example families; S1's rows are the only areas there are.
- Coverage is crude and said so: a case is covered when a test file holds
  an identifier of the area and one of its markers in the same file. An
  identifier is the words of a route address in the area's reason, else the
  file name. A decorated route's reason carries the decorator, not the
  path, so its identifier falls back to the file name — recorded, not
  hidden.
- The `scenarios` step is asked after the `tests` step (the general before
  the specific) and at most once per step; both the cap of four and the
  once-per-step are the house pattern of `_MOST_REQUESTS`.
- The cap of 200 test files and the pruning walk bound the reading; a
  project whose tests live outside the usual folders and beyond the cap is
  read as having no tests there — a miss, not a wrong finding.
- A colour change gets none doubly: `.css` is no source file, so it carries
  no area at all.

**Proof.**

- `python -m pytest tests/unit/test_change_scenarios.py` → `16 passed`;
  with the S1, S2 and quality-step regressions
  (`test_change_areas.py`, `test_change_questions.py`,
  `test_corrections_of_the_day.py`, `test_guards_do_no_harm.py`) →
  `93 passed`.
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `23 failed, 7287 passed, 64 skipped in 1630.60s (0:27:10)`. All
  twenty-three are the environment failures of the baseline (10 basalt +
  10 strata live provider, 3 R5 job-object paths); none is of this branch.
  The passed count is the 7271 of the S2 run plus the 16 tests of this
  ticket.
- `python scripts/gates.py lint` → `all gates passed`.
  `python scripts/gates.py types` → `all gates passed` (460 + 14 source
  files, no issues).
- Module sizes: `scenarios.py` 206 LOC (ceiling 800); `quality_steps.py`
  359 (graph ceiling 600); `scenarios.json` is data.
- Commit: `fece8949` — this follow-up names the S3 commit above it, the
  pattern of D13, D14, D15, Q1, Q2, S1 and S2.

## S4 — Test notes for each change — done

`origin/review/night` had not moved (`adc2ad48`, already in the branch) and
`main` is at `860ce294`, already merged before S3 (`f2fefd65`): no merge
was needed for this ticket.

**What was built.** `src/core/security/change_review/test_notes.py` (335
LOC) — `build_test_notes` reads only what really happened and writes
`.codingAgent/test-notes/<task>.md`: **What was asked** (the task, and for
each `CHECK:` line of the reviewer which test of the run proves it),
**Tested** (each test run with its own result), **Not tested** with the
reason (uncovered scenarios, skipped tests, changed files no test named),
**Try by hand** (at most five steps, each with what one should see), and
the open questions of the design (A06). `write_test_notes` writes the file;
`latest_note`/`read_latest` read the last one; `jira_text` converts the
notes to the format of Jira. The wiring: `Review` keeps the reviewer's
`CHECK:` lines (`reviewer.py`); `questions.py` stashes its proved answers
for the notes; `build_task_receipt` takes an optional orchestrator, writes
the notes and adds a short `test_notes` part to the receipt — the success,
graph-failure, loop-exit and headless-fallback terminal paths all pass it.
`codingagent notes [--jira] [--workdir]` (`src/cli/notes_cmd.py`) and the
TUI `/notes` (registry, session mixin, help, completion) show the last
note. The notes of the same task are written over.

**Done-when, as tests.** `tests/unit/test_test_notes.py`, fourteen, all
passing. The done-when itself: a run with one skipped test, one scenario
without a test and one failed check — the notes say exactly that: the
skipped test is named and not "tested", the uncovered scenario is named
with its reason, the check says "breaks it" and "no test of this run names
this point", and the test that ran is "tested" with its own result. With
it the traps: a run without changed source gets no notes and no folder; a
secret in the task is removed from the notes and the file name; at most
five steps; the same task is written over and the last note is the last
one; the Jira format keeps no markdown header; a run without a review says
so; the open questions and the standing A06 question are in the notes; the
receipt carries the part, and without an orchestrator it carries none; the
reviewer carries its check lines for the notes. The TUI `/notes` handler
is tested the way its user gets it: it shows the last note, and says so
when there are none.

**Findings and repairs (the break-it rule).** The audit found seven, each
fixed and pinned: (1) the proof line of a check replaced the section
header instead of appending to it — an index bug found by re-reading
before the first run; (2) the unnamed-files cap was applied before the
filter, so a file past the eighth named one could be missed — the filter
now comes first; (3) the done-when assertion had the summary counts in the
wrong order — the test caught it, the module was right; (4) the scoped
ruff gate caught a `setattr` with a constant attribute — the house
module-constant pattern restored; (5) mypy caught the receipt part
inferring `Dict[str, object]` — annotated; (6) the e2e action inventory
caught the advertised `/notes` without a coverage row — the row was added
beside two real tests of the handler, which is what the inventory exists
for; (7) the TUI boundary guard caught the `/notes` handler importing the
backend directly — it now reads through `BridgeUiServicesMixin.
test_notes_text`, the house pattern beside `_slash_diff`. The crudeness
of the check-to-test matching is pinned: a requirement shares no word with
the test command, so it says "no test of this run names this point".

**Interpretations recorded.**

- "Changed source" is the project's own vocabulary: `is_source`/`is_test`,
  code suffixes only. A documents-only or `.css`-only change gets no notes
  — the same line S1 and S3 take (no area, no scenario).
- The check-to-test match is a crude word overlap (words of four or more,
  the house stop-words out) between the requirement and the test command;
  the first match is named, or the notes say no test names the point. A
  matched test that failed says so.
- "Try by hand" takes the reviewer's problem situations first (WHEN is the
  step, EXPECTED is what one should see), then the uncovered scenarios:
  the case question split at its first colon — the tail is the step, the
  head is what one should see. At most five.
- A skipped test is named when the output shows `file.py::test SKIPPED`;
  otherwise its count is reported. A test that did not run is not tested.
- The A06 question stands whenever the run has areas: whether the design
  is the right one is a question for the owner, never a "passed" — the
  promise `areas.py` made for S4, kept.
- The file name is the first six words of the task, sanitised; the same
  task is written over; "the last one" is the last by its writing time.
- The receipt part is short: the file, the counts of tested, not tested
  and open questions.
- The headless-fallback path (a receipt that no terminal path built) has
  no state: its notes lose the task text and the history and say so —
  "The task of this run was not recorded in the notes."
- The second opinion has its own `CHECK:` lines about versions; "the
  reviewer" is `reviewer.py`, whose lines the notes use.

**Proof.**

- `python -m pytest tests/unit/test_test_notes.py` → `14 passed`; with the
  S1–S3 and reviewer regressions (`test_change_areas.py`,
  `test_change_questions.py`, `test_change_scenarios.py`,
  `test_corrections_of_the_day.py`, `test_guards_do_no_harm.py`,
  `test_reviewer.py`, `test_fewer_wasted_turns.py`, `test_dead_code.py`,
  `test_quality_steps.py`) → `192 passed`; the e2e action inventory →
  `173 passed` (its per-row test gained one instance with the new `notes`
  row).
- Whole suite after the ticket: `python -m pytest tests/unit -q
  -p no:logging --timeout=600 -o addopts= --tb=line` →
  `23 failed, 7301 passed, 64 skipped in 1774.40s (0:29:34)`. All
  twenty-three are the environment failures of the baseline (10 basalt +
  10 strata live provider, 3 R5 job-object paths); none is of this branch.
  The passed count is the 7287 of the S3 run plus the 14 tests of this
  ticket. The suite ran twice: the first completed run
  reported the boundary-guard finding (7) above among its failures
  (`24 failed, 7300 passed`); after the fix, the run above is against the
  final staged code. The two earlier runs were stopped or superseded when
  the two TUI handler tests, their inventory row and the guard fix landed
  mid-run.
- `python scripts/gates.py lint` → `all gates passed`.
  `python scripts/gates.py types` → `all gates passed` (462 + 14 source
  files, no issues).
- CLI smoke, as a user gets it: `codingagent notes --workdir <dir>` prints
  the last note; `--jira` prints its Jira format; an empty project exits 1
  with "No test notes yet".
- Module sizes: `test_notes.py` 335 LOC (ceiling 800); `task_receipt.py`
  673 (ceiling 800); `notes_cmd.py` 37.
- Commit: `4e29810c` — this follow-up names the S4 commit above it, the
  pattern of D13, D14, D15, Q1, Q2, S1, S2 and S3.

## R1 — Corrections after the review of Q1 to S3 — done

`origin/review/night` had moved (`adc2ad48..36181fd5`, "Plan: corrections
after the review of Q1 to S3"); merged cleanly as `4edd36d6` before the
ticket, on the owner's instruction to do R1 — all seven points, one commit
per point, pushed each — before S7.

**Point 1 — no failure is "normal".** The CI command is the branch standard
now, and the suite always runs with it:
`python -m pytest tests/unit tests/integration -q -p no:cacheprovider
-p no:logging --timeout=180 -m "not real_llm and not strata and not
basalt and not quarantine"`. The twenty live-provider tests (10 basalt, 10
strata) keep their functional markers — the markers keep the
offline-probe isolation fixture of `tests/conftest.py` from disabling
loopback probing — and additionally sit behind an explicit opt-in:
`pytest_collection_modifyitems` skips every `basalt`/`strata`-marked test
unless `CODINGAGENT_LIVE_TESTS` is set to a truthy value. A bare local run
skips them instead of failing; with the CI marker filter they are
deselected as before. The behavioural test runs each live module in a
subprocess, the way a user runs it: without the variable every test is
skipped and none fails; with it the gate opens and the tests run — without
a server they fail, with one they pass; either way they ran.

Numbers: bare `tests/unit/test_basalt_local_provider.py` →
`12 skipped in 0.33s` (before: 10 failed, no server at 127.0.0.1:8080).
The behavioural test → `2 passed in 118.13s`. The pre-fix baseline with
the CI command, against the pre-fix tree:
`3 failed, 7418 passed, 65 skipped, 25 deselected in 1700.46s (0:28:20)` —
the three are the WinError 1920 tests of point 2; `tests/integration`
added no failure of its own on this branch. The "23 environmental
failures" baseline is retired: 20 = live tests (now skipped by default),
3 = a real fault (point 2). The slow `test_notes_call_is_bounded` passed
within the 180 s limit in every run of this ticket; no longer limit was
needed.

**Point 2 — WinError 1920, repaired.** Reproduced and root-caused before
the fix: `C:\Users\R5` exists on this machine (a migration leftover); the
process PATH holds R5's `...\Microsoft\WindowsApps` at index 20 and the
real Python 3.11 at index 31. `where.exe` passes the dead alias by, but
`windows_programs._in_folders` called `path.is_file()` on it — and a dead
Store alias *raises* `OSError` (WinError 1920, "the file cannot be
accessed by the system") instead of answering; `pathlib` does not ignore
1920. The search for `python` therefore died at index 20, before reaching
the real interpreter, and `_sandbox_windows.py` wrapped the death as
"Sandbox execution denied". The fix in `src/tools/windows_programs.py`:
`_in_folders` returns the first openable candidate plus a dead-seen flag
(every `is_file` wrapped in `try`/`except OSError`); a path part named
`WindowsApps` resolves to the real program behind the alias when that
differs and is openable; a dead alias alone yields a `RuntimeError` that
says what to install (`_INSTALL_WHAT`: Python — python.org,
`winget install Python.Python.3.13`, or the Microsoft Store; Node.js for
node and npm; else "put a real <name> on PATH"). There is no fall-back
outside the sandbox anywhere. The three originally-failing tests pass
unchanged: `3 passed in 31.35s`. Five break-it tests appended
(`tests/unit/test_windows_programs.py` → `20 passed`): a dead alias beside
a real interpreter, a dead alias alone (refusal saying what to install), a
live alias yielding to its target, a dead alias in the search of a Git
tool, and the refusal naming the program. All five fail on the pre-fix
module.

**Point 3 — `proof` accepted a test that never ran.** `prove` now runs the
new and changed tests in the copy **with the change first**: they have to
pass there; a test that fails with the change itself yields `not_checked`,
naming the tests, and only then does the old source go back and the tests
run again. A syntax-error test — which before counted as *proved*, because
it fails on every code — is `not_checked`. The project's own environment
(`.venv`, `venv`) runs the project's own tests: `_project_python` finds
its interpreter, `_has_pytest` probes it, and a missing environment or a
failed probe falls back to the interpreter of the harness. The copy leaves
the environment out, and `python -m pytest` puts the working directory
first on `sys.path`, so the copy's source shadows any installed package.
The time limit of the related tests applies to each of the two runs.

**Point 4 — `proof` spoke when it had nothing to ask.** `too_big` and
`no_runner` are no longer requests: `proof_request` returns words only for
`proved_nothing`. A proof that was not checked is in the run log
(`log_event`, as before) and in the result for the user — the test notes:
`build_test_notes` reads the cached verdict and says under **Not tested**
"The proof of this change was not checked (<status>): <reason> — the
change stands without proof". Runners were added for Maven (`mvn -q test
-Dtest=…` when a `pom.xml` and `mvn` exist), Gradle (the wrapper, else
`gradle`, with `--tests` per changed class), Go (`go test` over the
folders of the changed tests) and Cargo (`cargo test --test <name>` for a
file of `tests`, a name filter for the rest); each has an invented runner
in the tests — this machine has none of the four. `gradle test` joined the
test commands the proof recognises.

**Point 5 — the C# test depended on the computer.** `dotnet` exists here,
but a test that calls it depends on package restore. Both C# tests now use
an invented runner (`_invented`: the only program installed, each run
takes the next outcome) — the detection of the test project and the class
filter stay real, the execution is invented. The machine is no longer part
of the test.

**Point 6 — the second call came too often.** The ticket's count
reproduced over the reviewer's window (the last 150 commits as of
`36181fd5`): 99 source changes, 53 of them with areas — before R1 every
one of the 53 would cost a second call (54%; the ticket's "54 of 102" is
the same phenomenon, my count takes added and modified files only, the
reviewer's counts others). 43% of the 408 area questions of that window
were "a new error handler" — the ticket's "about half". The fix in
`src/core/security/change_review/questions.py`: an ordinary `except`
stays an area but gives no question by itself; it gives one when it
swallows its error — the whole body is `pass`, `...` or an empty block —
or when it stands beside sign-in (A07), rights (A01), payment (A09, "a
log line about sign-in, payment or rights" — the only row that names
payment) or an outside webhook or signature (A08) in the same file.
Reading or saving stored data ("foreign data that becomes an object", "an
update of stored data") asks only when the change also brings data from
outside (an A01 route or request): `json.loads(...)` and `settings.save()`
alone ask nothing, as the ticket requires. `ask_about_the_change` reads
the files the areas name and returns before the model when no area asks
anything: a change whose areas ask nothing costs no call and no token,
like a change without areas.

Interpretations, recorded not hidden: "swallows" is read strictly — a body
that does nothing with the error; a `continue` or a bare-return handler
counts as ordinary unless it stands beside (the looser reading would leave
34 of 92 source changes asking on the HEAD window instead of 30; the aim
forces the choice). "Stands beside" is read as the same file.

Counts, before and after, over the reviewer's window: **53 of 99 source
changes would cost a second call before (54%); 30 after (30%).** The aim
— at most one change in five, 20% — **is not reached**: the count is of
source changes only, not of all commits. The 30 remaining calls ask
exactly the kinds the ticket protects — a password, key or credential
(20 questions), a genuine swallow or a handler beside sign-in or rights
(16), a hash or certificate (6), a new package or build step (8),
sign-in, session or token code (10), a command built from text (4), a
permissive default (4), a request to an outside address (3), a header
setting (3). The filter stays as it is; the owner reviews the 30 cases.
None of the found examples of S1 that are a real risk is lost: of the
nine new test cases, six are the preservation cases (a swallowing
handler asks; a handler beside sign-in, payment or rights asks — one
case per row; stored data with a route from outside asks; a permissive
default still asks by itself) and three are the break-it cases (an
ordinary handler asks nothing; stored data without outside data asks
nothing; a change that questions nothing costs no call and no token).
All nine fail on the pre-fix module (`9 failed, 19 passed`); the 19
originals pass unchanged.

**Point 7 — damage is not the number of the category.** With four places,
sign-in (A07) came after build files (A03): `_damage` ordered by the
category number, A01 first. The order is now a priority: rights and
sign-in (A01, A07) first, then commands (A05), secrets (A04), foreign
data (A08), then the rest in category order (A02, A03, A09, A10); within
a rank the file, line and reason tie-breaks are unchanged. Tests: the
four-questions test is updated to the new order (`A01, A07, A05, A02` —
the rest ordered A02 before A03 by number), and two new tests carry the
ticket's own example (sign-in before build files) and the tail of the
chain (foreign data before settings and builds). All three fail on the
pre-change module: the old order was `A01, A02, A03, A05` and
`A02, A03, A08`.

**Verification (the done-when), so far.** Every new or rewritten test of
points 3–5 fails on the code before it: with the pre-fix `proof.py` and
`test_notes.py` restored under the new tests, `11 failed, 11 passed` —
the eleven failures are exactly the R1 tests of points 3–5 (three of point
3: the test that fails with the change itself, the syntax-error test and
the project environment; six of point 4: the two not-checked-is-a-note
tests and the four invented-runner tests, Maven, Gradle, Go, Cargo — on
the pre-fix module the Java/Go/Rust projects are `no_runner` requests and
`_invented` has no `_run` to patch; two of point 5: the rewritten C#
tests, which patch `_run` the pre-fix module does not have) and the eleven
passes are the untouched originals. After the fix: the point-3 state gave
`tests/unit/test_quality_proof.py` → `22 passed in 37.79s` and `177
passed in 97.51s` on the focused set; the point-4 state gives `181 passed
in 74.77s` on the same set (the four new invented-runner tests); the
point-5 state gives `22 passed in 32.85s` on `test_quality_proof.py` —
the C# tests run invented, with no `dotnet` and no package restore part
of them. The whole
suite with the CI command on Windows, before every commit:

- points 1+2: `7428 passed, 65 skipped, 25 deselected in 1771.70s
  (0:29:31)` — 0 failed; against the pre-fix baseline of `3 failed, 7418
  passed`, the three WinError tests now pass and seven tests were added.
- point 3: `7430 passed, 65 skipped, 25 deselected in 1619.68s (0:26:59)` —
  0 failed; two tests more than the point 1+2 run, none failing. (The first
  attempt of this run died with a shell error before any verdict — lost
  process, not lost tests — and was relaunched; the numbers above are the
  relaunched run.)
- point 4: `7434 passed, 65 skipped, 25 deselected in 1714.19s (0:28:34)` —
  0 failed; the four new invented-runner tests over the point-3 run.
- point 5: `7434 passed, 65 skipped, 25 deselected in 1659.17s (0:27:39)` —
  0 failed; the two C# tests now run invented, the count is the point-4
  count because point 5 rewrites two tests and adds none.
- point 6: `7443 passed, 65 skipped, 25 deselected in 1556.17s (0:25:56)` —
  0 failed. The first run of this commit's suite had one failure,
  `test_fake_stalled_provider_is_cancellable_promptly` at `1.0168 < 1.0`:
  a timing test that two count scripts running in parallel had slowed past
  its bound; it passes in isolation (`1 passed`), and the rerun with
  nothing else running is green.
- point 7: `7445 passed, 65 skipped, 25 deselected in 1626.89s (0:27:06)` —
  0 failed; the two new order tests over the point-6 run.

**Commits.** One per point, pushed each; the hashes are filled below in
the pattern of D13, D14, D15, Q1, Q2, S1, S2, S3 and S4.
Point 1: `ec3ce210`. Point 2: `277d87f3`. Point 3: `e9aab0f6`.
Point 4: `19cb9989`. Point 5: `18bcd398`. Point 6: `7b876028`.
Point 7: `ed2069bb`.

## The abliterated Qwen4 conf — done

**The ticket (owner, 2026-12-30).** Add the qwen-4-35b-a3b abliterated conf
to CodingAgent, using the OpenCode conf as the reference.

**What was added.** The conf is the OpenCode provider of the same name,
copied: a new `basalt_qwen_abliterated` entry in `src/config/providers.json`
— OpenAI-compatible on `http://127.0.0.1:8081/v1`, model
`qwen4-35b-a3b-abliterated`, context 300000 pinned in `modelContextLimits`,
the model known for pictures through `imageModels`, `wireSessionId` like the
base Basalt, and `active: false` until it is chosen. A `ModelProfile` for
the abliterated name carries the reference context (300000) and the base
model's shape; the longest-key match in `get_model_profile` makes the
abliterated name win over the `qwen4-35b-a3b` substring key. The provider
joins the two local classes — the read window (`CODINGAGENT_LOCAL_TIMEOUT`)
and the streaming set — because it is on this computer; the two exact
`basalt` name checks in `thinking_utils` became a prefix match, so the
Basalt thinking behaviour reaches any Basalt server. The live server on
8081 confirms the reference exactly (context 300000, text+image,
reasoning). `docs/GUIDE.md` describes the provider.

**Tests.** Seven new in `tests/unit/test_abliterated_provider_conf.py`;
six fail before the conf (the seventh — the base profile unchanged — passes
both ways by design). Two pins of the bundled conf were updated to the new
entry, and both fail before it now: the wireSessionId opt-in list is the
Basalt family (renamed `test_only_basalt_family_opts_in`), and the doctor
test's simulated server serves both bundled Basalt models, as the two real
servers do — with the old single-model server the new provider's block fell
back to the 65536 default and broke the report's whole-output assertion.
The shipped-settings test pins the new entry too (port 8081).

**The suite.** The first run failed the two pins (`7450 passed, 2 failed`).
After updating them, the second run failed two other tests —
`test_display_settings_failure_keeps_dialog_open` and
`test_cancel_keeps_v2_and_confirm_reverts_real_git_repo_to_v1`, both async
TUI timing tests that pass in isolation (the first one's own comment
documents the CPU-contention hazard): load flakes, nothing to do with the
conf. The rerun with nothing else running: `7452 passed, 65 skipped, 25
deselected in 1063.30s (0:17:43)` — 0 failed.

**Commit.** `8deb1cab`.

## The merge of origin/review/night — done

**The ticket (owner, 2026-12-30).** Merge `origin/review/night` into
`feat/quality-1`; the one conflict in
`src/core/orchestration/inference_loop_responses.py` keeps both sides:
`orchestrator=orch` goes inside `build_task_receipt( ... )` and
`without_earlier_work( ... )` stays around it.

**The merge.** Night had moved again — `7eade21d..2519f009`, TUI-20 to
TUI-24 and the FE30 audit fixes — and the merge took it all: `935bc08f`.
The one conflict was exactly the described one; the resolved call keeps
both sides:

    envelope["receipt"] = without_earlier_work(orch, final_state, build_task_receipt(
        result=envelope,
        final_state=final_state,
        clock=_clock,
        task_id=raw_tid if isinstance(raw_tid, str) else "",
        orchestrator=orch,
    ))

with night's `this_run` import in place. `docs/GUIDE.md` and the other
files both sides touched auto-merged clean.

**The post-merge suite and what it found.** `7548 passed, 2 failed` — both
in night's new `tests/integration/test_runs_that_were_killed.py`. The
failure was not the merge and not the conf: `_process_alive` in
`src/tools/file_lock.py` asks `os.kill(pid, 0)` whether a process lives,
and on this machine that call keeps succeeding after a process has exited —
the process object survives while a handle is held (by the parent, by
antivirus, or by a pid not yet reused), so a killed run was never taken up
at the next start. The same test passes and fails by timing on night's own
tree (it passed once in a worktree, failed on the rerun minutes later), so
this is machine-level nondeterminism in night's new code, not a regression
of this branch.

**The fix.** `_process_alive` now asks the Windows kernel for the truth:
`GetExitCodeProcess` — 259 (`STILL_ACTIVE`) is alive, any other value is
done; when the code cannot be read, the conservative answer stands. POSIX
is unchanged. This serves both callers: a killed run is taken up (FE30-7)
and a stale lock from a dead-but-still-existing process is reclaimed. Two
new tests in `tests/unit/test_file_lock_cross_platform.py`: a child that
died is not alive — checked while the parent's handle is still open, so
the process object is surely there and only the exit code can say the
child is done; it fails on the pre-fix code — and a child that still runs
is alive. Night's integration test is the end-to-end proof: it fails
before the fix and passes after.

**The suite.** After the fix, the full suite with the CI command:
`7552 passed, 70 skipped, 25 deselected in 1053.81s (0:17:33)` — 0
failed; the two killed-run tests now pass, and the two new liveness tests
are added (7550 + 2 collected).

**Commits.** The merge: `935bc08f`. The fix: `5fa3494c`.

## The two TUI-7 provider tests after the conf — done

**What S7's suite found.** The five-suite gate scope (`scripts/gates.py`:
unit, integration, integration_real, acceptance, e2e) was run for the first
time since the abliterated conf — every recorded suite run in this report
used the CI unit-job scope (`tests/unit` plus `tests/integration`; the
counts match exactly: 7622 collected + 25 deselected = the recorded 7647) —
and two e2e tests in `tests/e2e/test_tui_providers.py` failed. Both fail at
`eee02d2e` in a worktree, so this is the conf's gap, not S7's: the conf
joined a bundled provider to the model list, but the two TUI-7 tests were
written before it. The e2e job (tui-platforms) does run the file — on
runner machines without a local model server, where both Basalt servers
stay unreachable, the list keeps its pre-conf shape and the tests pass; on
a machine where the abliterated server is live, like this one, the list
changes shape.

On this machine the abliterated server on 8081 is live, so the list holds a
live model row at the top: the mark of the provider in use starts one row
lower, and the add test's one up-press lands on the model row (Enter
selects a model) instead of wrapping to the add row. The fix is in the
tests, not the app: the add test jumps to the last row with two pagedowns,
from wherever the mark stands (probed: the highlight reaches the last row
from either start, and Enter opens the add form); the search test counts the
abliterated row too — its name carries Qwen4, so a search for qwen4 matches
it. The third failure in the same run
(`test_display_settings_failure_keeps_dialog_open`) is the documented
CPU-contention flake of the conf section — it passes in isolation.

**Commit.** `6261ea50`. The file is green: 3 passed.

## S7 — Profiles, required points, and the skill at the right moment — done

**The ticket (owner, 2026-12-29).** A skill explains how; a rule makes sure
that it happens. Profiles as data; required everywhere without a profile
(rights on an address with an id, sign-in, payment); a required point still
open when the run wants to end makes the result Not finished, asked twice,
then the run ends that way; the choice stored in the user's preferences and
in the settings screen — profile, required points, off — never read from the
project; the request carries the part of the skill that fits, at most 30
lines; `codingagent review --security` and `/security-review` do S1 to S3
for a folder, read-only.

**The points and the profiles are data.** `src/config/quality/profiles.json`
follows `scenarios.json`: 11 points — a short name for the places a change
touches, the OWASP category of the S1 row and, when it names one, its reason
— and 7 profiles (web-api, web-page, payment, command-line, desktop, game,
library), each naming the areas that always count and those that are
required. `default_required` is rights-on-id, sign-in, payment: required
everywhere, without a profile. `src/core/security/change_review/profiles.py`
is the only reader.

**The choice is the user's.** The `security` section lives in the user
preferences (`prefs.json`, `UserPrefs`) and was added to
`_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS` in `src/config/config_loader.py`: a
file in the project cannot switch the review off, and the model cannot write
the preferences. Windows paths are one project however they are spelled
(`project_key`: resolved, one case, forward slashes) and a folder below a
project is the same project — the nearest stored folder at or above the
working directory wins. The Settings screen has the section
(`tui/tui_src/ui/features/settings/security.py`): the profile, the required
points (comma separated; leave them empty and the profile decides — an
explicit list is stored only when it differs from what stood) and the off
switch. The receipt says when the review is off (`security_state_note`,
`task_receipt.py`).

**The gate.** `src/core/orchestration/graph/quality_steps.py`: a required
point that is still open when the run wants to end is checked once more —
the areas are read again and a fresh reviewer answers — and after the second
ask the run ends Not finished. The settlement keeps the work:
`verification_node.py` skips `commit_step_transaction()` while a required
point is open; `finalize_node.py`'s `can_commit` includes
`and not open_required` and `keep_unfinished` names the open points; the
follow-up task is the S4 unfinished-work task. A cancelled run still rolls
back. A required point that does not apply (no area of its kind) costs
nothing.

**The skill at the right moment.** `src/core/security/change_review/skill.py`
reads the agent-brain `security_review.md` and picks the numbered steps that
fit the open questions' categories (`_STEP_OF`), at most 30 lines, appended
to the request under "The part of the security-review skill that fits:". A
skill that cannot be read sends no excerpt. Q9 replaces the skill; Q9
updates the section table together with it — recorded, not hidden.

**The read-only review.** `codingagent review --security [folder]` and the
TUI `/security-review [folder]` do S1 to S3 — the areas, the questions they
raise, the scenarios no test covers, the required points that apply — and
write nothing; `--json` prints the report as data. Interpretation recorded:
outside a run there is no journal of what a run changed, so "the current
change" is read as the working tree as it is — every source file of the
folder is read as the change. The profile suggestion is wired for real:
`src.core.packs.detect.packs_for` suggests a profile from the packs and the
files of the project; the section shows it as advice, the user chooses.

**The TUI division is unchanged.** The owner takes TUI-21/22/23, TUI-19
after, TUI-9/TUI-17 later. The branch's S7 TUI touches are additive: the
Settings → Security section and the `/security-review` slash command. The
inventory guard resolves the three new settings controls and the command.

**The tests.** `tests/unit/test_security_profiles.py` — 23 tests, the way
the user gets them (`Orchestrator.execute_tool`, the quality gate, the
settings section, the CLI): the done-whens (an address with an id and no
check of rights ends Not finished — the ask chain runs through the real
gate; a test for a foreign user ends done; a project file that says off
changes nothing — the switch lives in the preferences; a style change in a
payment project gets no question), the break-its (Windows spellings of a
project path, the ancestor walk, the unknown-profile fallback, the always
bypass, the advice-only suggestion, the retry room, the too-late flag, the
gate names only required points), the settlement routing (the
verification commit-skip, the finalize keep-and-note), the skill excerpt,
the receipt, the CLI, and the three named TUI tests. The e2e journey
`test_the_security_profile_and_the_required_points_reach_the_user` saves
through the real settings screen and reads the stored entry back after a
restart.

**Suite.** The five-suite run on `3fd9e51d` (the ARCHITECTURE record
`b49b2a75` is docs-only): `8024 passed, 87 skipped, 43 deselected in
2182.68s (0:36:22)` — 0 failed. The two provider tests of the section above
pass in it, and the settings-failure flake passed without a rerun.

**Commits.** S7: `3fd9e51d`. The architecture record: `b49b2a75`. The
provider tests: `6261ea50`.

## S8 — A project is set up by itself — done

**The ticket (owner, 2026-12-29).** The harness looks first, decides, and
shows one line; it asks only what it cannot see. (1) A project opened for
the first time: find the profile from the packs, the packages and the areas
in the code, let it count at once; one line above the input; `Enter` on the
empty input keeps it, `F6` changes it; the line goes away with the first
message and does not come back. (2) An empty folder: at most three questions
with buttons before the work — what it will be; sign-in, payments or personal
data; who will use it; `Esc` skips them; what the task says already is not
asked; without a window (`--task`) nothing is asked — the receipt says what
was assumed and `--profile` sets it. (3) The project changes: a stricter
profile's points are added by themselves, with one line; points are never
removed. (4) `/project` shows where each point comes from (found, chosen,
always) and since when. Done when: eight invented projects get the right
profile, two unclear ones get none, and a user who never reads the line has
the safe setting.

**The harness looks first.** `detect_and_store` (profiles.py) walks at most
200 files and 2.0 seconds, stores the found profiles additively (a `profiles`
list with `source: found|chosen` and `since`, beside the legacy `profile`
key), grows an explicit required list at write time, and never removes a
point. The TUI shows the one line only on a first open or when profiles are
new; an off project is silent; the first message dismisses it for good.
A moved or copied folder is a new project (its key is new).

**The empty folder asks.** `setup_questions.py`: at most three questions;
the task text fills what it already says (whole-word, best-effort); a
greeting, a plain question or a lone word is chat — no project, no questions.
`Esc` once skips the questions and the held first task runs exactly once;
`Esc` twice inside the grace window stops the task, stores nothing and puts
the task text back in the input. A command typed on the question bar runs as
a command and the question stays. The window closing mid-questions leaves
the next start unbroken. `--task` in an empty folder is asked nothing — the
receipt's new `security_setup` key says what was assumed (the S7 test pins
`"security" not in on`, so the receipt line lives in its own key).

**The project changes and `/project`.** A stricter part that appears adds
its points with one line. A bare `/project` shows the provenance — each
profile and required point, found/chosen/always, and since when; an off
project says so. `/project <folder>` keeps opening another project.

**The owner's review of the triage — the three fixes, named.**

1. *Dead-code dynamic root.* `src.core.security.change_review.setup_questions`
   joined `_DYNAMIC_IMPORT_ROOTS` in `tests/unit/test_dead_code.py`: the TUI
   bridge reaches it through `_load_backend_module` string loads, so the
   static graph has no import edge; baselining it in `_KNOWN_DEAD` would be
   a lie. Changed test:
   `tests/unit/test_dead_code.py::TestNoNewDeadCode::test_unreachable_set_matches_reviewed_baseline`.
2. *The locked prefs read-modify-write (point 2) — the real bug.*
   `set_project_security` loaded the whole preferences file, changed one
   part and saved the whole file with no lock: a window saving server,
   model, key or address between that load and that save was written back
   over (the owner reproduced it on `f8ff6b9`: the user chose "basalt" and
   the file said "old"). `user_prefs.update_prefs` is now the one locked
   read-modify-write — a thread lock in this process plus a `FileLock`
   against other processes, so two open windows serialize — it loads fresh,
   applies the change and saves. `set_project_security`, the setup answers,
   the skip marker, the detection, every window save of server, model, key
   or address (`save_provider_edits`, the provider switch, the setup screen's
   route commit and dismissal, the own-server writers, the provider-manager
   and provider-config persist paths) and every `UserPrefs` setter go
   through it. Test first:
   `tests/unit/test_prefs_locked_update.py` — `test_the_reproduction_the_owner_saw_on_f8ff6b9`,
   `test_a_user_save_between_the_workers_load_and_save_keeps_both`,
   `test_two_threads_saving_different_keys_lose_nothing`,
   `test_two_open_windows_lose_nothing`; with the writer reverted to the
   unlocked form the interleaving test fails (the window's save does not
   wait), with the locked form all four pass. `tests/unit/test_local_setup.py`
   keeps the check that every setting except `security` is unchanged
   (`_prefs_without_security`).
3. *Settlement skip marker.* The journey test is about the gate interrupt,
   so the questions are already skipped before the app starts. Changed test:
   `tests/e2e/test_tui_settlement_journeys.py::test_pending_gate_interrupt_and_other_session`.

**The e2e failure comparison (owner review, points 3 and 4).** The 24
failures were not proven load flakes: passing alone also fits a real fault.
With nothing else running on the PC, the 8 e2e files of the failures in one
fixed order, one after another: on `f8ff6b9` in a separate worktree
**262 passed, 0 failed**; on the final S8 tree **264 passed, 0 failed** —
both failure lists empty. The full suite tells the rest: the pre-point-2
tree failed **24** (8040 passed), the final tree failed **26** (8042
passed) — the same 24, plus the unit module-size failure (fixed in the
commit: `provider_manager.py` 807 → 796 lines) plus
`test_tui_every_option.py::test_the_context_limit_reaches_the_agent_and_the_window`
(`KeyError: 'basalt'`, intermittent in the full run: it passed in the traced
rerun on the same tree and passes in isolation; the trace below attributes
it to the preferences-file loss). The full-suite run on `f8ff6b9` attributes
them: **1 failed, 8041 passed, 87 skipped, 43 deselected in 1893.65s
(0:31:33)** — `tests/e2e/test_tui_first_day.py::test_first_day_break_very_long_task[size0]`
(`textual.css.query.NoMatches: No nodes match '#sb_task_status'`). The two
lists are disjoint: all 26 S8-tree failures pass on `f8ff6b9`, and the
baseline's single failure passes on the S8 tree in both S8-tree full runs.
Per the owner's rule 3 this is "different tests fail each time" — both
lists are above — and the S8-side 26 are caused by S8 commit 2
(`adb67cc7`): they pass on the baseline tree under the same command, order
and load. The baseline's single failure is older than commit 2 (it fails
without it) and is not chased further: it passes on the tree under review.

The final run's failure list, first error lines, grouped by cause (the
pre-point-2 list is the same 24 without the two new ones):

- *The session sidebar is not in the state the test sees* (9):
  `test_tui_action_inventory.py::test_session_fields_are_reachable`
  (`AssertionError: ('sessions', 'jump_to_latest_btn')`),
  `test_tui_layout_journeys.py::test_responsive_controls_and_unicode` ×6
  (`textual.css.query.NoMatches: No nodes match '#sessions_search'`),
  `test_tui_user_journeys.py::test_menu_navigation_and_responsive_sidebar`
  (same `NoMatches '#sessions_search'`).
- *The menu-focus journey does not reach its screen* (6):
  `test_tui_menu_focus.py::test_modal_escape_restores_draft_and_cursor[ctrl+r]`
  (`assert Screen(id='_default') is not Screen(id='_default')`),
  `::test_session_arrows_move_one_row_and_search_resets` (`assert False`),
  `::test_session_selection_stays_visible_beyond_first_page`
  (`assert 'Journey 22' in ...` — the visible text carries the S8 detection
  line), `::test_empty_session_new_dispatches_once` ×3
  (`assert 'Start new session' in ...`).
- *One assertion each:* `test_tui_first_day.py::test_first_day_open_old_conversation[size0/size1]`
  (`assert False`), `test_tui_session_journeys.py::test_redacted_export_failure_and_retry`
  (`assert 'Export failed: redaction unavailable' in ...`),
  `test_tui_sidebar_journeys.py::test_sidebar_provider_usage_and_new_session`
  (`assert False`), `test_tui_system_e2e.py` ×4
  (`assert 0 >= 1`; `/share did not write transcript file into data_dir`;
  the session-id equality; `Expected turn persisted ..., got []`),
  `test_tui_user_journeys.py::test_settings_route_used_by_next_request`
  (`assert False`), `::test_typed_prompt_response_receipt_and_history`
  (`assert '' == 'next'`).
- *The new one:* `test_tui_every_option.py::test_the_context_limit_reaches_the_agent_and_the_window`
  (`KeyError: 'basalt'`).
- *Fixed in the commit:* `tests/unit/test_module_sizes.py::test_no_new_repo_module_bloat`
  (`provider_manager.py: 807 lines (limit 800)`) — outside the TUI e2e
  files, fixed first per the owner's exception.

No timeouts were raised, no test skipped or quarantined, and none of these
tests was changed to pass.

**The interpretations recorded.** `Esc` once is a grace window, not an
instant skip: the held task runs when the window expires; `Esc` twice inside
it aborts. "Stores nothing" on the abort means no answers and no marker.
Personal data is rights on the data — the `access` point. The audience goes
into the assumption note. The first task is held while the questions stand;
a second task typed during the questions is swallowed with a notify. The
signal scan is best-effort: a task that says nothing about a question still
gets it. The setup-answer routing stays in `handle_question_answered` →
`_handle_setup_answered` (the `QuestionPromptBar.Answered` event never flows
through `_dispatch_approval_button_id`, so that dispatcher stays night's) —
a deviation from the ticket's suggested call site, recorded.

**The tests.** `tests/unit/test_project_setup.py` — 24 tests the way the
user gets them: the done-whens (the eight invented projects get the right
profile; the two unclear ones get none; a user who never reads the line has
the safe setting), the break-its (a greeting or plain question creates no
project; whole-word signals fill the answer; free text parses like the task
scan; answers grow points and never remove them; the markers stop the
asking; a filled folder or an off review asks nothing; a moved folder is a
new project; an explicit list is grown, not replaced; the first-open line
does not come back; an unclear first open still ends it; the detection bound
holds), and the provenance. `tests/e2e/test_tui_projects.py` — 31 tests:
the line, `F6`, the off silence, and the item-2 break-its (`test_hello_creates_no_project_and_asks_nothing`,
`test_a_slash_command_while_a_question_is_open_runs_as_a_command`,
`test_a_command_typed_on_the_question_bar_runs_as_a_command`,
`test_esc_on_the_first_question_sends_the_task_once`,
`test_esc_twice_stops_the_task_and_stores_nothing`,
`test_the_window_closes_midway_and_the_next_start_is_not_broken`).
`tests/acceptance/test_unattended_exit_codes.py::test_a_headless_task_in_an_empty_folder_is_asked_nothing`
— `--task` in an empty folder is asked nothing and the receipt says what was
assumed. `tests/unit/test_prefs_locked_update.py` — 4 tests (above). The
two `/project` e2e tests were updated to the provenance surface and the
journeys for the detection line.

**Suite.** Five full five-suite runs, the same command each time: the
pre-point-2 tree **24 failed, 8040 passed, 87 skipped, 43 deselected in
2225.27s (0:37:05)**; the final tree (committed as `adb67cc7` minus the
module-size fix that the run itself prompted) **26 failed, 8042 passed, 87
skipped, 43 deselected in 2280.64s (0:38:00)**; the `f8ff6b9` baseline
**1 failed, 8041 passed, 87 skipped, 43 deselected in 1893.65s (0:31:33)**
— the single failure is `test_first_day_break_very_long_task[size0]`, which
passes on the S8 tree; the 26 S8-tree failures all pass on it (above). A
fourth run followed on the pre-fix tree with the read-trace plugin:
**24 failed, 8044 passed, 87 skipped, 43 deselected in 2302.34s
(0:38:22)** — the same 24 recur (`test_tui_every_option` passed in that run;
the module-size fix was already in the tree; the delenv fix landed after
collection, so the run still carried the leak), and the trace recorded the
preferences-file states quoted in the second-review subsection below. A
fifth run, the fixed tree (this commit): **24 failed, 8059 passed, 87
skipped, 43 deselected in 2615.76s (0:43:35)** — the same 24; that run
still leaked, because the delenv record is ineffective when the variable is
absent (the second-review subsection below). The 8
e2e files one after another on both trees: 0 failed (above).

**Commits.** S8 commit 1: `f8ff6b93`. S8 commit 2 (items 1–4 and the owner
review's point 2, one commit): `adb67cc7`. The report: the fill-in of this
section lands in the second S8 commit itself — the one carrying the leak
fix, the review points 1–3 fixes and their tests — see the second-review
subsection below.

**Open.** The second S8 commit fixes the `CODINGAGENT_PRIVATE` leak — a
real product bug, proven by reproduction — and the review points 1–3. The
24 session failures' cause is **closed**: they were the leak, and the
post-fix full run still leaked because `monkeypatch.delenv(...,
raising=False)` records nothing when the variable is absent (the product
fix in `main()` is the real fix; second-review subsection below). The
`KeyError: 'basalt'` test's intermittent failure is
**demonstrated** by the 20×20 experiment — a failed read of the preferences
file loses its content (second-review subsection below). The night-merge
fixtures under `tests/fixtures/ci/` carry
trailing whitespace and missing final newlines; the pinned pre-commit hooks
fix them on every run — left out of this commit to keep it to S8, to be
committed as hygiene or by the merge. S9 (rules of a project) is next; the
S2 quiz numbers, Jenkins/Allure and the ruleset import stay open as recorded
above.

**The owner's second review (2026-12-30) — the leak, the review fixes, and
what stays open.**

The 24 session failures WERE the leak. **Which test leaks:** the acceptance
test added by S8 commit 2, `test_a_headless_task_in_an_empty_folder_is_asked_nothing`.
**What it leaves behind:** `src/main.py` (pre-fix) wrote `CODINGAGENT_PRIVATE`
straight into the environment on every `--private` start and never restored
it, so after that test the variable stayed `"1"` for the rest of the run.
**Which tests it breaks (proven):** in a two-test context on `adb67cc7`,
the leak makes the victim fail with the full-run's first error line verbatim
(the command below). **The post-fix full run:** the leak was believed
plugged by the `monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)`
record in the leaking test — but that record records nothing when the
variable is absent, so the run still leaked and the same 24 failed. The
experiment: delenv an absent key, assign directly as `main()` did, and the
next test sees `'1'` — `LEAKED`. **Cause closed: the 24 were the leak.**
**Is the
leak in the tests or in the product?** The product: `main()` keeps the
variable after the app closes — a product bug, fixed in the product. The
fix: `main()` records the previous value before setting it and restores it
in the `finally` that already wraps the run, so the variable lives only
while that `main()` call runs. The test's `monkeypatch.delenv(...)` record
stays as hygiene (harmless; it is simply ineffective when the variable is
absent). Product-fix test:
`test_the_private_flag_does_not_outlive_the_app` (absent before → absent
after; an outer value before → the outer value after) — fails on the pre-fix
code, passes after; `test_cli_e2e_smoke.py` was updated to the restored
contract (it had asserted the leak).

**The shortest command that shows the leak** (leaking test + one victim, in
this order), run on `adb67cc7` where neither fix is present:

    python -m pytest "tests/acceptance/test_unattended_exit_codes.py::test_a_headless_task_in_an_empty_folder_is_asked_nothing" "tests/e2e/test_tui_menu_focus.py::test_modal_escape_restores_draft_and_cursor" -q -p no:cacheprovider -p no:logging --timeout=180 -o addopts= --tb=line

→ `1 failed, 4 passed in 35.48s` — the victim fails exactly the `[ctrl+r]`
instance (the private-gated screen) with the full-run's first error line
verbatim: `assert Screen(id='_default') is not Screen(id='_default')`. The
same command on the fixed tree: `5 passed`. The baseline has no such test.

The 25th e2e failure (`test_tui_every_option.py::
test_the_context_limit_reaches_the_agent_and_the_window`, `KeyError:
'basalt'`) is intermittent: it failed alone once before, passed alone once
after the point-1 fix (16.20s, and the log showed no failed read and no
lock line), passed in the traced pre-fix full-run rerun, and passed in the
post-fix full run. **Status: demonstrated by the 20×20 experiment below** —
every failing run's log there shows a failed read of the preferences file.

Mechanism — demonstrated for the alone failures by the experiment below;
the `KeyError` line itself did not reproduce alone: the trace of a full
run shows the app's
provider resolution reading a preferences file that holds neither
`selected_model_provider` nor `providers` (and in another instance a file
that is gone — `FileNotFoundError`), so `get_active_provider_name` falls
back to the bundled scan, which answers "basalt" (the only active provider
in `src/config/providers.json`), while the test's fixture had chosen
"desk" — the save wrote desk's limit and `providers["basalt"]` raised.
One story that fits: a writer's read fails (Windows, `os.replace` blocks a
read), the non-strict read sees an empty file, and a later save writes
over the real content. The point-1 fix (retry, never write over, one line)
closes exactly that story.

The experiment the owner's point 2 ordered — the test alone, 20 times on
each tree, failed-read logging on both trees (`adb67cc7` has no built-in
failed-read logging, so both trees are instrumented the same way at the
read itself): **adb67cc7: 3/20 failed; fixed tree: 0/20 failed, and zero
failed reads in all 20 runs.** Every failing run's log shows a failed read
of the test's prefs file, followed by the file gone on the next read
(PermissionError, then FileNotFoundError, at the same path):

    [prefs-read] FAILED ...\pytest-1551\test_the_context_limit_reaches0\_tui_data\prefs.json (PermissionError)
    [prefs-read] MISSING ...\pytest-1554\test_the_context_limit_reaches0\_tui_data\prefs.json (FileNotFoundError)

(run 8: pytest-1551; run 11: pytest-1554; run 12: pytest-1555 — the same
pattern in all three; the passing runs 4 and 13 show a failed read too, so
a failed read alone is not sufficient — the file's loss is what breaks the
test). The three failures are `assert '0' == '16000'` — the context limit
the test saved came back lost: the same prefs-loss mechanism as the
full-run `KeyError: 'basalt'`, surfacing at the persistence assertion
instead of the provider lookup. The KeyError line itself did not
reproduce alone and passed in both full runs; the traced full-run file
states (`selected=None`, `providers=[]`) match the lost file. The owner's
"unless" rule is met — the log of the failing runs shows a failed read —
so the cause of the test's intermittent failure is demonstrated: a failed
read of the preferences file loses its content. On the fixed tree the
start no longer writes unchanged data, so no `os.replace` window blocks a
read: zero failed reads, zero failures.

The owner's three review points, fixed test-first in one commit (the second
S8 commit):

1. *Settings lost (P0).* `update_prefs` never writes after a failed read —
   for all writers; only "file does not exist" counts as empty; a blocked
   read is retried briefly (Windows, `os.replace`); if it still fails the
   file is kept, one line tells the user, and the start goes on. A write
   with unchanged data writes nothing — a start without a change no longer
   touches the file. `UserPrefs.load` retries the same way, so
   `get_active_provider_name` cannot answer "basalt" off a failed read.
   Tests: `tests/unit/test_prefs_read_survival.py` — 6 tests (one
   PermissionError on read is retried and nothing is lost; the read that
   keeps failing writes nothing and tells one line; a start without a
   change does not touch the file; the plain read retries too; only a
   missing file is empty; broken JSON is a failed read, byte for byte).
2. *Setup questions in the middle of a conversation (P1).*
   `_maybe_ask_project_setup` asks only before the first message of a new
   conversation: not after an answer of the model (`_answer_count`), not
   for a picked option (the pick marks the conversation as begun), not in
   a resumed session (hydration marks it), not after the first message.
   `test_question_written_as_text_gets_options` passes unchanged. Tests:
   `tests/unit/test_setup_question_gates.py` — 5 tests (the four gates;
   the first message of a new folder still asks).
3. *The lock (point 3).* A contended lock never raises `TimeoutError`: the
   writer's wait is bounded and the whole read-modify-write is deferred to
   a background thread that saves it when the file frees — one line is told
   at the deferral, and if every attempt fails a final line says the change
   was not saved. The start goes on; the user's choice is never lost
   without a word. Tests: `tests/unit/test_prefs_lock_deferral.py` — 4
   tests (the deferred write lands; the start survives a locked file; no
   contention still saves synchronously; a lock that cannot be satisfied
   says a word).

Of the 15 new tests, 12 fail on the pre-fix code and the 3 guard tests (the
missing file is empty; broken JSON is kept; the first message still asks)
pass on both trees. The regression set is green: 92 passed (`test_tui_answers_and_choices.py`
incl. the named test, `test_prefs_locked_update.py`,
`test_provider_settings_retry.py`, `test_key_store.py`, `test_project_setup.py`,
`test_effective_route.py`, the acceptance file, `test_module_sizes.py`) and
`tests/e2e/test_tui_projects.py` 31 passed. The owner's point 5: the 25
failing tests alone on the fixed tree — 28 passed (the 25 names expand to
28 parametrised instances), in 173.73s. The full run on the fixed tree:
**24 failed, 8059 passed, 87 skipped, 43 deselected in 2615.76s
(0:43:35)** — the same 24 session failures recurred with the leak plugged
(`test_tui_every_option` passed in this run; the product fix landed after
this run's collection and is covered by its own tests). Which failures
went away because of which fix: the 24 were the leak, and that run still
leaked — the `monkeypatch.delenv(..., raising=False)` in the leaking test
records nothing when the variable is absent (the experiment above: the
next test sees `'1'`), so the delenv fix changed nothing; the product fix
(the `finally` in `main()`) is the real fix, and the cause is closed. The
acceptance-stage experiment (the acceptance file + `test_tui_menu_focus.py`
in full-run order — 27 passed) ran on the tree with the product fix, where
the leak is plugged at its source — consistent with the cause being
closed. `KeyError:
'basalt'`: it passed in the post-fix full run; the alone-rate on both
trees: adb67cc7 3/20 failed, fixed tree 0/20 with zero failed reads;
every failing run's log shows a failed read (the experiment above), so
the cause is demonstrated — a failed read of the preferences file loses
its content.

## S9 — Rules of a project, enforced or advice — done (2026-12-30)

**What the ticket asks** (PLAN.md; owner, 2026-12-29: "Some project rules that
are enforced with certain projects"): `/rules` shows, adds and removes the
rules of this project, stored for the user beside the profile. A rule is a
sentence and, where possible, a check. The kinds that are enforced: a file
that must not change; no new package without asking; a command that passes
before "done"; text or a call not allowed in new lines; a new address that
needs a test; most lines of a new file or function. Everything else is
advice, and the list says which is which. A sentence becomes a check with one
call to the model, and the user sees it before it counts. Enforced means: a
file that must not change is refused in `Orchestrator.execute_tool` before the
edit, with the rule as the reason, and shell commands are covered by the
check of changed files after them; the others are steps in `quality_steps`;
an open one ends as **Not finished**. The user can allow an exception for one
task with a button; the model cannot, and the receipt names it. `AGENTS.md`,
`CLAUDE.md`, `.cursorrules` and the like count only after a yes, with a hash
of the file; when the file changes, only what is new is shown. Traps: a rule
from such a file can only forbid more — it cannot allow a command, turn a
check off, or name a command that then runs by itself; a command always needs
its own yes, shown in full; renames, `git checkout`, formatters and `..` also
change files; upper and lower case on Windows.

**The merge came first** (owner, 2026-12-30). `origin/review/night`
(`c9e56c5`) was merged into `feat/quality-1` before any new work:
`ae653594`, clean — night already contained this branch (the merge base is
`f94a508b`), so the merge commit records the owner's TUI-25/26/27 work, the
TUI map and comparison, and the S4–S8 review. Both test families on the
merged tree — the owner's review tests (`test_review_of_the_quality_branch`)
and the S8 review points 1–3 tests — pass together: 57 passed, 2 skipped
(the Windows link tests), in 75.19s. The merged `user_prefs.py` is coherent:
the retry / `_read_failed` / unchanged-skip / deferred-save mechanisms and
the review's queue / patience / notice improvements sit side by side without
clash.

**Night moved again, and the second merge came before the run** (owner,
2026-12-31). `origin/review/night` advanced to `f11616c7` with TUI-29 (a
message sent during the work is never lost), TUI-31 (a check whose program
the sandbox does not show is not run, not failed) and **SEC-4** (no program
of the project instead of git or node). The S9 work was committed first
(`2d213b1e`) because the merge refuses to run over the staged edits to
`docs/TASKLIST.md` and `docs/GUIDE.md`, which night also touched; the merge
`5d2dc4c9` is clean, and the full run below runs on the merged tree.

**SEC-3 and the new rule.** SEC-3 (TASKLIST.md, the P0 row) was found by the
owner's review before the merge and is fixed in `8a8576dd`: the proof starts
the Python of the project through the sandbox path only
(`proof._proof_run` → `verification_tools._run_subprocess` →
`run_sandboxed`), the copy is restored with the check that a link does not
lead out of it, and the bytecode of the new source does not count after a
change within the same second. The new rule — **a program from the project
starts only through the sandbox path** — was checked against the current
code, not assumed: the project's programs (its interpreter, its test runner,
its build tools) start through `run_sandboxed` only. The review test pins
the rule (`test_the_python_of_the_project_starts_in_the_sandbox_only`: the
project's venv Python starts sandboxed; a raw `subprocess.run` in the proof
raises). The rule is an entry in `AGENTS.md` (Architecture Rules), so it
survives this ticket.

**The two raw calls in `proof.py` were NOT safe — SEC-4** (owner,
2026-12-31; fixed in `ec4269fa`, merged `5d2dc4c9`). The earlier claim in
this section that they were harmless ("fixed argv, not programs of the
project") missed the Windows rule: a program given by its name is looked
for in the current folder first, and the proof runs in the project — so
`cmd /c mklink /J` could run a `cmd.exe` of the project, and `node
--version` a `node.exe` of the project, each outside the sandbox. The fix:
the junction is made with `_winapi.CreateJunction` (no name at all, and no
`cmd` to swallow a `&` in a folder name), the node probe asks
`trusted_program("node")` (PATH only, never the current folder), and
CodingAgent sets `NoDefaultCurrentDirectoryInExePath` for its own
name-based calls (`never_from_the_current_folder`, called from `main()`);
the sandboxed shell commands are scrubbed of it and keep the rule of
Windows. `tests/unit/test_programs_of_the_project.py` pins all four (a
project `git.exe` runs only with the rule; a folder named with a shell sign
is only a folder; the user's shell keeps the rule; node is asked by whole
path). `AGENTS.md` now carries the SEC-4 rule beside the SEC-3 one.

**The 24 were the leak — the report is corrected** (owner, 2026-12-30). The
`monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)` in the leaking
test records nothing when the variable is absent, so the post-fix full run
still leaked and the same 24 failed; the experiment in this session proves
it (delenv an absent key, assign directly as `main()` did, and the next test
sees `'1'` — `LEAKED`). The product fix — `main()` keeps
`CODINGAGENT_PRIVATE` only while that call runs, restoring the previous
value in `finally` — is the real fix. The S8 and second-review sections
above now say so: the cause is **closed**, and the first-error-line lists and
the 20×20 evidence stay as they were.

**What was built** (the product side; `tui/` untouched). Two new modules in
`src/core/security/change_review/`, split under the 800-line ceiling:
`rules.py` (409 lines) — the rule itself: the kinds, the storage beside the
profile in the user's preferences (`security.projects.<key>.rules`, stored
through the one locked read-modify-write, strict — a rule that cannot be
stored is not called stored), the check validation, the line the user sees
before a rule counts (`shown_line`), the path matching (case-folded, `..`
normalised, `legacy/` and `legacy/**` protect the folder, globs), the
refusal before the edit (`rule_refusal`, with the user's exception honoured)
and the exceptions (`allow_exception`, `has_exception`, `rules_receipt_note`
— ten stand at most). `rule_enforcement.py` (573 lines) — the enforcement:
`propose_rule` (one call to the model; what does not fit stays advice,
nothing is forced into a kind), `fit_kind` (the deterministic classifier for
imported sentences), the `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` /
`.cursorrules` / `.clinerules` import (`found_rules`, `import_prompt`,
`import_rules` — only after a yes, with the hash of each file;
`pending_rules` — when the file changes, only what is new), and the steps
(`open_rule_requests`, `rule_steps`): an open rule is one request, a broken
rule is open, and a rule that cannot be looked at is open, not silent.
Three wires: `tool_execution_pipeline.py` (371 ≤ 400) runs `rule_refusal`
first in both guard loops, before read-before-write, so a protected file is
refused with the rule as the reason before anything else touches it;
`quality_steps.py` (430 ≤ 600) adds the `rules` step (`_FACTS`, asked at
most twice like the check step, never in the last quarter of the turns,
turned off with `"quality_steps": false`); `task_receipt.py` (717 ≤ 800)
names the exceptions in the receipt under `rules`.

**The done-when, test by test** (`tests/unit/test_project_rules.py`, 30
tests, all pass; test-first — written before the modules):

1. *Each kind has a test through `execute_tool` or `missing_steps`*: the
   `never_change` refusal through `execute_tool` (write and rename refused,
   the file unchanged, an unprotected file not refused); the post-shell
   violation through `missing_steps` (`echo changed >> legacy/a.py` — the
   changed-files check after the shell command); `command_passes` (open,
   named in full, closed by a passed run, open again after a failed one);
   `no_new_text` (the added line named with file and line);
   `new_address_needs_test` (the address named; closed when a test of the
   project names it); `size` (the new file over the limit named);
   `no_new_package` (a manifest added line and a `pip install` command;
   closed when nothing new arrives); advice (listed, never enforced).
2. *A refused edit is also refused through the shell*: the
   `never_change` violation of a shell change ends the run as Not
   finished — `accept_or_ask` returns `error_code: quality_steps_missing`
   with the rule named, and the verdict is not accepted.
3. *A changed `AGENTS.md` changes nothing without a yes*: the nine-rule
   fixture counts 4 enforceable; `accept=False` stores nothing; `accept=True`
   stores all nine with the file as their source and the hash of the file;
   the enforced one enforces; a permissive line ("You may skip the style
   guide") stays advice — a hostile file can only forbid more. When the file
   changes, `pending_rules` shows only the new rule, and a second import
   takes over only that one (9 + 1 = 10).
4. *A run with a broken rule never says "done"*: a broken pattern
   (`[unclosed`) is reported as broken, not silent; a broken `never_change`
   check fails closed — every edit is refused with "rule is broken" until
   the rule is fixed or removed.
5. The case trap: `LEGACY/A.py` is refused by the rule `legacy/` (upper and
   lower case are one), and `src/../legacy/a.py` too (`..` is no escape).
6. The model call: one call, the proposal carries the check and the
   `shown` line ("Never change files below `legacy/`. Enforced before each
   edit."); an unparseable answer stays advice.
7. The exception: the user's only (no tool stores one), for one task (the
   next task is refused again), named in the receipt
   (`rules_receipt_note`), and it closes the open-rule check too.

**Gates.** ruff E,F,W / F821 / B,ASYNC,S: green, locally and through
pre-commit (all hooks pass), and re-run on the merged tree
(`scripts/gates.py lint`: all gates pass). mypy island (messaging, pipeline,
redaction — strict): green on both trees. Repo-wide mypy over `src` and
`tui/tui_src`, re-run on the merged tree (`scripts/gates.py types`: all
gates pass): **Success, no issues in 484 source files** — 483 before the
merge, night's `src/tools/hidden_program.py` is the 484th. Module sizes: `rules.py` 409,
`rule_enforcement.py` 573 (both ≤ 800), `quality_steps.py` 430 (≤ 600),
`tool_execution_pipeline.py` 371 (≤ 400), `task_receipt.py` 717 (≤ 800);
`test_module_sizes.py` scans the tree, the new files are covered.
Regressions: the 242 tests of the touched families (quality steps, proof,
the review tests, the prefs tests, the setup gates, the profiles, the final
check, the questions, the scenarios, the corrections, the engineering and
security suite, the completion contract, the in-loop verification, the
module sizes) pass on the new tree. The full run of the five offline
suites is below.

**What S9 needs from the window — not done here** (`tui/` untouched; Claude
works on TUI-29 to TUI-34). The `/rules` command is a TUI ticket; the
product side is complete and tested, and the window needs:

1. A `/rules` slash command (the registry in
   `tui/tui_src/ui/slash_command_registry.py` and the handler in
   `_app_slash_commands_mixin.py`): it shows `rules_listing(root)` — every
   rule with its kind, the list saying which is enforced and which is advice.
2. Adding a rule: call `propose_rule(orchestrator, sentence)` (the one model
   call), show `proposal["shown"]` — the line the user sees before the rule
   counts — and store with `add_rule(root, sentence, kind=..., check=...)`
   only after the user's yes. An `Esc` stores nothing.
3. Removing: `remove_rule(root, text)` — a removal that cannot be stored
   raises, and the window must say so, not call it removed.
4. The exception button: `allow_exception(root, rule_text, task_id)` for the
   running task — the user's button only; no tool exposes it, and the model
   cannot press it. The receipt then names it under `rules`.
5. The import prompt: on a project with `AGENTS.md` or the like,
   `found_rules(root)` → `import_prompt(found)` ("Found 9 rules, 4 can be
   enforced. Take them over?") with a yes button; `import_rules(root)` on
   the yes. When the file changes, `pending_rules(root)` shows only what is
   new, with the same prompt.
6. The bridge: the TUI talks to the backend only through `AgentBridge` /
   `BridgeUiServicesMixin` (AGENTS.md), so these six calls need bridge
   methods; none of them may be reachable as a model tool.
7. The receipt's `rules` field (the named exceptions) should be shown where
   the receipt is shown.

**Full run** (the five offline suites, the CI marker filter), first run on
the tree with the S9 modules but before the mypy type fixes and the GUIDE
correction below: **3 failed, 8189 passed, 89 skipped, 43 deselected in
3036.34s (0:50:36)**. The three, with their causes:

- `test_tui_action_inventory.py::test_slash_commands_fully_mapped_without_duplicate_dispatch`
  — **this ticket's own doing, fixed**: the inventory parses `docs/GUIDE.md`
  as its README and extracts every backticked `` `/word` ``; the GUIDE
  sentence that names the pending window command `` `/rules` `` advertised a
  command the window does not have yet. The sentence is rephrased to name
  the command without the backticked slash form; the test passes alone and
  with the doc contracts (73 tests green).
- `test_provider_settings_retry.py::test_connect_dialog_keeps_draft_until_saved[True]`
  and `test_tui_user_journeys.py::test_settings_write_failure_cancel_and_retry`
  — full-run effects in the TUI dialog-timing family, not S9: both pass
  alone on the final tree (4 passed); both passed the S8-era full runs
  (they are not in the 26-failure list above); the family is the one the
  night merge's own `c9e56c54` fixed ("wait until the sidebar is drawn after
  Ctrl+B" — the full-run stderr carries the `NoMatches: No nodes match
  '#sb_provider'` shape that commit addressed); and S9 is inert in
  both — neither calls `execute_tool` (the rule guard returns at once when
  no `never_change` rule stands) and neither writes the preferences through
  a path S9 touched. The second full run on the final tree says whether
  they recur.

**Full run, second** (the committed tree — the GUIDE correction and the mypy
type fixes in): stopped at the owner's instruction before it finished — it
tested an old tree: `origin/review/night` moved to `f11616c7` with the SEC-4
fix (no program of the project instead of git or node) and TUI-31. One full
run on the merged tree follows; its numbers are filled in below before the
push.

**The two TUI dialog tests — names and first error lines** (first run
above, `--tb=line`, one line per failure; the tail capture kept both):

- `tests/unit/test_provider_settings_retry.py::test_connect_dialog_keeps_draft_until_saved[True]`
  — first error line `...\site-packages\textual\dom.py:1505:
  textual.css.query.NoMatches: No nodes match '#sb_provider' on
  Screen(id='_default')`. The failure block beside it carries the test's
  own locals (`provider = 'llama_server'`, an `AgentApp`), which ties the
  line to this test.
- `tests/e2e/test_tui_user_journeys.py::test_settings_write_failure_cancel_and_retry`
  — first error line `tests/e2e/test_tui_user_journeys.py:281: assert
  False`: line 281 is the bounded wait for the settings file after the
  second save click (`_wait_until(pilot, settings.is_file, timeout=3)`),
  and the stderr beside the block is "Provider unavailable: No adapter
  selected — no active provider found".

**Cause open** for both: "passes alone" and "S9 is inert there" are
observations, not a cause; the full-run order that makes them fail is not
reproduced yet. A failure in the TUI e2e files does not hold up the push
(owner, 2026-12-31).

**Full run, third** (the merged tree `5d2dc4c9` plus the SEC-4 corrections
to `AGENTS.md` and this report; the mypy gates had already run green on the
merged tree so the machine stayed quiet for the timing-sensitive tests):
**2 failed, 8200 passed, 90 skipped, 43 deselected in 2948.17s (49:08)**.
The 24 `CODINGAGENT_PRIVATE` leak failures stayed cleared, and the two TUI
dialog tests of the first run passed in this run.

- `tests/unit/test_project_setup.py::test_the_profile_flag_sets_the_project_profile`
  — first error line `...\tests\unit\test_project_setup.py:273:
  AssertionError: assert {'id': 'payment', 'since': '2026-12-30',
  'source': 'chosen'} in [{'id': 'payment', 'since': '2026-12-31',
  'source': 'chosen'}]`. Cause: the test pins `DAY = date(2026, 12, 30)`
  and expects `since` to equal it, but `choose_profile` recorded
  `date.today()`; the run crossed midnight, so the real day was
  `2026-12-31`. Fixed after the run (owner: a non-TUI failure is fixed
  first): `choose_profile` now takes the same `now: Optional[date] = None`
  its sibling `detect_and_store` already takes, and the test passes
  `now=DAY`. The production `--profile` caller (`src/main.py`) passes no
  `now`, so its behaviour is unchanged. Focused re-run green:
  `test_project_setup.py` 24 passed, `test_project_rules.py` +
  `test_documentation_and_ci_contracts.py` 49 passed, the three ruff gates
  and mypy on the changed file clean. This fix post-dates the full run.
- `tests/e2e/test_tui_settlement_journeys.py::test_failed_edit_receipt_matches_disk[True]`
  — first error line `...\tests\e2e\test_tui_settlement_journeys.py:38:
  assert False`: line 38 is the bounded wait (`_wait_until(..., timeout=25)`)
  for the receipt card to appear and the agent to stop. The stderr beside
  the block shows the backend did finish with the expected
  `recovery-required` outcome (a "Task canceled with rollback_failed" line
  at 01:33:07 against a 01:32:41 start — about 26 s for a 25 s wait) plus a
  "Provider unavailable: No adapter selected" warning; the test passes
  alone (2 passed in 31.95 s). **Cause open** — which timing test fails
  varies from run to run (the first run's two dialog tests are not the ones
  failing here) and the single cause is not reproduced yet. A failure in
  the TUI e2e files does not hold up the push (owner, 2026-12-31).

## Q4 — A bug report is a result — done (2027-01-01)

A run may end with a bug report instead of a fix, and the receipt says
"Bug found", not "failed". Delivered in three commits on `feat/night-5`,
44 named tests, each red before its code:

- `f1f22d10` — the report store and the CLI: `src/core/orchestration/bugs.py`
  writes `.codingAgent/bugs/N.md` (steps, expected, seen, proof, the
  smallest example, where in the code, how bad) and `N.json`.
  `record_bug` fails closed on a missing or blank field — a report without
  proof is not a result — and leaves secrets out of every field.
  `codingagent --bugs` lists, `--bugs N` goes on as a task,
  `--bugs "N done"` closes, `--bugs N --jira` prints the report for Jira.
  (`tests/unit/test_bug_reports.py`, 17 tests.)
- `503df00e` — the terminal outcome: `classify_terminal_outcome` returns
  `"bug-found"` for a verified report.  The red test that proves the bug no
  longer blocks, but the report excuses it and nothing else: explicit
  errors, an unconfirmed settlement, stale tests and missing checks still
  block; cancellation and rollback failure still win.  The ACP receipt says
  "✓ Bug found" and names the bug file; the headless classifier reports
  complete — a reported bug does not force the run to failed.
  (`tests/unit/test_bug_found_result.py`, 13 tests; the DP-10
  outcome-space pin updated to the new member.)
- `2f55fc89` — the claim check: `src/core/orchestration/bug_claim.py`, the
  settlement hook in `finalize_node.py`.  The claim is read from the final
  answer and accepted only on evidence: a test that existed before the run
  or follows from the task fails with the unchanged product — the FA26-15
  comparison, with the claim's own tests kept as the claim and the product
  files reverted to their pre-edit content.  The trap is pinned: a task
  that asks for the repair is not finished with a report.  A refused claim
  says why in the receipt; private mode writes nothing.
  (`tests/unit/test_bug_claim.py`, 14 tests, real pytest mini-projects and
  the finalize integration.)

**Open.** The TUI reflection — the receipt's own colour and words and the
`/bugs` command — is TUI-39, the other agent's window (`tui/`).  The
parity test `test_the_receipt_words_are_the_terminal_s_own` pins the two
wordings together.

## Q9 — Skills — done (2027-01-01)

The three skills of the plan, each under 60 lines
(`tests/unit/test_quality_skills.py`, 12 named tests):

- `test_design.md` — which level, which cases, how to name; the proof gate
  of Q1 is pinned in it (a new test fails without the change).
- `bug_report.md` — the seven fields of Q4 and `.codingAgent/bugs/`.
- `security_review.md` — replaced, not doubled: the old skill's content is
  the short security-review skill — the OWASP Top 10:2025 as steps, with
  the questions of S2 and their proof form (`SAFE | file:line | code`,
  `OPEN | what is missing`).  The `_STEP_OF` table of `skill.py` is updated
  with it, and the excerpt tests keep the 30-line cap.

## Q10(1) — The folder-deletion leftover — done (2027-01-01)

The D11 finding, closed with its candidate fix: `delete_file` on a folder
audits the folder path only, so the files inside it counted `missing` and
the run's note said "N file(s) could not be read" although the deletion was
audited.  `scan_files_for_verification` (`src/core/security/static_scanner.py`)
now counts a vanished file under an audited, still-absent deleted path as a
confirmed deletion; a recreated folder does not explain its files' absence
(fail closed).  Two named tests APPENDED to
`tests/unit/test_verification_after_scratch_cleanup.py` (the audited case
red at HEAD first, `status` was `error`); the FA26-5 trap (an unaudited
vanish still fails `missing`) holds.  The module stays within its 800-line
ceiling at 798.  Q10(2) — the `/mcp` screen — remains, the other agent's
window.

## Q7 — How healthy are the tests? — done (2027-01-01)

`codingagent quality [folder|address]` answers in one page, read only
(`tests/unit/test_quality_health.py`, 22 named tests, in three commits:
`4e751a55`, `b0c8c93a`, and the CLI commit):

- **From the test files** (`src/core/quality/health.py`): the tests that
  prove little (the Q2 weak-test findings, worst first) and the tests that
  are skipped — with the day each skip marker line came, from git blame of
  the line and the commit date; "day unknown" when git cannot say.  The git
  reads go through the shared sandbox path (SEC-3).
- **From the report with history (CI-6)**: which tests change their result
  (the CI-6 comparison — a history folder of earlier builds, else the
  report's own Allure history), which are slow (the three longest), and
  which causes come back, per team (the failure groups whose failures failed
  in an earlier build too — not new).
- **The three things to do first**: with a report the CI-6 order rules — a
  new regression first, then a test whose result changes; the weakest
  proofs and the oldest skip follow.

`--report PATH` and `--history PATH` point the report side; an address
target reads the Jenkins build and its cached report.  arg_parser.py grew
past its ratchet ceiling, so the three self-contained parser groups
(local-launch, hooks, ticket-loop) moved to `arg_parser_groups.py`
unchanged — the split lowers the ceiling, recorded in the pin test in the
same commit.

## Open items and the queue after R1 — 2026-12-30

- **Queue — updated 2027-01-01.** S8 and S9 are done (their sections
  above). Q4, Q9, Q10(1) and Q7 are done (their sections above). The
  remaining quality rows: Q10(2) (the `/mcp` screen; the other agent's
  window) — QA-3. Q8 needs the owner's benchmark. The TUI reflection of Q4
  is TUI-39.
- **TUI tickets (owner, 2026-12-30).** Division: qwen4 finishes R1 first;
  the owner takes TUI-21 (approval shown twice, fills half of a small
  window), TUI-22 (typing `/` shows no list of commands) and TUI-23 (the
  context size shows three different numbers), TUI-19 (one-line install
  and update, like OpenCode) after those, TUI-9 (plan mode can write plan
  documents) and TUI-17 (browser view) later. The owner's TUI-20 to TUI-24
  work landed on `origin/review/night` and is merged into this branch
  (`935bc08f`); the branch's own TUI touches are the S7 additions (the
  Settings → Security section, the `/security-review` command) — the
  division above is unchanged. Sign-off needs TUI-21, 22, 23; TUI-19 is
  needed before other people use it.
- **S2 reviewer quiz.** The done-when of S2 needs the quiz numbers:
  `python scripts/eval_review.py --repeats 5` (cases in
  `benchmarks/review/cases.json`, graded against the local model server at
  `http://127.0.0.1:8080/v1`). The server is down on this machine, so the
  numbers wait for a server; the command is written here as the ticket
  requires. The other half of the done-when — a fake reviewer that
  invents a quotation is caught — is tested
  (`tests/unit/test_change_questions.py`).
- **GitHub ruleset.** Main is not protected; the owner deferred the
  Settings → Rules → Rulesets → Import of `.github/rulesets/main.json`
  (2026-12-30). Open.
- **Jenkins and Allure.** No server for testing currently (owner,
  2026-12-30). The confirmations stay open.
- **S9 window (open, 2026-12-30).** The rules product side is done and
  tested (the S9 section above, `tests/unit/test_project_rules.py`); the
  window command — the list with the kinds, adding a sentence with its
  check shown before it counts, removing, the exception button, and the
  `AGENTS.md` import prompt — needs a TUI ticket. What it needs is named
  item by item in the S9 section, "What S9 needs from the window".
