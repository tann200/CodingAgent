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
