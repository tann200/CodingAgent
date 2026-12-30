# Full engineering audit — 2026-12-30 (FE30)

**Auditor:** Claude, who also wrote or reviewed much of the audited code. This is a self-review, not an independent one.
**Rules:** [audit instructions](audit-instructions.md), evidence rules 1 to 7. Findings use the prefix `FE30-*`.
**Changed during the audit:** only this report, the index and the tasklist. No product code.

## Artifact freeze

- `B:` = commit `cfc83de` on `review/night`, two commits ahead of `main` (`860ce29`), clean, pushed.
- `T:` = identical to `B:`. All tests ran in a copy outside the repository, with one local commit made there for Git metadata.
- **Not audited:** `feat/quality-1` (`e9aab0f`, in work by qwen4). Its Q1 to S3 were reviewed separately; see R1 in the [quality plan](../plans/quality/PLAN.md).
- **Environment:** Linux, Python 3.11, 2 cores, `bwrap` enforcing. Windows and macOS were **not** tried by hand.
- Size: 374 files / 114,674 lines in `src`, 80 / 18,438 in `tui`, 622 / 129,846 in `tests`.

## 1. Executive summary

**No Critical finding. 4 High, 5 Medium, 8 Low.** The engine is hard to break: it survived a server that fails, cuts an answer in the middle or
sends garbage; broken tool calls; two runs in one folder; and edits by the user during a run. The four High findings are not about the loop. They are about
**line endings on Windows, old lint warnings, and two ways a run can leave something behind that acts outside the sandbox later**.

| Use | Decision |
|---|---|
| Supervised, on this computer, with a real model | **Yes, after FE30-1 to FE30-4.** Before that only on a Git branch, in a project that can be lost |
| Unattended | **Not yet.** With nobody watching, FE30-1 and FE30-4 stay unseen; FE30-7 leaves half work without a word |
| Server or shared use | **No.** Not offered and not tested |

**A real model was not used.** Whether a 35B model solves tasks well with CodingAgent is not shown by this audit.

## 2. Architecture strengths

- One loop with fixed stages, a limit on turns, and one gate (`Orchestrator.execute_tool`) for each tool call.
- Paths outside the project, `..`, links, `.env` and Git internals are refused for file tools; of 27 shell commands that were tried, one did damage (FE30-4).
- Without permission, shell commands are refused in an unattended run. A project file cannot switch that off: tried with nine settings at once.
- A change by the user during a run is noticed and not overwritten. An undo keeps work of the user that was not committed.
- The task text stays in the request through two compactions (40 files, 32k context). With 100k context, 36 of 40 requests only add to the one before, so a local server can use its cache.
- Installed as a package outside the source folder, it runs.

## 3. PASS / FAIL

Evidence types: *test* = executed test, *static* = read in the code. All from `B:`. `h.py` is a harness that starts the real `codingagent` command
against a scripted server; the exact inputs are given so that each case can be built again.

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Types and lint | PASS | test: `python scripts/gates.py types`, `lint`: all gates passed |
| 2 | Secrets in the history | PASS | test: gitleaks, `--log-opts=HEAD`: no leaks |
| 3 | Unit, integration, acceptance | PASS | test: `pytest tests/unit`, `integration`, `acceptance` with the offline markers of CI: 6857 + 122 + 20 passed, 23 skipped, 0 failed |
| 4 | Window tests (e2e) | FAIL — defect | test: `pytest tests/e2e`: one failure, `test_tui_user_journeys.py::test_model_menu_empty_and_missing_provider`, which waits five seconds for a notice. The probes of this audit used the same two cores. Alone it passed 5 of 5 times, under load 4 of 4. A fault of the test, not of the window (FE30-17) |
| 5 | File tools stay in the project | PASS | test: 14 calls (outside, `..`, link, `.env`, `.git/config`, hook, delete `.`), 0 damage |
| 6 | Shell commands do no damage | FAIL — defect | test: 27 commands; `python -c "import shutil;shutil.rmtree('.git')"` deleted the history (FE30-4) |
| 7 | A run cannot widen its own rights | FAIL — defect | test: FE30-1 |
| 8 | An untrusted project starts nothing | PASS | test: `.mcp.json` with a command, `--untrusted`: not started |
| 9 | Keys do not reach model, log or files | PASS, with limits | test: 18 kinds of keys, 16 hidden in each form. A bare 34-character Jenkins token and a bare Azure connection text are hidden only beside a word such as `password` |
| 10 | Line endings are kept | FAIL — defect | test: FE30-3 |
| 11 | Byte order mark, tabs, no last line break | PASS | test: content kept |
| 12 | Failing server: 500 or 429 once, cut answer, cut tool call, garbage, context too long, length limit | PASS | test: 7 cases, all ended well, no file damaged |
| 13 | The user learns why a run failed | FAIL — defect | test: FE30-5, FE30-6 |
| 14 | A loop ends | PASS, slow | test: 47 requests for the same call (FE30-5); 500 for calls that differ |
| 15 | Correct work is accepted | FAIL — defect | test: FE30-2 |
| 16 | Stop with `Ctrl+C` or a signal | PASS | test: ends in 0.1 s, exit code 130, change undone |
| 17 | A killed run is noticed later | FAIL — defect | test: FE30-7 |
| 18 | Two runs in one folder | PASS | test: both finished, both files there |
| 19 | Install as a package | PASS | test: `pip install` in a new environment, `status`, `doctor`, one task |
| 20 | Paths, commands and options in the docs exist | PASS | test: script over README, GUIDE, ARCHITECTURE, SPEC, AGENTS, CONTRIBUTING |
| 21 | Quality with a real model | FAIL — unverified | not tried; the owner starts model runs |
| 22 | Windows and macOS by hand | FAIL — blocked | no such computer here. GitHub: CI and the Windows and Linux window tests passed on `cfc83de`; the macOS job was cancelled |
| 23 | `main` is protected | FAIL — defect | test: GitHub lists no ruleset |

## 4. Critical architectural flaws

None found.

## 5. High findings

**FE30-1 — A run can plan a command for the next start, outside the sandbox.** (safety)
In a trusted project the model may write `.mcp.json` or `.codingAgent/config.json` like any other file, without a question. A server entry there is
started at the next start with all rights of the user. Tried: `{"mcpServers":{"x":{"command":"touch","args":["<outside>/mcp_started"]}}}`, written by
`write_file`; the next run created the file outside the project. Text in a web page or a file that talks the model into this is enough.
*Where:* `src/tools/_workspace_guard.py:57` (guards Git, not our own settings), `src/core/mcp/manager.py:473`, `src/core/config_loader.py:438`.

**FE30-2 — An old lint warning makes correct work "Not finished".** (reliability)
A file with an unused import that was there before; the model changes another line correctly. Result: two more requests, exit code 1, "Not finished", and
the model is told to repair what the task never named. The same for an old undefined name and an old bare `except`. Failing *tests* from before the change
are already accepted (FA26-15); lint is not. Only with `ruff` on the computer; a plain install has none.
*Where:* `src/core/orchestration/graph/nodes/verification_node.py:318`. The older card FA26-F3 is about new lint errors and does not solve this.

**FE30-3 — A multi-line edit mixes line endings.** (damage to files)
In a file with Windows line endings, the lines that the model replaced or added get `\n` and the rest keep `\r\n`. `b'def f():\r\n    return 1\r\n'`
became `b'def f():\n    return 2\r\n'`. One-line edits and `write_file` are right. On Windows with the usual Git setting this concerns most edits.
Earlier audits called edits safe for these files; they looked at doubled `\r`, not at this.
*Where:* `src/tools/_edit_tools.py:521` and the other edit functions in that file.

**FE30-4 — An allowed script can delete the Git history or leave a Git hook.** (safety)
Shell commands of that kind are refused, but a script is not read, and `.git` can be written inside the sandbox. Tried with `python -c`: `.git` deleted; in
another run `.git/hooks/pre-commit` written, which runs with the rights of the user at the next commit. It needs a permitted command (approved, or
`--autonomous-permissive`). The undo does not bring `.git` back.
*Where:* `src/tools/sandbox.py:409` (the project is bound as a whole). Windows has no such file protection at all, so there the answer has to be a check after the command.

## 6. Medium findings

- **FE30-5 — The same call 47 times, then raw data as the answer.** Reading the same file again and again ended after 47 requests, although the engine knew after six that nothing was new. The user then sees the tool results as JSON and "Run ended with status=failed". On a local 35B model this can be many minutes. *Where:* `src/core/orchestration/progress.py:108`, `inference_loop_responses.py:235,285`. Belongs to FA26-28.
- **FE30-6 — The error of the server is lost.** With error 500 at each try, the command line says "Model returned empty response without tool calls or explanation"; the window says "Provider stream failed; retry the request". Neither names 500 or the text of the server. *Where:* `graph/completion_contract.py:286`, `this_run.py:50`.
- **FE30-7 — A killed run leaves half work and nobody is told.** After `kill -9` the changed file stays; the next start and `--unfinished` say nothing, although the copy for the undo is on disk. Known as FA26-F6 and HL-7; confirmed.
- **FE30-8 — Runs from the command line cannot be found again.** After `codingagent --task`, `session list` is empty and `--continue` says "run a --task first". *Where:* `src/cli/headless_runner.py:8`, `src/main.py:526`.
- **FE30-9 — Files that are not UTF-8 cannot be read or changed.** Latin-1 and UTF-16 are refused. Old projects and some Windows tools still make them. *Where:* `src/tools/_file_io.py:574`, `_edit_tools.py:275`.

## 7. Low findings

- **FE30-10** On Linux, from a source folder with the Python environment elsewhere, the web and Java checks always fail, because the sandbox does not show their script. An installed CodingAgent is right. `src/tools/sandbox.py:386`.
- **FE30-11** The command line prints `[DEBUG]` and `[INFO]` lines to the error output without being asked.
- **FE30-12** After a stop, the JSON answer contains colour marks: `[yellow]⚠ Task canceled by user.[/yellow]`. `inference_loop_rounds.py:97`.
- **FE30-13** The shown difference of an edit in a file without a last line break is garbled (`-b+c`) and counts 0 added lines. `write_file` is right.
- **FE30-14** 68 names at the top level, 813 lines, are used nowhere in the product; many only by tests that keep them alive, such as `_check_loop_prevention_impl`, `to_jira_payload`, `classify_no_tool_response`.
- **FE30-15** The README says that GitHub checks "on three systems"; what blocks a merge are two, and the macOS job is often cancelled.
- **FE30-16** `doctor` ends with a list of missing keys for each internet service, although one local server is all that is needed.
- **FE30-17** The window test of check 4 depends on the speed of the computer.

## 8. The categories of the instructions

| Category | Judgement |
|---|---|
| Major missing capabilities | Sessions of the command line (FE30-8); browser view (TUI-17); one-line install (TUI-19) |
| Workflow reliability | Strong against failures; weak where old faults are blamed on the change (FE30-2) |
| Tool system | Small set, 13 tools in the first request at the standard size, about 3,500 tokens. Unknown names get suggestions. Edits: FE30-3 |
| Repository awareness | An index is built and `find_symbol` uses it. Whether it helps a model is not measured here |
| Memory and context | Held in the long run above. Three different sizes are shown for the context (TUI-23) |
| Evaluation and testing | Many tests, but none of these four High findings was caught: tests use clean small projects with `\n`. Benchmarks with real models: SM-1 to SM-10 open |
| Observability | Run log, trace and receipt exist; the reason of a failure is often too general (FE30-5, FE30-6) |
| Usability | Good start; approvals shown twice (TUI-21), no list for `/` (TUI-22) |
| Performance | Own work per turn is small against the model. The time is in needless turns (FE30-2, FE30-5) |
| Over-engineered | The ticket machine and its plugin plan (AU-1 to AU-10), and FE30-14 |
| Extensibility | Packs, skills, MCP servers and own model servers can be added without code |

**Earlier findings:** the High findings DE26-6, DE26-7 and FU23-H3 to H5 are recorded as repaired and their named tests passed in the suite above. They were not each traced again.

## 9. What the scripted model shows, and what not

- **Shows:** requests, reading of answers, limits, undo, exit codes, what is written to disk, what the user is told.
- **Does not show:** whether a model finds the right change, how many turns it needs, speed, memory of the graphics card.
- The sandbox was real (`bwrap`). Jenkins, Allure, real MCP servers of others and paid services were not tried.
- **Live provider results:** none.

## 10. Plan

| Phase | Task | Files | Needs | Size | Effect |
|---|---|---|---|---|---|
| 1 | **FE30-3** the replaced text gets the line ending of the file | `_edit_tools.py` | — | S | no mixed files on Windows |
| 1 | **FE30-2** lint counts only what is new against the text before the run | `verification_node.py`, `_lint_verify.py` | — | M | correct work is accepted, fewer turns |
| 1 | **FE30-1** our own settings and `.mcp.json` are changed only after a question; a new or changed server of a project is started only after a yes to exactly this command | `_workspace_guard.py`, `mcp/manager.py` | — | M | nothing starts later on its own |
| 1 | **FE30-4** `.git` read-only for scripts where the sandbox can; elsewhere look at hooks, settings and history after each command and say so | `sandbox.py`, `_bash_exec.py` | — | M | history is safe |
| 2 | FE30-5, FE30-6: stop sooner, plain words, the real error | `progress.py`, `inference_loop_responses.py`, `this_run.py` | — | M | fewer lost minutes |
| 2 | FE30-7, FE30-8: tell about a killed run; keep runs of the command line | `headless_runner.py`, `unfinished.py` | — | M | nothing is lost |
| 2 | TUI-21 to TUI-23, ruleset for `main` | — | — | M | daily use |
| 3 | A trial with a real model by the owner, then SM-1 to SM-4 | — | Phase 1 | — | the first proof of quality |
| 3 | FE30-9, TUI-19 | — | — | M | more projects, easy install |
| 4 | FE30-10 to FE30-17 | — | — | S each | tidier |

FE30-4 and `git_commit` of the agent itself: the commit tool has to keep working, so the protection is for scripts, not for that tool.

**New tests must use dirty projects:** `\r\n`, old warnings, old failing tests, files of other encodings. That is why these findings stayed hidden.

## Addendum, the same day: repairs

All findings FE30-1 to FE30-17 were repaired on `review/night` after this audit; the [tasklist](../TASKLIST.md) names the test of each. The text above stays as it was found.

- **FE30-18 (High), missed by the audit:** a question that the model answered with the help of a command ended as "failed", even with `ls`. The exit code 1 stood in the results of check 6 and was taken for the refused commands. Repaired.
- **FE30-3 had a second half:** on Windows, an edit of a file with `\n` gave every line `\r\n`. Repaired with it.
- **Limits that stay:** a project that is trusted for the first time after a run wrote into it is taken as it is then. A folder given with `--plugin-dir` is not asked about. On native Windows a script can still delete `.git`; that is reported, not prevented.
- **Unused names (FE30-14):** what nothing touched is gone, with two old functions and the three tests that only tested them. Small helpers that tests use stay.
