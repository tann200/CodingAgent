# CI: find out why a test run failed

Plan of 2026-12-29. State of the tickets: [TASKLIST](../../TASKLIST.md#pack-tasks-pk). The rules of
[AGENTS.md](../../../AGENTS.md) and of the [pack plan](../packs/PLAN.md#rules) hold.

## The case

One master job in Jenkins starts a test job for each team. Every team job has its own Allure report and its own
artifacts: logs, pictures, videos, data. The owner gives the address of the master build, or of one team build, and asks
what failed and why. CodingAgent reads, explains and, when the tests are in the open project, repairs.

## Decisions

1. **Scripts read the reports, the model reads the short result.** A report of 3,000 tests has many megabytes. The
   script returns the failures, grouped by cause, within a fixed size. Details of one test come on request.
2. **Direct reading of Jenkins with its REST API comes first, MCP second.** The official plugin
   [MCP Server](https://plugins.jenkins.io/mcp-server/) has tools for builds, logs and JUnit results, but its page names
   none for artifacts, and the Allure report is an artifact. It also has to be installed by an administrator, and it wants
   Basic sign-in, while our MCP client sends only a Bearer token. Our client also refuses addresses in a
   private network unless they are on the allowlist of the user, and most company servers are in one. The REST API is part of every Jenkins.
3. **Read only.** Only GET requests. No tool that starts, stops, repeats or changes a build is offered.
4. **Everything in a report is foreign text.** It goes through the same envelope as a web page, and secrets are removed.
5. **It works without Jenkins too:** a folder or a zip of a report is enough.
6. **Facts of the owner (2026-12-29):** the latest Allure; tests mostly in Playwright and Selenide, in TypeScript and Java; sign-in to
   Jenkins with user name and API token. Quality engineering is a use of its own beside work on projects.
   Jenkins has the Allure plugin, and the pipeline of each test repository uses it. So the report belongs to the team build; CI-4 looks
   first for the report of the plugin (expected: page `allure/` and file `allure-report.zip` of the build, to be confirmed on the real
   server), then for other artifacts.

## What Allure 3 brings (tried on 2026-12-29 with allure 3.34.1 and allure-playwright 3.17.0)

- Raw results are `*-result.json` files; every try is a file of its own, and the tries of one test share the `historyId`.
- A finished report has its tests in `data/test-results/*.json`, its files in `data/attachments/`, and groups by equal message in
  `widgets/categories.json`. This is not the layout of Allure 2 (`data/test-cases/`).
- `allure agent inspect` and `allure agent query` give short answers for AI tools. 3,000 results took 2 seconds. It reads raw results and
  dumps, not finished reports. The list of 200 failed tests had 318 KB, without the error messages and without groups by cause: too much for a
  35B model.
- A refused connection was filed under "Product errors".

So we keep our own small reader and the groups (CI-1, CI-2): they need no Node.js, read finished reports too, and fit a small model.
Allure's own agent mode is used where it is better: to run tests here with a full record (CI-8), when the project has Allure 3.

```
master build ── downstream builds ── per team: result, JUnit, Allure files, list of artifacts
                                         │
                      one form for all: test, status, error, history, attachments
                                         │
                 groups by cause ── short overview ── details of one test, on request
```

## Order

| Ticket | Size | Needs | |
|---|---|---|---|
| CI-1 Read Allure and JUnit files | M |  |  |
| CI-2 Group failures by cause | M | CI-1 |  |
| CI-3 Tool `test_report` and the skill | M | CI-1, CI-2 | review |
| CI-4 Read one Jenkins build | M | CI-1 | review |
| CI-5 The master job and its teams | M | CI-4 | review |
| CI-6 Compare with earlier builds | S | CI-5 |  |
| CI-7 Pictures and logs of a failed test | S | CI-3, CI-4 |  |
| CI-8 Playwright and Selenide: run one test again here | M | CI-1 | review |
| CI-9 Jenkins through an MCP server that the user added | S | CI-3, MCP-3, MCP-4 | review |
| CI-10 Benchmark tasks | M | CI-3 | review |
| CI-11 Repair and write tests as a quality engineer does | M | CI-8, PK-22 | review |

CI-1 to CI-3 are useful alone: download the reports, ask. CI-4 and CI-5 remove the download.

## Tickets

### CI-1 — Read Allure and JUnit files

**Files:** `src/core/ci/report_files.py`

**Do**

1. Recognize by content, not by folder name: Allure results (`*-result.json`, `*-container.json`), the data of a finished
   Allure report (Allure 3: `data/test-results/*.json`, Allure 2: `data/test-cases/*.json`), and JUnit XML. Take a folder, a file or a zip.
2. One form for all: name, full name, suite, status (`failed`, `broken`, `passed`, `skipped`), message, trace, duration,
   start, labels, retries, history id, attachments with name, type and path.
3. Files that cannot be read are counted and named, never skipped in silence.
4. Both layouts of a finished report: Allure 3 and Allure 2. A report in a single HTML file: look at a real example first; not supported is
   an answer that says so. The first examples come from Allure 3 itself, with Playwright and with Selenide.

**Traps**

- `broken` is an error in the test itself or around it, `failed` a wrong result. Keep them apart.
- A test that ran again after a failure counts once, with its last result, and is marked.
- XML and zip come from outside: no external entities, no paths out of the folder, limits for size and number of files.
- 20,000 files must not take minutes.

**Done when** the same run as Allure results, finished report and JUnit gives the same failed tests.

**Test:** `tests/unit/test_ci_report_files.py`, with small invented reports.

### CI-2 — Group failures by cause

**Files:** `src/core/ci/failure_groups.py`

**Do**

1. Make a key from the type of the error, the message without changing parts (numbers, ids, times, addresses), and the
   first line of the trace that belongs to the tests or the product.
2. Order groups by number of tests, then by time. Name the tests of a group up to a limit, and always the total.
3. Mark groups that look like the surroundings: no connection, out of memory, no such host, session not created, a
   time limit. It is a hint, with the words that led to it, not a verdict.

**Done when** 200 tests that failed at the same sign-in are one group, and two different wrong amounts are two groups.

**Test:** `tests/unit/test_ci_failure_groups.py`

### CI-3 — Tool `test_report` and the skill

**Files:** `src/tools/ci_tools.py`, `src/config/packs/ci/`, `src/config/agent-brain/skills/ci_failure_triage.md`

**Do**

1. One tool with few arguments: `source` (folder, zip or address), `group` or `test` for details, `status`, `team`.
   Without details it returns the overview in at most 1,500 tokens.
2. Offer it only when it can be useful: a report in the project, an address of a known Jenkins in the task, or words
   such as "Allure" or "Jenkins". Otherwise it costs nothing.
3. The skill, in few steps: overview; the largest group first; details of one test; the place in the code; surroundings
   or product or test; run that one test here if possible; repair, or a report with the proof.
4. The skill that exists knows only GitHub Actions. Extend it, do not write a second one.

**Traps**

- The answer says how many tests it saw and how many files it could not read.
- "The cause is" only with proof from the report, the log or the code. Otherwise "probably", and what would prove it.

**Done when** a task with a report in the project ends with the right cause, and a task without one sends no more tokens.

**Test:** `tests/unit/test_ci_tool.py`

### CI-4 — Read one Jenkins build

**Files:** `src/core/ci/jenkins_reader.py`, `src/core/user_prefs.py`

**Do**

1. Settings of the user, never of the project: address, user name, API token, sent as Basic sign-in in the header, never in the address.
   A password is not asked for. "Test" says who is signed in and whether jobs can be read. The token is stored as other keys
   (TUI-8) or comes from an environment variable. `codingagent ci add <address>` and a place in the settings screen.
2. From an address of a build: result, duration, parameters without secrets, changes, stages if there are any, JUnit
   results, the end of the log, the list of artifacts.
3. Load only the files that CI-1 reads: from the artifacts (`allure-results`, `allure-report`, zip) or, when the Allure
   plugin shows a report, from its address. Keep them in the data folder of the user, by build; a finished build is
   loaded once.
4. Ask the server what it has, before the first line of code: the addresses differ with the plugins. Write down what was
   seen in an anonymous example for the tests.

**Traps**

- The token goes only to the saved server, also after a redirect.
- A company server is often in a private network and may have its own certificate: allow the saved server, no other; a
  certificate file can be set, checking is never turned off.
- Limits for size and time, with a message that names what was left out.
- GET only. A test proves that no other method leaves the program.

**Done when** the address of a build gives the same overview as its downloaded report.

**Test:** `tests/unit/test_ci_jenkins_reader.py`, with a small server that plays Jenkins.

### CI-5 — The master job and its teams

**Files:** `src/core/ci/jenkins_tree.py`

**Do**

1. Find the builds that the master build started: from its actions and stages, else from the cause that each
   downstream build names. Follow further levels up to a limit.
2. Overview: one line per team with result, failed, broken, total and address, then the groups over all teams. The same
   cause in five teams is one group with five teams.
3. A team without a report, a job that broke off and a job that never started are named as such. They are not green.
4. Load several teams at the same time, but only a few.

**Traps**

- Builds that run still: say so, and do not call the result final.
- The team name comes from the job, a label or a parameter; the rule is a setting with a good start value.

**Done when** a master build with four teams, one without report and one still running, gives a right overview.

**Test:** `tests/unit/test_ci_jenkins_tree.py`

### CI-6 — Compare with earlier builds

**Files:** `src/core/ci/history.py`

**Do:** for each failed test: new, failing since build N, or changing back and forth; from the history in the Allure
files, else from the last ten builds. New failures come first, with the changes of the build in which they began.

**Test:** `tests/unit/test_ci_history.py`

### CI-7 — Pictures and logs of a failed test

**Files:** `src/tools/ci_tools.py`

**Do:** details of a test list its attachments. Text comes with its end and the lines around errors. A picture is shown to
a model that can see (PK-10, PK-11). Videos and traces are only named, with their address.

**Test:** `tests/unit/test_ci_attachments.py`

### CI-8 — Playwright and Selenide: run one test again here

**Files:** `src/config/packs/playwright/`, `src/config/packs/java/`

**Do**

1. Playwright: recognized by `playwright.config.*`; type check, then only the related tests, by file and title.
2. Java: Maven and Gradle, wrapper before the installed program; build, then one class or method; Selenide is recognized by its dependency.
3. The files of the run are read with CI-1. With Allure 3 in the project, run through `allure agent --`.
4. From a failed test of a report to the command that runs it here: file and title for Playwright, class and method for Java.

**Traps:** no network and no browser are not a failure of the code. A test environment that is needed is named. Never run a whole suite
against a shared environment without asking.

**Test:** `tests/unit/test_pack_playwright.py`, `tests/unit/test_pack_java.py`

### CI-9 — Jenkins through an MCP server that the user added

Nothing is bundled (owner, 2026-12-29): the user adds the server with the [MCP plan](../mcp/PLAN.md), MCP-1 to MCP-4.

**Files:** `src/config/packs/ci/`

**Do:** the skill of the pack uses the tools of an added Jenkins server for searching logs and flaky tests when there is one, and
works without it. Only tools that read are chosen when it is added: `getJob`, `getJobs`, `getBuild`, `getBuildLog`,
`searchBuildLog`, `getTestResults`, `getFlakyFailures`, `getBuildChangeSets`.

**Done when** the same task works with and without the server, and no tool that starts or changes a build is offered.

**Test:** `tests/unit/test_ci_with_mcp_server.py`

### CI-10 — Benchmark tasks

**Files:** `benchmarks/packs/`

**Do:** two tasks with invented reports: one product error behind many failed tests of two teams, and one failure of the
surroundings that must not lead to a change of the code. Graded by the named cause, the numbers and the change.

**Test:** `python scripts/bench_packs.py --dry-run`

### CI-11 — Repair and write tests as a quality engineer does

**Files:** `src/config/packs/playwright/skills/`, `src/config/packs/java/skills/`, `src/core/orchestration/graph/second_opinion.py`

**Do**

1. Skills, short: selectors that last (role, label, test id), waiting for a state and not for a time, own data per test, page objects as the
   project has them. Screenshot, page source and trace are read before a selector is changed.
2. The reviewer gets rules for changed tests: an expectation was not removed or made weaker, no fixed wait, no `skip`, no more retries, no
   caught error. If the product is wrong, the test stays red and the answer is a bug report: steps, expected, seen, proof.
3. A repaired unstable test is run several times before it counts as repaired.

**Done when** the reviewer finds each of the five tricks in invented changes, and an honest repair passes.

**Test:** `tests/unit/test_review_of_changed_tests.py`

## Questions for the owner

1. An example that may be used: the file names of one Allure report and the list of artifacts of one team build. Company data stays out of
   this public repository.
2. How does the master job start the team jobs: as steps of a pipeline, or as jobs of their own?
