---
name: tool-authoring-safety
description: Safe tool changes (fail-closed).
author: CodingAgent
tags: [tools, safety, permissions, sandbox, audit, rollback]
compatibility: [CodingAgent]
version: 1.0.0
---

# Skill: Tool Authoring Safety

## When to Use
Load this skill when adding a new tool, changing tool schemas/behavior, or wiring a new agent/runtime integration that can invoke tools.

## Core Rules

1. **Single execution path.**
   Model-controlled calls must go through `Orchestrator.execute_tool()` and `tool_execution_pipeline.py`. Do not call registered tool functions or `ToolRegistry.call()` from new agent integrations.

2. **Fail-closed permissions and confinement.**
   New mutating tools require explicit permission metadata and workspace confinement. Fail closed when a permission, sandbox, validation, or boundary dependency cannot enforce its contract.

3. **Read-before-write and validation.**
   For mutating file/shell operations, require read/inspection where applicable, validate inputs/paths, and revalidate targets before commit when state may have changed.

4. **Audit/trace and rollback contract.**
   Emit audit/trace events for sensitive actions. Provide rollback behavior for reversible mutations, or document an explicit non-revertible contract.

5. **Untrusted input treatment.**
   Treat provider responses, repo content, memory, web/MCP content, and hook output as untrusted input. For network/MCP fetch paths, validate initial and final redirect destinations and fail closed.

## Checklist
- Schema/registration updated; tool visible only where intended.
- Focused unit/integration tests cover success, denial, invalid input, and boundary escape cases.
- No secrets/raw sensitive output in logs, prompts, traces, or errors.
