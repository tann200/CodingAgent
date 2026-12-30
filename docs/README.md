# Documentation map

## Current sources

1. [System specification](SPEC.md): mandatory invariants.
2. [Tasklist](TASKLIST.md): the only backlog, including priorities, status,
   implementation cards, historical findings and validation commands.
3. [December 30 audit](audit/2026-12-30-full-engineering-audit.md): the newest
   full assessment, with the plan for what comes next.
4. [December 13 review](audit/2026-12-13-remediation-review.md):
   corrected CI attribution and the lifecycle issue map.
5. [README](../README.md) / [guide](GUIDE.md) / [architecture](../ARCHITECTURE.md):
   current commands, runtime boundaries and limitations.
6. [December 12 full-stack/TUI audit](audit/2026-12-12-full-stack-and-tui-audit.md):
   scoped evidence and findings, not a universal readiness certificate.
7. [Shared exercise instructions](../tests/exercises/README.md):
   CLI/TUI matrix, opt-in and toolchain requirements.

## Evidence and history

- `audit/`: frozen dated assessments. A historical finding is not automatically
  still present, nor is a “fixed” addendum sufficient without current tests.
- [Full audits](audit/2026-12-12-full-stack-and-tui-audit.md) are preserved in
  date order: [Dec 12](audit/2026-12-12-full-stack-and-tui-audit.md),
  [Dec 10](audit/2026-12-10-full-engineering-audit.md),
  [Dec 7](audit/2026-12-07-orchestration-tools-prompts-audit.md),
  [Dec 2](audit/2026-12-02-full-engineering-audit.md),
  [Nov 30 delta](audit/2026-11-30-delta-audit-and-local-harness-comparison.md),
  [Nov 29](audit/2026-11-29-full-engineering-audit.md),
  [Nov 28](audit/2026-11-28-full-engineering-audit.md),
  [Nov 28 follow-up](audit/2026-11-28-follow-up-audit.md),
  [Nov 16](audit/2026-11-16-full-engineering-audit.md),
  [Nov 9 tools](audit/2026-11-09-tools-and-graph-workflows-audit.md) /
  [TUI](audit/2026-11-09-tui-subsystem-audit.md),
  [Nov 3 tools](audit/2026-11-03-tools-and-graph-workflows-audit.md) /
  [TUI](audit/2026-11-03-tui-subsystem-audit.md), and
  [Oct 9](audit/2026-10-09-engineering-audit.md).
- Historical [Nov 9](audit/2026-11-09-consolidated-remediation-roadmap.md) and
  [Nov 3](audit/2026-11-03-consolidated-remediation-roadmap.md) remediation
  roadmaps remain evidence, not active queues.
- `measurements/`: dated provider/hardware/protocol observations, not SLAs.
- `analysis/`: dated cross-system assessments and reference catalogues,
  including the 2026-12-25 tool catalogues (CodingAgent, OpenCode) and their
  strengths/gaps analysis.
- Superseded plans and the task diary are available in Git history at
  `c104e7f`. Unmatched historical findings remain open under DP-10.
