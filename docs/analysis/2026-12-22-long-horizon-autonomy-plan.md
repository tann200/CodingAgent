# Long-Horizon Unattended Autonomy — Research & Implementation Plan

**Date:** 2026-12-22
**Status:** Proposal (no code changed) — grill decisions recorded 2026-12-22 (§7)
**Goal:** Enable codingagent to solve long, chained tasks without user input on
low-VRAM local machines: user gives requirements + goal → agent creates tickets
with acceptance criteria → works them in long turn chains → verifies → reiterates
until done.

---

## 1. What the research says

### 1.1 The core problem is session bridging, not model weakness

Anthropic, *Effective harnesses for long-running agents* (Nov 2025,
anthropic.com/engineering). Even a frontier model looping across context windows
fails in two patterns: (a) it tries to one-shot everything and runs out of context
mid-implementation, leaving the next session a half-built undocumented mess;
(b) a later session sees partial progress and declares the whole job done.

Their fix is a harness pattern, not a bigger model:

- **Initializer agent** (first session only): expands the user prompt into a
  comprehensive **JSON feature list** — every feature with end-to-end verification
  steps and `"passes": false` — plus `init.sh`, a progress file, and an initial
  git commit. JSON over Markdown because models edit JSON less destructively.
- **Coding agent** (every later session): a fixed "get your bearings" routine —
  read the progress file + git log, run a basic end-to-end smoke check to catch a
  broken state, then pick **exactly one** not-yet-passing feature, work it, verify
  it as a user would, flip only its `passes` field, commit with a descriptive
  message, append to the progress file.
- Strong anti-cheat wording: *"It is unacceptable to remove or edit tests."*

### 1.2 Long-horizon decomposition works (PARC)

PARC (arXiv 2512.03549, Dec 2025): hierarchical multi-agent coding agent for
long-horizon tasks — planner decomposes, executor works leaf tasks, a
self-reflection pass after each step triggers re-planning when reality diverges
from the plan. The relevant transferable idea for a single-agent harness is the
**plan→act→reflect→replan cycle**, which this repo already half-has (replan
triggers, repeat-guard, todo DAG).

### 1.3 Goal drift is the dominant failure mode across the literature

- OpenAI Codex issue #67675 (*Codex Long-Horizon Agent Reliability*): keep a
  **durable, user-approved goal and acceptance criteria across turns and
  compaction**; persist decisions, evidence, blockers.
- sarkars/agent-failure-modes (*goal-drift-across-turns*): recency-weighted
  attention deprioritizes the original request as the window fills — the harness
  must **re-inject the goal every turn**, not rely on it surviving in history.
- loopandretry (*Goal drift: multi-agent crews*): bound the chain — cap rework
  loops like a retry budget.

### 1.4 Small context windows are workable — NVIDIA "You Don't Need Long Context"

Belcak et al., arXiv 2611.05306 (Nov 2026): frontier models sacrifice little or no
task accuracy under frequent compaction with short contexts; SWE tasks don't
collapse even at ≤1 action per context. Practical toolbox (via the PatchPal /
wiseprobe implementation, blog.wiseprobe.io Dec 2026):

1. **Tell the harness the real server window** (not the model-name default).
2. **Cut fixed overhead**: fewer tool definitions (tool schemas alone cost ~5.9K
   tokens of a 16K window in their harness; ~1.1K with a core-tool subset).
3. **Cap tool output relative to window** (~15%, min 2K chars) and make the
   truncation message *tell the model how to fetch the rest* ("to continue,
   call read_lines from line 169").
4. **Teach selective reading**: grep/head/wc first, then read small ranges; never
   dump whole files.
5. **Compact to a forward-looking handoff note, not a backward summary**:
   objective, established facts, changes made + verified, checks run, dead ends,
   remaining plan, immediate next step — capped ~10% of window. The summary looks
   back; the note looks forward.
6. **Keep full history grep-able on disk** so compaction is recoverable.
7. **Spell things out** for small models: working dir, exact tool names, window
   size — small models fill gaps with confident guesses.
8. **Repair malformed tool calls; retry empty responses** (an empty reply is a
   template bug, not "done").

Caveat from the same sources: these techniques make a small *window* usable, not
a small model smarter — one open-weight model dropped 53%→3.6% on SWE-bench at
its tightest setting. Tiny models do best on **focused tasks**: one feature, one
fix, small edits. That is an argument *for* the ticket loop, not against it.

### 1.5 Clarification: front-load it, filter it, then never ask again

- **grill-me** (bradford-marais/grill-me, Claude Code skill): interrogate a plan
  *before* implementation — one question at a time, each with a recommended
  answer, walking the full decision tree; check the codebase before asking
  anything; never ship a half-baked plan.
- **CONTRA** (arXiv 2610.01769): the filter for *which* questions are worth
  asking — a question qualifies only if relevant, unresolved by the spec, and
  **behavior-changing** (two plausible answers produce measurably different
  program behavior). Their plugin outperforms Claude Code/OpenHands built-in
  clarification on F1. Direct prompting and "ask or assume" both miss necessary
  questions or ask useless ones.
- **Ask or Assume** (arXiv 2603.26233): coding agents are optimized for
  autonomous execution but frequently fail on underspecified instructions by
  silently assuming.

**Design consequence for unattended runs:** the agent must NOT ask questions
mid-run (this repo already hard-fails `ask_user` in autonomous mode — correct).
Instead: one **grill pass before execution** converts ambiguity into recorded
decisions + assumptions + acceptance criteria; during execution, a blocking
unknown gets a *documented default* (assumption recorded in the ticket), not a
stall.

### 1.6 Durable execution / crash recovery

The durable-execution pattern (checkpoint each step; resume from last checkpoint;
never re-run completed steps — dbos.dev, reactiveagents.dev) is already the repo's
model: `durable_step_state.py` persists per-step open/mutation/evidence/settlement
with workspace fingerprinting, and `checkpoint_saver.py` persists graph state.

---

## 2. What already exists in this repo (inventory, verified)

| Capability | Where | Notes |
|---|---|---|
| Todo DAG | `src/tools/todo_tools.py` | `manage_todo` with `create/check/update/next/...`, `depends_on` DAG + cycle check, single-active-step `start`, atomic dual-write `.codingAgent/todo.json` + `TODO.md` with backups; all-done triggers verification nudge (CP-5) |
| Plan mode + approval gate | `src/core/orchestration/plan_mode.py`, `pipeline/permissions.py` | 21 write tools blocked until user approves; TUI Shift+Tab toggles strategic/operational |
| Autonomous mode | `src/main.py`, `src/tools/tools_config.py`, `src/tools/command_approval.py` | `--autonomous`, fail-closed empty allowlist, `--autonomous-approve TOOL`, `--autonomous-approve-bash EXACT CMD` (no wildcards), sandbox enforcement required |
| ask_user disabled unattended | `src/tools/interaction_tools.py` | returns "proceed with best-effort assumptions" in autonomous/headless mode |
| Checkpoints + resume | `checkpoint_saver.py`, `durable_step_state.py`, `headless_runner.py` | graph-state jsonl checkpoints, per-step ledger, `--continue` / `--resume-session` |
| Compaction | `compaction_engine.py`, `auto_compactor.py`, `compact_node.py`, `compaction_marker.py` | 0.85 threshold, versioned marker, stubs stale tool payloads, per-tier limits (0/1/2 by tier) |
| Verification authority | `completion_contract.py`, `validation_authority.py`, `verification_node.py` | evidence-based completion gate, revision-bound red→green debt, SHA-256-dedup post-edit verification |
| Loop guards | `loop_guards.py`, `frontier_repeat_guard.py`, `permission_policy.py` | read dedup, degenerate-repetition notice, A/B oscillation block, repeat-replan after 3 failures, doom-loop hard-deny |
| Replan | `frontier_completion.py::compute_replan_trigger` | >200-line patch forces targeted replan; `use_replan` routing flag |
| Clarification *detection* | `completion_contract.py::_CLARIFICATION_PATTERNS` | detects the model asking instead of acting → classified, not treated as completion |
| Skills system | `src/tools/skill_tools.py`, `agent_brain_loading.py` | progressive disclosure, workspace overlay, 11 agent-brain + 8 bundled skills |

### Confirmed gaps

1. **No "grill me" / requirements-elicitation skill** anywhere; no clarification
   *stage* (only detection of model-initiated clarification).
2. **No ticket artifact with acceptance criteria.** `manage_todo` steps have no
   acceptance-criteria / deliverables / verification-command fields, and todos are
   not re-injected as a durable goal anchor.
3. **No initializer→worker two-prompt pattern** (Anthropic §1.1): nothing expands
   a goal into a checked feature/criteria list, and nothing runs a
   "get-your-bearings" resume routine that smoke-checks state before working.
4. **Autonomous bash approval is exact-command-only** — an unattended long run
   needs every anticipated command pre-listed, which is impractical for open-ended
   ticket work unless the allowlist is generated from the plan.
5. **No small-window harness tuning**: no window-relative tool-output caps with
   continuation hints (PatchPal §1.4 items 3–4), and compaction summaries are
   backward-looking (`_summarize_messages` summarizes history) rather than
   forward-looking handoff notes.

---

## 3. Proposed solutions (phased)

### Phase A — Ticket artifact + goal anchor loop *(highest leverage, lowest risk)*

Build the Anthropic §1.1 pattern on top of `manage_todo`:

1. **Extend the todo step schema** into a tracker-agnostic ticket: stable ticket
   ID (assigned at create, never reused), `acceptance_criteria` (list),
   `deliverables` (paths), `verify` (validation command or null), `assumptions`
   (list), `research_mode` (online/offline, see Phase E). New action `detail` or
   extended `create` fields; JSON + Markdown writers keep the dual-write
   invariant — the human-readable Markdown and the machine-readable JSON are the
   same ticket rendered twice. Implementation note: `todo_tools.py` sits exactly
   at the 800-LOC ceiling, so schema/render/ID logic goes into a new helper
   module (e.g. `src/tools/_todo_tickets.py`) with re-export, following the
   `file_lock.py` extraction precedent.
2. **Ticket interchange seam** (external trackers, e.g. Jira): the local
   artifact stays canonical; a thin adapter layer (protocol + field mapping,
   e.g. ticket→Jira-payload) allows export/sync without the agent loop knowing
   about any tracker. Mapping is offline — no silent network calls; sync is an
   explicit operator action. See §4.
3. **`--goal` / ticket-init flow**: a first-pass "initializer" prompt that turns
   the user's requirements into todo steps with acceptance criteria and
   verification commands, using a JSON feature-list discipline (criteria are
   immutable once set; only status fields may change — enforced by
   read-before-write + audit, and by prompt wording per Anthropic's
   anti-cheat phrasing).
4. **Goal re-injection**: render the original goal + current step + acceptance
   criteria into the prompt anchor every turn. `loop_guards.py::render_active_plan_anchor`
   already exists for ≥2 steps — extend it to include the goal statement and the
   active step's criteria (drift mitigation per §1.3).
5. **Per-ticket verification**: when `manage_todo(check)` fires, run the step's
   `verify` command through the existing validation-authority path so a ticket
   cannot close without its acceptance evidence (revision-bound debt already
   prevents stale greens).
6. **Reiterate**: when all steps close, the CP-5 verification nudge already
   fires; add a bounded "audit pass" (max N=1) that re-checks the whole criteria
   list end-to-end before declaring done — the anti-premature-victory guard.

### Phase B — Grill stage (front-loaded clarification)

1. **New bundled skill** `src/config/agent-brain/skills/requirements_grill.md`
   adapting grill-me + CONTRA discipline: before any mutating work, walk the
   decision tree one question at a time *with recommended answers*; only ask
   **behavior-changing** questions (CONTRA qualification); check the codebase
   before asking; resolve everything into an explicit **decision record**
   (`.codingAgent/decisions.json`: question, chosen answer, rationale, assumed
   defaults, open risks).
2. **Unattended variant**: in autonomous mode the grill pass cannot ask the
   user — instead it must *pre-answer every qualifying question itself* with a
   documented assumption, and record assumptions in each ticket's
   `assumptions` field (Phase A). Mid-run blocking unknowns → documented default
   + flag, never a stall (this matches the existing `ask_user` autonomous
   contract).
3. `submit_plan_for_review` is already a reserved-but-unimplemented name in the
   denial lists — the grill stage's output could legitimately register under that
   name (plan review artifact) or a new one; decision needed at implementation.

### Phase C — Small-window harness tuning (low-VRAM machines)

Port the PatchPal/NVIDIA techniques (§1.4), tier-gated like everything else:

1. **Window-relative tool-output cap** with continuation hint in the truncation
   message (~15% of active window, min 2K chars) for `small`/`compact` tiers;
   the hint teaches "call read from line N" (bounded document reader).
2. **Forward-looking handoff compaction** for small tiers: replace
   `_summarize_messages`' backward summary with the handoff-note structure
   (objective / facts / changes+verified / checks / dead ends / next step),
   capped ~10% of window, triggered at 80% like PatchPal. Keep the existing
   versioned marker + full-history-on-disk (already true via session store) so
   compaction stays recoverable.
3. **Fixed-overhead audit**: measure the tool-schema token cost of the full
   registry on the small tier; consider a core-tool subset (read/edit/write/bash
   only) for `nano`/`compact` — smaller schema *and* fewer wrong-tool picks by
   small models.
4. **Prompt spelling-out** for small tiers: working dir, exact tool names, window
   size, read limits (PatchPal §7) — most of this already lives in tier prompts;
   verify and extend.
5. Explicit-window plumbing already improved (`provider_context.py` CTX-BY-MODEL
   change): the harness now plans against the probed server window, which was
   PatchPal trick #1. Done.

### Phase D — Operational runbook for unattended runs

1. **Allowlist generator**: derive `--autonomous-approve-bash` entries from the
   plan's declared `verify` commands + `init.sh`-style setup commands at ticket
   creation time, so the operator approves the *plan's* commands rather than
   guessing up front. Still exact-match, still fail-closed — just pre-computed
   from an artifact the user reviews.
2. **Crash-resume routine**: document the `--continue` + durable-step-ledger +
   checkpoint path as the "get your bearings" entry for unattended restarts
   (session bridging without a human).
3. **Budget/loop sizing for long runs**: `max_turns=50` / `max_tool_calls=30`
   defaults are per-task; a ticket-loop driver needs either a raised budget per
   ticket or one run per ticket. Recommendation: **one run per ticket** — the
   loop driver (below) spawns `codingagent --task "..." --autonomous ...` per
   ticket, which keeps each run inside existing limits, gets a fresh small
   context per ticket (ideal for small models, per §1.4), and makes crash-restart
   per-ticket.

### The outer loop (driver)

Minimal, no new orchestration inside the graph (SPEC-safe): a thin
**ticket-loop driver** (CLI subcommand, e.g. `codingagent ticket-loop --goal-file
goal.md`) that: reads the todo artifact → picks `next` step → spawns one
headless autonomous run scoped to that step (allowlist from its `verify` command)
→ on exit, checks the step's acceptance evidence → marks done/blocked → repeats
until all done or a blocked-step budget is hit (goal-drift chain bound, §1.3).
This reuses every existing primitive and keeps the 400-LOC pipeline caps intact
(it's a CLI service, not a graph node).

### Phase E — Research stage + tiered zero-registration MCP

Grill-session decisions (§7); implementation lands after A+D.

1. **Research stage**: a dedicated pass whose findings feed the tickets
   (grounding `acceptance_criteria`/`assumptions`). Repo exploration is always
   available and is the baseline (`grep`/`glob`/`read_file`, explore subagent).
2. **Web research is operator-gated and default-deny** (OpenCode websearch
   pattern — tool visibility *is* the consent gate):
   - Search runs only through a *configured* provider (API-key env gate; the
     provider choice is the trust decision).
   - Page fetches must match an operator-maintained domain allowlist
     (`research.allowed_domains`), validated at fetch time and on every redirect
     hop (reuses existing SSRF containment). Fetched content stays wrapped as
     untrusted.
   - No mid-run prompts: consent is the configuration act.
3. **Tiered bundled MCP set** — one switch (config or run flag), no per-server
   registration:
   - **T0**: native tools, no MCP (existing `web_search`/`fetch_url`,
     provider/permission-gated).
   - **T1**: remote MCP, zero local code — flip the `docs` preset from
     `npx @upstash/context7-mcp` stdio to the context7 remote endpoint; network
     and consent still required.
   - **T2**: local stdio servers with pinned versions (playwright/browser,
     fetch, git) — enabled by the switch; existing trust/pinned-transport checks
     apply; fail-closed → degrade to no MCP tools when the runtime is missing or
     offline, never a silent skip.
   - `codingagent mcp warm` pre-caches T2 packages so air-gapped machines run
     offline after warm-up.
   - Goal setup may *narrow* the enabled set per goal but never widen it (no
     silent approval widening).
4. **MCP management on user request**: the agent may add a new local MCP server
   or enable/disable a configured one **only on explicit user request in a
   session** — never model-spontaneously. Implemented as a new mutating tool
   (e.g. `manage_mcp`) wrapping the existing config paths (`upsert_mcp_server`,
   enable/disable helpers), inheriting the AGENTS.md mutating-tool contract:
   permission metadata, workspace confinement, entry validation (secret literals
   rejected — env-var names only), audit/trace events, rollback. Local stdio
   servers only; remote servers stay a CLI-operator action. Changes needing a
   manager reload are reported, not silently applied.
5. **Offline degradation**: repo + pre-warmed corpus; tickets record
   `research_mode: offline`; acceptance criteria must not silently assume
   external facts.

---

## 4. What we deliberately do NOT do

- **No network sync inside the agent loop** — the local JSON+Markdown artifact
  is the canonical ticket; the schema (stable ID, acceptance criteria, verify,
  assumptions) is tracker-agnostic so external trackers (e.g. Jira) attach via
  the Phase A.2 adapter seam: offline field mapping/export as an explicit
  operator action. No auth tokens or network surface in the run path.
- **No LangGraph or new graph orchestration** — already excluded by SPEC; the
  driver is process-level, not graph-level.
- **No silent approval widening** — exact-command allowlist and fail-closed
  sandbox stay; the Phase-D generator only *pre-computes* what the operator
  would otherwise type.
- **No mid-run questioning in unattended mode** — `ask_user` stays disabled;
  ambiguity is resolved before execution (Phase B) or defaulted-with-record.

## 5. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Small model writes loose handoff notes → detail lost per compaction | Cap note at ~10% window but keep full history on disk (grep-able); verify-with-evidence per ticket bounds damage |
| Model marks criteria done without real verification | Acceptance `verify` command runs through validation authority; revision-bound debt; CP-5 nudge; audit pass |
| Goal drift across many compactions | Goal + active criteria re-injected every turn (anchor extension) |
| Unbounded rework loop on a stuck ticket | Blocked-step budget in the driver; existing repeat-guard + repeat-replan |
| Exact-command allowlist too rigid for open-ended work | Generator from plan's declared commands; operator reviews the generated list once per goal |
| One run per ticket costs startup overhead | Acceptable: fresh small context per ticket is a feature on low-VRAM hardware (§1.4) |
| Allowlisted web source serves adversarial content | Existing untrusted wrapping; research findings recorded as assumptions, not facts; acceptance criteria require local verification |
| Tier-2 stdio servers fetch code on first use | Pinned versions + `mcp warm` pre-cache + fail-closed offline; single-switch consent gate |
| `manage_mcp` config mutation abused via prompt injection | Explicit user request only; local-stdio scope; validated entries (no secret literals); audit + rollback |

## 6. Suggested order

A (artifact + anchor + per-ticket verify) → D (runbook + driver, small) →
E (research stage + tiered MCP + on-request MCP management) →
B (grill skill + unattended pre-answer contract) → C (small-window tuning,
largest surface, benefits from A/B artifacts existing).

Phases A+B+D together deliver exactly the user scenario: goal in → tickets with
acceptance criteria out → unattended chained execution → verify → reiterate →
done. Phase C makes it viable on the low-VRAM boxes.

## 7. Recorded decisions (grill session, 2026-12-22)

| # | Question | Decision |
|---|---|---|
| 1 | What does "agent can do research" mean? | Repo exploration is the baseline; web research = trusted sources with prior agreement (config gates, no mid-run prompts); air-gapped options required |
| 2 | How deep does the MCP effort go? | Zero-registration: bundled servers enabled by one switch, tiered by trust (T0 native provider-gated tools → T1 remote MCP → T2 pinned stdio opt-in), following OpenCode's consent-by-configuration pattern. Fully-automatic provisioning rejected (silent third-party code execution) |
| 3 | How is "trusted" enforced for web research? | Provider gate (configured provider = the consent act) + operator-maintained domain allowlist, default-deny, redirect revalidation via existing SSRF containment |
| 4 | What does research degrade to when air-gapped? | Clean degradation: repo + pre-warmed corpus; tickets record `research_mode: offline`; criteria must not assume external facts |
| 5 | Ticket format and external trackers | Local canonical (Markdown human + JSON machine dual-write); tracker-agnostic schema; Jira-class trackers via an offline adapter seam, never inside the loop |
| 6 | On-request MCP management (addendum 2026-12-22) | The agent may add new local MCP servers, or turn configured ones on/off, only on explicit user request — via a permission-gated mutating tool over the existing config paths, with validation + audit + rollback; remote servers stay CLI-operator-only |

## 8. E2E validation addendum (2026-12-23)

**Result: first full unattended chain success** (Phases A + D validated
end-to-end on local hardware).

Setup: throwaway workspace (`%TEMP%/opencode/ticket-loop-e2e-20261222`),
goal: stdlib-only `fib.py` CLI + `test_fib.py` pytest coverage. Driver
`ticket-loop --timeout 1800 --provider basalt` (local qwen4-35b-a3b), fresh
`.codingAgent/` state.

Chain and evidence:

1. Planning run → 3 tickets with full schema (`ticket_id`,
   `acceptance_criteria`, exact `verify` commands, `deliverables`,
   `assumptions`, `research_mode`, `depends_on`); goal sidecar
   `todo_goal.txt` written. Child exited 1 but the artifact persisted;
   driver schema-validated and continued (by design).
2. T-001 attempt 1 → done (`fib.py` created; child ran its 5-command
   allowlist).
3. T-002 attempt 1 → exit 0 but step not checked; attempt 2 confirmed the
   criteria against the existing artifact and checked the step (ledger:
   2 attempts).
4. T-003 attempt 1 → acceptance gate (full suite + exact outputs) passed;
   step checked.
5. Driver: "all tickets completed", exit 0. Ledger
   `ticket_loop_ledger.json`: `{T-001: 1, T-002: 2, T-003: 1}`,
   `blocked: []`.

Operator-side independent verification (child claims treated as untrusted):
`python -m pytest -q` → 5 passed; `python fib.py 10` →
`0 1 1 2 3 5 8 13 21 34`; `python fib.py abc` → rc 2 + stderr message;
`todo.json` → all 3 tickets `status: done` with full schema intact (no
flattening).

Fixes validated by this run: AU-5 (no cp1257 charmap crash; UTF-8 child
env), lenient-parse + corruption repair (the earlier `\r\n` mid-key
corruption did not recur), artifact-driven completion judgment
(`ticket_loop.py:412-418`) — which absorbed two misleading child envelopes
(see F-1) — and fail-closed per-ticket exact-command allowlists derived
from `verify` (5/1/3 commands; no widening).

Findings:

- **F-1 → AU-9 (engine, P2)**: runs whose acceptance criteria were already
  satisfied by existing artifacts (planning run; T-002 attempt 2; T-003 —
  all `modified_file_count: 0`, verification `not_run`) settled as
  `status=failed` / receipt `outcome=blocked` / `settlement=rolled_back`,
  even though the model correctly concluded "already done" and checked the
  TODO step. The driver's artifact-based judgment absorbed this, but child
  rc/receipt are misleading and any automation trusting them would
  misreport. Fix: a no-change run that verifies existing artifacts should
  settle `completed` with evidence (C-1 lesson: classify failure before
  status).
- **F-2 (model behavior, no action)**: T-002 attempt 1 exited 0 without
  checking the step; the attempt budget + retry prompt handled it exactly
  as designed.

Parallel workstreams (recorded elsewhere): Mode A/B decisions and ticket
policy → `2026-12-23-autonomy-plugin-architecture.md` + TASKLIST (AU);
plugin-ization sequencing → validated first (this addendum), then the
AU-1→4 chain; game research → `2026-12-23-ai-game-dev-use-cases.md`
(research only); control-plane side goal →
`2026-12-23-control-plane-feasibility.md` + TASKLIST (CP-1..6), local-only
scope, no memory tiers.

Next: AU-9 fix; AU-1→2→3→4 plugin chain; AU-6→7→8 with a project-agnostic
quality goal; then Phase E.

## 9. Owner contract addendum (2026-12-25)

Owner decision (TASKLIST AU-10): CodingAgent gets as much detail as it
needs, then churns away on the task. Tier differentiation:

- **SMALL (9–15B)** — exhaustive front-load via the Phase B grill:
  interactive sessions ask CONTRA-filtered behavior-changing questions one
  at a time, each with a recommended answer (ask-when-present decision);
  unattended runs pre-answer every qualifying question into documented
  assumptions (`decisions.json` + ticket `assumptions`). Then churn
  silently: small focused tickets, one at a time, no mid-run stalls,
  documented defaults for blocking unknowns (§1.5 design consequence).
- **MEDIUM** — verbal clarification is fine; leaner ceremony, leanness
  preserved (tier prompt budgets per TG-23).
- **Cross-cutting goal** — quality raised via smaller tasks with bigger
  per-task success; multi-part prompts seed per-requirement tickets (S1
  initializer; TG-34 completion audit over the ledger).

Enforcement grounding: `2026-12-25-harness-task-decomposition-comparison.md`
— no mainstream harness forces decomposition in default interactive mode;
the unattended `ticket-loop` already implements the Anthropic initializer
pattern (E2E-validated 2026-12-23), and the interactive equivalent is the
next slice. Implementation notes: grill output lands in tickets
(`acceptance_criteria` + `verify`) and `.codingAgent/decisions.json`
(redaction-pinned); `submit_plan_for_review` stays reserved; small-tier
grill invocation is harness-driven (deterministic trigger), because
catalog-only tools under-fire on small tiers (TG-27 finding).

## Sources

- Anthropic, *Effective harnesses for long-running agents*, Nov 2025
- PARC: *Autonomous Self-Reflective Coding Agent for Long-Horizon Tasks*, arXiv 2512.03549
- NVIDIA, *You Don't Need Long Context*, arXiv 2611.05306
- WiseProbe/PatchPal, *Harness Tricks for Coding Agents on Local Models with Small Context Windows*, Dec 2026
- CONTRA: *Behavior-Changing Questions for Selective Clarification*, arXiv 2610.01769
- *Ask or Assume? Uncertainty-Aware Clarification-Seeking in Coding Agents*, arXiv 2603.26233
- bradford-marais/grill-me (Claude Code skill)
- OpenAI Codex issue #67675 (long-horizon reliability); sarkars/agent-failure-modes (goal drift)
- Durable execution: dbos.dev, docs.reactiveagents.dev
