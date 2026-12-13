# Phase 5 Measurement Baseline (2026-11-29)

**Commit:** `68a64a5`  
**Host:** local macOS development host, Python 3.11+ virtual environment  
**Scope:** offline CLI measurement only. No live provider, external web/MCP server, reverse proxy, or public deployment was exercised.

This document records the first measurement cycle for the rewrite decision gate in
[original Python/MCP proposal](https://github.com/tann200/CodingAgent/blob/c104e7f/docs/archive/2026-11-29-python-viability-tools-mcp-plan.md).
A language rewrite is not justified by this cycle alone; the plan requires a measured
threshold to be breached for two consecutive release cycles.

## Commands and results

### Startup latency

Five sequential local process runs per command, stdout and stderr discarded:

```bash
for i in 1 2 3 4 5; do
  .venv/bin/codingagent --help >/dev/null 2>&1
  .venv/bin/codingagent system-prompt >/dev/null 2>&1
  .venv/bin/codingagent context-report --tier nano --json >/dev/null 2>&1
done
```

| Command | Min (s) | Median (s) | Max (s) |
|---|---:|---:|---:|
| `--help` | 0.0378 | 0.0406 | 0.0452 |
| `system-prompt` | 0.2135 | 0.2177 | 0.2901 |
| `context-report --tier nano --json` | 0.3009 | 0.3105 | 0.3432 |

These are wall-clock observations on one host, not service-level targets.

### Maximum resident set size

One run per command via `/usr/bin/time -l`:

| Command | Maximum RSS |
|---|---:|
| `--help` | 15,941,632 bytes (15.2 MiB) |
| `system-prompt` | 42,876,928 bytes (40.9 MiB) |
| `context-report --tier nano --json` | 52,477,952 bytes (50.1 MiB) |

These are short-lived CLI maxima, not steady-state server or long-session memory.

### Prompt and tool-schema budgets

Collected with `codingagent context-report --tier <tier> --json`. The tier names below are
the CLI aliases; the effective policy tiers are `nano`, `compact`, `standard`, and `frontier`.

| CLI tier | Upfront tokens | Visible tools | Tool-schema tokens | Tool cap | Schema-token cap | Violations |
|---|---:|---:|---:|---:|---:|---|
| `nano` | 2,079 | 10 | 1,159 | 10 | 1,300 | none |
| `compact-flat` | 2,479 | 10 | 1,159 | 10 | 1,300 | none |
| `standard-flat` | 4,264 | 14 | 1,711 | 14 | 1,900 | none |
| `frontier-flat` | 4,820 | 18 | 2,267 | 18 | 2,500 | none |

No MCP servers were configured in this workspace, so no additional MCP tools were visible.
Token counts use the project's deterministic ~4 chars/token estimator, not a provider tokenizer.

## Not measured in this cycle

The following Phase 5 metrics are not claimed as current measurements:

- **Tool-call error rate:** no isolated current measurement was produced. Historical live
  runs reported `0%` malformed tool calls, but that is not the same metric.
- **Task success by tier:** historical `bench-diff` evidence in `docs/TASKLIST.md` reports
  Ollama `compact-flat` at `20/23` effective and Gemini `compact-flat` at `23/23`. No current
  `nano`, `standard`, or `frontier` task-success run was executed in this cycle.
- **Repair-loop count:** the quality report records validation debt and settlement state,
  but repair-loop count is not a standalone emitted metric.
- **Provider-adapter maintenance cost:** no direct engineering-cost measure exists. As a
  rough repository proxy, `src/core/inference/adapters/` contains 5,559 lines across 12
  adapters; since `2026-09-30`, 25 commits touched that directory with 1,831 insertions and
  377 deletions. This is churn, not a maintainability verdict.
- **Steady-state RSS:** not measured. The RSS values above are short CLI process maxima.

## Decision

No rewrite trigger was breached or evaluated against a two-cycle threshold. Python remains
the implementation language under the plan's decision gate. Future cycles should rerun the
same commands and add provider-scoped task success, tool-call error, and repair-loop
measurements before revisiting the language choice.
