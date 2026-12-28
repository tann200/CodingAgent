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
