# Work for the night of 2026-12-31

For qwen4 in OpenCode, on the owner's Windows computer, alone until the morning. Seven tickets that do not need an answer from anybody.
Do them in this order. **A ticket that does not work after three honest tries, or 90 minutes without progress, is left with a note, and the next one starts.**
Three tickets that are right are a good night.

## Rules

1. New branch `feat/night-3`: start from `feat/quality-1` (`e33374e5` or later), then merge `origin/review/night`. Push after every ticket. Never `main`, never `review/night`.
2. **Do not touch `tui/`**, `.github/`, `README.md` and `tests/e2e/`. Claude works there tonight. If a ticket needs the window, write what it needs into the report.
3. The rules of `AGENTS.md`, SEC-3 and SEC-4 hold: a program is started by `trusted_program(name)` or in the sandbox. No limit of a file size is raised, no linter rule switched off,
   no existing test changed to make it pass, no timeout made longer, nothing skipped.
4. First the named test, and see it fail for the right reason. Then the code. Then five inputs of your own that a real user would have: each becomes a test.
5. Before each commit: the tests of the changed area, `python scripts/gates.py lint`, `python scripts/gates.py types`, `tests/unit/test_module_sizes.py`, `tests/unit/test_dead_code.py`,
   `tests/unit/test_documentation_and_ci_contracts.py`. **Not the whole suite**: it takes 50 minutes. One whole run at the very end of the night, on the last commit.
6. You may install exactly one package, into the `.venv` of the project: `agent-client-protocol==1.2.0`. Nothing else.
7. No benchmark, no `scripts/eval_review.py`, no restart of a model server. You run on that server yourself.
8. If the code is not as a ticket says: write down what you found, and take the next ticket. Do not guess, do not ask, do not wait.
9. Report `docs/plans/night/REPORT-3.md`, after **each** ticket, at most one page: done, partly or left; the last lines of the proof, copied; what is open. "Cause open" is a good answer, a
   guess is not. The status in `docs/TASKLIST.md` is set by the review, not by you.
10. A made-up key in a test looks made up: `not a real key`.

| # | Ticket | New files | Size |
|---|---|---|---|
| 1 | N1 — `codingagent acp`: talk (APP-1) | `src/acp_server/agent.py`, `run.py` | M |
| 2 | N2 — Tools, changes, approvals over ACP (APP-2) | `src/acp_server/updates.py`, `approvals.py` | M |
| 3 | N3 — Why does settling a failed edit take 15 seconds on Windows? | none | S |
| 4 | N4 — Two holes in the tool tables (TG-1, TG-2) | none | S |
| 5 | N5 — A new package is looked at, without network (S6, first half) | `src/core/quality/new_packages.py` | M |
| 6 | N6 — Changed lines without a test (Q5) | `src/core/quality/coverage_files.py` | M |
| 7 | N7 — Questions and the receipt over ACP (APP-4) | `src/acp_server/questions.py` | S |

---

## N1 — `codingagent acp`: talk

**Why.** ACP is the open standard between an agent and its window: [app plan](../app/PLAN.md), read it first. Apps that exist (Panda, Zed, JetBrains) then work with CodingAgent.

**What is there, tried and tested.** `src/acp_server/stdio.py`: `take_stdio()` gives the protocol stdin and stdout and sends every `print` to stderr; `protocol_streams()` makes the two
streams. `tests/unit/test_acp_stdio.py` has a small agent and a client that starts it: **copy its pattern**. Do not use the stdio functions of the package: on Windows a `print` breaks them.

**Facts about the package** (`import acp`, `from acp import schema`; version 1.2.0):

- `acp.run_agent(agent, writer, reader)`: the writer comes first. The agent is a plain class with async methods `initialize`, `new_session`, `prompt`, `cancel`, and `on_connect(conn)`, which is not async.
  All take `**_`, because fields are added later.
- `await conn.session_update(session_id=..., update=...)` with `schema.AgentMessageChunk(session_update="agent_message_chunk", content=schema.TextContentBlock(type="text", text=...))`;
  thoughts: `AgentThoughtChunk`, `"agent_thought_chunk"`.
- From another thread: `asyncio.run_coroutine_threadsafe(conn.session_update(...), loop).result(30)`.
- `prompt` answers only when the run has ended: `schema.PromptResponse(stop_reason="end_turn")`, or `"cancelled"`, `"max_turn_requests"`, `"refusal"`.

**Do**

1. `src/cli/arg_parser.py`: subcommand `acp` with `--workdir` and `--trusted`. In `main()` of `src/main.py` the very first lines: when `argv[:1] == ["acp"]`, call `take_stdio()` before anything
   else is imported or printed, then `src/acp_server/run.py`. `src/main.py` may grow by at most ten lines. Without the package: one sentence on stderr, `pip install "codingagent[app]"`, exit code 2.
2. `agent.py`, class `CodingAgentServer`. `initialize`: always `protocol_version=1`, `agent_info` name `codingagent`, title `CodingAgent`, the real version. **Announce only what works**: nothing more in N1.
3. `new_session(cwd)`: makes **one** `Orchestrator(working_dir=cwd, trusted=..., answers_possible=True, defer_provider_probe=True)` and answers with an id from `make_session_id()` (`src/core/session_snapshot.py`).
   Set `orch._current_task_id` to that id. A second session in the same folder: close the first with `orch.close()`, clear `session_approvals`, make a new one. In **another** folder: refuse with
   `acp.RequestError` and the sentence "One CodingAgent works on one project. Start another one for this folder." `cwd` must be an absolute path of a folder that exists.
4. `prompt`: join the text blocks; other kinds of blocks get a short answer in words, no error. Run `orch.run_agent_once(system_prompt_name="operational", messages=..., tools=None, cancel_event=...)`
   with `asyncio.to_thread`. How messages are kept from one prompt to the next: do it like `BridgeAgentMixin._run_agent` in `tui/tui_src/ui/_bridge_agent.py` (`msg_mgr.append`, then the list).
   Set `orch.stream_responses = "auto"`.
5. Text as it comes: subscribe to `"response.stream_chunk"` on `orch.event_bus` (`chunk`, `is_reasoning`). **Secrets:** a key can be cut in two by chunks. `run_headless` solves this with
   `_flush_stream_buffer`: move that part into `src/cli/stream_redaction.py` as a small class, use it in both places, and keep the headless tests green. When nothing was streamed, send the final text
   (`assistant_message`) once. Never both.
6. `cancel`: set the event **and** `cancel_owner_gates(orch._gate_closed)`, as `force_interrupt` does. The same when the app is gone; then `orch.close()`, and the program ends within ten seconds.
7. `mcp_servers` in the request: not started. One line in the log on stderr. They are programs, and nobody was asked.

**Traps.** Two prompts at once: the second gets an error, the first goes on. `src/core` does not import `src/acp_server`. No `print` in `src/acp_server`. An exception in the run becomes a
message with `redact_secrets`, and `end_turn`; the program goes on.

**Test** `tests/unit/test_acp_talk.py`: a client starts `python -m src.main acp` as a program against a scripted server. For the server take the pattern of `_FirstDayServer` in
`tests/e2e/test_tui_first_day.py` (copy what you need, do not change it), with a settings folder in `tmp_path`. Cases: two prompts, and the second request to the model holds the first question; stop during an answer;
a tool that prints; a folder that does not exist; another folder; the app is closed in the middle of a run; a made-up key in two chunks does not arrive.

**Done when** these pass, and `tests/unit/test_dead_code.py` no longer names `src.acp_server` in its list.

## N2 — Tools, changes and approvals over ACP

After N1. If N1 is left, leave this and N7 too.

**Facts.** Events on `orch.event_bus`: `tool.execute.start` (`tool`, `args`, `tool_call_id`), `tool.execute.finish` (`title`, `content`, `raw_output`), `tool.execute.error` (`error`),
`tool.permission_required` (`tool_id`, `tool`, `args`, `action_digest`), `bash.approval_required` (`tool_id`, `command`, `action_digest`). Secrets are removed there already. A yes is published as `tool.permission_granted`,
a no as `tool.permission_denied`, both with `tool_id`, `session_id`, `action_digest`: see `tool_allow` and `tool_deny` in `tui/tui_src/ui/_app_tool_handlers_mixin.py`.

In the package: `schema.ToolCallStart(session_update="tool_call", tool_call_id=, title=, kind=, status="pending")`, `ToolCallProgress(session_update="tool_call_update", tool_call_id=, status=, content=[...])`,
`FileEditToolCallContent(type="diff", path=, old_text=, new_text=)`, `await conn.request_permission(session_id=, tool_call=schema.ToolCallUpdate(...), options=[schema.PermissionOption(option_id=, name=, kind=)])`.
The answer: `.outcome.outcome == "selected"` and `.outcome.option_id`; anything else is a no.

**Do**

1. `updates.py`: each tool gets a kind (`read`, `edit`, `delete`, `search`, `execute`, `think`, `fetch`, `other`) and a short title as in the terminal: `$ git status`, `Read src/a.py`, `Search "greet" (3)`. Failed is `failed`,
   with the first line of the error. Output: at most 60 lines or 8,000 characters, then "… 120 more lines".
2. A change is a diff with the **whole** old and new text of the file: old from `files_of_the_run(orch)` in `untried_conditions.py`, new from the disk. A new file has `old_text=None`. Over 1 MB or not text: only words.
3. `approvals.py`: options `once` (`allow_once`), `session` (`allow_always`) and `no` (`reject_once`). The name of `session` says what it covers, from `kinds_of` in `src/tools/session_approvals.py`: "Yes, every `git diff` in this
   session". Only `bash` and `delete_file` have it. A yes for the session calls `session_approvals.allow_for_session` first, then the grant.
4. Modes in the answer of `new_session`: `build`, `plan`, `turbo`. `set_session_mode` switches: plan as in the terminal (see how `action_toggle_plan_mode` reaches the core), turbo with `session_approvals.set_turbo`.
   `turbo` in a request for a **new** session or in `config_options` has no effect.
5. A folder that is not trusted (`--trusted` is missing): the first prompt asks once with `request_permission`: "Do you trust this folder? Its settings, hooks and skills then count." Without a yes it stays untrusted and works on.

**Traps.** The handler of an event runs on the thread of the run: it must not wait there for the answer. Give it to the loop and return; the gate waits by itself. An answer after the time is over is a no. The digest is always sent back. When the
app is gone, each open question is a no. `request_permission` that fails or raises is a no.

**Test** `tests/unit/test_acp_approvals.py`, through the program as in N1: yes, session (the second `git diff` does not ask, `git push` does), no, unknown option, the app closes while the question is open, turbo. After each no the file is the same
byte for byte.

## N3 — Why does settling a failed edit take 15 seconds on Windows?

`tests/e2e/test_tui_settlement_journeys.py::test_failed_edit_receipt_matches_disk` needs 32 seconds for two cases with a **scripted** model that answers at once. So this is our time, and a user waits for it too.

**Do.** Measure, do not guess: `python -X importtime` is not enough, use `cProfile` in a small script with the same steps but without the window, or the times in the log. Where do the seconds go: tests that are started again and again,
Python that starts, the copy of `proof`, the reviewer, waiting for a lock? Write the table with the ten largest parts into the report. Then repair **at most the largest one**, when it is a plain waste (the same check twice, a wait with nothing to
wait for). What a check decides stays the same.

**Not allowed:** longer waiting in a test, a smaller number of checks, a cache that can answer for changed files.

**Done when** the table is in the report. A repair is good, but not needed. If it is slow because each start of Python takes a second: say so with the number.

## N4 — Two holes in the tool tables

1. **TG-1.** `git_commit(add_all=True)` in `src/tools/git_tools.py` also commits `.codingAgent/`. Leave out the folder of the agent (`agent_context_path` in `src/tools/tools_config.py`), with `git add -A -- . ":(exclude).codingAgent"`,
   with the real name of the folder. A file there that the user has committed before, stays as it is. Nothing else changed: `no_change`, no empty commit. Test with a real git in `tmp_path`: also in a folder below the root, and with a space in the name.
2. **TG-2.** `security_scan` and `check_background_task` are missing in `TOOL_PERMISSIONS` and count as writing. First look whether that is still so. Add both as `READ_ONLY`, after you have read that they change nothing. Then a test that compares **all** registered
   tools with the table: a new tool without a row fails with its name. What else that finds: into the report, and only what is plainly reading gets a row.

## N5 — A new package is looked at, without network

The first half of S6 in the [quality plan](../quality/PLAN.md). Models invent names of packages, and people publish harmful ones under such names.

**Do.** `src/core/quality/new_packages.py`, a pure function first: `added_packages(name, before, after)` for `package.json`, `requirements*.txt`, `pyproject.toml`, `pom.xml`, `build.gradle(.kts)`, `*.csproj`, `go.mod`, `Cargo.toml`. A changed version is not a new package.
Then for each new one:

- one letter away from a well-known name (Damerau-Levenshtein 1, names of four letters or more), and not itself well known: list in `src/config/quality/known_packages.json`, about 150 names for each of npm, PyPI, NuGet, Maven, crates; only names you are sure of;
- no version, `*`, `latest`, or an address (`git+`, `http:`, `file:` outside the project);
- npm: `preinstall`, `install`, `postinstall` in the `package.json` of the package, when `node_modules` is there;
- the project has something for the same purpose already: a short table (http, dates, tests, logging, validation), at most ten rows.

A step `packages` in `quality_steps.py`, asked once, says which package and what to look at. No finding, no words. No network at all.

**Traps.** `@scope/name`, `name[extra]`, comments, `-r other.txt`, `project.optional-dependencies`, `dependencyManagement`, a central `Directory.Packages.props`. A lock file alone is no new package. A file that cannot be read says so, once.
`react-dom` is not a mistake for `react`.

**Done when** each kind of file has a test through `quality_steps.missing_steps`, `reqeusts` is named and `requests` is not, and the function was run over the history of this repository: number of findings, and how many were wrong, in the report.

## N6 — Changed lines without a test

Q5 in the quality plan. **Do.** `src/core/quality/coverage_files.py` reads what is there and is **newer than the changed files**: lcov (`lcov.info`), Cobertura (`coverage.xml`), JaCoCo (`jacoco.xml`), Go (`coverage.out`), `coverage.json`. The answer: lines that were counted and never
reached, for each file. Compare with the lines that this run changed. A step `uncovered`, asked once, with at most five places, those with a condition first (`untried_conditions.py` knows them).

**Traps.** Paths in reports: absolute, relative to another folder, `\` and `/`, a package name instead of a path (JaCoCo). Not found is "no answer", never "not covered". JaCoCo and Cobertura start with a plain `<!DOCTYPE report PUBLIC "..." "...">`: cut that one line out, then read. Anything with `<!ENTITY` or a `[` inside the `DOCTYPE` is refused, as `_read_xml_file` in
`src/core/ci/report_files.py` does it (that function itself refuses every `DOCTYPE`, so do not call it). Files over 20 MB are left. A report that is older than the change says nothing:
no step. Never start a coverage run, never name a percentage.

**Done when** each of the five formats has a small real example in `tests/fixtures/coverage/` and a test through `missing_steps`, and an old report causes no step.

## N7 — Questions and the receipt over ACP

After N2. **Do**

1. The tool `ask_user` publishes `agent.waiting_for_user` (`request_id`, `raw_question`, `choices`) and waits for `user.response` (`request_id`, `answer`, `cancelled`): `src/tools/interaction_tools.py`. With choices: `request_permission` with one option for each choice and "Skip". Without
   choices: the question as a message, then `cancelled: true` at once, so that the run goes on with an assumption; the next prompt of the user is the answer. No forms tonight.
2. The end of a run: the receipt as short text after the answer: Changed, Checked, Not run, Not finished, in the words of the terminal. The same as data in `_meta` of the `PromptResponse` under `codingagent/receipt`, without secrets and without absolute paths outside the project.
3. Context: `schema.UsageUpdate(session_update="usage_update", used=, size=)` after each call of the model, from the same source as `context_in_use()` (`src/core/inference/context_in_use.py`).

**Test** `tests/unit/test_acp_receipt.py`: a run with a failing check says "Not finished" in the text; a question with three choices comes back as the chosen one; closed app: cancelled.

## If there is still time

Read your own work of the night once more as somebody who wants to break it, and write what you found into the report. Do not start anything that is not in this file.
