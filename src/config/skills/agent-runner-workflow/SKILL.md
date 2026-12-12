---
name: agent-runner-workflow
description: Change AgentRunner safely.
author: CodingAgent
tags: [workflow, orchestration, agent-runner, routing, state]
compatibility: [CodingAgent]
version: 1.0.0
---

# Skill: AgentRunner Workflow Changes

## When to Use
Load this skill when changing orchestration flow, node behavior, routing, run state, or workflow topology.

## Current Model
- The live engine is the native async 6-stage `AgentRunner` (`initialize -> agent_loop -> [approval | verify | compact | finalize] -> END`).
- LangGraph `StateGraph` is not used on the live path. Do not add LangGraph-only patterns.
- Key files: `src/core/orchestration/runner.py`, `graph/builder.py`, `graph/canonical_routing.py`, `graph/nodes/*`, `graph/state*.py`.

## Change Rules

1. **Pick the right layer.**
   - Node behavior: `graph/nodes/*`
   - Transition decisions: `graph/canonical_routing.py`
   - Assembly/wiring/compat entrypoints: `graph/builder.py` / `runner.py`
   - State fields/schemas: `graph/state.py` and `graph/state_schemas.py`

2. **Preserve invariants.**
   Keep strict node-boundary schema validation, `history`/`verified_reads` merge-or-replace list semantics, `recursion_limit` enforcement, cancellation/timeout/token-budget/loop-limit behavior, and fail-closed settlement/verification contracts.

3. **Do not reintroduce framework bloat.**
   Prefer explicit Python control flow and typed state over hidden channel/reducer behavior. Keep crash-recovery snapshots redacted/JSON-safe.

4. **Test the workflow contract.**
   Add/update focused routing/node/runner tests for the changed transition, including failure/denial/cancel paths. Run relevant unit/integration tests before claiming completion.
