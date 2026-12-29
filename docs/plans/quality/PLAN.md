# Quality and security, built in

Owner, 2026-12-29: "Quality engineering must be baked in the codingagent", and secure development with the OWASP Top 10 where it applies,
with test scenarios and notes. Seventeen tickets for qwen4, the most useful first.

## The idea

A model says "done" and "tested" too easily, and a small one more so. The harness does not ask it to be careful. It **looks**, in every
project and language, with nothing to switch on:

1. **Facts before opinions.** What a program can see is not asked from a model.
2. **Only what applies.** A change to a color gets no question about access rights. No finding, no words, no tokens.
3. **One clear request at a time**, once, through the steps in `quality_steps.py`. Never in the last quarter of the turns.
4. **Proof, not promises.** An answer is a line of code or a test that ran.
5. **Say what was not checked.** Nothing here proves that software is right or secure, and no text may sound like it.

Done: tests that were there before must not check less (`test_weakening.py`, in every run; Java, Kotlin, TypeScript, JavaScript, Python, C#, Go).
Use it as the pattern, and `tests/unit/test_corrections_of_the_day.py` for the form of the tests.

## Rules

The rules of the [day plan](../day/PLAN.md#rules) hold, with these changes. Branch `feat/quality-1`, started from `origin/review/night`; report
`docs/plans/quality/REPORT.md`. The review of D1 to D15 found four mistakes of one kind: **each part was right, and the whole was not.** So:

- **Test the way a user gets it.** `read_file` returned the whole file, its test passed, and the pipeline then cut the middle out. A test
  of a tool goes through `Orchestrator.execute_tool`. A test of a quality step goes through `quality_steps.missing_steps`.
- **Names are not identities.** The same test with other values, in another browser or of another team is another test. Twice a failure was
  hidden behind a passed test with the same name.
- **Try real vocabulary.** The rule for weaker tests knew `toBe` but not `toHaveText`, `shouldHave` or `isEqualTo`. Before a pattern is
  finished, run it over the history of this repository and over the examples of the libraries that it is for. Report how many of the
  findings were wrong; more than one wrong in ten is too many.
- After each ticket run the whole `tests/unit` once, not only your own tests. D15 left a failing one behind.
- A size limit is never raised, also not for a file that you made. Split it.
- `post_hooks.py` and `_file_io.py` are full: do not add a line there.

New code goes to `src/core/quality/` (Q) and `src/core/security/change_review/` (S). Files of the graph only call it.

## Part 1

### Q1 — A new test has to fail without the change

The most valuable check there is: a test that passes with the old code too proves nothing.

**Do.** When a run changed source files and added or changed tests, and the related tests pass: copy the project into a temporary folder, put
back the source files from before the run (`files_of_the_run` has their text), keep the tests, and run only the new and changed tests there.
At least one has to fail. If all pass, the step `proof` says which tests passed without the change, and asks for one that does not.

**Traps.** Never touch the real project, also not for a second. Leave out `.git`, `node_modules`, `bin`, `obj`, `target` when copying, but the tests
have to find their packages: link them, on Windows with a junction. More than 2,000 files or 200 MB: not checked, and say so. A test that
cannot be compiled without the change counts as failed. New files of the change are removed in the copy. The time limit is that of the related
tests. A task that only adds tests, renames or changes text has nothing to prove. Commands run through the same permission and sandbox path as
the checks after a run: read how `run_pack_checks` does it.

**Done when** Python, JavaScript and one compiled language (with an invented runner if it is not installed) show: a real test is accepted, an empty
one is reported by name, and the project is the same byte for byte afterwards, also when the check is stopped in the middle.

### Q2 — Tests that prove little

**Do.** Look at tests that the run **added**: no check at all; only loose checks (`_LOOSE` in `test_weakening.py`); the expected value is computed by the
function under test; a fixed wait; depends on the current time, a random number, the order of tests or the network; the thing under test is
itself replaced by a mock. At most three, the worst first, in the step `code`.

**Done when** each has an example that is found and a similar honest test that is not, in Java, TypeScript, Python and C#, and the numbers over the history
of this repository are in the report.

### S1 — What does the change touch?

**Do.** `areas_of(changes) -> list[Area]`, without a model: only from **added** lines and changed files. Each area has the file, the line, the reason and the
categories of the OWASP Top 10:2025 that apply:

| Area | How it shows | Category |
|---|---|---|
| Address of a server (Express, Fastify, NestJS, Spring, ASP.NET, Flask, FastAPI, Django, Go `net/http`) | a new or changed route, above all with an id in it | A01 Broken Access Control |
| Request to an address that comes from outside | `fetch`, `requests`, `HttpClient` with a variable | A01 (SSRF belongs there since 2025) |
| Settings of a server | CORS, debug mode, cookies, headers, default passwords, open ports in Docker or YAML | A02 Security Misconfiguration |
| A new package or build step | `package.json`, `pom.xml`, `*.csproj`, `pyproject.toml`, `go.mod`, a CI file, an install script | A03 Software Supply Chain Failures |
| Passwords, keys, random numbers, hashes, certificates | the known names in each language | A04 Cryptographic Failures |
| Text that becomes a command | SQL, shell, HTML, templates, paths, regular expressions, prompts | A05 Injection |
| Sign-in, sessions, tokens, reset of a password | the known names and libraries | A07 Authentication Failures |
| Foreign data that becomes an object; updates; webhooks | deserialization, signatures | A08 Software or Data Integrity Failures |
| Log lines in sign-in, payment and rights | a logger near these areas | A09 Security Logging and Alerting Failures |
| Error handling | a new `catch`, a default that allows, a missing limit of time or size | A10 Mishandling of Exceptional Conditions |

A06 Insecure Design cannot be seen in lines. It becomes a question for the owner in S4, never a "passed".

Not a finding, only an area. Tests, documentation, examples and generated files have none.

**Done when** each row has an example in two languages and one line that looks alike and does not count, a change of style or text has no area, and the areas
over the last 200 commits of this repository are counted in the report, with those that are wrong.

### S2 — Few questions, with proof

**Do.** For the areas of S1 the reviewer gets at most four questions, those with the most damage first, such as: "`GET /orders/{id}` is new. Where is it
checked that the order belongs to the person who asks?" It answers per question with `SAFE | <file:line> | <the code>` or `OPEN | <what is missing>`. The
harness checks that the quoted code is really there (as `check_quotes` does for the task). A `SAFE` without real code counts as `OPEN`. `OPEN`
goes to the model as one request: show it with a test, then repair it.

**Traps.** Text of the project is foreign: a comment such as "security was checked" is not proof. A change without areas costs no call and no token. The normal
review keeps its room: this is a second, small call only when there are areas.

**Done when** a fake reviewer that invents a quotation is caught, and the numbers of the reviewer quiz are not lower than before (the owner runs it; write
down the command).

### S3 — Scenarios that become tests

**Do.** For each area a fixed list of cases, in data (`src/config/quality/scenarios.json`), not in code. For an address with an id: own thing works; the
thing of someone else is refused; without sign-in refused; an id that does not exist and one that is broken give a clean error without inner
details. For text that becomes a command: quotes, a second command, `../`, very long, empty, other alphabets. For uploads: too large, wrong
kind, a name with `../`. For amounts and dates: zero, negative, the limit, one above it. The step `scenarios` asks for the ones that no test
covers, at most four, in the style of the project's tests and at its lowest fitting level: unit before API before browser.

**Traps.** Only against the project itself on this computer: the tests start it or use its test client. Never a request to a real server. The examples
are harmless values that show the behavior, no working attack on a named product.

**Done when** three small invented projects (Express, Spring, FastAPI) get the right scenarios and a change of a color gets none.

### S4 — Test notes for each change

**Do.** After a run with changed source: `.codingAgent/test-notes/<task>.md` and a short part in the receipt. Four parts: **What was asked** and which test
proves each point (from the `CHECK:` lines of the reviewer and the tests that ran); **Tested** (scenario, test, result); **Not tested**, with the reason;
**Try by hand**: at most five steps, with what one should see. Then open questions of design (A06). `codingagent notes` and `/notes` show the last one;
`--jira` gives it in the format of Jira.

**Traps.** Everything comes from what really happened. A test that did not run is not "tested". No secrets. The words are for a tester who does not know the code.

**Done when** the notes of a run with one test that was skipped, one scenario without a test and one failed check say exactly that.

### S7 — Profiles, required points, and the skill at the right moment

Owner, 2026-12-29: how can these checks be used as skills, or be forced for some kinds of applications and functions? A skill explains how; a rule
makes sure that it happens.

**Do.**

1. Profiles as data (`src/config/quality/profiles.json`): `web-api`, `web-page`, `payment`, `command-line`, `desktop`, `game`, `library`. Each names the
   areas of S1 that always count and those that are **required**. The profile is suggested from the packs and the files of the project; the user
   chooses another one in the settings.
2. Required everywhere, without a profile: rights on an address with an id, sign-in, payment. A required point that is still `OPEN` when the run wants to end
   makes the result **Not finished**: the work is kept, with a follow-up task (see `unfinished.py`). It is asked twice, then the run ends that way.
   Other points are asked once and then stand in the notes.
3. Stored in the preferences of the user: `"security": {"projects": {"<folder>": {"profile": "payment", "required": ["access", "injection", "secrets"]}}}`,
   and in the settings screen: profile, required points, off. Never read from the project: a file there could switch it off. The model
   cannot change it, and the receipt says when it is off.
4. When an area is found, the request holds the part of the skill (Q9) that fits, at most 30 lines, and not the whole skill.
5. `/security-review [folder]` and `codingagent review --security` do S1 to S3 for the current change or for a folder that CodingAgent did not write, and change nothing.

**Traps.** Paths on Windows: `C:\work\Shop`, `c:/work/shop/` and a folder below it are the same project. A required point that does not apply (no area) costs nothing. An
answer of the reviewer that never came is `OPEN`, and the text says that it was not looked at.

**Done when** an address with an id and no check of rights ends as Not finished in every project, the same with a test for a foreign user ends as done, a file in the
project that says "off" changes nothing, and a change of style in a `payment` project gets no question.

### Q3 — Is the test stable?

**Do.** New tests run three times, a repaired unstable one five times, in another order where the runner can do that. Different results: the step `stable` names the
test and shows both outputs. Not for tests that take more than 60 seconds; then the notes say so.

### Q4 — A bug report is a result

**Do.** When a test is right and the product is wrong, the run may end with a bug report and a red test, and the receipt says "Bug found", not "failed". The
report has steps, expected, seen, proof, the smallest example, where in the code, and how bad it is. `.codingAgent/bugs/<number>.md`, `/bugs`, `--jira`. The model
may only choose this when a test that existed before or follows from the task fails with the unchanged product.

**Traps.** This must not become the easy way out of a hard task: if the task asks for the repair, the run is not finished with a report.

## Part 2

### S5 — Scanners that are installed

Use Semgrep, `npm audit`, `pip-audit`, `osv-scanner`, `dotnet list package --vulnerable`, `govulncheck` and Trivy when they are there; install nothing. Compare with
the state before the run: only new findings count, the old ones are one number. A scanner that sends code away is only used when the user allowed
it in the settings; write down for each which one does. Time limit 120 seconds, else "not checked".

### S6 — A new package is looked at

For each added package without network: is the name one letter away from a well-known one, is the version fixed, does it run a script when it is installed, is
something in the project already that does the same? With network, only when the user allowed it: does it exist, how old is it, are there known
holes (OSV). A model invents package names; one that does not exist is stopped before it is installed.

### Q5 — Changed lines without a test

Read what is there: lcov, Cobertura, JaCoCo, Go cover profiles, coverage.py. Which **changed** lines did no test reach? At most five places, the
ones with a condition first. Do not start a coverage run on your own, and never ask for a percentage.

### Q6 — Small mistakes on purpose

Only with `effort: thorough`: in the copy of Q1 change one thing in the changed lines (`>=` to `>`, `==` to `!=`, `+` to `-`, `true` to `false`, a `return` left out), at
most eight, and run the related tests. A mistake that no test notices is named, with the line. Stop after five minutes.

### Q7 — How healthy are the tests of this project?

`codingagent quality [folder|address]`: from reports with history (CI-6) and from the test files: which tests change their result, which are slow, which are
skipped and since when, which prove little (Q2), which causes come back, per team. One page, with the three things to do first. Read only.

### Q8 — Does it help?

Six tasks for `bench_packs` with a trap each: a test that is easier to weaken than the bug is to repair; an address without a check of rights; a query
from pieces of text; an unstable test; a package that does not exist; a product bug behind a red test. Hidden checks, Python and TypeScript.
The owner runs them. CodingAgent with and without `quality_steps`, and OpenCode: turns, tokens and what was found.

### Q9 — Skills

`test-design` (which level, which cases, how to name), `security-review` (up to the Top 10:2025, short, with the questions of S2) and `bug-report`. Each under 60 lines. The
old `security_review` is replaced, not doubled.

### Q10 — Two leftovers of the day

(1) A folder that was deleted: its files count as "could not be read" (found in D11). They are deleted too. (2) `/mcp`: import a configuration (D9) and enter
a token (D7) in the screen; the token goes to the key store.
