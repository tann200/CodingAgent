# Work for a day and a night, 2026-12-29

For qwen4 in OpenCode, on the owner's Windows computer. Fifteen tickets, the most useful first. The night before was done in two hours and
its code was good, so these are larger. There is no hurry: quality counts, not the number of tickets.

## Rules

The nine rules of the [night plan](../night/PLAN.md#rules-for-every-ticket) hold, with these changes:

1. Branch `feat/day-1`, started from `origin/review/night`. The work of the night is in there already, with small corrections.
2. **Try to break it.** The review of the night found that N1 and N2 did what the examples show and failed on input that is as common.
   So after the named tests pass: write at least five inputs of your own that a real user would have and the ticket does not name. Each one
   becomes a test. What you find and repair goes into the report.
3. A real person sees the answers. Read each text that you print once more as someone who does not know the code: does it say what happened
   and what to do now?
4. A ticket that says "ask" or "to be confirmed": build it by the public documentation, and list what has to be confirmed. Do not wait.
5. Do not touch: `.github/`, `CONTRIBUTING.md`, `README.md`, `pyproject.toml`, `src/core/orchestration/pipeline/permissions.py`, plan mode, and
   everything about installing and updating. Claude works there at the same time. Describe new features in `docs/GUIDE.md`.
6. Merge `origin/review/night` into your branch before each ticket. If that conflicts in a file that you did not change, stop and say so.
7. Tests must also pass on Linux and macOS. Nothing may depend on `C:\`, `\`, the order of a folder or a time zone.
   `python scripts/gates.py types` reports other errors on Linux: anything that exists only on Windows needs `# type: ignore[attr-defined]`.
   The checks on GitHub run with `-p no:logging`, so the fixture `caplog` does not exist there.
8. A made-up key in a test looks made up: `not a real key`, never `sk-...`. The secret scan stops everything else.
9. The report is `docs/plans/day/REPORT.md`, written after **each** ticket, one page per ticket at most.

## D1 — The reader and the groups, second round (CI-1, CI-2)

**Files:** `src/core/ci/report_files.py`, `src/core/ci/failure_groups.py` and their tests.

These were tried in the review and are wrong today:

| Input | Today | Right |
|---|---|---|
| Allure 3 and Allure 2: `shop.PayTest.pays` with `currency=EUR` failed and `currency=USD` passed, both not a retry | one case, `passed`, `unstable` | two cases, one failed. Parameters belong to the identity; `Retry` (Playwright) and `excluded` ones do not |
| JUnit: the same class and name in two suites (`hostname` chromium and firefox), one failed | one case, `passed`, `unstable` | two cases. Only `rerunFailure`, `flakyFailure`, `rerunError`, `flakyError` are tries |
| A zip with JSON that is nested 200,000 levels deep | the program ends with `RecursionError` | the file is in `unreadable` |
| `Connection refused: shop-db:5432` and `Connection refused: auth.local:8443` | two causes | one |
| `getaddrinfo ENOTFOUND api.shop.ee` and `... pay.shop.ee` | two causes | one |
| `page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:3000/a` and `.../b?x=1` | two causes, no `surroundings` | one cause, with `surroundings`. The same for `ERR_NAME_NOT_RESOLVED`, `ERR_CONNECTION_RESET`, `ERR_CONNECTION_TIMED_OUT` |
| `locator.click: Timeout 30000ms exceeded.` with `waiting for locator('#pay')` and with `locator('#login')` in the call log | one cause | two: the locator belongs to the key |
| `expect(locator).toBeVisible() failed` with `Locator: locator('#a')` and `locator('#b')` | one cause | two |
| `\x1b[31mTimeoutError\x1b[39m: ...` and the same without colors | two causes | one, and no color codes in any text of a case |

Also: the cause that is shown is the text of the first case, not the key, and for a locator it names the locator. A finished Allure 2 or 3
file that is given alone is read as what it is. Files in a folder have the same limit of 20 MB as in a zip.

**Done when** each row is a test, and the tests of the night still pass.

## D2 — Tool `test_report` and the skill (CI-3)

As in the [CI plan](../ci/PLAN.md#ci-3--tool-test_report-and-the-skill), with a folder, a file or a zip as `source`. An address follows in D3.
First read how a tool on demand is added: `src/tools/tool_group_tools.py`, PK-13 in the tasklist, and `docs/SPEC.md` on tools. The number of
tools that a model always sees must not grow.

Also a command for people: `codingagent ci report PATH` prints the same overview, and `--json` the data.

**Done when** also: an overview of 3,000 tests with 200 failed in 12 groups has at most 1,500 tokens, says every total, and says how
many files could not be read.

## D3 — Read one Jenkins build (CI-4)

As in the [CI plan](../ci/PLAN.md#ci-4--read-one-jenkins-build), without the settings screen: `codingagent ci add ADDRESS`, `ci test`, `ci remove`.
The token is asked for without showing it, or comes from `CODINGAGENT_JENKINS_TOKEN`; it is stored with `src/core/security/key_store.py`.

You have no Jenkins. Work from the public documentation of the remote access API and of the Allure plugin, build a small server for the
tests that answers in that form, and list every address that has to be confirmed on the real server.

**Done when** also: a test with two servers shows that the token never reaches the second one, whatever the first one answers (redirect to
another host, another port, `http` instead of `https`).

## D4 — The master job and its teams (CI-5)

As in the [CI plan](../ci/PLAN.md#ci-5--the-master-job-and-its-teams). It is not known yet whether the teams are jobs of their own or stages of one
pipeline: support both, and let the answer say which one was found.

## D5 — Run one test of Playwright or Selenide here (CI-8)

As in the [CI plan](../ci/PLAN.md#ci-8--playwright-and-selenide-run-one-test-again-here). Look at `src/config/packs/dotnet/` for the form of a pack. The
tests do not need Node.js, Java or a browser: they check the command that would run, for Windows and Linux, for npm, pnpm and yarn, for Maven and
Gradle with and without a wrapper, for a test title with quotes, `$`, `(` and umlauts, and for a project that is a part of a larger one.

## D6 — `/mcp` opens a screen (MCP-1)

As in the [MCP plan](../mcp/PLAN.md#mcp-1--add-a-server-in-the-tui). Take `tui/tui_src/ui/screens/models.py` and `screens/server.py` as the pattern: a list
with search, a form with "Test", words instead of codes. Files in `tui/` never import `src.core`; that goes through the listed `_bridge_*.py`.
`/mcp add ...` and the other forms with words keep working.

**Done when** also: it works at 80x24 with the keyboard alone, and every new control is in `tests/e2e/tui_action_inventory.py`.

## D7 — Sign-in with a key or with a name and a token (MCP-3, without OAuth)

As in the [MCP plan](../mcp/PLAN.md#mcp-3--sign-in-key-basic-oauth), items 1 and 3. OAuth stays open; write down what it would need.

## D8 — Choose the tools of a server (MCP-4)

As in the [MCP plan](../mcp/PLAN.md#mcp-4--choose-tools-many-servers-do-not-make-a-small-model-slow). Measure the tokens before and after with the counter that
the code uses, for a task that needs no server, and put both numbers into the report.

## D9 — Paste or import a configuration (MCP-2)

As in the [MCP plan](../mcp/PLAN.md#mcp-2--paste-or-import-a-configuration). Forms: Claude Code, Claude Desktop, OpenCode, VS Code, Cursor. Comments and commas at
the end of a list are common in these files.

## D9b — From the review of D1 to D8: before D10

The whole suite of D1 to D8 passes on Linux too. Good work. Three things have to change; one commit, each with a test:

1. **One test of a Jenkins build cannot be asked for.** `test_report` with an address returns the overview before `group`, `test`, `status`
   and `team` are looked at, and says nothing about it. This is the main use of the tool. All four work for the address of a build, with the
   same words as for a folder, and for a master build with `teams` they look at the cases of all teams. The answer for one test names the
   team and the build. Where the project of that test is not on this computer, `rerun` says so and gives no command.
2. **`--grep` gets a regular expression.** Tried in the review: the title `pays (EUR)` as it stands does not find the test `pays (EUR)`, and
   `costs $5` does not find `costs $5`, so no test runs. Escape what has a meaning in a JavaScript expression (`\ ^ $ . * + ? ( ) [ ] { } |`),
   and end with `$` so that `pays` does not also run `pays later`. The tests that hold the title as it stands are changed; say so in the report.
3. **The secret scan stops D8**: `_FAKE_TOKEN` in `tests/unit/test_mcp_tool_choice.py` looks like a real key (rule 8). Change its value.
   The old commit stays as it is: do not rewrite pushed commits. Claude handles that when the work is taken over.

Working in `CodingAgent` instead of `CodingAgent-gpt` is fine; stay there.

## D10 — A file is read as far as there is room (FA26-85)

**Files:** `src/tools/_file_io.py` (`_resolve_read_guard_limits` and where it is used), new `tests/unit/test_read_follows_free_context.py`.

A file of 477 lines and 26,000 characters came back with 30 lines while 100,000 tokens were free. Find out why first, with a test that shows it.
Then: a file that fits into a quarter of the free context comes whole. If it does not fit, it comes up to that size, at a whole line, and the answer says
which lines are there, how many there are and how to get the next ones. Small windows (8,000 and 16,000 tokens) must not get more than today.

**Done when** the numbers for windows of 8,000, 16,000, 32,000, 100,000 and 200,000 tokens are a table in the report, before and after.

## D11 — Five small errors

One commit each, with the test that the [tasklist](../../TASKLIST.md) names: FA26-55 (a folder that is deleted), FA26-10, FA26-14, FA26-7, and part 2 of
PK-22 (a .NET change also runs the test project that refers to the changed project). For FA26-7 first list who reads `ok` today. If more than
ten places depend on it, write that down and leave it.

## D12 — The first day of a user (TUI-10)

As in the [TUI plan](../tui/PLAN.md#tui-10--a-test-suite-that-works-as-a-user-does). Only keys and the mouse, a fake server with the OpenAI protocol,
nothing set from inside. Remove no old test; make a list of those that prove the same. What looks wrong to a user on the way is a
finding: write it down with the screen text, and repair it only when it is small.

## D13 — Earlier builds, pictures and logs (CI-6, CI-7)

As in the [CI plan](../ci/PLAN.md#ci-6--compare-with-earlier-builds). Needs D2 to D4.

## D14 — The reviewer sees a test that was made weaker (CI-11)

As in the [CI plan](../ci/PLAN.md#ci-11--repair-and-write-tests-as-a-quality-engineer-does), item 2 first: find the five tricks by comparing the two versions of a
test file, without a model. Java and TypeScript. Then the skills of item 1.

## D15 — Pack: web pages (PK-14)

As in the [pack plan](../packs/PLAN.md#pk-14--pack-web-design). `pyproject.toml` is changed by Claude: say in the report what has to be added. The tests
that need a browser are marked and skipped with the reason when there is none; everything else is tested without one.
