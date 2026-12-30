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
