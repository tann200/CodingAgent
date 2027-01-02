# Architecture

## Product and dispatch boundary

CodingAgent is a local Python application, not a server or multi-tenant service.
`codingagent = src.main:main` selects the headless CLI or Textual TUI.
`src/main.py` remains the dispatch boundary; core orchestration does not import
TUI presentation code.

The live implementation and `docs/SPEC.md` are authoritative.
[Tasklist](docs/TASKLIST.md) and
[remediation review](docs/audit/2026-12-13-remediation-review.md) distinguish
implemented behavior from open work.

## One native runner

```text
CLI task ─────────────────┐
Textual → AgentBridge ────┴→ Orchestrator.run_agent_once()
                              ↓
  initialize → agent_loop → approval / verify / compact / finalize → END
                    ↑            └──── bounded recovery/resume ───┘
                    ↓
  Orchestrator.execute_tool() → shared pipeline → ToolRegistry → implementation
```

`src/core/orchestration/runner.py:AgentRunner` is a native async state machine,
assembled by `graph/builder.py` with strict `NodeOutputSchema` wrapping.
LangGraph/LangChain are not runtime dependencies. Compatibility methods such as
`compile_canonical_graph()` still return this native runner.

State updates use canonical merge/replace semantics for history and verified
reads. Runtime policy supplies immutable budgets, cancellation, tool limits,
recovery limits, output bounds and targeted/full verification.
All model tiers share the same six stages.

`inference_loop.py` owns invocation/result plumbing. `canonical_routing.py`
owns transitions; the agent loop handles model/tool turns; `finalize_node.py`
settles open file transactions. The outer inference exception path also
settles open steps without asking another model to describe an internal error.
Rollback failure takes precedence over cancellation and retains recovery state.

Degenerate-behavior governors (`src/core/orchestration/degenerate_governor.py`)
convert wasted turns into one-shot course corrections: 4 consecutive or 6 total
failed patch attempts on one file (no-op `old==new` patches count) refuse
further patching of that path at dispatch, steer the model to rewrite it with
`write_file` (the successful rewrite resets the spiral), and drain the steering
notice into history as a user message; a mid-task greeting regression after
tool work swaps the generic incomplete-turn nudge for a continue-where-you-left-off
injection.

Python is retained because the safety-critical implementation and integration
surface already exist. A rewrite needs measured product constraints and
behavioral parity evidence, not merely the absence of LangGraph.

## CLI and Textual client

`src/cli/` provides task execution and status/doctor/setup/session/security/
MCP/skill/evaluation commands, plus `ticket-loop` (`src/cli/ticket_loop.py` is
the CLI boundary: it gates on the ticketing plugin being loaded — without it,
guidance + exit 1 — and re-exports the historical import paths; the driver
lives in the plugin at `src/plugins/ticketing/driver.py` (AU-4);
`ticket_plan.py` splits and hands over, `ticket_checks.py` runs the checks,
`ticket_progress.py` judges a run),
a process-level unattended driver that spawns one headless autonomous run per
TODO ticket. The driver is a CLI service, not a graph node: it re-reads the
durable todo artifact at every boundary, derives each child's bash allowlist
only from the ticket's declared `verify` commands via the shared exact-match
canonicalizer, and never executes model-generated commands itself. The
operator's explicit `--autonomous-permissive` opt-in (TG-8) is forwarded
verbatim to child runs. Headless
results fail closed on unknown or
nonterminal status: exit 0 only for completion, 130 for cancellation, 1 for
failure. `--output stream-json` emits sanitized NDJSON with a terminal result.

`tui/tui_src/ui/` contains the sole Textual tree. `AgentBridge`,
`BridgeUiServicesMixin` and provider-service adapters form the intended backend
boundary. Static/dynamic tests reject direct backend imports from presentation.
Some presentation handlers still inspect bridge orchestrator internals; import
guards alone do not prove a fully narrow service interface.

Each bridge owns an EventBus/MessageBus pair and a worker pool. Typed messages
carry streaming, status, tool lifecycle, approval, clarification and receipt
updates. Bash approval registration uses `@on(BashApprovalEvent)`. Inline and
docked decisions share the approval parser and retain raw tool identity,
session identity and action digest. The backend gate remains authoritative.
Late receipt events are guarded by monotonic run sequence.
Each approval is claimed once from the docked queue. The app rejects
decisions for a different session and does not convert an unsupported
always-allow shortcut to a one-time grant. Interrupt sets the turn's
cancellation event before denying gates owned by that orchestrator.
The registry checks the captured event under its registration lock so a
late worker cannot open a gate after cancellation. A new turn uses a fresh
event; shutdown additionally closes the owner permanently.

Turns of local servers stream when the model has native tools (`stream_choice.py`); a server
that cannot is asked once more without. `CODINGAGENT_TUI_STREAM=1` adds `openai_compat`, `0`
turns streaming off. Stream chunks are ordered with thoughts and tools on the bus. The frontier node requests SSE through the normal timed model call.
The TUI consumes `ResponseStreamChunk` once, ignoring its `ModelToken` alias.
The adapter call owns a context-propagated event that revokes publication
when the await ends, even if a blocking reader returns after another turn
starts. Cancellation keeps the bridge busy until the worker settles. Failed
streams cannot enter the text tool parser; the UI discards unfinished output.
A per-run stream fence drops chunks delivered after the response has been
finalized so a late chunk cannot mount a second stream widget or duplicate
text; `stop_stream` always renders the full authoritative response even when
a tail was dropped.

The sidebar adds local `/queue` prompts to the current session's backend
queue count and shows pending approvals separately. `TokenBudgetUpdate`
describes context occupancy. Only `UsageTurnSummary` increments displayed
session input/output and estimated cost. The graph checks the provider's
usage block before treating two zero counters as measured usage because
adapters can synthesize zeros when the block is missing. Session switches
reset the displayed totals; they are not reconstructed from chat text.

The settings form stages display edits until `SettingsStore.save` replaces
the JSON file using a temporary file in the same directory. A failed write
leaves the previous display preferences active and shows an inline error.
`SettingsScreen` compares role selections to their initial values so mount
events and display-only saves do not switch adapters. When multiple model
selections change, the active role takes precedence, otherwise the last
changed role in form order supplies the route. `BridgeUiServicesMixin`
writes the selected provider/model and provider edits together in user
preferences after display staging. The two file replacements are separate:
if the final display replacement fails, the form reports which save succeeded.
Live route updates follow successful saves. Setup invalidates verification
on endpoint edits and applies verified selections via `AgentBridge`.
The autonomy switches (TG-8) stage the same way: on save they persist
atomically to the user-level `config.json` — the canonical source the core
config chain reads and the bridge applies before every run — with
`settings.json` kept as the display mirror for prefills. The status bar
renders live `[auto]` / `[permissive]` markers from effective core state, so
env/config precedence is shown truthfully. Untrusted workspaces cannot
enable either key (both are privileged config keys).

The chat input preserves command spelling until dispatch. Known commands
match case-insensitively; unknown prompts retain their original case.
The timeline returns the selected turn on dismissal so the chat screen
can render its preview through the usual bounded chat mount path.
`slash_command_registry.py` binds only the requested simple async command.
Screen actions and discovered-skill/unknown-command fallback remain in the
app dispatcher. Streaming uses Textual Markdown streams, bounded chat pruning
and finalization in place. Settings/OAuth/session screens are largely imported
locally already; type-only imports are not runtime-loading work.

`Orchestrator.run_agent_once` establishes a task ID for embedded runs without
a session. `execute_tool` binds each gate to an owner event and a captured
session in the copied execution context. Closing that owner denies its pending
requests across task changes. Response checks still require the bound session
and action digest. A missing owner ID in a scoped gate fails closed.

Quit and unmount share one completion future. Admission stops under the
bridge agent lock; cancellation is signalled before waiting. A background
worker drains the orchestrator, bridge pool and owned bus, persists the
session once and skips worktree removal if teardown was incomplete.
`ShutdownBudget` uses monotonic remaining time for executor waits, MCP,
background threads and bus drain. The UI deadline bounds waiting, not the
lifetime of arbitrary Python or third-party code. Unfinished stops are logged.

Owner shutdown also fences staged config reloads, scoped event publication
and cooperative tool writes. Registered sandbox processes are stopped by
owner. Cancellation routes through finalization; rollback failure keeps its
snapshot and recovery record.

`AgentApp` and `AgentBridge` default to production. Only the explicit
`mock_backend=True` constructor argument selects a separate development bus.
Bus and orchestrator construction failures unwind owned resources. The
bridge retains a fixed, stage-specific startup error for Textual to render
directly, without a working bus. Unavailable sessions skip provider startup,
reject input and skip snapshot/history writes on exit.

Fresh TUI chats do not import the global transcript cache. The session
browser lists redacted projections. `BridgeUiServicesMixin.saved_messages`
checks the selected file, identity and workspace before loading ordered
SQLite messages. Resume resets task state and hydrates the bridge, model
and visible transcript. Fork compensates a failed projection write by
deleting the new store entry. Confirmed deletion moves the projection
to trash and deletes the SQLite session. These are separate operations;
crash recovery across them is not guaranteed. Private sessions skip
prompt and conversation history I/O. Export requires successful redaction
before clipboard access or atomic file replacement.

## Model-controlled tool pipeline

`tool_execution_pipeline.py` coordinates `pipeline/preflight.py`,
`permissions.py`, `dispatch.py`, and `post_hooks.py`; the interactive
approval-gate wait (register, announce, wait, reconcile) lives in
`pipeline/interactive_gate.py`:

1. Validate input and normalize aliases before policy.
2. Enforce role/mode, read-before-write, scope and workspace confinement.
   Read-before-write knowledge is tied to the file's version (device, inode,
   size, mtime_ns, else a content digest): a file changed after the session's
   last read or write requires a fresh read before it is written or deleted.
   An edit by exact text is checked against the current file instead, and
   does not make the unseen change known.
3. Check permissions and pending session/digest-bound approvals.
4. Validate contracts, candidate content and declared rollback preimages.
5. Dispatch with shared timeout/cancellation/sandbox facilities.
6. Normalize/redact output, run permitted hooks and record diagnostics.

Post-dispatch results run a fixed sequence: sanitize, then the
injection-detection note, then a separate untrusted-read envelope step
(`envelope_untrusted_reads` in `tool_result_safety.py`), so a detection
warning stays inside the envelope. `injection_watch.py` records recent
detections per session; the pipeline forces an approval gate on any
mutating call while a detection is fresh, and fails closed to gating if
the registry errors.

New model integrations must use `Orchestrator.execute_tool()`, not raw tool
functions or a new registry bypass.

The registry has 25 canonical built-ins. Flat YAMLs contain 10/14/18 definitions;
nano/compact/standard/frontier runtime ceilings are 10/10/14/18, including dynamic
extras and explicitly exposed MCP tools. Whole definitions are admitted under
estimated serialized-size budgets; errors in real-registry policy resolution
return no schemas. The estimator is not provider tokenization.

File edits use lexical/realpath workspace checks, protected-path and
symlink/hardlink safeguards and read-before-write rules. Required previews are
bounded/redacted, request-correlated, and reject absent responders/stale review.
Reviewed content does not receive a hidden post-approval formatting pass.
Stat-based revision revalidation is not filesystem locking.

`RollbackManager.capture_preimages()` must capture supported declared mutation
targets before dispatch. Repeated edits retain original preimages. Directory
rollback removes journaled empty new directories only. Shell, external tools
and targets discovered after dispatch are not automatically transactional.
`git_commit` declares no path parameter, so committing captures no preimage;
post-commit undo is delegated to git (`reset`/`revert`/`restore`), and
`/revert` restores only saved workspace file/directory preimages.

## Verification and completion

`graph/nodes/verification_node.py`, verification helpers,
`validation_authority.py`, completion contracts and finalization own evidence.
Revision-bound, sandbox-enforced matching receipts may satisfy validation debt;
unrelated passes, skipped checks and model claims do not substitute for evidence.

Project dispatch recognizes Python, JS/TS through `package.json`, Rust through
`Cargo.toml`, Go through `go.mod`, and guarded custom verification config.
`standalone_js.py` handles trusted flat projects without `package.json`.
It stages regular root JS/TS sources and `tsconfig.json` (512 files, 16 MiB
total), compiles before `node test.cjs`, and checks staged and original
inputs for changes. Nested projects and arbitrary package scripts need
separate verification. `core/packs/run_checks.py` runs checks from bundled
and user packs in trusted workspaces alongside language checks. Go and Rust
use `go.mod` and `Cargo.toml` to select the nearest project. Targeted tests
narrow to changed packages unless validation debt requires the full command.
Checks use the network-disabled sandbox or the user's explicit optional
sandbox setting. Missing programs are reported as unchecked. Skips, nested
project commands and unenforced checks cannot clear root command debt.
They do not grant approval to model-submitted shell commands.

When targeted Python tests fail, `preexisting_failures.py` reruns the same files
against a temporary copy with the pre-edit content from the step journal.
Failures that are identical there are reported as `skipped` and do not block,
after the agent was told once. New, changed or incomparable failures, tests that
the session changed or the task names, and open validation debt still block.
Code findings of the security scan use the same journal: a finding already
present before the edit is reported without blocking. Secrets always block.

`src/core/quality/proof.py` proves a change the same way: the project is
copied, the pre-run source is put back from the journal, and only the new or
changed tests run in the copy; when none fails, the `proof` quality step
names them and asks for one that fails on the old code. The copy itself —
its limits, the skipped folders, the linked `node_modules` and the removal
however the check ends — lives in `src/core/quality/project_copy.py`, which
both quality checks use. Over 2,000 files or 200 MB is not checked and is
reported as such. The package is called from `quality_steps.py`; the graph
file holds no proof logic.

`src/core/quality/stable.py` asks whether a new test is stable: when the
proof has run and its tests pass with the change, the same tests run three
times — five when the task names flakiness — in a fresh copy, a different
hash seed (`PYTHONHASHSEED`), test-file order and time zone (`TZ`) each
time, and what a run leaves behind is removed between the runs. Results
that differ are the `stable` quality step: it names the file, the run in
which it failed (order, time zone, hash seed) and at most 20 lines of that
run with secrets removed, and asks for the cause to be repaired, not for a
longer wait or a retry. The first run is measured: over 60 seconds nothing
more starts and the test notes say so; a test that always fails or needs
the network is not unstable. The test notes carry "ran 3 times, always the
same" or the reason it was not checked.

`src/core/quality/scanners.py` runs the security scanners that are installed
on the computer — Bandit, Semgrep, Trivy, `npm audit`, pip-audit,
osv-scanner, govulncheck, one table line each — over the files the run
changed, and the same scanners over the texts before (a temporary folder
from the step journal). Only new findings count; the old ones are one number
in the test notes. New high/medium findings are the `scanners` step: at most
five, worst first. The user's `scanners` setting (`local`, `online`, `off`)
decides which run: the online ones send the package list away. 120 seconds
for all together; a scanner that did not run, is not readable or is not
there is "not checked" in the notes, never "no findings". The answer of a
scanner is outside text: cut, stripped of control characters, redacted; an
exit code other than 0 is read as the JSON says, not as the code. An
untrusted project brings no Semgrep rules of its own; tests are left out.
Called from `quality_steps.py`; the graph file holds no scanner logic.

`src/core/quality/mistakes.py` asks whether the tests would notice a mistake
(D7): the lines the run added — in source files, not in tests, comments or
texts — each offer one sign turned into its neighbour (`>=` into `>`, `==`
into `!=`, `and` into `or`, `true` into `false`, a return into `None`), at
most eight, condition lines first. Python signs are read with `ast` and
`tokenize`, so a sign in a text stays; other languages leave out lines with
a quote or a comment sign. One mistake at a time, each beginning with the
original text byte for byte, in a copy; a Python file that no longer
compiles throws the mistake away. The tests of the run and the tests that
ran green in it run with the mistake; a mistake every test passes is a line
no test tries, and the `mistakes` step names at most three of them. Only
with `"effort": "thorough"`; five minutes for all, 60 seconds for one run —
over, the check stops and the notes say how many were tried; an endless
loop is killed by the limit and counts as noticed. Called from
`quality_steps.py`; the graph file holds no mistake logic.

`src/core/quality/weak_tests.py` reads the tests a run added for the six ways
a test can pass and still prove little — no check, a mock of the code under
test, an expected value the function under test computes, a dependence on the
clock/random/network that reaches a check line, only loose checks, a fixed
wait — Python through ast and the other supported languages line-based,
reusing the `test_weakening.py` check patterns. Only tests the run added
(`before is None`) are read; changed tests belong to the weakening step. The
readings are heuristic: order-dependence is not read, before/after captures
are treated as before/after comparisons, and a test named for the
not-raising contract is taken at its name. Called from `code_findings.py`
through the `code` step; the graph files hold no reading logic.

`src/core/security/change_review/` is the new home of the S tickets. S1
reads what a change touches: `areas.py` maps the added lines of the run's
files — from the same step journal the proof steps use, through
`files_of_the_run` — to the ten rows of the OWASP Top 10:2025 table, each
area carrying the file, the line, the reason and the category;
`patterns.py` holds the row matchers. Comments, docstrings and lines that
hold nothing but a string are prose and carry no area; tests, documents,
examples, generated files, scratch files and hidden directories are not
read; A06 Insecure Design is no row because it cannot be seen in lines.
An area is not a finding — it says where to look. S2 turns the areas into
at most four questions — those with the most damage first, in the order of
the OWASP categories — and `questions.py` holds the questions, the prompt,
the answer reading and the proof rule: a `SAFE` is believed only when the
quoted code is in one of the files the run changed, on the quoted line, and
code rather than a comment or a docstring; a `SAFE` without real code
counts as `OPEN`, and the open questions go to the model as one request —
show each with a test, then repair it. `ask_about_the_change` is called
from `quality_steps._review` after the normal review, once per step; a
change without areas costs no call and no token, and its failure never
takes a review request with it. S3 adds the fixed scenarios:
`scenarios.py` reads the cases of `src/config/quality/scenarios.json` —
data, not code — matches them to the areas (an address with an id, text
that becomes a command, an upload, an amount with a limit) and asks for
the ones no test of the project covers, at most four, as the `scenarios`
step of `missing_steps`, after the `tests` step. Coverage is read without
a model: a case is covered when a test file holds an identifier of the
area — the words of a route address, else the file name — and one of the
case's markers in the same file; a crude reading, bounded to 200 test
files behind a pruning walk, and recorded as such. A task that rules
tests out is never asked. S4 adds the test notes: `test_notes.py` is
called from `build_task_receipt` when an orchestrator is passed — the
success, graph-failure, loop-exit and headless-fallback terminal paths
all pass it — and reads only what really happened: the run's journal for
the changed source, the history for the test runs, the last step's review
for its `CHECK:` lines (kept in `Review.checks`), the stashed S2 answers
for what stayed open, and the S3 scenarios for the uncovered cases. It
writes `.codingAgent/test-notes/<task>.md` and adds a short `test_notes`
part to the receipt. `codingagent notes` (`src/cli/notes_cmd.py`) and the
TUI `/notes` read the last note with `read_latest`, through
`BridgeUiServicesMixin.test_notes_text` as the TUI boundary requires;
`jira_text` converts headers and lists. The check-to-test matching is a crude word overlap and
is recorded as such. The graph files hold no reading logic.

S7 adds profiles and required points. `profiles.py` reads
`src/config/quality/profiles.json` — data, not code: a point is the short
name of the places a change touches (the OWASP category of the S1 row and,
when it names one, its reason), and a profile names the areas that always
count and those that are required. The choice is the `security` section of
the user preferences (`prefs.json`) and is a workspace-privileged key: a
file in the project cannot set it and the model cannot write the
preferences; the nearest stored folder at or above the working directory is
the project, and Windows paths are one project however they are spelled. A
required point that is still open when the run wants to end is asked once
more through `quality_steps`, and the settlement keeps the work:
`verification_node` skips the step commit while a required point is open,
`finalize_node`'s `can_commit` excludes it and `keep_unfinished` names the
open points. When an area is found, the request carries the part of the
security-review skill that fits: `skill.py` reads the agent-brain skill and
picks the numbered steps of the open questions' categories, at most 30
lines. `codingagent review --security` and the TUI `/security-review` read
a folder through the same path, read-only — outside a run every source file
of the folder is read as the change.

The fast security scanner distinguishes checked files, intentional exclusions
and unverified coverage; it is bounded heuristic scanning, not SAST/dependency
certification. Quality cards from the installed lifecycle skill are advisory,
budgeted prompt guidance, not new policy or graph nodes.

Terminal receipts and quality reports expose verification/settlement state.
Canonical SQLite schema v5 (`step_dispositions`, `action_revisions`, and
`verification_evidence`) persists step/snapshot dispositions, mutation revisions,
workspace fingerprints, and redacted verification/receipt records across process
restarts, rejecting stale evidence when revision or disk state changes.
Trace `result_ok` remains tool-scoped and redacted rather than promoted to a
terminal receipt outcome.

## Context, repository intelligence and storage

`src/core/context/` constructs tier-budgeted prompts from identity, roles,
active tool guidance, installed/workspace skills and repository instructions.
`skill_sources.py` names the skill folders (shared with other agents), reads the
`skills` settings and bounds the search; `agent_brain_loading.py` builds the catalog.
The system message is a byte-stable cacheable prefix: per-turn volatile state
(`task_progress`, `session_summary`, `past_mistakes`, the engineering-phase
card) rides in a trailing `<turn_state>` reminder appended after the history
(`context/turn_state_reminder.py`), and the active-plan anchor appends as a
trailing user message, so provider prefix caches survive todo/progress
updates. Relocated blocks are sanitized at fetch time, so the move is
trust-neutral; workspace/user/external content remains untrusted and uses
nonce envelopes. Nested instructions load lazily; compaction preserves
tool-call/result groups. Static-prefix and output-budget logic reduce pressure
but do not establish live KV-cache hit rates or general latency savings.

Requests are append-only (`context/prompt_ledger.py`). A reminder or plan anchor
stays where it was sent; a new one is added only when its text changes and says
that it replaces the earlier one. Old tool outputs are shortened in steps (from
46% to 38% of the budget, at most 40,000 tokens kept) and stay shortened. The
ledger lives on the orchestrator and starts over when the history is compacted.
For a 35B model on a local server with room beyond the 128,000-token working size,
that budget comes from the server's size (`server_context.prompt_budget`), so
compaction, which keeps facts and notes, starts before old outputs are shortened.

Tool results are shortened for the model in `graph/nodes/model_view.py`: search
paths are relative to the workspace and each hit is sent once. Secrets in JSON text
are redacted value by value, so code around them stays intact.

When the history is compacted, one checkpoint replaces the older turns
(`graph/nodes/compact_node.py`, `compaction_notes.py`). It holds facts that the
program recorded (files read, searches, commands with results) and notes that the
model writes in one extra call: findings, what was ruled out, changes, the likely
cause and the next step. Facts and notes carry over to the next checkpoint. If the
call fails, the earlier notes and the facts stay. The checkpoint is data in a nonce
envelope, at most 6,000 characters, with secrets redacted; the oldest facts are
dropped first.

`src/core/indexing/` supplies lexical/symbol/import ranking and optional LSP.
Index refresh occurs after mutations; a failed parse may retain last-good
symbols until parsing succeeds. Cached prompt snippets and current file reads
have different freshness guarantees. No active vector database is required.
LSP subprocesses are trust-gated and environment-scrubbed.

`src/core/memory/` uses canonical SQLite SessionStore (schema v5, including
`step_dispositions`, `action_revisions`, and `verification_evidence`) with
redacted JSON projections for listing/resume and portable JSONL import/export.
`--private` selects `NullSessionStore` (keeping durable step/revision/evidence
state in memory only) and disables SQLite/index/snapshot/trace/timing/journal
disk persistence; requested workspace edits remain permitted. On restart,
`inspect_session_recovery()` surfaces unresolved or `rollback_failed`
dispositions and rejects stale verification evidence or receipts when workspace
revisions or file fingerprints no longer match.

`/revert` lists/restores existing snapshots via bridge services and offloads disk
work to a thread; normal completed edits need not leave a post-commit undo
snapshot — undo after a commit is delegated to git (`reset`/`revert`/`restore`).
Revision-aware conflict preview refuses changed targets unless `--force` is given.

## Configuration and providers

`resolve_project_config_paths()` defines bundled defaults, user config, then
workspace config/config.local/settings/settings.local layers. Consumers select
the layers relevant to them; untrusted security/provider overrides are filtered.
The `security` section of the user preferences (S7: the security review's
profile, required points and off switch) is stored in prefs.json and is one
of those untrusted-privileged keys: workspace files cannot set or clear it.
User data paths honor `CODINGAGENT_DATA_DIR`; preference paths also honor
`CODINGAGENT_PREFS`. Every write to prefs.json goes through one locked
read-modify-write (`user_prefs.update_prefs`): an in-process thread lock
plus a file lock against other open windows, the file is loaded fresh, the
change applied and the whole file saved — a concurrent save is never
written back over by a stale copy (S8 owner review, point 2).

Bundled provider defaults are read-only. User preferences and one-run CLI
overrides select routes; explicitly supplied legacy provider catalogs may have
their own persistence behavior. `providers.json` is persisted in the nested
`{"providers": {"<id>": {"options": {...}, "models": {...}}}}` shape;
`src/core/inference/provider_schema.py` is the single normalize/serialize
boundary (internal consumers stay flat snake_case; legacy top-level arrays are
rejected fail-closed). `effective_route.py` projects provider/model,
endpoint/destination, context, trust, permissions and credential presence/source
for CLI and TUI without exposing secret values.

Provider adapters live in `src/core/inference/adapters/`. A catalog entry is
not proof that its adapter imports, endpoint is reachable or model is loaded.
Probe status is distinct from task completion. Model/cross-provider fallback
is denied for private runs or an unknown/unverifiable privacy decision; cross-provider fallback
requires explicit opt-in. Confirmed escalation is run-scoped and default-off.

LLM-call timeout policy (TG-18): the resolved per-attempt window (bundled
local engines/presets and an unset provider default to 600s via
`CODINGAGENT_LOCAL_TIMEOUT`; hosted providers 120s; the
`max_llm_wait_seconds` project override replaces both, `<=0` removes the
turn deadline) rides in the model-call kwargs, so the HTTP read window
matches the budget instead of the adapter default firing first. The
turn-level deadline covers the adapter's bounded retry chain (3 attempts +
backoff headroom), and read/connect timeouts retry like connection errors;
exhausted failures still fail closed through the existing error-dict path
(no raw exception or URL leaks). Field contrast verified at source:
OpenCode layers header/chunk idle timeouts with no total deadline by
default; pi and oh-my-pi pair idle windows with retryable-text/message
policies; LocalHarness fails fast on local timeouts (zombie-cascade
rationale) while giving connection drops a server-recovery wait; SmallCode
is the total-deadline outlier. Phase 2 (TG-31): loopback/private-address
class detection for generic-adapter-routed engines, iterator-level
first-event vs inter-chunk idle distinction, and probe-latency-derived
windows.

Wire session attribution (WS-1): every `call_model` invocation derives a
sanitized `cas_`-prefixed token from its explicit `session_id` argument
(prefixed-token schema; OpenCode's `ses_` id + `X-Session-Id` header
delivery is the inspected analog) and rides it in the dispatched kwargs,
so fallback re-dispatch (which forwards only kwargs) preserves it. The
generic OpenAI-compatible adapter sends the token as an `X-Session-Id`
header whenever present, and as a top-level `session_id` payload field
only for entries that opt in via the `wireSessionId` option (internal
`wire_session_id`; fail-closed — stripped otherwise). Tokens reject
whitespace, strip everything outside `[A-Za-z0-9_-]`, and cap at 64
characters. Basalt is the only bundled opt-in: its request monitor
retains bodies but not headers, and extra top-level field retention was
verified live against the running server; opting other entries in
requires the same per-server tolerance check. Missing session ids
produce no wire attribution.

Live model discovery (`src/core/inference/model_discovery.py`) merges a
credential-gated live `/models` probe into every provider listing, live-first,
behind an in-memory TTL cache (default 300s). Provider responses are untrusted:
IDs are sanitized (control characters, length and count caps). Discovery
results never rewrite the bundled `providers.json`, never block startup
publishes on failure, and are never persisted beyond the process TTL cache.
The TUI payload collector (`tui/tui_src/ui/_provider_payload.py`) merges the
discovery cache when publishing provider data to the SystemSettings model
listings.

## Security, outbound MCP and diagnostics

Provider responses, repository/memory content, hooks and external tools are
untrusted. `security/redaction.py` and nonce-fenced envelopes protect prompt,
trace, log and output boundaries; neither is universal adversarial certification.

Outbound MCP supports stdio, Streamable HTTP, SSE and WS. SSE/WS require the
optional `mcp` extra. Remote transports validate destinations, pin approved IPs,
disable environment proxies and reject unvalidated redirects. Web fetch validates
redirects and the connected peer rather than pre-pinning like MCP. Setup stores
secret-reference names and TUI add requires explicit trust confirmation.

Shell and verification commands use the shared analyzer/sandbox facilities and
fail closed unless an explicit unsafe opt-out is configured. Linux bwrap and
enforcing macOS SBPL provide containment. Native Windows Job Objects provide
process/UI/temp limits, not kernel filesystem/network isolation; results from
that backend report `sandbox_enforced=False` honestly and never confirm
receipts or pay validation debt, and background tasks spawn confined with the
job handle held open until the task is reaped. Opt-in WSL2 bwrap reports
availability after a version probe; equivalent policy enforcement still
requires the deferred Windows/WSL2 acceptance lane.
With `CODINGAGENT_COMMAND_CHAINS=1`, `tools/_bash_steps.py` splits simple chains
and runs each command separately through all `bash` gates; it never starts a
shell, and results without a sandbox still confirm nothing.

Logs are redacted; execution traces are a bounded JSON array rewritten atomically,
and timing diagnostics are bounded sidecars. Do not describe them as append-only
JSONL telemetry. The run journal (``src/core/orchestration/run_journal.py``) is
the separate append-only exception: one JSONL file per run under
``.codingAgent/runs/``, every event appended and flushed at once, so a run
stopped at the time limit keeps its finished steps and the missing ``end``
event is itself the evidence. ``codingagent trace [RUN]`` reads it back
(``--file``, ``--failed``, ``--json``); private runs write none, redaction
fails closed to tool and time, and receipts, traces and session data stay
exactly as they are. The benchmark leak check reads the journal as evidence.
The stdlib root handler installed by `main()` and the TUI
file/memory handlers run redacting filters that fail closed with a placeholder;
TUI presentation code reaches redaction only through the bridge-owned loader,
never `importlib` directly. Shutdown/reload ownership remains an explicit open
defect.

## Evaluation and maintenance boundaries

`src/core/evaluation/` contains 21 bundled scenarios plus comparison/regression
and exact-node-ID SWE-bench grading. Scenario commands use the common
network-disabled sandbox with scrubbed environment. Anti-gaming checks are
scenario-specific, not a universal hidden-test defense.

`tests/exercises/catalog.py` defines six polyglot exercises shared by a real CLI
subprocess and Textual Pilot. Both require terminal completion and independent
sandboxed grading with protected tests/configuration. Missing toolchains are
skips. Live Google runs are separately opted in; their result is specific to the
model, tasks, artifact and interface exercised.

CI and the offline gate test deterministic contracts, including real local
transport/sandbox fixtures on suitable hosts. They do not prove all providers,
external deployments, platform parity or human usability. Keep these limits
explicit when extending workflows, tools, screens or documentation.
