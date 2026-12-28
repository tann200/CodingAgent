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
| CI-8 Build tools: Maven, Gradle, npm | M | PK-5 |  |
| CI-9 MCP: Basic sign-in and a preset for Jenkins | S | CI-3 | review |
| CI-10 Benchmark tasks | M | CI-3 | review |

CI-1 to CI-3 are useful alone: download the reports, ask. CI-4 and CI-5 remove the download.

## Tickets

### CI-1 — Read Allure and JUnit files

**Files:** `src/core/ci/report_files.py`

**Do**

1. Recognize by content, not by folder name: Allure results (`*-result.json`, `*-container.json`), the data of a finished
   Allure report (`data/test-cases/*.json`), and JUnit XML. Take a folder, a file or a zip.
2. One form for all: name, full name, suite, status (`failed`, `broken`, `passed`, `skipped`), message, trace, duration,
   start, labels, retries, history id, attachments with name, type and path.
3. Files that cannot be read are counted and named, never skipped in silence.
4. Allure 3 and reports in a single HTML file: look at a real example first. Not supported is an answer that says so.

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

1. Settings of the user, never of the project: address, user name, API token. The token is stored as other keys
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

### CI-8 — Build tools: Maven, Gradle, npm

**Files:** `src/config/packs/java/`, `src/config/packs/node/`

**Do:** packs with checks as in PK-6: wrapper before the installed program, build, then only the related tests, and the
JUnit files of the run read with CI-1. Skills say how to run one test of a failed CI run here.

**Traps:** no network is not a failure of the code. A build that needs an internal server says which one.

**Test:** `tests/unit/test_pack_java.py`, `tests/unit/test_pack_node.py`

### CI-9 — MCP: Basic sign-in and a preset for Jenkins

**Files:** `src/core/mcp/manager.py`, `src/config/mcp/presets/catalog.json`

**Do**

1. Remote servers: user name and token from environment variables as Basic sign-in, beside Bearer. No values in the file.
2. A preset `jenkins-read` for the official plugin that offers only tools that read: `getJob`, `getJobs`, `getBuild`,
   `getBuildLog`, `searchBuildLog`, `getTestResults`, `getFlakyFailures`, `getBuildChangeSets`.
3. The refusal of a private address names the setting that allows this one server.
4. A tool group in the pack `ci` (PK-13): log search and flaky tests are what it adds to CI-4.

**Done when** the tools that change something are not offered, also when the server names them.

**Test:** `tests/unit/test_mcp_basic_sign_in.py`

### CI-10 — Benchmark tasks

**Files:** `benchmarks/packs/`

**Do:** two tasks with invented reports: one product error behind many failed tests of two teams, and one failure of the
surroundings that must not lead to a change of the code. Graded by the named cause, the numbers and the change.

**Test:** `python scripts/bench_packs.py --dry-run`

## Questions for the owner

1. An example that may be used: the zip of one Allure report and the list of artifacts of one master build. Company
   data stays out of this public repository; the tests get invented reports with the same form.
2. Allure 2 or 3? Which languages and test programs?
3. May a personal API token be used, and is the MCP Server plugin installed there?
