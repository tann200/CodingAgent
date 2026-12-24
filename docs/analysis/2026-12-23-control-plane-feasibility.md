# Control-plane feasibility: chat + ticket-driven local taskboard

Date: 2026-12-23
Status: Decision recorded; tasks queued in `docs/TASKLIST.md` (CP section).
Decision-maker: repo owner.

## 1. Decision

The owner asked for a "local Replit/Bolt-style" control plane: drive CodingAgent
from an app or browser via chat and tickets. On 2026-12-23 the owner
**overruled the SPEC.md:173 retirement note as a product constraint**: the
control plane is adopted as a **side end goal**, conditioned on a viability
assessment, which this document provides (verdict: viable, §3).

Scope narrowing (same day, owner): **local-only app** — loopback binding, no
external networking initially. The **web preview pane and Docker packaging are
deferred** to post-MVP phases. A whole-system security review and hardening
pass is planned, but sequencing is **engine first**: the ticket-loop engine
must run end-to-end before control-plane work proceeds. The §7 checklist stays
a non-negotiable design constraint for CP tasks; the full review lands with
CP-4/CP-5.

Governance notes:

- The SPEC.md note ("the former HTTP/WebSocket server ... have been retired")
  remains **historically accurate** — nothing in the working tree listens on a
  port today. It does not forbid a future, differently-designed surface.
- A SPEC revision is required **when the rebuild lands** (CP-4/CP-5), not
  before; until then the retirement stands and the sidecar (CP-1..3) lives
  outside the engine in `tools/control_plane/`.
- The owner raised a suspicion that the original deletion may have been
  influenced by model-side discouragement of such systems. That influence is
  **unverifiable from the repo record** and is not load-bearing for this
  decision. What the record does show is documented security findings (§4);
  the rebuild therefore stands on the security checklist in §7, derived from
  those findings, so the old failure modes cannot recur regardless of motive.

## 2. What was asked, decomposed

| Layer | Replit-clone fidelity | Adopted scope (MVP) |
| --- | --- | --- |
| Chat entry | hosted web app, accounts | localhost HTTP server + one static HTML page |
| Task model | projects/apps/billing | existing ticket artifacts as the board's source of truth |
| Execution | container farm | existing engine: headless runs / ticket-loop driver |
| Approvals | org policies | permission requests surfaced + replied over HTTP |
| UI | full IDE + preview | chat + board + diff/artifact view |

Non-goals (explicit): hosting/multi-tenancy, external exposure without an
explicit opt-in plus audit re-review, web preview pane and Docker packaging
(deferred post-MVP, owner 2026-12-23), billing.

Memory posture (owner context, 2026-12-23): this repo previously carried a
multi-tier memory stack; the `VectorStore` tier (725 LOC,
`src/core/indexing/vector_store.py`) was removed in commit `3207028` bundled
with the server. It had documented breakage before removal — the 2026-10-09
audit found indexing never ran, so semantic search always returned `[]`, and
the 2026-11-16 audit found 8-dim stub vectors mixed with 384-dim embeddings.
Consequence for the side goal: **do not reintroduce memory tiers**. Board and
run persistence stays the minimal file-based artifacts that already exist
(ticket JSON/Markdown, goal sidecar, attempt ledger). Feature count is
secondary; engine E2E reliability is the first criterion.

## 3. Viability verdict and evidence

**Viable.** Four independent lines of evidence:

1. **The engine surface already exists.** Headless runs
   (`--task`, `--continue`, `--output-format json|raw|stream|stream-json`,
   `--resume-session`, `--parallel` worktree-isolated sessions) are the exact
   seams a server needs; nothing in-repo must change to drive them.
   `src/cli/headless_runner.py` / `headless_stream.py` are existing precedent
   for a non-TUI consumer.
2. **The event seam is frontend-agnostic.** `AgentBridge` talks to the
   `Orchestrator` through the typed `MessageBus`/`EventBus`
   (`src/core/messaging/bus.py`, `event_types.py`); a non-Textual consumer can
   subscribe the same way (caveat: bridge mixins call `AgentApp` widgets —
   consume the bus directly, not the bridge).
3. **A proven reference shape exists.** OpenCode V2's HTTP API (verified
   2026-12-23 against its OpenAPI spec, 174 operations) covers the whole
   surface this project would build: session create/prompt/wait/interrupt,
   permission requests with HTTP reply endpoints, SSE event stream, fs
   read/list, VCS status/diff, PTY terminals, worktrees, scheduled
   automation, background jobs. Its gap is the absence of a task/ticket data
   model — which this repo already has (tickets, goal sidecar, ledger).
4. **The old design is recoverable as reference.** `git show
   3207028^:src/server/app.py` (and `task_endpoints.py`, `websocket_handler.py`,
   `sse_adapter.py`, plus the 1009-LOC
   `tests/acceptance/test_live_server_orchestrator.py`) provides a working
   prior implementation to learn from — not to restore wholesale (§7).
5. **Real-world precedent.** The owner observed a browser Bolt-style clone
   running with Codex behind it (reported 2026-12-23; the specific product was
   not identified). The shape it demonstrates is exactly this project's target:
   a thin browser UI (chat + diff/preview) over a programmatic agent-engine
   surface, with the engine pluggable behind a server API. Two distinctions for
   the local variant: (a) bolt.new-style in-browser execution (WebContainers,
   Node-only sandbox) is *not* what we want — a Codex-behind-UI clone executes
   server-side in a real workspace, matching this repo's real-filesystem,
   subprocess-confined model; (b) the engine works behind such a UI because it
   exposes a programmatic surface (CLI/exec with structured output) — the same
   property the headless runner already provides (§3.1). The only genuinely new
   build for us is the browser UI itself.

## 4. Why the server was removed (evidence-based reconstruction)

- Commit `3207028` (2026-12-02, "refactor(phase1)") removed the server
  **bundled with** the scheduler (`src/core/scheduler/`), OTel exporter,
  vector store, remote skills, and inbound MCP server — a product-surface
  simplification, not a targeted server rejection.
- Open findings at removal time (per audit history):
  - **SEC-H14 (High, 2026-11-16 audit)**: unauthenticated ASGI when launched
    `--host 0.0.0.0`; WebSocket never checked `Origin` (cross-origin
    localhost hijacking); `/session/all/events` and `/ws/session/all`
    broadcast leaked all sessions.
  - **M-1 (2026-11-29 audit)**: approval session binding accepted empty
    session IDs — a session-bound gate could be released.
  - **M-2 (2026-11-29 audit)**: exposure guard was launcher-specific; an
    alternative ASGI launcher could bypass `validate_server_exposure()`.
  - **C-1 (2026-11-29 audit)**: graph-failure envelopes reported as
    `COMPLETED` because the server only checked `ok` (fixed in-place for the
    server code before removal; the lesson stands for any rebuild).
  - Raw exceptions logged via `log.exception()` before response redaction.
- The 2026-11-29 audit also recorded: "Server/web deployment remains
  FAIL — unverified for reverse proxy, authentication under external
  exposure, and multi-process deployment." The 2026-12-10 audit recorded the
  retirement as intentional and serving as out of product scope.

Reading: fail-closed surface reduction with open High findings and an
unverified external-exposure posture. A minimal, loopback-first, single-user
control plane is a different design with a far smaller attack surface; the
checklist in §7 is what makes it defensible.

## 5. Paths

| Path | Shape | Trade-off |
| --- | --- | --- |
| **C — Sidecar (first step)** | Thin process under `tools/control_plane/` (outside `src/`): drives the headless CLI as subprocesses, reads `.codingAgent/` artifacts for the board, serves localhost HTTP + token auth | Zero engine/SPEC change; security burden isolated; process-boundary coupling via files/CLI; approval injection needs a bridge (CP-2) |
| **A — Native server (end state)** | Minimal in-repo server on the typed bus: loopback-first, token auth, board + chat + approvals | Most integrated; requires SPEC revision (CP-4) + checklist tests + audit re-review (CP-5) |
| **B — OpenCode as engine** | Run `opencode serve`; port ticket discipline onto it as plugin/skill | Rejected as primary: diverges from this repo's invariants and re-implements ticket schema/ledger/verify contracts. Retained as reference design (§3.3) |

Sequencing: **CP is a side goal.** The primary engineering sequence
(AU-5 encoding fix → lenient-parse tests → E2E re-run → AU plugin chain) is
unaffected and continues to take precedence.

## 6. MVP scope (what "done" means for the side goal)

1. `POST /goal` — create a run: write goal sidecar, spawn engine (headless
   or ticket-loop) in a confined workspace; returns run id.
2. `GET /board` — aggregated read-model: tickets (id, status, criteria,
   verify, deliverables), attempt ledger entries, artifacts, run status.
3. `GET /events` — progress stream (SSE or polling) for board/chat updates.
4. `POST /chat` — message → engine run prompt; streamed reply.
5. `POST /approvals/{id}` — surface pending permission requests, reply
   allow/deny; bound to non-empty session id (checklist §7.3).
6. Ticket add/propose — hybrid policy (auto-add during run vs post-plan
   proposal) per the autonomy plan.
7. One static HTML page: chat pane + board pane + diff/artifact view.

Hard constraints: localhost bind by default; token auth on every endpoint;
single-writer lock per board; all runs confined to their workspace; engine
output treated as untrusted (existing redaction rules apply to everything the
server logs or serves).

## 7. Security checklist for the rebuild

Each item derives from a documented old failure mode and requires a focused
test before merge. Non-negotiable per AGENTS.md fail-closed rules.

1. **Loopback-only by default.** Non-loopback bind requires an explicit opt-in
   flag/env **and** token auth; validate the *effective* bind, not launcher
   assumptions (kills SEC-H14 first half, M-2).
2. **WebSocket `Origin` check** against an explicit allowlist; no wildcard
   session broadcasts; per-session scoping everywhere (kills SEC-H14
   remainder).
3. **Approval replies bound to a non-empty session id** + request digest;
   empty/unknown session rejects fail-closed (kills M-1).
4. **Failure classification before status**: `ok is False` / `error` /
   non-terminal `status` must beat `COMPLETED`; error beats cancellation
   (C-1 lesson; keep the `_classify_result` pattern).
5. **Redact before logging.** No raw exceptions, no provider payloads, no
   secrets in logs, traces, or served artifacts (telemetry lesson + existing
   rule).
6. **Single-writer lock per board.** `todo.json` + ledger mutations serialized
   (file lock or single-owner process); readers get snapshots.
7. **Workspace confinement for board-driven runs.** Allowlists derived from
   ticket `verify` (ticket-loop pattern); sandbox fail-closed — on Windows
   where the sandbox is unenforced, the server must warn and require explicit
   opt-in before serving shell-capable runs.
8. **Token hygiene.** Token generated at startup or stored in the global data
   dir with owner-only permissions; never in URLs served to logs; rotation on
   restart acceptable.
9. **UI hardening.** Static page, no build toolchain in-repo; CSP header;
   engine output rendered as text (no HTML injection); treat all served
   content as untrusted.
10. **Audit re-review before any non-loopback exposure** (reverse proxy, LAN,
    internet): the 2026-11-29 "FAIL — unverified" posture applies to any such
    deployment until re-audited.

## 8. Task mapping

Queued in `docs/TASKLIST.md` under "Control plane tasks (CP)":

- **CP-1** Sidecar spike (loopback server driving headless CLI; `GET /board`
  from artifacts; `POST /goal`; token auth) — viability proof in a throwaway
  workspace.
- **CP-2** Approval bridge (permission requests surfaced + replied over HTTP).
- **CP-3** Board read-model + event stream + single-writer lock.
- **CP-4** SPEC.md revision + native-server decision gate (audit-flaw
  remediation plan per §7).
- **CP-5** Native minimal server (Path A), gated on CP-4.
- **CP-6** UI polish (chat + board + diff view), after CP-3.

Dependency order: CP-1 → CP-2/CP-3 → CP-4 → CP-5; CP-6 after CP-3. CP never
blocks the AU/E2E primary sequence.

## 9. Reference appendix: OpenCode V2 surface (verified 2026-12-23)

Selected endpoints relevant to the control-plane shape (full spec:
`https://opencode.ai/docs/openapi.json`):

- Sessions: `POST /api/session`, `POST /api/session/{id}/prompt` (queues +
  starts agent; returns on queue, not completion), `POST .../wait`,
  `POST .../interrupt`, `POST .../background`, `POST .../fork`, message
  history via `GET .../message`.
- Permissions: `GET/POST /api/session/{id}/permission`,
  `POST .../permission/{requestID}/reply`, saved-permission CRUD — the
  approvals-over-HTTP pattern CP-2 mirrors.
- Events: `GET /api/event` (SSE, all sessions; volatile by contract — plan
  for resync-after-drop, do not treat the stream as durable).
- Workspace: fs read/list/find, `vcs` status/diff/branch, per-session `diff`,
  `worktree` CRUD (isolation-per-task pattern), PTY with WS connect-tokens.
- Scheduling: `POST /api/experimental/automation` (time/interval/cron
  prompts), `GET /api/experimental/job` + cancel (background jobs, not a
  task queue).
- SDKs: `@opencode/sdk` (in-process host), `@opencode/client` (network),
  Rust SDK. Auth: pairing / server password.
- Gap that justifies keeping this repo's ticket layer: no task/ticket data
  model, no dependencies, no verify contracts, no ledger.
