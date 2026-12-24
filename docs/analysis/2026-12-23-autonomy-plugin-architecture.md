# Project-Agnostic Autonomy Architecture — Plugin Design & Quality Enforcement

**Date:** 2026-12-23
**Status:** Design (no code changed)
**Prerequisites:** [Long-horizon autonomy plan](2026-12-22-long-horizon-autonomy-plan.md),
[Game-dev use cases](2026-12-23-ai-game-dev-use-cases.md)
**Goal:** Make the ticket-driven autonomy system a project-agnostic, opt-in plugin
where quality and delivery are the only success criteria — time and token cost
are secondary on local hardware.

---

## 1. Design principles

| # | Principle | Enforcement |
|---|-----------|-------------|
| P1 | **Project-agnostic** — the goal can be a game, a QA solution, a documentation product, a library, or anything with a spec. The agent self-determines required tools, additions and checks from the goal text + supplied materials. | Planning prompt reads all supplied docs; ticket schema has no domain-specific fields. |
| P2 | **Quality over speed** — on local hardware (RTX 5070 Ti + 5060 Ti, 96 GB RAM), wall-clock time and token cost are secondary. The run may take hours; it must not take shortcuts. | No timeout-driven "good enough" completion. A ticket is done only when its declared verify commands pass AND an evidence artifact exists. |
| P3 | **Plugin, not core** — the ticket mechanism (schema, driver, planning phase, allowlist derivation) is opt-in. Core keeps simple TODO tracking. | `plugin_tools` config entry; graceful degradation without plugin. |
| P4 | **Evidence-driven completion** — every ticket closure produces a durable artifact (report, log, screenshot, test output). "Done" is a claim backed by evidence, not a model assertion. | Evidence path required in ticket status transition; driver rejects closure without it. |
| P5 | **Fail-closed autonomy** — no silent approval widening; exact-command allowlist + sandbox stay. Unattended runs never widen permissions mid-run. | Existing HS-1 / sandbox invariants unchanged. |
| P6 | **Iterate, don't stall** — when verification fails, the agent repairs and re-runs, not escalates. Retries are bounded per-ticket but generous (quality > speed). | Per-ticket retry budget default raised (e.g. 5); block only on structural impossibility. |

---

## 2. Plugin boundary

### 2.1 What stays in core (builtin)

- `manage_todo` with plain-string steps (legacy TODO.md behavior)
- TODO.md / todo.json rendering and persistence
- Goal sidecar (`todo_goal.txt`) read/write
- File locking, atomic writes, backup rotation

### 2.2 What moves to the plugin (`src/plugins/ticketing/`)

| Module | Current location | Responsibility |
|--------|-----------------|----------------|
| `schema.py` | `src/tools/_todo_tickets.py` | Ticket dict normalization, ID assignment, schema validation, Markdown/JSON rendering, Jira payload |
| `repair.py` | `src/tools/_todo_tickets.py` | Lenient parse + corruption repair (`_repair_corrupted_ticket`, `_parse_lenient_ticket_json`) |
| `driver.py` | `src/cli/ticket_loop.py` | Outer loop: planning run, per-ticket spawns, budget/ledger, crash-resume |
| `planning.py` | (new) | Goal intake, document reading, tool/addition self-determination, ticket decomposition prompt |
| `evidence.py` | (new) | Evidence artifact collection, closure validation, per-ticket report rendering |
| `plugin.py` | (new) | `@tool` registrations, plugin entry point, config manifest |

### 2.3 Integration seams

```
todo_tools.py (core)
  └─ optional import: try schema.normalize_ticket_step
     except ImportError: steps are plain strings only; ticket dicts rejected

main.py dispatch
  └─ "ticket-loop" subcommand checks plugin loaded
     if not: print guidance + exit 1

tools_config.py
  └─ plugin registers its own permission entries at load time
     (ticket tools get WORKSPACE_WRITE; driver gets DANGER)
```

### 2.4 Config

```json
// .codingAgent/config.json or providers.json
{
  "plugin_tools": ["src.plugins.ticketing.plugin"]
}
```

Without this entry, the ticket surface does not exist. `manage_todo` accepts
plain strings; ticket dicts produce a clear error: *"Ticket schema requires the
ticketing plugin. Add `"plugin_tools": ["src.plugins.ticketing.plugin"]` to
your config."*

---

## 3. Quality-first autonomy contract

### 3.1 Success criteria (project-agnostic)

The agent receives:
1. A **goal** (any domain: "build a retro car racing game", "create a QA test
   suite for this API", "produce integration documentation for this library")
2. Optional **supplied materials** (spec docs, product code, reference repos,
   asset guidelines, constraint lists)

The agent must:
1. **Read and internalize** all supplied materials before planning.
2. **Self-determine** what tools, additions, test harnesses, CI gates, or
   artifacts are needed. This is not a fixed list — it depends on the product.
3. **Decompose** into tickets with:
   - `acceptance_criteria`: observable, testable conditions
   - `verify`: commands that prove the criteria (must actually run)
   - `deliverables`: files/artifacts that must exist at closure
   - `evidence`: what artifact proves closure (report, log, screenshot, output)
4. **Execute** each ticket in a fresh headless session (crash-isolated).
5. **Verify** by running declared commands; collect evidence.
6. **Iterate** on failure: repair, re-run, escalate only on structural block.
7. **Report** per-ticket: what was done, what was verified, what evidence exists.

### 3.2 "Done" definition

A ticket is **done** if and only if:
- All `acceptance_criteria` are met (judged by the verify commands passing).
- All `deliverables` exist on disk.
- An `evidence` artifact has been written (path recorded in ticket status).
- The per-ticket report exists (`docs/tickets/rNN-report.md` or equivalent).

A run is **done** if and only if:
- All tickets are done (or explicitly blocked with a recorded reason).
- The goal-level acceptance criteria (if any) are met.
- A summary report exists.

**Not done** if:
- Verify commands were not actually executed (simulated/asserted without run).
- Evidence is a model claim without a backing artifact.
- The agent declared success without running the declared checks.

### 3.3 Time and cost posture — the local-model equation

Frontier-model harnesses are shaped by token cost: aggressive compaction,
strict context budgets, "be concise" system prompts, early termination to
avoid overspend. **None of these constraints apply to local hardware.**

On local hardware (dual RTX, 96 GB RAM, effectively free electricity):

- **Unlimited sessions.** The fresh-subprocess-per-ticket design means the
  agent can work "almost endlessly" — each session picks up from the ledger,
  ticket state, and handoff note. There is no cross-session token budget.
  The only per-session constraint is the context window (handled by fresh
  start + selective reading), not a cumulative cap.
- **No wall-clock timeout pressure.** Default per-ticket timeout raised from
  3600s to 7200s (2h). Total run timeout is advisory, not blocking. A 6-hour
  run that produces verified quality beats a 30-minute run that produces
  unverified claims.
- **Token cost is not a gate.** The agent may use generous context, deep
  exploration, multiple approaches, broad searches, full-file reads. Cost
  optimization is explicitly NOT a design goal. The equation is:
  `cost ≈ electricity ≈ 0`, so spend freely on quality.
- **Retry generously.** Per-ticket retries default to 5 (not 2). A local
  model failing a verify command can attempt 10 repair strategies if needed.
  The cost of a retry is minutes of GPU time, not dollars. Block only on
  structural impossibility, not on "we've tried a few things."
- **Explore without penalty.** The agent can read entire files, run wide
  searches, try multiple implementations, compare approaches — because there
  is no token-cost pressure to be terse or skip exploration.
- **Quality gates are absolute.** A failing verify command blocks closure
  regardless of how many tokens or hours were spent. The gate is the only
  budget: "did it pass?" not "did it pass cheaply?"

**What still matters per-session:** the context window is finite (even 100k+
tokens fill up). The harness handles this via:
1. Fresh subprocess per ticket (no cumulative drift).
2. Selective reading (grep/head first, then targeted ranges).
3. Forward-looking handoff notes on compaction (not backward summaries).
4. Ledger + ticket state as the durable "where am I" anchor across sessions.

The design principle: **the harness removes the cost anxiety; the model gets
to focus entirely on quality.**

---

## 4. Project-agnostic example: QA / testing engineering solution

**Input to the agent:**
- Goal: "Create a comprehensive testing and quality engineering solution for
  this product."
- Supplied: product source code, API docs, existing test stubs, CI config,
  constraint list (e.g. "no external services", "must run offline").

**Agent self-determination (not a fixed template):**
1. Reads product docs → identifies public API surface, critical paths,
   error handling, data boundaries.
2. Determines test types needed: unit, integration, contract, property-based,
   regression, smoke.
3. Determines tooling: pytest + coverage, mypy, ruff, hypothesis, maybe
   playwright for UI, maybe locust for perf.
4. Creates a test harness skeleton if none exists.
5. Decomposes into tickets:
   - T-001: "Test harness infrastructure (conftest, fixtures, markers)"
   - T-002: "Unit tests for module X critical paths"
   - T-003: "Integration tests for API boundary"
   - T-004: "Coverage gate ≥ 80% on new code"
   - T-005: "CI workflow: lint + type + test + coverage"
   - T-006: "Regression suite for known bugs"
   - ... (agent determines based on what it reads)

**Each ticket carries:**
- `acceptance_criteria`: e.g. "pytest tests/unit/test_x.py passes with ≥ 90%
  branch coverage on src/x.py"
- `verify`: `["python -m pytest tests/unit/test_x.py -q --cov=src/x
  --cov-fail-under=90"]`
- `deliverables`: `["tests/unit/test_x.py", "tests/conftest.py"]`
- `evidence`: test output log at `docs/quality/t002-output.log`

**The agent does NOT ask the user** which test types to write. It reads the
product, determines what quality means for THIS product, and proceeds. The
user's goal text + supplied docs are the entire input.

---

## 5. Plugin-ization gaps (from review, to fix)

| Gap | Fix | Task |
|-----|-----|------|
| No builtin-disable mechanism | Plugin adds; core degrades gracefully via optional import | AU-3 |
| CLI subcommand not plugin-aware | Gate `ticket-loop` dispatch on plugin loaded | AU-4 |
| Coupling: driver imports private `_load_todo_json` | Expose public `read_todo(workdir)` in core; plugin uses it | AU-4 |
| Permission metadata doesn't travel with plugin | Plugin registers `permission_kind` on its tools at load | AU-1 |
| Schema entangled in `todo_tools` | Optional import seam; plugin owns schema | AU-2, AU-3 |

---

## 6. Task breakdown

### AU-1: Plugin skeleton and entry point (P1)

**Scope:** Create `src/plugins/ticketing/` package with `__init__.py`,
`plugin.py` (entry point that registers tools + permissions), and config
manifest. Wire into `build_registry()` plugin loading path (already exists via
`plugin_tools` config key).

**Acceptance:**
- `plugin_tools: ["src.plugins.ticketing.plugin"]` in config loads the plugin.
- Plugin tools appear in registry with `origin="plugin"`.
- Without config entry, no ticket tools registered; `manage_todo` rejects
  ticket dicts with clear error.
- Unit test: plugin loads, tools registered, permissions correct.

### AU-2: Schema and repair migration (P1)

**Scope:** Move ticket schema logic from `src/tools/_todo_tickets.py` to
`src/plugins/ticketing/schema.py` and `src/plugins/ticketing/repair.py`.
Keep `_todo_tickets.py` as a thin re-export shim (deprecated) for backward
compatibility during transition.

**Acceptance:**
- All existing tests pass with shim in place.
- Plugin schema module is self-contained (no core imports except `Protocol`
  types).
- Shim emits deprecation warning; removed in next major version.

### AU-3: Optional import seam in core (P1)

**Scope:** Modify `todo_tools.py` to try importing `normalize_ticket_step`
from the plugin; on `ImportError`, fall back to plain-string-only mode.
Ticket dicts in plain-string mode produce a clear error message.

**Acceptance:**
- Without plugin: `manage_todo` with plain strings works; ticket dicts error.
- With plugin: ticket dicts normalize, validate, render correctly.
- No circular imports.
- Unit tests for both modes.

### AU-4: Driver migration and CLI gate (P2)

**Scope:** Move `ticket_loop.py` logic to `src/plugins/ticketing/driver.py`.
Core `main.py` keeps the `ticket-loop` subcommand but gates on plugin loaded.
Expose `read_todo(workdir)` public API in core for the plugin driver to use
(replaces private `_load_todo_json` import).

**Acceptance:**
- `ticket-loop` without plugin: prints guidance, exits 1.
- `ticket-loop` with plugin: runs as before.
- No private cross-boundary imports.
- Integration test: full loop with plugin loaded.

### AU-5: Encoding and spawn fixes (P1, prerequisite for E2E)

**Scope:** Fix `_default_spawn` in driver: set `PYTHONIOENCODING=utf-8`,
`PYTHONUTF8=1` in child env. Guard driver stdout/stderr with UTF-8 reconfigure.
Add spawn-env tests.

**Acceptance:**
- Child process does not crash on cp1257 Windows console.
- Unit test asserts env vars present in spawn call.
- E2E re-run succeeds (or reveals next blocker).

### AU-6: Evidence-driven closure enforcement (P2)

**Scope:** Create `src/plugins/ticketing/evidence.py`. Driver rejects ticket
closure without an evidence artifact path. Per-ticket report template
(`rNN-report.md` pattern). Summary report at run end.

**Acceptance:**
- Ticket marked done without evidence → driver rejects, retries.
- Evidence file must exist on disk at closure time.
- Per-ticket report rendered with: what was done, verify output, evidence path.
- Unit tests for closure validation.

### AU-7: Project-agnostic goal intake and planning (P2)

**Scope:** Create `src/plugins/ticketing/planning.py`. Planning prompt that:
- Accepts any goal domain (not just code).
- Reads supplied materials (docs, specs, code) before decomposing.
- Self-determines required tools, additions, checks from the goal + materials.
- Produces tickets with quality-first acceptance criteria.
- No mid-run questions; blocks only on structural impossibility.

**Acceptance:**
- Goal "create QA solution for this product" + product docs → tickets cover
  test infrastructure, unit/integration tests, coverage gate, CI.
- Goal "build a game" + spec → tickets cover engine, assets, mechanics,
  verification.
- Planning run produces valid ticket schema (passes `validate_ticket_schema`).
- No domain-specific hardcoding in planning prompt.

### AU-8: E2E validation and quality gate (P1, after AU-5)

**Scope:** Re-run `ticket-loop` E2E with a project-agnostic goal (e.g. QA
solution for a small product). Validate: planning → tickets → execution →
verification → evidence → completion. Record results.

**Acceptance:**
- Full chain completes without user input.
- All tickets have evidence artifacts.
- Summary report exists.
- Failures are recorded with repair attempts, not silent skips.

---

## 7. Dependency order

```
AU-5 (encoding fix) → AU-8 (E2E validation)
AU-1 (skeleton) → AU-2 (schema move) → AU-3 (seam)
AU-3 → AU-4 (driver migration)
AU-4 + AU-6 (evidence) → AU-7 (planning) → AU-8 (E2E)
```

AU-5 is independent and unblocks E2E immediately. The plugin chain
(AU-1→2→3→4) can proceed in parallel with quality enforcement (AU-6→7).

---

## 8. What this is NOT

- **Not a framework.** No abstract "task runner" API. The plugin is concrete:
  it reads goals, writes tickets, spawns children, runs commands, collects
  evidence. Project-agnostic means the *goal domain* varies, not that there's
  a plugin interface for arbitrary backends.
- **Not a replacement for interactive mode.** Mode B (approval-gated, user
  in the loop) remains the default for exploratory work. This plugin is for
  unattended execution of well-specified goals.
- **Not time-optimized.** On local hardware, a 6-hour run that produces
  verified quality beats a 30-minute run that produces unverified claims.
  Cost reduction is a future concern, not a design constraint.
