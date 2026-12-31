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

## N3 — Why settling a failed edit took 15 seconds — DONE

**Done.** Measured, not guessed: `cProfile` over the same steps as
`test_failed_edit_receipt_matches_disk` without the window
(`python -m src.main`-style run: same workspace, same scripted model, same
rollback patch, same `run_agent_once`). Both e2e cases pass before and
after; the repair is the one plain-waste part below. Commit `c39cc049`,
pushed. Done-when met: the table is here.

**Where the seconds went** (windowless run, 13.78s wall; ten largest parts,
cProfile cumulative — items 1–7 are the same subprocess wait seen at
different depths, which is the point):

| # | Part | Calls | Cumulative |
|---|------|-------|------------|
| 1 | `subprocess.communicate` (pytest waits) | 16 | 11.99s |
| 2 | `_thread.lock.acquire` (the same wait) | 249 | 11.96s |
| 3 | `verification_node` — the same check re-run per recovery round | 3 | 11.84s |
| 4 | `preexisting_failures.run_targeted_tests` | 3 | 11.61s |
| 5 | `_run_subprocess` via `with_a_look` (12 pytest launches) | 12 | 11.71s |
| 6 | `preexisting_failures._run` (now-run + before-run) | 6 | 7.91s |
| 7 | `_old_failures` — comparison recomputed, journal unchanged | 3 | 7.93s |
| 8 | `verification_tools.run_tests` — the same pytest, every round | 3 | 3.68s |
| 9 | `discover_skills` (skill scan per turn) | 10 | 0.65s |
| 10 | yaml `safe_load` ×411 (skill frontmatter) | 411 | 0.51s |

The receipt itself said it: `last_edit_to_flush_ms 12550`,
`verification_ms 3902`, model calls 2.86ms total, settlement 0.03ms.
Python start is **not** the cause: `python -c pass` is 0.05s here; the
~1.2s per subprocess is pytest importing and collecting in the workspace.
The window adds ~2.3s on top (16.13s vs 13.78s).

**The repair (the largest, plain waste).** The verification node runs three
times (one per recovery round) and each time re-ran the targeted tests and
the pre-edit comparison although no file had changed — the same check twice.
`run_targeted_tests` now answers the expensive pair from a per-run cache
keyed on content hashes of every workspace file, the journal, the task and
the modified sets; the decision is made on every call, and a changed file
changes the key, so the cache never answers for a file that moved (the
ticket's one forbidden cache). Without an orchestrator there is no cache.
Tests: `tests/unit/test_targeted_tests_cache.py` (4 cases: the cache hits
once, a changed file re-runs, a different task re-runs, no orchestrator
never caches) — red first for the right reason, then green.

**Proof.**
- `tests/unit/test_targeted_tests_cache.py` → `4 passed in 21.03s`.
- Changed area: `test_preexisting_test_failures.py test_unfinished_work.py`
  → `40 passed in 41.89s` (the decisions stay the same).
- The ticket's own journey: `test_failed_edit_receipt_matches_disk` both
  cases → `2 passed in 16.38s`, down from `32.06s` (16.13→8.06,
  15.10→7.42). Windowless run: 13.78s → 6.03s; receipt
  `verification_ms` 3902 → 83.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts → `38 passed`.

**Open.** None. One note: the remaining ~6s windowless is the first
verification (3 pytest launches, ~3.9s) plus graph overhead — it is real
work, not waste; making it cheaper would mean fewer or faster checks, and
fewer checks is not allowed.

## N4 — Two holes in the tool tables — DONE

**Done.** Commit `bdfed996`, pushed.

**TG-1.** `git_commit(add_all=True)` ran a plain `git add -A`, which swept
`.codingAgent/` into the commit. It now stages with
`git add -A -- . ":(exclude)<folder>"`, where `<folder>` is the real
configured name read through `agent_context_path` (not hardcoded):
verified with the folder below the root (`state/agent`) and with a space
in the name (`my agent dir`) against real git in `tmp_path`. A file there
the user committed before stays as it is — tracked, and its change stays
unstaged. When nothing outside the folder changed, the answer is
`no_change` (checked via `git diff --cached --name-only`, which works on
an unborn HEAD) and no empty commit is made. One consequence beyond the
ticket, written down: the secret pre-check now skips paths inside the
agent folder, because those paths can no longer be staged — "would stage
protected secret path" would be a lie for them. A secret at the root
(`.env`) still refuses.

**TG-2.** First checked whether the two tools still count as writing —
they do not: `security_scan` runs the static scanner (no writes anywhere);
`check_background_task` only polls process state and reaps its own
bookkeeping (temp `.sb` file, Windows job object — never the workspace);
`test_report` reads CI reports and its Jenkins cache goes to the data
directory (`%LOCALAPPDATA%/CodingAgent`), outside the project. All three
are now `READ_ONLY`, so read-only (plan) mode no longer blocks them —
that was the effect of the hole: the default level is `WORKSPACE_WRITE`.

**What the comparison finds besides the ticket's two.** `test_report` —
a third registered tool with no row. It is plainly reading, so it got a
row. The other direction (table names with no registered tool) is not a
hole: the table carries legacy and alias names (`read_file_chunk`,
`bash_readonly`, …) that discovery does not register; the ticket's test
direction is registered → row, and that is what `test_tool_permission_
table_coverage.py` checks — a new tool without a row fails with its name.

**Proof.**
- N4 tests, test-first: `10 failed, 1 passed` (the one pass is the
  root-secret refusal, which must hold before and after), then
  `11 passed` after the fix. The coverage test failed with
  `['check_background_task', 'security_scan', 'test_report']`.
- Changed area (+ `test_git_folder_stays`, `test_audit_phase1_residual`,
  `test_mutating_tool_guardrails`, `test_network_tool_permissions`,
  `test_output_reducers_and_read_guard`): `45 passed, 3 skipped` — the
  3 are the pre-existing `skipif` "needs bwrap" in `test_git_folder_stays`.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts → `38 passed`.

**Open.** None.

## N5 — New packages, looked at without network — DONE

**Done.** Commit `4939b9b5`, pushed to `origin/feat/night-3`.
`src/core/quality/new_packages.py`: pure `added_packages(name, before, after)`
for package.json, requirements*.txt, pyproject.toml, pom.xml,
build.gradle(.kts), *.csproj, go.mod, Cargo.toml; a changed version is not a
new package; a lock file alone is no finding. The `packages` step
(`quality_steps.py`, asked once, a fact — no model) names each new package
and what to look at: one letter from a known name (Damerau-Levenshtein 1
against `src/config/quality/known_packages.json`, 852 sure names across npm,
PyPI, NuGet, Maven, crates), a missing/`*`/`latest`/outside version, an npm
install script when `node_modules` is present, and a second package for a
purpose the project already has one for (nine rows, ≤10). No finding, no
words; no network; the step never raises.

**Proof.**
- `tests/unit/test_new_packages.py` → `34 passed in 0.78s` (test-first: the
  file was written before the module; the first run against the finished
  module was 32/33 — the one failure was a bug in my own test's XML string
  concatenation, fixed in the test, the module untouched for it).
- Changed area (the ten quality-step suites + N5): `283 passed in 17.97s`.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts → `38 passed`.

**The done-when history run** (temp script, not committed): 33 commits
touched `pyproject.toml` or `requirements.txt`; each was run through
`packages_request` with its real before/after from git. **4 findings, 0
wrong**, each verified against `git show`: `wheel` and `hatchling` named
with no version (`[build-system].requires`, where omitting one is
conventional — the ticket's rule says name it, so it is named; noted here,
not hidden), and `aiohttp` named twice against the `httpx` the project
already had. The first pass over history found 9 — 5 of them wrong or noisy;
the causes, found and fixed, each with a test:
- the table form `[project.dependencies]` (this repository used it once)
  was not parsed, so a migration commit looked like it added packages it
  already had;
- "the project already has" read the current disk state, so two packages
  arriving in the same change named each other — it now means names *kept*
  across the change, plus untouched root manifests;
- an unreadable *before* made everything look new (this repository's real
  history: an invalid TOML 1.0 multi-line inline table at `efeabcb4^`) — it
  now says so once and guesses nothing; an empty file is readable, not
  unreadable.

**Decisions taken and written down (not guesses).**
- go has no known-name list (the ticket names five ecosystems), so the
  typo check is skipped there — tested: a clean new require is no finding
  and never a crash.
- Maven `dependencyManagement` is a version pin, not a package the build
  uses: skipped. NuGet no-version is suppressed when
  `Directory.Packages.props` exists or the version is a `$(...)` property.
- XML (pom, csproj) refuses `<!DOCTYPE`/`<!ENTITY` before parsing, the way
  `report_files.py` does — no `defusedxml` (that would be a second new
  package, and the ticket allows exactly one).
- The docs stay factual: the conceptual list of what the harness checks in
  `docs/TASKLIST.md` gained "new packages the change added" in the report
  commit; no step names are enumerated in README or GUIDE.

**Open.** None for N5.

## N6 — Changed lines without a test — DONE

**Done.** Commit `dab81b04`, pushed to `origin/feat/night-3`.
`src/core/quality/coverage_files.py` reads what is there and is newer than
the changed files: lcov (`lcov.info`), Cobertura (`coverage.xml`), JaCoCo
(`jacoco.xml`), Go (`coverage.out`), `coverage.json` — in the project root
and the folders where tools put them (`coverage/`, `.coverage/`, `cover/`,
`htmlcov/`, `target/site/jacoco/`). The answer is lines counted and never
reached, per file, compared with the lines this run changed (`added_lines`).
The step `uncovered` is asked once, names at most five places, those with a
condition first (`untried_conditions` knows them: the condition's own
`describe()` line is used). Never starts a coverage run (proved: the test
makes `subprocess.run`/`Popen` raise), never names a percentage.

**Traps, each a test.** Paths: absolute with drive letter and `\`, relative
to another folder (`app.py` for `src/app.py`), a package name instead of a
path (JaCoCo `com/example` + `App.java`) — all find their file by path tail.
Not found is "no answer", never "not covered": a changed file the report
does not name is never claimed. JaCoCo and Cobertura DOCTYPE: the plain one
(`SYSTEM` or `PUBLIC`) is cut, then read; `<!ENTITY` or `[` inside the
DOCTYPE refuses the file — `_read_xml_file` is not called, as the ticket
says, because it refuses every DOCTYPE. Over 20 MB: left. An old report:
says nothing, no step (test: report one hour older than the change).

**Done-when met.** Five small real examples in `tests/fixtures/coverage/`
(one per format, real shapes: `TN:`/`SF:`/`DA:` records, Cobertura
`line-rate` document, JaCoCo `sessioninfo`/`sourcefile`/`line nr/ci`,
`mode: set` blocks, coverage.py `missing_lines`), each tested through
`quality_steps.missing_steps`; an old report causes no step.

**Proof.**
- `tests/unit/test_coverage_files.py` → `13 passed in 0.67s` (test-first:
  the collection error named the missing module; the one red test after the
  module existed was the backslash path — `_matches` compared the raw entry;
  fixed, in the module, for the right reason).
- Changed area (the eleven suites: every `missing_steps` caller + N5 + N6):
  `296 passed in 18.60s`.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts → `38 passed`.

**Open.** None for N6. One note: a report newer than some changed files but
older than others is treated by the strict reading — newer than all of them
or not read at all; the looser per-file reading would need per-file report
timestamps, which no format carries.

## N7 — Questions and the receipt over ACP — DONE

**Done.** Commits `f6914049` + `1881b2f7` (the fix the full run caught,
below), pushed to `origin/feat/night-3`.
`src/tools/interaction_tools.py` already published `agent.waiting_for_user`
and waited for `user.response`; the window's side was missing and is now
`src/acp_server/questions.py` (the module the ticket names): with choices,
one `request_permission` with one option per choice and a Skip — the chosen
option is the answer, a Skip/no/timeout/failure is `cancelled: true`;
without choices, the question as a message (redacted) then `cancelled: true`
at once, so the run goes on with an assumption. No forms. The tool's own
Yes/No gate is granted at once in `tool_events.py` — the ticket did not
mention it, but `ask_user` is PROMPT level and the gate asked before the
question; asking twice is wrong, so the question IS the interaction.
The end of a run: the receipt as short text after the answer, in the words
of the terminal — the terminal's wording (`Changed`, `Checked`, `Not run`,
`Not finished`) copied verbatim into `src/acp_server/receipt.py`, because
the hygiene invariant (`test_no_reverse_tui_imports_inside_src`) forbids
`src/` importing `tui.*` except the dispatch boundary `src/main.py`, and
pinned to `tui/.../components/task_receipt.py`'s own `short_receipt` by a
parity test over four representative receipts, so the words cannot drift —
and the same data in
the `PromptResponse`'s `_meta` under `codingagent/receipt`
(`src/acp_server/receipt.py`): secrets redacted, a path inside the project
relative, a path outside keeps its name only. After each model call
(`model.response` on the bus), one `schema.UsageUpdate`
(`src/acp_server/usage.py`): `used` from the token budget the run keeps
(the one `token.budget.update` reports), `size` from
`build_effective_route(...).context` — exactly the call `context_in_use()`
makes. Never a percentage; a model call that cannot be measured says
nothing.

**Proof.**
- `tests/unit/test_acp_receipt.py` → `12 passed in 38.41s` (test-first: the
  red run named `No module named 'src.acp_server.receipt'`; the named cases
  pass — a run with a failing check says "Not finished" and names the
  failing check, three choices come back as the chosen one, a closed app
  cancels; plus five real-user inputs: no-choices question, Skip, two
  questions in one run, a run that changes nothing, stopping a run; plus
  the parity test pinning the receipt words to the terminal's own).
- Changed area (the three ACP suites + the four ask_user suites):
  `73 passed in 100.65s`.
- `scripts/gates.py lint` → `all gates passed`; `types` → `all gates
  passed`; module sizes / dead code / doc contracts / hygiene invariants →
  `42 passed`.

**Open.** None for N7. Two honest notes: (1) the `used` count is read from
the token budget when the event fires; on a non-streaming reply the budget
is updated after the event, so the first update of a run can lag the
current call by one — the next call or the finalize corrects it. (2) The
receipt text is rendered from the scrubbed `_meta` data, so a failed run's
text shows relative paths; the raw receipt (terminal, CLI) still shows the
paths as the builder produced them.

## The one full run — and the night's breaker pass

**Full run.** Canonical command on the last commit `9881fc47`
(`tests/unit tests/integration tests/integration_real tests/acceptance
tests/e2e`, CI unit-job markers): **`8326 passed, 90 skipped, 43 deselected
in 2646.58s (0:44:06)`** — 0 failed, with nothing else running.

An earlier full run on `67259cab` (before the two N7 findings below were
fixed) caught the one violation the per-ticket gates do not cover:
`test_no_reverse_tui_imports_inside_src` — `receipt.py` imported `tui.*`,
which the invariant allows only through `src/main.py`. Fixed in `1881b2f7`.
That run failed nothing else but ran with concurrent load and flaked the
two documented CPU-contention TUI timing tests (`test_display_settings_failure_keeps_dialog_open`
— the prior night's report documents the same flake, and
`test_hello_creates_no_project_and_asks_nothing`); both pass in isolation
on this commit, and the final run above had nothing else running.

**Breaker pass** (the ticket's "if there is still time": read the night's
work as somebody who wants to break it). What the pass found and did:

1. `src/acp_server/receipt.py` imported `tui.*` — the hygiene invariant
   (`test_no_reverse_tui_imports_inside_src`) allows only `src/main.py`.
   The per-ticket gates do not run that suite, the full run caught it.
   Fixed in `1881b2f7`: the terminal's wording copied verbatim, pinned by
   a parity test. No existing test changed.
2. `src/acp_server/questions.py` built the options and the tool call
   outside its `try`: a raise there would have left the run to the tool's
   own 300 s timeout instead of the module's contract. Fixed in
   `9881fc47`: the construction rides the same try; a regression test
   forces the raise and asserts the published cancelled response.
3. The `ask_user` auto-grant in `tool_events.py` is only reachable in
   build/plan modes: turbo mode skips the gate entirely
   (`interactive_gate.without_asking`), so the two paths never conflict.
   No action.
4. The receipt text is rendered from the scrubbed `_meta` data itself, so
   the text and the data cannot disagree; a cancelled run still carries
   its receipt (the test stops a run and asserts "Stopped"). No action.
5. `quality_steps.py` (the N5+N6 seam): scenarios → uncovered → packages,
   each "no finding, no words"; `_FACTS` and `_MOST_REQUESTS` agree.
   No action.

What the pass noted and left open (a guess is not a cause):

- `_redact` in `questions.py` fails open: if `redact_secrets` itself
  raises, the raw question goes out. Redaction raising is pathological
  (pure function over the model's text); failing closed there would lose
  the question entirely, which is worse than a possible secret. Left as
  is, recorded here.
- The `used` count in a `usage_update` can lag one call on a non-streaming
  reply (the budget is updated after the event) — recorded in the N7
  entry; the next call or the finalize corrects it.
- Prior night's open items stay open in `docs/plans/quality/REPORT.md`
  (two TUI dialog tests, the settlement e2e failure; S9 `/rules` awaits a
  TUI ticket) — the earlier run flaking one of the two under load again
  only confirms their documented cause.

**Night closed.** N1–N7 done, every ticket pushed with its report entry;
all code and tests stand at `9881fc47` (the full run above is on it); this
closing entry is the only commit after. Branch `feat/night-3`, local ==
remote, tree clean. The window (`tui/`, `tests/e2e/`, `.github/`,
`README.md`) was not touched all night; no ticket needed it.
