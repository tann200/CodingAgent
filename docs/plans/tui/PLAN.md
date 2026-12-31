# TUI: small tickets

Each ticket stands alone; do them in this order. The rules of [AGENTS.md](../../../AGENTS.md) hold.

- Files in `tui/tui_src/ui` do not import `src.core` or `src.tools`. Only the `_bridge_*.py` files may
  (`tests/unit/test_tui_boundary_guard.py`).
- Use the widgets and styles that exist. No new colors, no new packages, no new layout.
- Tests drive the real app with `run_test`, as `tests/e2e/test_tui_unfinished.py` does, and wait with `_wait_until`.
- Check new text at 80x24 and at 155x60: nothing is cut off or covers something else.
- Do not edit `docs/TASKLIST.md`.

## TUI-1 — Show that the change is being reviewed

Size S. After the last edit the reviewer thinks for 10 to 45 seconds. The TUI shows nothing in that time and looks
frozen.

**Files:** `src/core/orchestration/graph/reviewer.py`, `src/core/orchestration/graph/second_opinion.py`,
`tui/tui_src/ui/_bridge_subscriptions.py`, `tui/tui_src/ui/_bridge_agent.py`

**Do**

1. Publish the event `AgentStatus` that exists (`src/core/messaging/event_types.py`): `status="working"`,
   `node="reviewer"`, `task="Reviewing the change"` before the call of the reviewer, `"Comparing both versions"` before a
   second opinion. Afterwards the same event with the result in plain words: `"Review: no problems"`,
   `"Review: 2 points to check"`, `"No review this time"`.
2. The TUI shows the text in the status line that exists (`#sb_status`), without a pop-up. The next status replaces it.

**Traps**

- An error while publishing never stops the review or the run. A run without an event bus works as before.
- Nothing of the task, the code or the answer of the reviewer goes into the event.
- The frontier loop publishes `AgentStatus` too, with the text of the task. Show only events with `node="reviewer"`.

**Done when**

- Both texts are published in the right order, also when the review fails with an exception.
- The TUI shows the text while the call runs and does not keep it after the run.

**Test:** `tests/unit/test_review_is_announced.py`, `tests/e2e/test_tui_review_status.py`

## TUI-2 — FA26-24: tests that fail only under load

Size S. The whole ticket is in [docs/TASKLIST.md](../../TASKLIST.md), section "FA26-24". Follow its traps. This ticket
may edit the three tests that it names, and only the way they wait.

## TUI-3 — Start with a model that the server has

Size M. The TUI starts with its saved model. When another one is loaded on the local server, the first request fails.

**Files:** `src/core/inference/served_model.py`, `tui/tui_src/ui/_bridge_provider_services.py`,
`tui/tui_src/ui/_bridge_subscriptions.py`

**Do**

1. Reuse `served_model.choose`; do not write a second set of rules.
2. After the start, off the UI thread, ask the active local server for its models. The saved model is there: nothing happens.
3. It is not there and the server has exactly one: use that one for this session and say so in one notification.
   The saved choice stays as it is.
4. It is not there and the server has several: change nothing, and say in one notification to choose with `/model`.

**Traps**

- No answer, an empty list or a server on the internet: no message and no change.
- The user may have chosen a model while the question was running. Then the answer is thrown away.
- A task that runs already keeps its model.

**Done when**

- Each of the cases above has a test with a fake server.
- The start is not slower: the window appears before the server answers.

**Test:** `tests/e2e/test_tui_served_model.py`

## TUI-7 — Settings, providers and models work

Size L, in three commits. Today a user cannot add a provider, and `/model` prints every model into the chat.

**Files:** `tui/tui_src/ui/features/settings/screen.py`, `tui/tui_src/ui/_bridge_provider_services.py`,
`tui/tui_src/ui/_slash_model_commands_mixin.py`

**Do**

1. Add a provider: name, address, key if it needs one. "Test" asks the server for its models and shows the answer in words.
   Edit and remove only providers that the user added.
2. `F2`, `/model` and `/provider` without a word open one list with search. The model that the server has loaded is on top;
   providers without key or connection are at the end and say why.
3. Go through every option: change, save, restart, and see that it works, not only that it is stored. An option without
   effect is removed. `context_window` shows the size of the server, and a smaller number only as a limit.

**Traps:** the screen has 765 of 800 lines; providers go into a file of their own. A failed save keeps what was typed.

**Done when** a new user connects a server at another address and runs a task without editing a file.

**Test:** `tests/e2e/test_tui_providers.py`, `tests/e2e/test_tui_every_option.py`

## TUI-8 — API keys are stored safely

Size M, **review**. Keys are in the preferences of the user, readable only for the owner on Linux and macOS, but as plain text.

**Files:** `src/core/user_prefs.py`, `src/core/security/key_store.py`

**Do:** on Windows encrypt with the account of the user (DPAPI, no new package). Keys that exist are changed at the next
save. Environment variables still win. Remove a key in the settings.

**Traps:** a key that cannot be decrypted, such as after a copy to another computer, counts as missing and says so; it is
never deleted. No key in the project folder, a log, an export, an error text or the settings file of the TUI.

**Done when** the text of a key is in no file after saving on Windows, and the search over all written files proves it.

**Test:** `tests/unit/test_key_store.py`; the part for Windows runs on the PC of the owner.

## TUI-9 — Plan mode writes plan documents

Size S. **Files:** `src/core/orchestration/graph/runtime_policy.py`, `src/core/orchestration/pipeline/permissions.py`

**Do:** in plan mode the model may write Markdown files in `docs/plans/` or the folder that the user names, and nothing
else. "Build this plan" changes to build mode and starts with that file.

**Traps:** the path is checked after links are followed. No commands.

**Test:** `tests/unit/test_plan_mode_documents.py`

**Delivered 2026-12-31 (`4c9315ff`), link-following check 2027-01-01:** the rule sits in
`src/core/orchestration/plan_mode.py` and both gates (the loop gate and the pipeline gate)
take it from there — a write whose path is a markdown file under a `plans` directory is not
held back; bash, git and every other path stay blocked pending approval. The path is checked
after links are followed: a link out of a `plans` directory cannot hide a file that is not a
plan document, and a path that cannot be resolved fails closed. Tests:
`tests/unit/test_plan_mode_writes.py` (the card's name above was never used). Open, narrower
than the card: the folder is not a user setting — any directory named `plans` qualifies, and
only that; and plan approval continues the run in build mode, but nothing seeds the work from
the plan file itself.

## TUI-10 — A test suite that works as a user does

Size M. Today many tests set the inner state first, and so nobody saw that a fresh start could not edit.

**Do:** journeys with only keys and a fake server, from the first start: connect, first task with an edit, approve and refuse,
stop, go on, plan and build, open an old conversation, change the model, close. Each at 80x24 and 155x60. The tests that fail
now and then get a real cause or are replaced. Tests that prove the same as a journey are removed, with a list for review.

**Test:** `tests/e2e/test_tui_first_day.py`

## TUI-21 — One place for an approval

Done 2026-12-30.

Size S. **Files:** `_app_message_handlers_mixin.py`, `components/approval_bar.py`, `approval_ui.py`

**Do:** the question and its buttons only above the message box. In the conversation one line after the answer: what was asked, and allowed or denied.

**Traps:** the buttons in the conversation have tests (`test_tui_approval_ui.py`, `test_tui_contracts.py`, `test_tui_system_e2e.py`): they pin what the owner
replaces here, so change them and say so in the report. Several questions at once, "Allow Always", an answer by mouse, and the end of a run while a question is open.

**Test:** a journey at 80x24 and 155x60: each question is on the screen exactly once.

## TUI-22 — `/` shows the commands

Done 2026-12-30.

Size M. **Files:** `components/chat_input.py`, `components/chat_mixin.py`, `components/file_picker` (the list for `@` files is the model)

**Do:** `/` opens a list above the message box with name and explanation (`chat_input.py` has both). Letters filter, up and down choose, `Enter` or `Tab` takes it, `Esc` closes.

**Traps:** a path such as `/home/me/file` or a message that starts with `/` is still sent. An `Enter` after a complete command runs it at once, not after a second one. At
most eight lines on 80x24. An invisible list once caught the keys: when nothing shows, nothing catches.

**Test:** a journey with keys only, at both sizes.

## TUI-23 — One number for the context

Done 2026-12-30.

Size S. **Do:** sidebar, line under the message box, settings and `codingagent status` take the size from one function: the limit of the user for this model, else what the
server says, else the default; and show which of the three it is.

**Test:** all places agree after the start, after a change of model and after a change of the limit.

# After the comparison with OpenCode (2026-12-30)

Evidence and screens in words: [comparison](../../analysis/2026-12-30-tui-map-and-comparison.md). Each ticket starts with its failing test.

## TUI-29 — A message during the work is never lost

Size S. **Files:** `_bridge_agent.py` (`send_prompt`, `pop_pending_injections`, the end of the run), `_app_message_handlers_mixin.py`

**Cause:** the text waits in `_pending_injections` and is read only before a call of the model. If the run ends first it stays there, and the next `send_prompt` clears the list.

**Do:** what is left when the run ends becomes the next prompt by itself, several texts together in their order. The label says "waits" and goes away when the model has the text.

**Traps:** after `Esc` twice nothing starts by itself: the text goes back into the message box. The list also carries refusals of the approval gate
(`orchestrator_event_subscriptions.py`): those are not prompts and still end with the run. No start after the program closes. Use the queue that exists (`_queued_messages`), not a second one.

**Test:** a scripted model that answers with one call; a message during this call is in the next request, once. The same with stop: it is in the box and in no request.

## TUI-30 — One final answer

Size M. **Do:** a try that a check sent back is folded to one line, with the reason in plain words: "Goes on: the linter found 1 problem in src/hello.py". Only the last answer is
shown in full. The end is one line (done or not, time) and one with what changed and what was not checked; the rest is under Details. No internal words ("status=failed", "deferred").

**Traps:** what the checks decide does not change. The last answer after the limit of tries is shown, together with "Not finished".

**Test:** a scripted model that is sent back twice: one full answer on the screen, two lines with reasons.

## TUI-31 — A program that the sandbox cannot see

Size S. **Files:** `src/tools/sandbox.py`, `src/core/orchestration/graph/nodes/verification_helpers.py`, `src/tools/verification_tools.py`

**Do:** `bwrap: execvp <program>: No such file or directory` becomes return code 127, as macOS has it. A check that ends with 127 because of this is "not run", with the name of the program.

**Traps:** never run the program outside the sandbox instead. A script of the project that itself returns 127 stays a failure. "Not run" must not count as passed.

**Test:** `ruff` in a folder outside the sandbox: not failed, not passed, the model is not sent back.

## TUI-32 — `Ctrl+P` and `/`

Size S. **Files:** `palette_provider.py`, `components/chat_input.py`

**Do:** without a search: Session, Work, Model, View, Setup, each with its key. The commands of Textual (Screenshot, Maximize, Keys) only when searched for. Themes and models as one
entry each that opens its list; models only of providers that are set up. `/` shows no second names, but they still work when typed.

**Test:** the first ten entries; the search for "model" with one provider shows no other provider.

## TUI-33 — Everything once

Size M. **Do**

1. Question: `$ command`, the description under it in grey. After a yes no line of its own: the command is shown by its result. After a no one line, with an optional sentence for the model.
2. Thoughts: one line with the time, a click opens it, no empty lines around it.
3. Tool lines: number of matches for a search; a failed call in red, a click shows the error.
4. Change: line numbers, no `DIFF`/`OLD`/`NEW` header, one column under 120 columns.
5. Sidebar by itself only from 120 columns: title, context, to-do, files with + and −. Counts of zero, open approvals and tokens in and out are not shown there; `/status` has them.
6. The context is shown under the box when the sidebar is closed, else in the sidebar.

**Traps:** changes what TUI-21 and TUI-23 pinned: adapt those tests and say so in the report. Color is never the only sign: a failed call also has a word or a mark.

**Test:** the task of the comparison at 80x24 and 120x40: each command and the context are on the screen once.

## TUI-34 — `/undo` with files, and `/redo`

Size M. **Do:** `/undo` takes back the last prompt, puts its text into the message box and returns the files of that turn from the snapshots that exist (`/revert`). It names the files. `/redo` until the next prompt.

**Traps:** a file that was changed by someone else since then is not overwritten: name it and leave it. What commands changed outside the snapshots is said plainly. Not while the agent works.

**Test:** change, undo, redo: the file is equal byte for byte; a change by hand in between stays.

## TUI-35 — The message box

Size M. **Files:** `components/chat_mixin.py`, `components/chat_input.py`

**Do:** `@` reads the files at the start in the background and updates the open list when they arrive; it leaves out what git ignores and shows the best match on the name first, folders too.
`!command` runs in the project and shows the output; the model gets it with the next prompt. Pasted text over 5 lines is shown as `[Pasted 30 lines]` and sent in full.

**Traps:** `!` goes through `Orchestrator.execute_tool()` with the sandbox and the redaction; the user typed it, so there is no question, but deny rules hold. Not while the agent works.

**Test:** `@he` right after the start finds `src/hello.py`; `.ruff_cache` is never in the list; the model gets all 30 lines.

## TUI-36 — `/diff` as a view

Size M. **Do:** a screen: files with + and − on the left, the change on the right; `n`/`p` next and previous file, `Esc` closes. Source: this session, or everything since the last commit. Under 120 columns the list is above.

**Test:** two files, keys only, 80x24 and 155x60; a file with 5,000 changed lines opens within a second.

## TUI-37 — Keys, editor, a sign when it is finished

Size M. **Do:** `keys` in the settings changes a key (name of the action: key); two actions on one key are named at the start. `Home` and `End` in an empty box go to the first and last message.
`/editor` opens the editor from `VISUAL` or `EDITOR`. When a run of more than 20 seconds ends or a question waits and the window is not in front: the bell of the terminal, can be switched off.

**Traps:** a project cannot set keys or an editor, only the user can. `Ctrl+C` and `Ctrl+Q` always work.

**Test:** a changed key works and is shown in the line at the bottom and in `Ctrl+P`.
