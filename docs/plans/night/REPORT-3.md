# Night 3 report

Night shift on `feat/night-3`, tickets N1–N7 of `docs/plans/night/NIGHT-3.md`.
One entry per ticket, at most one page. Pushed after every ticket.

## N1 — `codingagent acp`: talk (APP-1) — DONE

**Done.** `codingagent acp` speaks the ACP protocol over the taken-over stdio.
A client starts `python -m src.main acp` as a program; `CodingAgentServer`
answers `initialize` / `new_session` / `prompt` / `cancel`. One window, one
project, one orchestrator. Commit `4016fa4c`, pushed to `origin/feat/night-3`.

**Proof.**
- `tests/unit/test_acp_talk.py` (15 cases: the seven named, five real-user
  inputs, three in-process boundary/trap), plus `test_acp_stdio.py`,
  `test_headless_streaming.py`, `test_module_sizes.py`, `test_dead_code.py`,
  `test_documentation_and_ci_contracts.py`: `67 passed in 56.82s`.
- `scripts/gates.py lint` → `all gates passed`; `scripts/gates.py types` →
  `all gates passed`.
- Done-when met: `tests/unit/test_dead_code.py` no longer names `src.acp_server`
  (both baseline entries removed; the modules are statically reachable).

**Decisions taken and written down (not guesses).**
- "Other kinds of blocks get a short answer in words, no error": text blocks
  are newline-joined; if any non-text block is present the run is not started
  and a canned in-words answer is sent; if text is present the run proceeds.
- An `_emit` on the loop thread is scheduled (`ensure_future`) and drained
  before `prompt` returns; from the worker thread it blocks on
  `run_coroutine_threadsafe(...).result(30)`. Blocking the loop on `.result()`
  would deadlock — found by the in-process exception test, fixed before commit.
- `run_agent(cast(Agent, server), ...)` bridges the structural-typing gap: the
  server implements the part of the `Agent` protocol N1 uses.
- `--workdir` is the fallback folder for a session that names none.
- The tool test prints with `bash echo hello` under `--trusted`: `echo` is a
  safe command, so the DANGER gate never fires (no N1 approval UI to hang on).

**Open.** None for N1. One note for the record: the app-closed-mid-run test
closes the client's stdin pipe, because that EOF is the "app gone" signal —
acp 1.2.0's `MessageSender.close()` only sets a flag and does not close the
pipe, so `conn.close()` alone would never wake the agent.

## N2 — tools, changes and approvals over ACP — DONE

**Done.** Every tool call reaches the app as a `tool_call` /
`tool_call_update` card with a readable title, bounded output, and a diff for
edits and deletes; every gate becomes a real permission question (once /
session / no), with the digest always going back. Session modes
build/plan/turbo; an untrusted folder is asked once on the first prompt.
Commit `edd18123`, pushed to `origin/feat/night-3`. Done-when met:
`tests/unit/test_acp_approvals.py` passes.

**Proof.**
- `python -m pytest tests/unit/test_acp_approvals.py` → `12 passed in
  47.55s` (the ticket's named cases plus five real-user inputs of my own).
- Regression, the N1 changed area: `tests/unit/test_acp_talk.py` →
  `15 passed in 45.82s`.
- `scripts/gates.py lint` → `all gates passed`; `scripts/gates.py types` →
  `all gates passed`; `test_module_sizes.py test_dead_code.py
  test_documentation_and_ci_contracts.py` → `38 passed in 7.28s`.

**Decisions taken and written down (not guesses).**
- `ToolCallProgress` is the wire shape of an update: the plain
  `ToolCallUpdate` carries no `sessionUpdate` tag, and without it the client
  cannot route the notification (found by the diff test failing on the wire,
  fixed before commit). Update content blocks must be wrapped in
  `ContentToolCallContent(type="content", ...)` — bare text blocks fail the
  discriminated union.
- A bash gate attaches to the in-progress bash call (command match, with the
  200-char `ToolExecuteStart` truncation handled by prefix match), so the app
  sees one card, not two; a bash denial is silent because the bash tool
  returns and its finish event closes the call.
- A session yes records its coverage (`allow_for_session`) BEFORE the grant
  is published — the spec reverses the TUI's order; the spec wins.
- The trust question is asked once on the first prompt when `--trusted` is
  absent; yes makes the server and the orchestrator trusted, no works on and
  is never asked again. A client without a `request_permission` handler gets
  method-not-found from the router, treated as no — N1's image test stays
  green.
- `new_session` resets the mode to build and forgets session approvals;
  plan makes the next run use the strategic prompt (exactly the TUI path);
  turbo turns answers off; an unknown mode is a `RequestError`.
- Tool logic lives in `src/acp_server/tool_events.py`, split out of
  `agent.py` to keep it inside the 800-LOC limit (new monoliths forbidden).
- The diff's `old_text` is the rollback snapshot's pre-image, so Windows
  CRLF on disk is preserved verbatim; the test writes exact bytes to assert
  it.

**Open.** None for N2.
