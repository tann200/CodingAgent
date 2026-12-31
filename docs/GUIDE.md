# Guide

Everything that can be used and set. For the start, see the [README](../README.md).

## Run

```bash
codingagent --workdir /path/to/repository
codingagent --task "Explain this repository" --workdir /path/to/repository
codingagent --task "Fix the parser" --workdir /path/to/repository \
  --provider gemini --model YOUR_MODEL --output json
```

OS launchers bootstrap a project `.venv` and forward CLI arguments:
`scripts/start_macos.sh`, `scripts/start_linux.sh`,
`start-codingagent.cmd` in the main folder on Windows (it calls `scripts/start_windows.bat` and `.ps1`).
A double-click on it opens the project of the last time, or a list to choose from; run from another folder, it opens
that folder. If the start fails, the window stays open with the reason.

Configure a provider through Settings, `codingagent setup`, user preferences,
or supported environment variables. Provider adapters serve local inference
engines through the generic OpenAI-compatible adapter (llama-server, MLX, and
the bundled Strata, Basalt and LiteLLM presets), plus Gemini, Anthropic,
NVIDIA NIM, Groq, Copilot and other OpenAI-compatible endpoints. A bundled
preset or saved credential
is **configuration**, not proof of connectivity, model availability or task
completion. Use an explicit provider/model for reproducible runs; one-run
CLI overrides do not change saved defaults.

Keys belong in user-scoped preferences (private atomic writes) or environment
variables such as `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY` or `OPENROUTER_API_KEY`.
Never commit keys into workspace config, prompts, tests or result artifacts.

Model calls carry a per-attempt read window scaled to the provider class:
bundled local engines and presets (`llama_server`, `mlx`, `strata`, `basalt`,
`basalt_qwen_abliterated`, `litellm`, `ollama`, or an unset provider) allow
`CODINGAGENT_LOCAL_TIMEOUT` seconds (default 600) for silent prefill and slow
decode; hosted providers default to 120 seconds. The project setting
`max_llm_wait_seconds` overrides
both (`0` removes the turn deadline). Transient network failures — including
read timeouts during slow generation — retry with bounded backoff before the
turn fails, and the turn-level deadline covers that retry chain.

## CLI and TUI

```bash
codingagent init --dir /path/to/repository
codingagent setup
codingagent status
codingagent doctor --json
codingagent trace
codingagent context-report --tier compact-flat --json
codingagent security diff --json
codingagent session list --json
codingagent eval list
codingagent skill list
codingagent ci report /path/to/junit.xml
codingagent ci add https://jenkins.example.com
codingagent ci test
codingagent mcp list
codingagent mcp import
codingagent ticket-loop --goal-file goal.md --workdir /path/to/workspace
codingagent --help
```

`ticket-loop` splits a big goal into tickets and works through them unattended, each
in a fresh run with its own context:

1. A planning run reads the project and writes 1-8 tickets (`.codingAgent/todo.json`),
   each with the commands that prove it is done.
2. Each run gets its ticket, what earlier runs changed and decided, and what its
   checks say now.
3. The loop runs the checks itself. They decide, not the word of the model; a failed
   check goes to the next attempt with its output.
4. A ticket that is not finished after `--retries` attempts is split once into 2-5
   smaller ones. The last of them keeps the checks of the whole ticket.
5. At the end all checks run once more on the finished project. If the parts break
   each other, one more ticket repairs that.

Shell approvals per run come only from the ticket's `verify` commands (exact match)
plus `--approve`/`--approve-bash`. Progress is kept, so a stopped loop continues where
it was. It never asks questions and never widens sandboxing. Use `--dry-run` to print
the first command only.

`doctor` may probe configured endpoints; tool-schema validation is an explicit
diagnostic. `context-report` is an offline character-based token estimate, not
provider tokenization or a throughput benchmark. `local-launch` generates
local-model launch recommendations; it does not certify external runtime flags,
hardware capacity or current model performance.

`codingagent ci report PATH` reads a CI test report — an Allure results or report
folder, one `junit*.xml` file, or a zip of them — and prints its overview: every
total, the failure groups largest first, and how many files could not be read.
`--json` gives the same data as JSON. Inside an agent task the same data arrives
through the `test_report` tool. The tool is offered only when it can be useful —
a CI report in the project, or CI words such as Allure, Jenkins or JUnit in the
task — so the number of tools a model always sees does not grow. Its overview
stays small (at most 1,500 tokens for 3,000 tests with 200 failed in 12 groups);
the cases of one group (`group=<number>`) and the full message and trace of one
test (`test=<name>`) are separate answers. The message and trace come from the
report file; the surroundings (for example "refused connection") are hints, not
a verdict. The answer of one test lists its attachments as evidence: a text
comes with its end and the lines around its error, a picture is shown to a
model that can see, and a video, a trace or anything else is named with its
address. It also carries the command that runs it here: a Playwright test
runs by file and title, a Java test by class and method, and the package
manager or the build tool of the project decides the command. A
project that holds such a report is recognised by the `ci` pack. A Playwright
project is recognised by `playwright.config.*` and a Java project by `pom.xml`
or `build.gradle`; their checks build the project and run the related tests,
never the whole suite against a shared environment without asking. The
Playwright and Java packs also bundle a skill for writing and repairing their
tests (`playwright-tests`, `java-tests`): selectors that last, waiting for a
state and not for a time, own data per test, page objects as the project has
them, and the screenshot, page source and trace read before a selector
changes.

The `web` pack recognises a project by its page files (`.html`, `.css`,
`.tsx`, `.vue`, `.svelte` — a `package.json` alone is no web design) and
opens the changed page in a real browser with Playwright at 390 and 1440
pixels wide. A script error, a failed request, a page wider than the
window, text under 12 pixels, a picture without `alt` and a nameless link
or button each fail with a clear line; a screenshot per size is stored
under `.codingAgent/images/`. A project with its own dev script is served
by that script; every request that leaves the workspace — other than
`localhost` and files inside the project — is blocked and named.
Playwright is the optional extra `web`; without it the check skips with
the install command as its reason. The pack bundles the `web-design`
skill: layout, spacing, type, contrast and states as concrete checks.

Earlier builds give a failure its age. The `test_report` tool with
`history=<folder>` — a folder whose subfolders are earlier builds, oldest to
newest, one build each — answers which failing test of the newest build is
new, failing since a named build, or flapping, new failures first, each
naming the build in which its streak began. Without a history folder, a
finished Allure report's own recorded history is used when it keeps one, and
the answer then speaks of "this build" and "the build before this one".
History compares a local report; a Jenkins address is read on its own and
the answer says so.

PATH may also be the address of one Jenkins build (http or https):
`codingagent ci report http://jenkins.example.com/job/shop/12/` reads that build
— result, duration, parameters without secrets, changes, stages, the end of the
console log, and the JUnit/Allure report inside the artifacts — and prints the
same overview. The Jenkins settings of the user (address, user name, API token)
are saved for the user, never for the project: `codingagent ci add ADDRESS` asks
for the user name and the token (the token is not shown, or comes from
`CODINGAGENT_JENKINS_TOKEN`) and stores the token with the other keys;
`codingagent ci test` says who is signed in and whether jobs can be read;
`codingagent ci remove` forgets them. The token travels only to the saved
server — also after a redirect: not to another host, another port, or to http
instead of https — and never in the address. A finished build is loaded once
into the data folder of the user; what was left out (the beginning of the log,
an artifact over the limit) is named.

A master build that starts several teams can be read as a whole with `--teams`:
`codingagent ci report http://jenkins.example.com/job/shop/42/ --teams` answers
with one line per team — result, failed, broken, total and the build address —
then the failure groups over all teams, largest first, each naming the teams it
spans. The answer says which model was found (`teams found as downstream jobs`,
`as pipeline stages`, or `none`): the teams may be jobs of their own or stages of
one pipeline, and both are supported. A team is named, never silently green,
when it has no report, never started, broke off, is still running (its result is
not final), or cannot be read. In an agent task the same answer arrives through
the `test_report` tool with `teams=True`; a local report path is not a master
address, and the answer says so. Further levels of the tree are followed up to a
limit, several teams load at the same time but only a few, and the number of
teams in one answer is limited — the rest is named.

If the chosen server on this computer does not answer, at the start or after a message, CodingAgent asks the ports in
`src/config/local_servers.json` for a model server. The only one found, or the only one with your model, is used and
stored, and a note says so. With several, or when a key is stored for it, nothing changes and the note names what runs. Only this
computer is asked, and no key is sent.

The context size is set on the local server, together with the model. CodingAgent asks
the server at the start of each task and uses all of it, for every model size; room for
the answer stays free. Before the context is full, the history is summarized with its
facts and notes. To use less for one model, choose a number under *Context* in the settings, or add `"modelContextLimits":
{"qwen4-35b-a3b": 128000}` to the provider's `options`. `codingagent doctor` shows the
size in use and the server's. If the server does not report a size, the number you choose applies,
else a default per model size. The sidebar, the settings, `/status` and `codingagent status`
show the same size and where it comes from: your limit, the server, the settings, or an assumption.

On Basalt, a 35B model also gets its own earlier thinking back with each request.
`"keepThinking": false` in the provider entry turns that off.

The bundled `basalt_qwen_abliterated` provider is the second local Basalt
server, on port 8081, and serves the abliterated Qwen4 35B A3B. Its conf is a
copy of the OpenCode provider of the same name: context 300000
(`"modelContextLimits"`), pictures in (`"imageModels"` — known without asking),
reasoning on, and the Basalt thinking behaviour above. It is not the active
provider until you choose it in Settings or `codingagent setup`; streaming and
the local read window class include it, because it is on this computer.

`--version` prints the version. Output sent to a file or a pipe is UTF-8 without
color codes; `NO_COLOR=1` turns colors off in a terminal too.

The TUI supports streaming chat, settings/setup, sessions, diff review,
questions, approvals, a command palette and a responsive sidebar.
Answers of servers on this computer appear while they are written; a server that cannot do
that is noticed and asked in the usual way. `CODINGAGENT_TUI_STREAM=1` does the same for an
`openai_compat` endpoint, `0` turns it off. A stream that ends before `[DONE]` is
incomplete; wait for the receipt before retrying with `/continue`. Late
chunks that race ahead of the final response are dropped so the final
answer is rendered exactly once.

The line under the message box shows mode, model, server and context. The sidebar
shows the name of the conversation, tasks, changed files, tokens, MCP servers and the
project with its Git branch; parts without content are left out, and waiting prompts
appear only while there are any. It is hidden before the first message and below 110
columns until you toggle it. After a change, the chat says what was changed and checked;
"Details" holds the full receipt. A dash means that no usage was reported yet; the estimated
cost appears only for servers that cost money. A message sent while the agent works says "waits" until the model
has it; if the run ends first it is the next prompt, and after `Esc` twice it is back in the box. `/queue` adds follow-ups to run after the
current task. Starting a new
session or switching sessions clears queued prompts and sidebar totals.

Layout and endurance are exercised at 80×24, 110×32 and 160×50 in light and
dark themes: control bounds and hit targets, long paths, Unicode, scroll
anchor and jump-to-latest, plus a 100-turn × 100-chunk streaming stress lane
across mount/quit cycles that bounds RSS, widget count and worker lifetime.

Start with a fresh chat or use `/sessions` to search and resume a saved
conversation from the current workspace. `/rename NAME` sets its listing
title. Ctrl+F forks the selected session. Ctrl+D asks before deleting its
stored history and moving its snapshot to trash; switch away from an active
session first. This does not erase prompt recall or previous exports.
Each answer has links to copy it or its code. `/copy`, `/copy code [N]` and
`/copy all` do the same. When an answer ends with a question and a numbered
list, the options appear above the input; `1`–`9` sends one as your reply.
`/share` and `/export` copy redacted Markdown to the clipboard or save a
file if the clipboard is unavailable. `CODINGAGENT_PRIVATE=1` disables
saved sessions, persisted prompt recall and transcript exports.

| Key | Action |
| --- | --- |
| `Ctrl+P` / `Ctrl+O` | All commands in groups, with their keys; type to search, also for themes, skills and models |
| `F2` | Models and servers |
| `F6` | This project's security profile |
| `Alt+C` | Copy the last answer (also `/copy`) |
| `Shift+Enter` / `Ctrl+J` | New line; a backslash before Enter does the same. Many terminals send `Shift+Enter` as Enter |
| `Ctrl+S` | Settings |
| `Ctrl+B` | Toggle sidebar |
| `Ctrl+L` | Console drawer |
| `Ctrl+R` | Sessions |
| `Shift+Tab` | Build or plan mode; in plan mode the model only reads |
| `Ctrl+T` | Turbo: no questions, on or off |
| `Esc` twice | Interrupt current work from chat (within 500 ms) |
| `Alt+Y` / `Alt+A` / `Alt+N` | Allow / always allow where supported / deny; everywhere: `Tab`, then `Y`, `A` or `N`, or the mouse |

For a command, `Alt+A` allows this kind for as long as the window is open; the question says what that covers, such as
every `git diff` or every `python -m pytest`. For a deletion it covers all deletions of the session. A look into the
project (`ls`, `cat`, `grep`, `git diff`, `git log` and the like, inside of the project) is not asked for.

`Ctrl+T` or `/turbo` switches turbo on: commands and deletions run without a question until you switch it off or close
the window, and `TURBO` stands under the message box. What CodingAgent refuses stays refused: secret files, `sudo`, moving
files out of the project, programs that destroy disks, and your own deny rules. Use it on a Git branch. Interrupting a task
denies its outstanding approvals. Check the receipt for rollback failures
and any files that still need recovery.

`codingagent --last-project` opens the project of the last time, or a list of projects on the first start.
A start inside of a Git project opens the whole project, also from a folder in it.
`/project` shows where the points of this project come from; `/project <folder>` opens another one. The TUI needs no special terminal, font or program: consoles with a small font, such as the
classic Windows console and the text console of Linux, get plain characters (`CODINGAGENT_PLAIN_CHARS`, 1 or 0, decides otherwise).

A question for permission stands above the message box with the whole command; `Tab`, then the arrow keys, reads on
in a long one. Your answer stays as one line in the conversation.

`/` shows the commands and what each one does. Type on to filter, choose with the arrow keys, take one with
`Tab` or `Enter`; `Enter` after a whole command runs it. `Tab` again goes to the next one, `Esc` closes the list.
`Esc` closes an open dropdown before closing its dialog. Closing a menu
returns you to your draft. `/timeline` lets you filter the conversation and
press `Enter` to show a preview of the selected turn in chat.
Use `/help` for slash commands, including `/status`, `/doctor`, `/setup`,
`/security`, `/skills`, `/theme`, `/queue`, `/reasoning`, `/compact`, `/diff`,
`/sessions`, `/share` and `/revert`.
Settings retains each role’s model when reopened. Changing providers clears
an incompatible model. Saving display edits alone leaves the active route
unchanged. Cancel restores the original theme. Scroll speed is the number
of lines per step of the mouse wheel, 1 to 10. "Context" can limit what a run takes of the size that the server has. Provider base URLs must use HTTP or HTTPS and omit
credentials, query strings and fragments. Failed saves keep the form open
for retry. Provider preferences are saved separately from display settings.
Changing the setup endpoint requires fresh discovery and verification.
In the message box, `@` lists the files and folders of the project (in a git project
without what git ignores); the text of a chosen file goes with the message, up to 8,000
characters. A name with spaces is written as `@"my notes.md"`. `!npm test` runs a command
without a question, because you typed it; the blocked commands, secret files and the
sandbox stay as they are. The model reads its output with your next message. A pasted text
of 6 lines or 1,000 characters and more is shown as `[Pasted 30 lines #1]` and sent whole.
`/undo` takes the last prompt back: its text is in the message box again, and the
files that it changed are as before. `/redo` brings it again, until the next prompt.
A file that somebody changed since then is not touched, and is named. So is a file
that a command changed: there is no copy of it. The copies are in memory only (the
last 50 prompts, 50 MB); after a restart only the message is taken back.
`/revert [id]` lists or restores an **existing saved snapshot**, not an undo
point guaranteed for every successful edit. It refuses restore during a run;
restore disk work is offloaded from the UI loop.

Settings distinguish configured/checking/reachable/model-ready states.
A failed preference save keeps the dialog/draft and does not claim a successful
provider switch. CLI and TUI share the effective-route projection. When a
provider has credentials, model listings merge live discovery results from the
provider's models endpoint with the bundled catalog (sanitized, TTL-cached in
memory); the bundled catalog is never rewritten and discovery failures never
block startup.

A new model on a local server needs no configuration. Without `--model`, a headless run uses
the default model of the provider, or the only model that the server has. `--model` also takes
a part of the name, such as `--model glimmer`. If nothing fits, the models of the server are listed.
In the TUI, `F2` or `/model` shows one list with search: models of your servers first, with the size of the context where one
is loaded, and what cannot be used last, with the reason. `/model WORD` takes the only model that fits.

"Add a server" in that list connects any program or service with the OpenAI protocol by its address, with or without `http://`,
and a key if it wants one. "Test" asks it for its models. `Ctrl+E` changes or removes it. These servers stand in the
`prefs.json` of the user (`"own": true`), never in a project. A key goes only to the server that it was typed for.

`/mcp` opens the MCP server screen: every configured server in words — its
name, its state and the number of tools it has — with search by part of the
name. With the keyboard: `Ctrl+A` adds a server — a name, the program or
address that starts it, and whether it is for this project or for all
projects. **Test** connects and lists the tools before anything is saved; a
missing program is named with where to get it. `Ctrl+T` tests the marked
server, `Ctrl+O` turns it on or off, and `Ctrl+R` removes it after a second
press. Saving asks first and shows the whole command: the server runs with
the rights of the user and can read and change files and use the network.
Suggestions only fill the form. A project never gains a server by itself.
`/mcp list`, `/mcp add <name> <cmd…>` and `/mcp status` still answer in
words beside the screen.

Servers from another tool can be imported instead of retyped: paste the JSON
the makers of a server publish, or read the known config files of Claude
Code, Claude Desktop, OpenCode, VS Code and Cursor. The other tools' files
are only read, never changed, and comments or a trailing comma are fine. The
list is shown and you choose which servers arrive — nothing is taken over
without the choice:

```bash
codingagent mcp import
codingagent mcp import --text '<json>' --select name1,name2
codingagent mcp import --from path/to/mcp.json --select name1
```

A secret value in the imported text (a token-like environment value, an
authorization header, an auth token) goes to the key store and is replaced
by its stored form; an environment reference like `${NAME}` stays as it is.
An imported server gets the same policy and the same asking before a change
as one added by hand. The `/mcp` screen has no import flow yet; the command
above is the way in.

Servers the makers publish to the official MCP registry can be found by name
instead of retyped. The search goes to `registry.modelcontextprotocol.io`
only when you ask, and every result shows the maker, the source and the
command the server would run under, with its required environment names and
the exact line that adds it:

```bash
codingagent mcp search filesystem
codingagent mcp search filesystem --json
```

A search name needs at least three characters. Being listed says nothing
about safety — check the maker and the command before adding. No connection
to the registry is an ordinary message, not an error.

An added server does not flood the model. It becomes a tool group without a
pack: its own name is one line in `load_tool_group`, and its tools arrive
only when the model asks for that group — read-only tools first, decided at
add time by the server's mark and by the tool name (the mark is not proof: a
name that says change overrides it, and every MCP tool still asks before a
change). This holds in every flat tier, including the 9B/12B compact tier.

An MCP server that asks for a key, a name and a token, or a header of its own
can be given it in the server's config: an `auth` block with `"type": "bearer"`
and a `"token"`, or `"type": "basic"` with a `"user"` and a `"token"`, and any
header under `headers`. Every value may be plain text, an environment reference
like `"${JENKINS_TOKEN}"`, or a protected string from the key store (on Windows
the secrets the app saves begin with `dpapi:`). The value travels only to the
server it was configured for — the remote clients refuse redirects, so it
cannot follow a hop to another host — and status, logs, and the `mcp list` and
`mcp inspect` outputs show names and sources, never values. A server on a
private network (for example `192.168.1.5`) is refused until you allow it: add
the address or its network to `web.ssrf_allowlist` in the user settings; the
refusal names the same setting.

### Quality steps

A model can say "done" too early. CodingAgent looks at what really happened and sends it
back, one missing step at a time:

1. a test or script ran successfully after the last edit
2. a reviewer looked at the change, and the problems that it reported were tried
3. tests that were there before do not check less now
4. the change has tests, when the project has tests and the task does not forbid it
5. the new or changed tests fail without the change
6. no hidden errors, debug code, open TODOs or functions over 80 lines in the change,
   and no added test that proves little
7. scratch files are gone

Each step is asked for once, the first one twice at most, and never in the last quarter
of the turns. A step that is already done is not mentioned. `"quality_steps": false` in
the user `config.json` turns this off, for example to measure its effect.

For step 3 the tests are compared with how they were before the run, without a model, in Java, Kotlin, TypeScript, JavaScript,
Python, C# and Go: a check was removed or says less, a fixed or longer wait, a skip, more retries, or an error that is caught and
forgotten. The model undoes it or says why the test needs it. When the product is wrong, the test stays red and the answer is a
bug report. Another expected value is not reported: whether it is right follows from the task.

For step 5 the harness checks the change is real. When a run changed source files and added or changed tests, and those
tests pass, the project is copied to a temporary folder, the source files are put back the way they were before the run,
the new tests are kept, and only those tests run there. At least one has to fail on the old code; when all pass, the
model is asked for a test or an assertion that fails on the old code, naming the tests that passed without it. The real
project is not touched and the copy is removed afterwards, however the check ends. A project over 2,000 files or 200 MB
is not checked, and the step says so; a task that only adds tests, renames or changes text has nothing to prove. The
commands run through the same permission and sandbox path as the checks after a run, with the time limit of the related
tests; a test that does not compile counts as failed.

For step 6 a test the run **added** is read without a model — in Java, Kotlin, TypeScript, JavaScript, Python, C# and Go —
for the ways a test can pass and still prove little: a test that checks nothing; one with only loose checks; one whose
expected value is computed by the function under test, so the function agrees with itself; a fixed wait; a dependence on
the clock, a random number or the network; and one that replaces the very code it is about with a mock. At most three are
reported, the worst first. A test whose contract is "the code does not raise" is not reported as checking nothing — the
harness is its check — and a test that was there before the run belongs to step 3, not here.

Alongside the steps the harness reads what a change touches, without a model: the added lines of the run are mapped to
the OWASP Top 10:2025 categories — a new route, a request to an address that comes from outside, a server setting, a
new package or build step, a password or key, text that becomes a command, sign-in code, foreign data that becomes an
object, a log line about sign-in or payment, and error handling. Each area names the file, the line and the reason.
Comments, docstrings and lines that hold nothing but a string are prose and carry no area; tests, documents, examples,
generated files and a change of style or text have none either. The areas are not findings: they say where to look.

After the review, a change with areas costs one more small call. The areas become at most four questions, the ones
with the most damage first — who is allowed to reach a new route, whether a setting is safe by default, whether text
that becomes a command can carry a second command — and the reviewer answers each with real code at a real line or
with what is missing. The harness checks every quotation: code that is not in the file the run changed, code that is
on another line, or a comment such as "security was checked" is not proof and counts as open. The open questions go to
the model as one request: show each with a small test, then repair it; a test that passes before the repair too means
nothing was missing. A change without areas costs no call and no token, the call happens once per step, and its
failure never stops a finished run.

A fixed list of cases sits beside each kind of area — in a data file, not in code: an address with an id (the thing of
its own owner works; the thing of someone else is refused; without sign-in it is refused; an id that does not exist
and one that is broken give a clean error without inner details); text that becomes a command (quotes, a second
command, `../`, very long, empty, other alphabets); uploads (too large, wrong kind, a name with `../`); amounts and
dates (zero, negative, the limit, one above it). The `scenarios` step asks for the situations that no test of the
project covers — at most four — in the style of the project's tests and at the lowest level that shows the behavior:
a unit test before an API test, an API test before a browser test. The tests are against the project itself on this
computer — its test client or a started copy — never a request to a deployed server, and the values are harmless
examples that show a behavior, no working attack on a named product.

After a run with changed source (not with `--private`) the harness writes test notes: `.codingAgent/test-notes/<task>.md`, and leaves a
short part in the receipt. The notes are written for a tester who does not know the code, and everything in them
comes from what really happened. **What was asked** — the task, and for each `CHECK:` line of the reviewer which
test of the run proves it; a test proves a point only when its command shares a word with the point, a crude match
and said so. **Tested** — each test run, with its own result. **Not tested**, with the reason — the scenarios no
test covers, the tests that were skipped (a test that did not run is not "tested"), and the changed files that no
test run named. **Try by hand** — at most five steps, from the situations of the reviewer's problems and the
uncovered scenarios, each with what one should see. Then the open questions of the design (A06): the questions the
reviewer left open, and the one question no line answers — whether the design is the right one belongs to the
owner, and the harness never says "passed" for it. `codingagent notes` and the TUI `/notes` show the last note;
`codingagent notes --jira` prints it in the format of Jira. The notes of the same task are written over: the last
note is the last one.

The reviewer is one separate model call that sees only the task and the change, and has
no tools. It reports at most three problems, and the model that made the change must
reproduce a problem before fixing it. The reviewer has to quote the task, and the task
decides: a point that contradicts it is left alone. If the code changes after a review, a
fresh call compares both versions with the task. When the new one contradicts it, the
model goes back to the version before.
Changes
of up to ten lines without a new condition are not reviewed. If the reviewer does not answer, the model is asked to
try its new conditions itself. By default the reviewer is the model of the run. The user
`config.json` can choose another one or turn it off:

```json
{"reviewer": {"enabled": true, "provider": "basalt", "model": "another-model"}}
```

`timeout_s`, `max_tokens` and `rounds` can be added there. Without them `effort` decides.

In a project with more than 25 test files, a command that runs the whole suite is refused
with the names of the related tests, unless the task asks for the whole suite or the
command is on the list of approved commands. After a small change, the final check of
Go and Rust projects covers only the changed packages. A change to a .NET project also
runs the test project that refers to it: a project whose `.csproj` carries a test marker
(Microsoft.NET.Test.Sdk, xUnit, NUnit, MSTest or IsTestProject) and whose
`<ProjectReference>` points at the changed project file. Those tests run through the
referring project's own project file, and only when the changed project's own checks did
not fail.

### Security profiles and required points

Some places a change touches are **required**: a required point that is still open
when a run wants to end makes the result **Not finished**, with the work kept and a
follow-up task that names the open points — the settlement does not undo it.
Required everywhere, without a profile: rights on an address with an id in it,
sign-in, payment. A required point that does not apply — no area of its kind —
costs nothing.

The points and the seven profiles are data, in `src/config/quality/profiles.json`:
a point is a short name for the places a change touches (the OWASP category of the
row and, when it names one, its reason), and a profile names the areas that always
count and those that are required. The choice is the user's, in the `security`
section of the user's preferences (`prefs.json`) and never in the project: a file
there cannot switch the review off, and the model cannot write the preferences.
Paths on Windows are one project however they are spelled, and a folder below a
project is the same project — the nearest stored folder at or above the working
directory wins.

The Settings screen has a Security section: the profile of this project, its
required points (comma separated; leave them empty and the profile decides
them) and the off switch. When the files of the project suggest a profile — a
payment library, a web framework — the section says so; the suggestion is
advice, you choose. With no profile stored, the default required points apply.

A project opened for the first time is looked at on its own: the harness checks
the bundled packs, the package manifests and the areas the code touches, and one
line above the input says what the project looks like and what is required of it
now. A project that cannot be made out gets no profile — the points required
everywhere apply, which is the safe setting, and the line says so. `Enter` on the
empty input keeps the line; the first message ends it for good, and `F6` opens the
Security section to change it. When a project later grows a part of a stricter
profile — a payment library appears — its points are added by themselves, with one
line. The harness and the model never remove a point.

The first task that creates a project is preceded by three short questions:
what kind of project it is, whether it handles personal data, and who it is for.
The answers choose the profile and the required points and are stored with the
project. A greeting, a plain question or a single word is chat — no project is
created for it, and nothing is asked. The questions stand above the message box:
`Esc` once skips them and the held task runs; `Esc` twice stops the task and
stores nothing, and the task text is back in the input. A command typed on the
question bar runs as a command and the question stays. A headless run (`--task`)
is asked nothing: its receipt says what was assumed, and `--profile` sets the
profile.

A bare `/project` shows where each profile and required point of this project
comes from — found, chosen or always — and since when; an off project says so.

A required point that is still open when the run wants to end is checked once
more: the areas are read again and a fresh reviewer answers — the model may have
repaired it since. After the second ask — the request of the change review and
this one — the run ends that way. The requests about the change carry the part of
the security-review skill that fits the open questions, at most thirty lines.

To look at a folder without a run — the areas, the questions they raise, the
scenarios no test covers, and the required points that apply — read-only:

```
codingagent review --security [folder]
```

Outside a run there is no journal of what a run changed, so the reading is
whole-file: every source file of the folder is read as the change. The command
writes nothing; `--json` prints the report as data. Only `--security` is
supported so far. The TUI `/security-review [folder]` shows the same report.

### Project rules

A project can have its own rules, stored for the user beside the profile, in
the `security` section of the user's preferences — a file in the project
cannot store or remove them, and the model cannot write the preferences. A
rule is a sentence and, where possible, a check. The kinds that are enforced:
a file that must not change; no new package without asking; a command that
passes before "done"; text or a call not allowed in new lines; a new address
that needs a test; and most lines of a new file or function. Everything else
is advice, and the list says which is which.

A sentence becomes a check with one call to the model, and the user sees it
before it counts: "Never change files below `legacy/`. Enforced before each
edit." What does not fit a kind stays advice; nothing is forced into a kind.

Enforced means: a file that must not change is refused in
`Orchestrator.execute_tool` before the edit, with the rule as the reason, and
shell commands are covered by the check of changed files after them — a
rename, `git checkout`, a formatter and `..` change files too, and upper and
lower case on Windows are one project. The other kinds are steps in the
quality steps: an open one ends as **Not finished**, asked at most twice like
the other steps, and `"quality_steps": false` turns them off with everything
else. The user can allow an exception for one task; the model cannot — no
tool stores an exception — and the receipt names what was excepted.

`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules` and `.clinerules` are
read for rules: "Found 9 rules, 4 can be enforced. Take them over?" They
count only after a yes, with a hash of the file. When the file changes, only
what is new is shown. A rule from such a file can only forbid more: it cannot
allow a command, turn a check off, or name a command that then runs by
itself — a command always needs its own yes, shown in full — and taking
rules over adds, it never removes what the user stored.

A broken rule is open, not silent: a rule whose check cannot run is reported
as broken and the run does not end as done. A `never_change` rule with a
broken check fails closed — every edit is refused with "rule is broken"
until the rule is fixed or removed.

The window command for the rules — the list with the kinds, adding a sentence
with its check before it counts, removing, and the exception button — is not
wired yet; the rules are managed through the product API
(`src/core/security/change_review/rules.py` and `rule_enforcement.py`) until
the TUI ticket adds the screen.

### Effort

`"effort"` in the user `config.json` says how much time a run may spend on quality:

| | `fast` | `normal` (default) | `thorough` |
|---|---|---|---|
| Turns, as a safety net | 24 to 150 by model size | 500 | 2000 |
| One review may take | 3 minutes | 15 minutes | 60 minutes |
| Reviews per run | 1 | 1 | 2 |
| Reviewed changes | over 10 lines or new conditions | the same | all |

Models below 8.5B get 16, 100 or 300 turns. The number of turns should not end a run
that is getting somewhere. A run is stopped when it makes no progress: after 6 turns in
a row without a new result the model gets a hint, and after 15 a new attempt starts. When
the attempts are used up, the run ends as failed.

### Run log

`.codingAgent/run_log.jsonl` in the project shows what happened in a run: each command, the
start of its result, the answers of the model, what the harness asked for and what the
reviewer said. Secrets are removed and the content of written files is left out. The
file stays on your computer. `"run_log": false` in the user `config.json` turns it off.

### Pictures from tools

A picture that an MCP tool returns, such as a Blender render, is stored in
`.codingAgent/images/` of the project. The model gets one line with its size and path
instead of the data. The folder keeps the newest 200 files, up to 200 MB.

### Long results from tools

A server result longer than 8,000 characters is shortened in the answer to
head and tail. The whole result is kept in `.codingAgent/tool-output/` of the
project, and the shortened answer names the file and says to open it with
`read_file` (`start_line` and `end_line` choose lines; the file keeps the
newest results, like the pictures folder). Reading it does not leak a
secret: `read_file` redacts on the way.

A `read_file` without a line range reads a file as far as there is room: a
quarter of the free context, at least 500 characters; with less than 16,000 tokens free no more than any other tool gets. A file that fits
comes whole. A file that does not fit comes up to that room at whole
lines, and the answer names the lines it holds, the total number of lines,
and the `start_line` of the next ones — ask for those, or use grep. A cut
does not count as having read the file, so a cut alone does not unlock
overwriting; asking for the lines the answer names does.

A model that can see also gets the newest three to five pictures themselves. CodingAgent
finds that out alone: the first time a run has a picture, the model has to name the colors
of a small generated one. `codingagent doctor --images --provider basalt` shows the answer.
`"imageModels": ["qwen4-*"]` in the options of a provider decides without asking; an empty
list means that no model of it can see.

`read_file` shows the model a png, jpeg or webp file of the project in the same way, such
as a screenshot that a test just made. `--image FILE` (repeatable) adds pictures to a
`--task`; these files may lie outside the project.

### Work that is not finished

When the checks still fail after two repairs, or a run reaches its limit, the changed files
stay as they are and the answer says **Not finished**. The work is noted in
`.codingAgent/unfinished/`: `3.md` is a complete follow-up task with the original request, the
changed files and what failed. You can also give it to another agent. `3.patch` holds the change.

- `/unfinished` or `codingagent --unfinished` lists the notes of the project.
- `/unfinished 3` or `codingagent --unfinished 3` reviews the change and finishes it as a new
  task. The note moves to `unfinished/done/` when its checks pass.
- `/unfinished 3 done` or `codingagent --unfinished "3 done"` closes a note without a run.

Secrets and the contents of binary files are left out of the notes. In private mode the
changed files stay, but no note is written.

Changes are still undone when the security scan finds something dangerous, when a file lies
where the run may not write, and when you cancel. A check that could not run is named in the
answer and does not count as a failure. `"on_failure": "undo"` in the user `config.json` undoes
all work that failed its checks. `ticket-loop` always works that way, because every attempt has
to start clean.

### Bug reports

When a test is right and the product is wrong, a run may end with a bug report instead of a
fix. The report is written in `.codingAgent/bugs/`: `3.md` is the report itself — steps,
expected, seen, proof, the smallest example, where in the code, and how bad it is; `3.json`
is the same for programs.

- `codingagent --bugs` lists the bug reports of the project.
- `codingagent --bugs 3` goes on with one as a new task: repair the product, run the proof again.
- `codingagent --bugs "3 done"` closes one without a run.
- `codingagent --bugs 3 --jira` prints the report in the format of Jira.

A report with a missing field is not a result: recording it is refused. Secrets are left out
of every field.

A run ends with a bug report when its answer carries the report and the claim survives the
evidence check: a test that existed before the run or follows from the task must fail with
the unchanged product. The check fails closed — a claim it cannot verify is labelled
**unverified** in the receipt, not accepted. The receipt of a reported run says
**Bug found**, not "Not finished", and the CLI does not count the run as failed. The trap:
a task that asks for the repair is not finished with a report — the run says so.

### Test health

`codingagent quality [folder|address]` answers how healthy the tests of a project are, in one
page. It reads only: it scans the test files and reads the report, writes nothing and runs no
test. From the test files it names the tests that prove little (the weak-test findings, worst
first) and the tests that are skipped — with the day each skip marker line came, from git; when
git cannot say, "day unknown".

`--report PATH` reads a CI report with the page — a folder, a junit*.xml file, a zip, or the
address of one Jenkins build — and `--history PATH` compares it with a folder of earlier builds
(CI-6): which tests change their result, which are slow, and which causes come back, per team.
At the end of the page, at most three things to do first: with a report the CI-6 order rules —
a new regression is the first to repair, then a test whose result changes; the weakest proofs
and the oldest skip follow.

### Sandbox

`"sandbox"` in the user `config.json` says what a computer without a sandbox may do.
Windows has none of its own.

| Value | Meaning |
| --- | --- |
| `"required"` | The default. Only results from a sandbox prove that a failing test is fixed; without one, a run can end as "not finished" although its tests pass, and Go, Node and TypeScript checks are left out. |
| `"optional"` | Do without where there is none: checks run with your own rights, as in most coding agents, and their results count. The model may also use `python -c`, `node -e` and simple command chains. An existing sandbox is still used. |
| `"wsl"` | Windows: run commands in WSL2 with bubblewrap. The tools of the project must be installed inside WSL. |

With `"optional"` programs of the project run unprotected on Windows, so work only on
projects that you trust. A project file cannot change this setting.

### Skills

A skill is a folder with a `SKILL.md`, as in Claude Code, OpenCode and other agents
that follow the [Agent Skills](https://agentskills.io) standard. Copy the folder to
one of these places; no conversion is needed:

- for one project: `.codingagent/skills/`, `.agents/skills/`, `.claude/skills/` or
  `.opencode/skills/`
- for all projects: the same places in your home folder (OpenCode: `~/.config/opencode/skills/`)

Skills that live somewhere else, such as a cloned repository, are added in the user
`config.json`. `disabled` takes names and patterns and also works for bundled skills:

```json
{"skills": {"paths": ["~/repositories/opencode-skills"], "disabled": ["marketing-*"]}}
```

A project skill hides a personal one of the same name, and both hide a bundled one.
The model sees names and descriptions, loads a skill with `load_skill`, and reads its
other files with `load_skill(name, file="references/api.md")`. Skills that do not ship
with CodingAgent are treated as untrusted text and gain no extra permissions: scripts
outside the project can be read this way, but running them stays subject to the
sandbox and path rules. An untrusted project cannot change the `skills` settings.
`codingagent skill list` shows what was found.

## Safety and execution boundaries

- Model-controlled tools pass through `Orchestrator.execute_tool()` and the
  shared pipeline: alias normalization, permissions, workspace checks,
  read-before-write (a folder is known when every file inside it has been
  read or made), validation, preimages, timeout/cancellation and redaction.
  The built-in registry currently has **25 canonical tools**; dynamic exposure
  is smaller. Flat toolsets contain **12 / 16 / 19** definitions, with runtime
  schema ceilings **10 / 10 / 14 / 18** for nano/compact/standard/frontier
  profiles; a toolset larger than a ceiling is reported as the surface the
  bounded selection keeps — the displacable tool is the one left out.
- `load_tool_group` exposes supported optional groups on demand in every flat
  tier; an added MCP server is a group without a pack (its own name, one line
  for the model, tools when asked, read-only ones first). Tools such as
  `ask_user`, LSP, Git and saved-output inspection are conditionally advertised.
- Approval is bound to the pending action's session and digest. Required
  previews need a responder; reviewed writes do not secretly autoformat after
  approval. Preview truncation/redaction is disclosed. Revalidation is not a
  filesystem lock and cannot eliminate every external race.
- Use `--permission-mode read_only`, `workspace_write`, or `--dry-run` as
  appropriate. `--autonomous-approve bash` or `'*'` does **not** authorize shell
  commands: unattended shell approval needs exact commands via
  `--autonomous-approve-bash` or `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`.
- For long unattended runs, `--autonomous-permissive` (or
  `CODINGAGENT_AUTONOMOUS_PERMISSIVE=1`, or the TUI **Settings → Autonomy**
  switches) is an explicit operator opt-in that auto-approves **every** gated
  tool and **every** shell command at the approval gates (superseding
  `--autonomous-approve` and the exact-command list). Command-safety layers
  (Gate 1/2 analysis, denylist, git-flag safety, sandbox, workspace
  confinement) and audit recording remain in force, and untrusted workspaces
  cannot enable the policy. The TUI switches persist to the user `config.json`
  and render live `[auto]` / `[permissive]` markers in the status bar.
- Without an enforcing OS sandbox (always on native Windows) shell operators
  are refused. `"sandbox": "optional"` or `CODINGAGENT_COMMAND_CHAINS=1` allows simple
  chains (`0` turns them off again):
  `a && b`, `a ; b`, `2>&1` and `| head/tail/grep/wc -l`. No shell is started;
  each command passes the same checks as a separate call, all before the first
  one runs. Redirection to files, `||`, `&` and other pipes stay refused.
- In a project started with `--trusted`, MCP servers, plugins and settings that start something or
  widen a right are used only as they were at the first trusted start. New or changed ones stay off, because a
  run could have written them. `codingagent mcp approve` or `/mcp approve` shows them and asks. What you add with
  `mcp add` or in the window needs no second yes.
- Commands of a run cannot write to `.git`. On native Windows, where no sandbox can hold them, hooks and the
  settings of Git are put back after each command, and a deleted history is reported. The commit tool of
  CodingAgent still works.
- Shell sandboxing fails closed by default. Linux bwrap and enforcing macOS
  sandbox-exec provide OS containment. Windows Job Objects limit processes/UI/
  temp resources, **not kernel filesystem/network access**. Opt-in WSL2 bwrap
  exists, but its availability probe is not policy-parity certification.
  `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` is an explicit unsafe opt-out.
- Supported declared file mutations require preimages before dispatch.
  Cancelled steps and dangerous changes roll back, others that failed are kept (see
  "Work that is not finished"); a failed rollback is reported
  as recovery-required with residual metadata. Use
  `codingagent session errors SESSION_ID --json` to inspect persisted errors.
  Arbitrary shell and remote side effects are **not transactional**. `git_commit`
  captures no preimage; undo after a commit is left to git
  (`reset`/`revert`/`restore`).
- `--private` disables session/index/trace/snapshot persistence and model/
  provider fallback, while allowing requested workspace edits. Cross-provider
  fallback otherwise requires explicit opt-in; escalation is default-off,
  confirmed, run-scoped and capped.
- Workspace config, instructions, memory, hook output, provider responses and
  web/MCP content are untrusted. Nonce envelopes and redaction reduce risk;
  they are not a universal prompt-injection guarantee.
- Outbound MCP supports stdio/http/sse/ws with destination validation and
  guarded redirects; remote MCP uses IP pinning. Setup stores secret-reference
  names, not values. TUI `/mcp add` requires trust confirmation.

Configuration precedence: bundled defaults < user config < workspace
`config.json` < `config.local.json` < `settings.json` < `settings.local.json`.
Readers consume the relevant layers through the shared resolver and filter
untrusted security/provider overrides.

| Flat toolset | Bundled definitions |
| --- | --- |
| `compact-flat` | 12 |
| `standard-flat` | 16 |
| `frontier-flat` | 19 |

Common environment controls: `CODINGAGENT_DATA_DIR` (user data/config),
`CODINGAGENT_PREFS` (preferences), `CODINGAGENT_CONTEXT_DIR` (one relative
workspace context directory), `CODINGAGENT_PRIVATE`,
`CODINGAGENT_SANDBOX_LEVEL`, `CODINGAGENT_SANDBOX_EXPOSE`,
`CODINGAGENT_WINDOWS_WSL_SANDBOX`, `CODINGAGENT_FINISH_CHECK` (SM-6
experiment: one "what else does this change affect?" check before a code
change is accepted as done; off by default), `CODINGAGENT_DEBUG`.
See `codingagent --help` and `docs/SPEC.md` before changing safety settings.

## Tests and evidence

```bash
python scripts/gates.py          # full offline gate: lint + types + pytest
python scripts/gates.py lint     # the three ruff gates only
python scripts/gates.py types    # the two mypy gates only
python scripts/gates.py pytest   # the offline pytest suites only
python scripts/gates.py --list   # inspect the frozen command table
```

The canonical gate command table lives in `scripts/gates.py` (DP-14 item 10,
frozen by `tests/unit/test_quality_gate_pins.py`; the CI quality job calls
the same table for its lint and type steps). The pytest gate covers the five
offline suites with the CI unit-job marker filter; `tests/benchmarks` stays a
CI-only scope.

Local fast-gate hooks ship with the repo (`.pre-commit-config.yaml`, every
revision pinned): after `pip install -e '.[dev]'`, run `pre-commit install`
once per clone; `pre-commit run --all-files` mirrors the CI lint verdicts —
the three ruff gates at the dev-dependency ruff revision — plus file hygiene
(trailing whitespace with Markdown hard breaks preserved, end-of-file
newlines, YAML/TOML validity). CI remains the authoritative gate.

Shared Python, Node/JavaScript, TypeScript and Go exercises use identical tasks
and executable grading for CLI and TUI:
[exercise instructions](../tests/exercises/README.md). Live Google runs require an
explicit opt-in; missing toolchains and OS prerequisites are skips, not passes.
For trusted, dependency-free projects without `package.json`, verification
recognizes a root `test.cjs` and compiles root TypeScript sources with
`tsc -p tsconfig.json` before running the script. It uses a fresh directory
and requires installed tools. Go modules use `go vet` and final `go test ./...`.
Pilot drives the real Textual message loop but is not a physical-terminal,
accessibility or human-usability study.

Run the Python TUI journeys with
`python -m pytest tests/e2e/test_tui_user_journeys.py -p no:logging -o addopts='' -q`.
They exercise settings across restarts, menus, sidebar resizing, chat,
and Python edits. The conversation uses a local HTTP fixture with the
production provider adapter. No API key, TypeScript or Go is required.

CI checks quality, Python 3.11/3.12 unit tests, platform smoke, integrations,
acceptance, e2e and synthetic benchmarks, and scans the full git history for
secrets with a version-pinned gitleaks (`.gitleaks.toml` extends the default
ruleset; allowlist entries are path-AND-shape scoped to triaged false
positives only). Optional live-provider jobs are separate. Local green is not
hosted CI green; dated measurements are not SLAs.

## Current limitations

Supervised local work on a reviewed branch is the recommended use. See the
[tasklist](TASKLIST.md) for known limitations, priorities and verification
requirements.

Quitting the TUI stops new prompts, denies that backend's pending approvals
and signals cancellation. Quit and unmount share a three-second cleanup budget.
An incomplete-shutdown warning means a worker or persistence operation may
still be outstanding. Check the workspace and `codingagent session errors`
before resuming interrupted edits.

If the TUI shows **Backend unavailable**, input is disabled. Run
`codingagent doctor` in a terminal, check the installation and restart.
Startup errors identify the failing component without printing exception
details. A failed launch does not replace saved conversation history.

No general unattended, hostile-workspace, platform-parity or provider-accuracy
certificate is claimed. Historical audits/benchmarks remain available through
the [documentation index](README.md), clearly separated from current
operating instructions.
