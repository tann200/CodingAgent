# Work order 4, 2026-12-31

For qwen4 in OpenCode, on the owner's Windows computer. Seven tickets that need no answer from anybody. Do them in this order.
**A ticket that does not work after three honest tries, or 90 minutes without progress, is left with a note, and the next one starts.** Three tickets that are right are a good result.

## Rules

1. New branch `feat/night-4` from `origin/main` (the commit that has this file, or later). It has all your earlier work with the fixes of the review. Push after every ticket. Never `main`, never `review/night`.
2. **Do not touch `tui/`**, `.github/`, `README.md`, `install.*` and `tests/e2e/`: Claude works there. If a ticket needs the window, write what it needs into the report.
3. The rules of `AGENTS.md`, SEC-3 and SEC-4 hold: a program is started by `trusted_program(name)` or in the sandbox. No limit of a file size is raised, no linter rule switched off, no existing test changed to make it pass,
   no timeout made longer, nothing skipped.
4. First the named test, and see it fail for the right reason. Then the code. Then five inputs of your own that a real user would have: each becomes a test.
5. Tests run in parallel now, in about a quarter of the time. Once: `pip install -e .[dev]`. Then `python -m pytest <files> -q -n auto --dist loadfile -p no:cacheprovider`.
6. Before each commit: the tests of the changed area, `python scripts/gates.py lint`, `python scripts/gates.py types`, and `tests/unit/test_module_sizes.py`, `test_dead_code.py`, `test_documentation_and_ci_contracts.py`,
   `test_hygiene_invariants.py`. One whole run at the very end, on the last commit.
7. No new package. No benchmark, no `scripts/eval_review.py`, no restart of a model server: you run on that server yourself.
8. If the code is not as a ticket says: write down what you found and take the next ticket. Do not guess, do not ask, do not wait.
9. Report `docs/plans/night/REPORT-4.md` after **each** ticket, at most one page: done, partly or left; the last lines of the proof, copied; what is open. "Cause open" is a good answer, a guess is not.
   The status in `docs/TASKLIST.md` is set by the review.
10. A made-up key in a test looks made up: `not a real key`.

## What the review of night 3 found

The work was good and is merged. These mistakes come back easily, so check for them before each commit:

- **A file that git ignores was never pushed** (`coverage.xml`), and its test was green on your computer only. After each commit: `git status --short --ignored tests/ | grep '!!'` must show nothing that a test reads.
- **The usual case was not tried.** `git_commit(add_all)` failed in every project whose `.gitignore` names `.codingAgent`, which is nearly every one. Ask first: how does this look in an ordinary project?
- **False alarms.** `python_dateutil` was "one letter from `python-dateutil`", a driver beside an ORM was "the same purpose". A step that is wrong once in five is worse than none. For each finding write a test with something similar
  that is right and must stay quiet.
- **A cache forgot what a command can change** (`pip install`). Whoever keeps a result writes down everything that can make it wrong.
- **What a user has to decide was cut off** (a command after 200 characters). A question shows everything that the yes covers.

| # | Ticket | New files | Size |
|---|---|---|---|
| 1 | D1 — Fair counting (SM-1) | `scripts/bench_summary.py` | S |
| 2 | D2 — Only what the agent has seen counts as known (FA26-F2) | none | S |
| 3 | D3 — Is a new test stable? (Q3) | `src/core/quality/project_copy.py`, `stable.py` | M |
| 4 | D4 — Repair what only the linter complains about (FA26-F3) | `.../graph/nodes/lint_repair.py` | M |
| 5 | D5 — ACP: project settings and sessions (first part of APP-3) | `src/acp_server/sessions.py` | M |
| 6 | D6 — Scanners that are installed (S5) | `src/core/quality/scanners.py` | M |
| 7 | D7 — Small mistakes on purpose (Q6) | `src/core/quality/mistakes.py` | M |

D1 to D4 are independent. D7 needs D3. D5 and D6 stand alone.

---

## D1 — Fair counting

**Why.** Before CodingAgent and OpenCode are compared again, the table has to show more than a mean score: a run that says "done" and is wrong is worse than one that says "I could not do it".

**Facts.** `scripts/bench_real_issues.py` and `scripts/bench_packs.py` are **not touched** (owner). The new script only reads the files that they write.

- `bench_real_issues`: `{"metadata": {...}, "cells": [...]}`. The names of the models are in `metadata`. A cell has `instance`, `harness` (`codingagent` or `opencode`) and `runs`. A run has `resolved`, `score`, `timed_out`, `contaminated`, `outcome`, `result_outcome`, `turns`, and `harness`, which is the raw result
  with `elapsed_s`, `exit_code`, `usage` (`output_tokens`, `llm_calls`).
- `bench_packs`: `{"about": {...}, "runs": [...]}`. A run has `task`, `agent`, `solved`, `score`, `seconds`, `status`, `cost` (`turns`, `read`, `new`, `written`; each can be `null`).
- Old real files: `docs/measurements/2026-12-22-agent-faceoff-results.json` is a third form. Unknown forms are refused with one sentence, never read half.

**Do.** `python scripts/bench_summary.py FILE [FILE ...] [--json]`.

1. Each run becomes one record: `task`, `agent`, `model`, `solved`, `claimed`, `false_success`, `seconds`, `output_tokens`, `model_calls`, `timed_out`, `left_out`. A value that the file does not have is `None`, never 0.
2. `claimed`: for CodingAgent `result_outcome == "success"`. OpenCode has no such field: exit code 0 without a timeout. The table says under itself that this is a different measure. `false_success` is claimed and not solved; `None` when `claimed` is not known.
3. One table for each model, both agents side by side: solved of all, claimed but wrong, **median** seconds of the solved runs, output tokens for each run (median), timeouts, left out (contaminated).
4. Under it one line for each task: `3/3 : 2/3`. A tie is a tie: no winner is named, no percentage from fewer than ten runs.
5. The development and the held-out tasks apart, when the pack names them (`split` of the instance in the pack file, given with `--pack FILE`). Without it one table.

**Traps.** A run that was left out is in no number except "left out". A timeout counts as not solved and stays in the total. The same run in two files is counted once: `(task, agent, model, run)`; when they differ, stop with a sentence. A model name differs between the agents
(`basalt/qwen…` and `qwen…`): compare the part after the last `/`, in small letters. Windows console: `sys.stdout.reconfigure(encoding="utf-8")` as `bench_packs.py` does.

**Test** `tests/unit/test_bench_summary_metrics.py`: invented files of both kinds; a wrong claim; all runs timed out (median is `—`); a run left out; a tie; tokens missing for one agent; two files with one run twice.

**Done when** one invented file with 12 runs gives a table that you have counted by hand, and the hand count is in the report.

---

## D2 — Only what the agent has seen counts as known

**Why.** A file may only be overwritten when the model has read it or written it. This hole exists today, tried on `cd313c7`:

```
never read                                   → refused, right
a command changed it, the model never saw it → write_file is allowed, wrong
```

A formatter, a generator or `git checkout` touches a file, and the next `write_file` replaces work that nobody has looked at.

**Cause.** `_check_read_before_write` (`src/core/orchestration/pipeline/read_before_write.py`) takes every path in `_session_modified_files` as "written by the session". `record_bash_mutations` (`graph/nodes/frontier_dispatch.py`) puts the files of a command
into the same set. And `version_matches` (`src/tools/guardrails.py`) takes a file without a known version for current.

**Do.**

1. A new set `_session_authored_files` on the orchestrator: only paths that a **successful file tool** wrote. Find the one place where the pipeline records a successful write (`pipeline/post_hooks.py`; `remember_file_version(..., written=True)`), and add it there.
2. `session_written` reads this set, not `_session_modified_files`. The same in `known_in_session` in `guardrails.py`.
3. `_session_modified_files` stays as it is: the checks, the receipt and `/undo` need every changed file.
4. Clear the new set wherever `_session_read_files` is cleared (`inference_loop.py`, `task_lifecycle.py`), and save and load it at the same places.
5. `frontier_exit.py`: when the turns ran out, "Turn budget exhausted" comes first and the last error of a tool after it. Today an old error of a tool hides it.

**Traps.** Create, then edit, has to work without a read. A file that the model wrote and a formatter of the project then changed: refused for the whole file, allowed for an edit by exact text (`by_text`), as today. A command that writes a file with the
text in the command (`cat > a.py <<EOF`): the model has seen it, but we do not try to find that out; the refusal tells it to read, and that costs one turn. A folder that is deleted (`_all_known`) goes by the same rule. A restored session without the
new set: known is only what was read.

**Test** `tests/unit/test_authored_content_credit.py`: the two lines above; create and edit; format and write; an outside change; a restored session; the two messages when the turns ran out.

**Done when** `tests/unit/test_session_write_read_before_write.py`, `tests/unit/test_mutating_tool_guardrails.py` and `tests/unit/test_turn_undo.py` are green without a change.

---

## D3 — Is a new test stable?

**Why.** A test that passes only sometimes costs a team more than no test. Models write them easily: a fixed wait, today's date, an order that a set does not have.

**Facts.** `src/core/quality/proof.py` has all that is needed: `proof_target` (the new and changed tests), the copy of the project (in `prove`), `_run_tests(root, copy, tests, timeout)` → `({file: "passed" | "failed"}, unsupported)`, the limits `_MAX_FILES` and `_MAX_BYTES`,
and the cache by `_facts_key`. A step is a line in `_MOST_REQUESTS` and `_FACTS` and a value in `missing` in `graph/quality_steps.py`, **and a line in `WORDS` in `graph/goes_on.py`**: the window shows it to the user.

**Do.**

1. Move the copy into `src/core/quality/project_copy.py` as `with project_copy(root) as copy:` (limits, `_SKIP`, linked `node_modules`, always removed). `proof.py` uses it. Its tests stay green without a change.
2. `src/core/quality/stable.py`: when the proof has run and its tests pass with the change, run the same tests three times in a fresh copy. Different each time: `PYTHONHASHSEED` 0, 1, 2; the order of the test files (as it is, turned round, as it is); the time zone (`TZ`: `UTC`, `Asia/Tokyo`,
   `America/Los_Angeles`; Windows ignores it, and that is all right).
3. Results that differ: the step `stable`, asked once. It names the file, says in which run it failed (order, time zone, hash seed), and shows at most 20 lines of the output of the failed run, with secrets removed. It asks for the cause to be repaired, **not** for a longer wait or a retry.
4. A test that the run repaired because it was unstable (the words `flaky`, `unstable`, `sometimes`, `random` in the task): five times instead of three.
5. The test notes say "ran 3 times, always the same" or why it was not checked.

**Traps.** The first run is measured: over 60 seconds for all new tests together, nothing more is started, and the notes say so. A test that always fails is not unstable: that is for the check after the run. Tests that need the network fail always in the sandbox: also not unstable. The copy
is made once, but `.pytest_cache` and files that a test leaves behind are removed between the runs: otherwise the second run is another project. Never in the real folder. Cancelled: stop after the current run.

**Test** `tests/unit/test_quality_stable.py`: a test that needs the order of a set; one that needs a file which another test leaves; one with the time zone (not on Windows); a slow one (invented clock, no waiting); an honest one stays quiet; one that always fails stays quiet.

**Done when** the honest tests of this repository stay quiet: take 20 test files of `tests/unit` that you choose at random, and write the number of alarms into the report. More than zero has to be explained one by one.

---

## D4 — Repair what only the linter complains about

**Why.** A finished change is sent back to the model, or undone, because of an import in the wrong order. `ruff --fix` repairs that in a tenth of a second, without a model.

**Facts.** `verification_node.py` has **599 of 600 lines**: at most one line more is possible, so move a small, complete part out first (for example the block `Failed command or failed mutation`), as its own commit without a change in what it does. `results["linter"]` comes from
`run_targeted_ruff` through `only_new_findings` (`new_findings.py`): old findings of the project do not count already. `preimage_texts(orch, paths)` has the text before the run.

**Do.** `src/core/orchestration/graph/nodes/lint_repair.py`, called once for each verification, after all results are there:

1. Only when `linter` is the **only** check that failed, and `security` is `ok` with nothing left unread. Anything else: not touched.
2. `ruff check --fix` with safe fixes only, on the `.py` files that this run changed, in the open step, so an undo takes it back too. Through `verification_tools._run_subprocess`, as the check itself.
3. A file that the user had already changed by hand since the run: left alone. Compare with `version_matches`.
4. Run **all** checks again. Only the new results count. The files are known to the model as before (`remember_file_version(..., written=True)`), and the receipt says "ruff repaired 2 files".
5. What is left in a file that the run made and the task does not name becomes a note, not a failure. In a source file that existed before it still fails.

**Traps.** Never when security failed, was not run or is incomplete: a repair must not be a way around it. `--fix` can remove an import that is used through its side effect; that is why everything is checked again, and when a check that was green is now red, the text from before the repair is put
back, byte for byte. Line ends and encoding stay (CRLF). `# noqa` and the settings of the project count. No `--unsafe-fixes`. No other linter in this ticket.

**Test** `tests/unit/test_lint_only_repair_gate.py`: an import too many is repaired without another call of the model; lint and security together stay failed; a repair that breaks a test is taken back; CRLF stays; an unused variable, which safe fixes do not touch, goes to the model as today.

**Done when** the pinned tests about keeping and undoing are green without a change. If one of them has to change, stop and leave the ticket.

---

## D5 — ACP: project settings and sessions

**Why.** `codingagent acp` does not read the settings of a trusted project, and a session that began in the terminal cannot go on in an app.

**Facts.**

- `src/main.py` loads the settings in the block "CP-13 / CP-8": `load_project_settings(workdir, trusted=...)`, then `permission_mode` only when trusted, then `project_settings._ACTIVE_SETTINGS`. The branch `argv[:1] == ["acp"]` returns before that.
- Saved sessions: `list_sessions(limit)` and `StoredSession` in `src/core/session_snapshot.py` are the list that the terminal shows; the messages come from `orch.session_store.get_messages(session_id)`. `resume_session` in `tui/tui_src/ui/_bridge_session.py` shows how a session is taken up:
  `start_new_task()`, `_current_task_id`, then the messages into `msg_mgr`. `save_session_snapshot` in `_bridge_ui_services.py` shows how one is written.
- Protocol: `load_session(cwd, session_id, **_)` answers `schema.LoadSessionResponse(modes=...)`, **after** the whole conversation went out as `UserMessageChunk` and `AgentMessageChunk`. `list_sessions(cwd=None, cursor=None, **_)` answers `schema.ListSessionsResponse(sessions=[schema.SessionInfo(session_id, cwd, title,
  updated_at)])`. Announced with `AgentCapabilities(load_session=True, session_capabilities=schema.SessionCapabilities(list=schema.SessionListCapabilities()))`.

**Do.**

1. The block of `main.py` becomes `apply_project_settings(workdir, trusted, permission_mode=None)` in `project_settings.py`. `main.py` calls it (and gets shorter), `new_session` calls it, and so does a yes to the question about the folder. Not trusted: `_ACTIVE_SETTINGS` holds nothing of the project.
2. After each run the session is saved as the terminal does it: name from the first words of the first prompt, so that `/sessions` and `codingagent session list` show it.
3. `list_sessions`: only sessions of this project (`working_dir`, resolved), the newest first, 50 at a time, `cursor` is a number as text.
4. `load_session`: the same rules as `saved_messages` in the terminal: same folder, a valid id (`_validate_session_id`), not while a run works (use `_stop_the_run`). Then the messages into the engine, then out to the app with secrets removed; tool results are not sent, only the words of the user and the answers.
5. A session begins without approvals: `session_approvals.forget()`, mode `build`, also when it was loaded.

**Traps.** The id in a request is text from outside: never build a path from it before the check. A private run (`CODINGAGENT_PRIVATE`) writes nothing and lists nothing. A session of another folder: the sentence that is there already. A session that is open in the terminal at the same time: the store has a lock;
the last one that writes wins, and the messages of the other are not lost: try it, and write down what happens. A stricter `permissionMode` of a project counts; one that allows more counts only when trusted.

**Test** `tests/unit/test_acp_sessions.py`, through a real client like `test_acp_talk.py`: a session made by `run_headless` or the store goes on in the app, and the model gets the old question; the other way round; another folder is refused; an id with `..`; a yes to the folder brings `permissionMode`; private lists nothing.

**Done when** `codingagent session list` in a terminal shows a session that an app made.

---

## D6 — Scanners that are installed

**Why.** Many teams have Semgrep, Bandit or Trivy. CodingAgent uses what is there, compares with before, and installs nothing.

**Facts.** The hook is the step mechanism as in D3. `files_of_the_run(orchestrator)` gives `(name, text before | None)`. Programs run through `run_sandboxed(cmd, cwd, timeout, network=...)` from `src/tools/sandbox.py`, with `trusted_program(name)` for the path. Keys that only the user may set are in `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS` in
`src/core/config_loader.py`; the file is **at its size limit**: put the new key on a line that exists.

**Do.** `"scanners"` in the settings of the user: `"local"` (default), `"online"`, `"off"`. A table in `scanners.py`, one line for each: program, files it is for, needs the network, sends something away, how to read the answer.

| Program | When | Mode |
|---|---|---|
| `bandit -q -f json FILES` | Python files changed | local |
| `semgrep scan --json --metrics=off --disable-version-check --config PATH FILES` | the project has its own rules (`.semgrep.yml`, `.semgrep/`); never `--config auto`: that loads from the internet | local |
| `trivy fs --offline-scan --skip-db-update --format json .` | a manifest or a container file changed, and there is a database already | local |
| `npm audit --json`, `pip-audit -f json`, `osv-scanner --format json`, `govulncheck -json ./...` | the manifest of its language changed | **online only**: they send the list of packages away |

1. Only new findings count: the same scanner over the files as they were before (a temporary folder with the texts from `files_of_the_run`). Compare by rule and text without numbers, as `_key` in `new_findings.py`. Old findings are one number in the test notes.
2. New findings that the scanner calls high or medium: the step `scanners`, asked once, at most five, the worst first, with file, line, rule and one sentence.
3. 120 seconds for all scanners together. Not finished, not readable or not there: a line in the test notes, "not checked: …". **Never "no findings" when it did not run.**

**Traps.** The answer of a scanner is text from outside: cut to length, without control characters, secrets removed. An exit code other than 0 often means "found something" (Bandit 1, npm 1): read the JSON, not the code. A program from the folder of the project is never started (`trusted_program`). An untrusted project: its own Semgrep rules are not used.
A test file with `assert` (Bandit B101) is no finding: leave out tests.

**Test** `tests/unit/test_scanners.py` with small invented programs that print recorded answers (write them as Python scripts, started through a table that the test replaces): one new and one old finding; exit code 1 with findings; broken JSON; too slow (invented clock); a program in the project folder; `online` not set: nothing is started that sends something.

**Done when** the report has, for each scanner that is installed on your computer, one real run over this repository: seconds, findings, and how many of the first five are real.

---

## D7 — Small mistakes on purpose

After D3. Only with `"effort": "thorough"` (`current_effort().name`). **Why.** The honest question about a test is not "does it pass" but "would it notice a mistake".

**Do.** `src/core/quality/mistakes.py`, in a `project_copy`:

1. Lines that the run added (`added_lines`), in source files, not in tests, comments or texts: `>=` ↔ `>`, `<=` ↔ `<`, `==` ↔ `!=`, `+` ↔ `-`, `and` ↔ `or`, `&&` ↔ `||`, `true` ↔ `false`, `return x` → `return None` or its like. At most eight, lines with a condition first (`find_conditions`), at most two for each line.
2. For Python with `ast` and `tokenize`, so that a sign in a text is not changed; for other languages leave out lines with a quote or a comment sign. One mistake at a time. The file has to compile (Python: `compile()`), else the mistake is thrown away.
3. Run the tests of the run (`proof_target`), and the tests that ran green in this run. All pass: nobody notices this mistake.
4. The step `mistakes`, asked once: at most three places: `src/pay.py:14: with > instead of >= every test still passes`. It asks for a test that notices it, or one sentence why it makes no difference.
5. Five minutes for all, 60 seconds for one run. Over: stop, and the notes say how many were tried.

**Traps.** Some mistakes change nothing (`x >= 0` for a length): that is why one sentence is enough as an answer, and the step is asked only once. A loop that never ends after a change is killed by the time limit and counts as noticed. `+` between texts in JavaScript: leave it out when a quote is in the line. Each mistake begins with the
original text of the file, byte for byte.

**Test** `tests/unit/test_quality_mistakes.py`: a border that no test tries is named; with a test for it, nobody is asked; a sign in a text stays; an endless loop ends; not with `effort` normal; the project folder is the same byte for byte afterwards.

**Done when** you ran it over three changes of this repository from `git log`, and the report says for each mistake that was named whether it is real.

---

## At the end

One whole run on the last commit, with nothing else running: `python -m pytest tests/unit tests/integration tests/acceptance tests/e2e -q -n auto --dist loadfile -p no:cacheprovider -p no:logging --timeout=180 -m "not real_llm and not strata and not basalt and not quarantine"`. A test that fails only in the parallel run: run it alone three
times, and write both results down.

Then, if there is time, read your own work as somebody who wants to break it, with the list "What the review of night 3 found" beside you.
