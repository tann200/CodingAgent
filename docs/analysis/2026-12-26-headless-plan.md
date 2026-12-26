# Headless refactoring plan

Date: 2026-12-26 · Status: **proposal, waiting for the owner**. Tasks: HL-1 to HL-7 in
[TASKLIST](../TASKLIST.md). Related: [app spec](2026-12-26-app-spec.md),
[autonomy design](2026-12-23-autonomy-plugin-architecture.md).

## Goal

CodingAgent runs fully without the TUI: started, watched, answered and stopped by a script, by the ticket
loop, or later by a browser page with story cards. All of them, and the TUI, use one way to run a session.

## What exists

The engine does not depend on the TUI. `codingagent --task` runs one task and can print events as JSON lines.
`codingagent ticket-loop` plans tickets from a goal and starts one run per ticket. This is a good base. **No
rewrite is needed.**

## What is missing

Tested on 2026-12-26 on Linux with a scripted model, except where noted.

| # | Finding | Evidence |
| --- | --- | --- |
| 1 | **Stopping a headless run leaves half-finished changes.** The engine's own stop cleans up, but headless mode never calls it. | After SIGTERM, and after SIGINT followed by a kill, the unverified edit stayed in the file. SIGINT alone had not ended the run after 25 s. The same edit was undone at once when the engine's `cancel_event` was set |
| 2 | **The ticket loop does the same at its time limit** and starts the next attempt on top of the leftovers. | Read in the code: `_kill_process_tree`, then `continue` |
| 3 | **The ticket loop believes the model.** A ticket counts as done when the model ticked it off. The exit code is only logged and the loop does not run the `verify` commands. | A run that exited with 1 and never created the promised file: "all tickets completed", exit code 0 |
| 4 | **Nobody can answer.** Without `--autonomous`, a command approval waited two minutes and then reported "denied by the user". A question was still waiting when the test ended after 100 s; its limit is 5 minutes. | Two test runs |
| 5 | **A program cannot take part.** It can read events but not send an answer, an approval, a note or a stop. Events name the tool, but not the file or command. | `headless_stream.py` |
| 6 | **Two versions of the session code.** Starting a run, choosing the model, autonomy settings and history are written once in `headless_runner.py` and again in the TUI bridge. They already differ: only the TUI reads the autonomy settings from the configuration before each run. | `headless_runner.py`, `_bridge_agent.py` |

## Checking gives quality, undoing gives safety

Undoing edits does not make the work better. It only keeps unchecked changes out of the project. Three separate rules:

1. **Check.** Only the `verify` commands decide whether work is good. The model's word does not count (HL-3).
2. **Keep the project clean.** Work that did not pass never stays in the user's folder. In the user's own folder the
   engine undoes it, as today. For cards the separate copy does this (HL-6).
3. **Never lose work without a word.** A check can be wrong. In benchmark rerun 2, task pytest-15471, a correct fix was
   undone because of tests that had already failed before the change (fixed in FA26-15). So undone work must be easy
   to find, look at and apply again (HL-7).

Today rule 3 is half built. A rollback writes the undone version of a file to `.codingAgent/snapshots/backups/`, but
nothing else in the program uses that copy: no message, no command and not the next attempt. Files that the agent
created are deleted without any copy.

## Target

```text
codingagent --task ──────┐
ticket loop ─► worker ───┤
browser (later) ► worker ┼──► AgentSession ──► Orchestrator (unchanged)
TUI screens ─► bridge ───┘         │
                                   └──► run journal (FA26-21)
```

- **`AgentSession`** (`src/session/agent_session.py`): `send`, `stop`, `answer`, `decide`, `set_model`, `resume`,
  `undo` and a stream of events. It knows nothing about screens, terminals or HTTP.
- **Worker** (`codingagent worker`): one `AgentSession` in its own process. Commands come in and events go out as
  JSON lines. It opens no network port.
- **TUI bridge:** keeps only the translation of events into screen messages.

One process per session stays, because autonomy flags and the active provider are shared by the whole
process.

## Steps

Each step is useful alone and leaves everything working.

| Step | Result | Size |
| --- | --- | --- |
| HL-1 | A stopped run cleans up, also in the ticket loop | small |
| HL-2 | A run without a listener never waits for an answer and says the true reason | small |
| HL-3 | The ticket loop checks the work itself | small |
| HL-4 | `AgentSession`: first the headless mode uses it, then the TUI | large, three commits |
| HL-5 | The worker, with two-way messages | medium |
| HL-6 | Story cards from the command line. Each card works in its own copy of the project and waits for review | large, three commits |
| HL-7 | Undone work can be shown and applied again, and the next attempt knows about it | small |

**Order:** baseline benchmark → HL-1, HL-2, HL-3, HL-7 → FA26-21 (journal) → HL-4 → HL-5 → finish the TUI → HL-6 →
browser, if still wanted. HL-1 to HL-3 and HL-7 improve what exists and do not depend on the rest. HL-4 comes before
finishing the TUI, so that new TUI features are not written into code that will move.

**Why after the benchmark:** HL-1 changes what remains in a workspace when a run reaches the time limit. The
baseline has to be measured before that.

## Story cards

A card is a ticket that already exists in `.codingAgent/todo.json`: description, acceptance criteria, `verify`
commands, deliverables, dependencies. A second store is not needed.

| Column | Meaning |
| --- | --- |
| To do | Waiting, or waiting for another card |
| Running | A worker has it |
| Needs you | Blocked: what is missing, and what was tried |
| Review | `verify` commands passed, run by the loop and not by the model. The owner looks at the changes |
| Done | Accepted, and the changes are in the project |

**Each card has its own copy.** A card runs in a separate git worktree on its own branch. A failed card cannot damage
the project or the next card. The existing `--parallel` option already creates such copies.

**Review is on by default.** The owner accepts, sends back with a comment, or rejects. `--no-review` accepts every
card that passed its checks, for fully unattended work. A card without `verify` commands always waits for review.

**Cards that depend on each other:** with review on, the next card waits until the first is accepted. With
`--no-review`, the chain runs through.

- Questions belong **before** the start (AU-10). During a run the agent writes down an assumption and continues.
- One card runs at a time by default, because the local model server handles one request at a time. The separate
  copies are for safety, not for speed.
- A browser page later shows the same cards and sends the same commands to the same worker. It adds a server
  and a page, no new logic.

## Effect on other plans

- The [app spec](2026-12-26-app-spec.md): HL-4 replaces APP-1 and HL-5 replaces APP-2. The board comes back into
  the spec as a view of the cards, after chat.
- CP-1 to CP-3 (sidecar) are not needed any more, if the owner approves this plan.
- AU-6 keeps the evidence reports. Its most urgent part moves to HL-3.
- AU-1 to AU-4 (ticketing as a plugin) do not block anything here. Decide after HL-6 whether they are still wanted.

## What does not change

Prompts, tools, settlement and rollback rules (HL-7 only shows what a rollback already saves), approval rules, and the current options and output formats of
`codingagent --task`. New fields may be added to the JSON events; existing ones stay.

## Risks

| Risk | Answer |
| --- | --- |
| HL-4 changes behaviour without anyone noticing | Before moving code, record the tool calls, files and receipts of scripted tasks. They must stay equal |
| Stopping works differently on Windows | A stop message on stdin is the main way. Signals are only for Ctrl+C. Test on the owner's PC |
| A run is killed hard, for example by a power cut | The next start finds the unfinished run and restores its files before new work begins. If it cannot, it stops and says which files |
| A separate copy has no `.venv` and no uncommitted files | Checks must use the project's existing environment, and must test the copy, not the original. If the project has uncommitted changes, say so and ask before the first card |
| A project without git | No separate copy possible. Run one card at a time in the folder, with the engine's rollback, and say so |
| The module size limit (`headless_runner.py`: 609 lines) | HL-4 makes the file smaller. Do not raise the limit |
