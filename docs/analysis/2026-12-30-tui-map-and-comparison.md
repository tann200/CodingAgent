# The screens of OpenCode and CodingAgent: map and comparison

2026-12-30. Tickets: TUI-29 to TUI-37 in the [task list](../TASKLIST.md), described in the [TUI plan](../plans/tui/PLAN.md).

## How it was compared

- OpenCode 1.19.6 and CodingAgent (`review/night`, 2ab86ff), each in a real terminal, on the same small project.
- Both talked to the same scripted server, so the model says and does the same: read, search, edit, run a script with
  60 lines of output, run a check that fails, read a file that does not exist, answer.
- Sizes 80x24, 120x40 and 170x60. After the task: lists, search, sessions, undo, paste, a message during the work.
- The functions come from the source of both, the behavior from the screen.

Not judged: speed of the task (OpenCode waited for an address that is blocked where this ran), Windows consoles, the
quality of answers (the model was a script). "Source" below means: read, not tried.

## The short answer

CodingAgent has most functions, and some that OpenCode lacks. What makes it feel unfinished:

1. **It loses a message.** Text sent while the agent works is marked `INJECTING`. When the run ends before the next
   call of the model, the text never reaches the model, and the next prompt deletes it. OpenCode answers it afterwards.
2. **It says the same thing several times**, where OpenCode says it once.
3. **Three everyday things work differently than expected:** `Ctrl+P`, `/undo` and `@`.

## One task, line by line

| Moment | OpenCode | CodingAgent | Better |
|---|---|---|---|
| Start until the box is ready | about 5 s | 1.0 to 1.4 s | CodingAgent |
| First request | about 8,200 tokens | about 3,700 tokens | CodingAgent |
| Thinking | one line: `+ Thought: 561ms` | a row of its own with empty lines, starts with the text of the thought | OpenCode |
| Read, search | `✱ Grep "greet" (3 matches)` | the same line without the number | OpenCode |
| A read that failed | red, a click shows the error | looks like one that worked | OpenCode |
| Question before a command | `$ python3 say.py` | `command="python3 say.py" description="…"` | OpenCode |
| After the yes | the command once | a line "Allowed: bash command=…" and then the command again | OpenCode |
| Output of a command | 10 lines, click for the rest | 3 lines, click for the rest | equal |
| Change of a file | line numbers and the change | a header (`DIFF`, `OLD`, `NEW`), `@@ -1,2 +1,2 @@`, no line numbers | OpenCode |
| What is allowed for the session | a list of patterns to confirm | says which kind of command is covered | equal |
| A check sends the model back | has no such checks | each try looks like a final answer, no line says why the work goes on | improve |
| End | `▣ Build · model · 1m 46s` | done or not, what changed, what was checked, what was not | CodingAgent, but long |
| Sidebar | only wider than 120 columns: title, context, to-do, files with +/− | from 110 columns: also queue 0, approvals, tokens in and out | OpenCode |
| Context | once | in the sidebar and under the box | OpenCode |

## Using it

| Action | OpenCode | CodingAgent | Ticket |
|---|---|---|---|
| Send a message during the work | shown, answered in turn | can be lost | TUI-29 |
| `Ctrl+P` | its own commands in groups, with their keys | first "Keys, Maximize, Quit, Screenshot, Theme"; "model" lists models of services that were never set up | TUI-32 |
| `/undo` | takes back the message **and** the files, `/redo` returns them | removes the message only, the file stays changed; "cannot be undone"; no `/redo` | TUI-34 |
| `@he` | files and folders, best match first | the first time after the start nothing, because only the top folder is known; later also files of `.ruff_cache` | TUI-35 |
| `!ls` | runs it, shows the output | goes to the model as a prompt | TUI-35 |
| Paste 30 lines | `[Pasted ~30 lines]` | fills the box | TUI-35 |
| `/diff` | a view with file tree, jump between changes, "seen" marks | raw text in the conversation | TUI-36 |
| `/` | list, letters filter | list, letters filter, but seven second names (`/reset`, `/exit`, `/models` …) take room | TUI-32 |
| `/help` | one sentence that points to `Ctrl+P` | a complete list in groups | CodingAgent is better |
| Page up and down | yes | yes | — |

## Map of the functions

**Both:** new, list, search, rename, fork, delete, export sessions; timeline; status; compact; model and provider list; themes;
skills; MCP servers; plan and build mode; to-do list; sidebar on and off; thoughts on and off; reasoning level; history of
prompts; `/` and `@`; copy an answer; stop with `Esc` twice; approve once, for the session, or not; server address by hand.

**Only OpenCode** (source, unless tried above)

| Area | Functions | Take it? |
|---|---|---|
| Undo | message and files together, redo | yes, TUI-34 |
| Changes | viewer with tree, one or two columns, source: working tree, main, last turn | yes, small, TUI-36 |
| Message box | `!` command, short form for pasted text, editor of the user (`/editor`), put a draft aside | first three yes, TUI-35 and TUI-37 |
| Keys | 164 actions with keys that can be changed, leader key `Ctrl+X`, first and last message | changeable keys, first and last: TUI-37 |
| Attention | message of the system when it is finished or asks | yes, TUI-37 |
| Models | favorites, last used with `F2`, variants with `Ctrl+T` | later: two models do not need it |
| Sessions | pin, numbers 1 to 9, title written by the model | later |
| Agents | list and change of agents, sessions of subagents, background | no: CodingAgent has other subagents |
| Refusal | "no" with a sentence for the model | yes, TUI-33 |
| Rest | workspaces, organization, share by link, plugins, hints on the start screen | no |

**Only CodingAgent**

| Function | Why it stays |
|---|---|
| Turbo (`Ctrl+T`), and a yes for a kind of command | fewer questions, with the limits named |
| Receipt: changed, checked, not run | the main reason to use it with small models |
| `/unfinished`, `/continue`, undo after a killed run | work is not lost |
| Finds the server, `/setup`, `/doctor` | no file to edit before the first start |
| Context with its source | it is clear whose limit it is |
| `/security`, `/worktree`, `/revert`, `/project`, `/queue`, `/fast` | stay, but not all need a place in the first eight lines |

## What to do, in this order

| Ticket | What | Size |
|---|---|---|
| TUI-29 | A message during the work is never lost | S |
| TUI-30 | One final answer; a line says why the work goes on; a short end | M |
| TUI-31 | A check whose program the sandbox cannot see is "not run", not "failed" (Linux) | S |
| TUI-32 | `Ctrl+P` and `/`: our commands with their keys, only models that are set up | S |
| TUI-33 | Everything once: question, thoughts, tool lines, change, sidebar | M |
| TUI-34 | `/undo` takes the files back too, `/redo` | M |
| TUI-35 | Message box: `@` at once and without caches, `!`, pasted text | M |
| TUI-36 | `/diff` as a view | M |
| TUI-37 | Keys that can be changed, own editor, message when finished | M |

About TUI-31: `ruff` was installed, but in a folder that the sandbox does not show. The check ended with "No such file
or directory", counted as failed, and the model was sent back twice for work that was correct: 10 to 11 calls instead
of 7. macOS already has a rule for this case, Linux does not.
