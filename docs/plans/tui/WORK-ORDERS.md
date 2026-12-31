# Work orders, 2026-12-31

The [TUI plan](PLAN.md) says what and why. This file says where and how, after reading the code. One commit for each ticket. The rules of `AGENTS.md`
hold; `tui/tui_src/ui/app.py` has 799 of 800 lines, so new code goes into modules of its own.

| Order | Ticket | Size | Who | Depends on |
|---|---|---|---|---|
| 1 | TUI-30 One final answer (**done**) | M | Claude | — |
| 2 | TUI-34 `/undo` with files, `/redo` (**done**) | M | Claude | — |
| 3 | TUI-35 Message box (**done**) | M | Claude | — |
| 4 | TUI-19 Install and update (**done**) | M | Claude (`.github/`) | — |
| 5 | SM-1 Fair counting | S | qwen4 ([D1](../night/NIGHT-4.md)) | — |
| 6 | SM-2 Twenty tasks | L | Claude, then the owner's computer | SM-1 |
| 7 | TUI-36 `/diff` as a view | M | anybody | — |
| 8 | TUI-38 `/rules` | M | anybody | review of S9 (done) |
| 9 | TUI-37 Keys, editor, a sign at the end | M | anybody | — |

---

## TUI-30 — One final answer

**Cause.** `accept_or_ask` (`graph/quality_steps.py`) and `build_deferred_rollback_feedback` (`graph/nodes/verification_node.py`) send the model back with a message that only the model sees. The window has already
drawn the text as an answer and hears nothing.

**Do**

1. A new event `AgentGoesOn(reason, detail)`, published at both places. The reason is one of a fixed list of plain sentences for each step (`check`, `tests`, `scenarios`, `proof`, `rules`, `review`, …), not the text for the model.
2. The window folds the text that was written since the last tool call to one line: `↻ Goes on: no test covers the change yet`. A click shows the text. No copy links under it.
3. End card: the outcome with the time, `Changed`, `Failed`, `Not run`. `Reason` only as a plain sentence; a code such as `status=failed` or `deferred` is shown under Details only.

**Traps.** What the checks decide does not change. A text between two tool calls ("First I read the file") is no answer and is not folded. When the model is sent back and then stopped, the last text is shown again. Without streaming there is
nothing to fold, but the line is still there. Text from the model or a file never gets into the reason.

**Test** `tests/e2e/test_tui_one_answer.py`: a scripted model that is sent back twice: one full answer, two lines; after a stop the last text can be read.

## TUI-34 — `/undo` with files, `/redo`

**Cause.** `/undo` calls `undo_last_user_message`, which changes the history only. The copies of the old files are deleted by `commit_step` the moment a run succeeds, so `/revert` finds nothing either.

**Do**

1. `src/core/orchestration/turn_undo.py`: when a step is committed or kept, before the copy is deleted: for each file the bytes before and after, with the rights. In memory, for this window, at most 50 turns and 50 MB.
2. `/undo`: takes the last prompt back, puts its text into the empty message box and returns its files. It says which. `/redo` until the next prompt. No question in between: `/redo` is the way back.
3. A file that is not as the run left it is not touched, and is named. A turn without files says "message only". A run that is going on: refused, with "Esc twice stops it".

**Traps.** New files are deleted, and folders that the run made when they are empty. Deleted files come back with their rights. No link is followed out of the project. A message during the work belongs to the prompt that started the run; `/continue` is a prompt of its own. What a command did outside the copies (packages, git, a database) is not taken back; files of the project that a command changed are named. After a restart only the message can be taken back. Nothing is written to the disk in a private run.

**Test** `tests/unit/test_turn_undo.py` for the files and `tests/e2e/test_tui_undo.py` for the window: change, undo, redo are equal byte for byte; a change by hand stays.

## TUI-35 — The message box

Three parts, each with its own commit.

**a) `@` at once.** `_list_workspace_files` in `components/chat_mixin.py` answers with the top folder until a thread has read the rest, and nothing draws the list again. Start the thread when the window opens; when it is ready and `@…` is still in the
box, draw again. In a git project the list comes from `git ls-files -co --exclude-standard -z` through `trusted_program("git")`; elsewhere `_AT_SKIP_DIRS`, with `.ruff_cache`, `.mypy_cache`, `.pytest_cache`. Order: name begins with the word, word in
the name, word in the path; shorter first; folders with a `/`. Limit 20,000 files. **Test:** `@he` one second after the start; a file that git ignores is not there; a name with a space and with `ü`.

**b) `!command`.** Runs through `Orchestrator.execute_tool({"name": "bash", …})` on a thread, shown as a normal command block. The user typed it, so `record_approved_bash_digest` for exactly this command; deny rules, blocked patterns and the sandbox stay. The
command and at most 4,000 characters of output go to the model with the next prompt, wrapped as output of a tool, not as words of the user. While the agent works: refused with a sentence. `!` alone and `!` in the middle of a text are text.
**Test:** the output is on the screen and in the next request; a blocked command stays blocked; a key in the output is removed.

**c) Pasted text.** From 6 lines or 1,000 characters on the box shows `[Pasted 30 lines #1]`; sent is the whole text. The mark is one unit: backspace removes it whole, a changed mark is plain text. Several marks in one message. The history (arrow up)
has the whole text. **Test:** two pastes with a word between; the model gets all; Windows line ends.

## TUI-19 — Install and update with one line

**What works already:** `uv tool install` from a copy of the repo, and the workflow `release.yml`, which builds and publishes from a tag.

**Do**

1. `install.ps1` and `install.sh` in the root: `uv` if it is missing, from its own official installer; then `uv tool install` of the wheel of the newest release, or of `main` when there is no release yet; then `codingagent --version`. A second start
   updates. No admin rights, no change outside of the user's folder. They say what they are going to do before they do it.
2. `codingagent upgrade` (`src/cli/upgrade_cmd.py`): shows the installed and the newest version, updates through `uv`. Started from a folder with the source: says `git pull`, and changes nothing.
3. A note in the window when a newer release exists: at most once a day, in the background, `api.github.com` only, no data sent, can be switched off (`"update_check": false`), never in a private run. A line under the welcome, no dialog.
4. The workflow adds a file with SHA-256 sums; the scripts compare them.

**Traps.** On Windows a running `codingagent.exe` cannot be replaced: say so, do not leave half an install. `PATH` is new only in a new terminal. PowerShell 5.1 and 7. A proxy. The first release is made by the owner: the tag `v0.1.0`.

**Test:** both scripts in CI on a clean Windows, macOS and Linux with a wheel that was just built; `upgrade` with an invented answer of the server; no request when switched off.

## SM-1 — Fair counting

`scripts/bench_real_issues.py` is not touched (owner). So the counting reads its result files: new `scripts/bench_summary.py FILE...`.

**Do.** For each run: `resolved`, `claimed_success`, `false_success`, `elapsed_s`, `output_tokens`, `model_calls`, `timed_out`, `contaminated`. For each model one table with both agents: solved, claimed but not solved, median time of a solved run, tokens, timeouts,
left out. A tie is a tie. A value that a file does not have is `—`, never 0. `claimed_success` for OpenCode is exit code 0 without a timeout: the table says that this is a different measure. `--split` when the pack has it. Text and `--json`.

**Test** `tests/unit/test_bench_summary_metrics.py` with invented results, and one old real file from `docs/measurements/`.

## SM-2 — Twenty tasks

As in the [task list](../../TASKLIST.md). It needs the internet and two passes for each task, so it goes in three steps: (1) `scripts/verify_instances.py` and its tests with an invented project; (2) a list of about 30 candidates with
project, date, size and the reason, checked on Linux; (3) the owner's computer verifies on Windows, and 16 are drawn with a fixed seed. No agent runs on a candidate. **The list goes to the owner before SM-3.**

## TUI-36 — `/diff` as a view

New `tui/tui_src/ui/screens/changes.py`. **Do.** Left the files with `+` and `−`, right the change, drawn by `_rows` of `components/diff_viewer.py` (numbers, one or two columns). Keys: up and down in the list, `n` and `p` next and previous file, `s` source, `Esc` closes. Sources: this session (from
`turn_undo`, also without git) and everything since the last commit (`git diff HEAD`, and new files). Under 120 columns the list is above.

**Traps.** Binary files and files over 1 MB: a line instead of the text. Only the file that is shown is drawn; 5,000 changed lines open within a second (draw 500, then more while scrolling). Names with spaces and `ü` from git: `-z` and `core.quotepath=off`. No repository: only the session.
**Test** `tests/e2e/test_tui_changes_view.py`: two files with keys only at 80x24 and 155x60; a new, a deleted and a binary file.

## TUI-38 — `/rules`

The product side is done (S9, SEC-5). **Do.** `/rules` opens a screen like `McpScreen`: the rules with `enforced` or `advice`; `a` adds: a sentence, then `propose_rule` (one call of the model, with "asking the model…"), then `shown` with Yes and No; `d` removes; `i` takes over `AGENTS.md`: the rules one by one with a tick, and
**each command as a question of its own, whole** (`import_rules(root, commands=(…))`). In a running task a refused edit gets a button "Allow for this task". Calls only through `_bridge_security.py`. Receipt: the line `rules`.

**Also in the core:** the exception is stored with `_current_task_id`, which is the same for the whole session in the window. It has to hold for one prompt: use the number of the run.

**Test:** `Esc` stores nothing; a command without its own yes is advice; the exception is over with the next prompt; a settings file that cannot be written says so.

## TUI-37 — Keys, own editor, a sign at the end

**Do**

1. `"keys": {"toggle_sidebar": "ctrl+g"}` in the settings of the user; Textual has `App.set_keymap`, the bindings need an `id`. Two actions on one key, an unknown name or a key that the terminal never sends: one line at the start, the old key stays. `Ctrl+C` and `Ctrl+Q` cannot be taken. The line at the
   bottom and `Ctrl+P` (`key_of`) show the new keys.
2. `Home` and `End` in an empty box: first and last message.
3. `/editor` and `Ctrl+X`: the text of the box in the editor of `VISUAL` or `EDITOR`, with `App.suspend()`; on Windows `notepad` when none is set. The file is temporary, only for the user, and is deleted. Not in a private run.
4. A run of more than 20 seconds that ends, or a question that waits, while the window is not in front (`AppBlur`): the bell, and the title of the terminal says `● CodingAgent`. `"bell": false`.
5. The line `↳ 10 in / 10 out` after each call of the model goes: `/status` and the sidebar have the numbers.

**Traps.** Settings of a project cannot set keys or an editor. An editor that fails leaves the text as it was. `EDITOR="code --wait"` has arguments: `shlex`, no shell.
**Test:** a changed key works and is shown; an invented editor changes the text, one that fails does not; the bell comes once.
