# Google CLI/TUI exercise run — December 12, 2026

Provider: Google AI Studio OpenAI-compatible endpoint
`https://generativelanguage.googleapis.com/v1beta/openai`.
Model: `gemini-3.5-flash-lite`. Model and cross-provider fallback disabled.
Artifact: exercise/runtime sources committed as `e3e0a11`; invocation began
on the equivalent pre-commit working tree. Fixtures were disposable repositories
with separate preferences/data/home; no product source was edited by the model.

```bash
CODINGAGENT_RUN_STACK_EXERCISES=1 python -m pytest \
  tests/e2e/test_stack_exercises_live.py -p no:logging --timeout=300 \
  -o addopts='' -q --tb=short -r fEs --junitxml=stack-exercises-google.xml
```

**Result: 2 passed, 6 failed, 4 skipped, 14 warnings in 1,389.93 seconds.**
The local JUnit artifact is in the approved OpenCode temporary directory;
raw logs and credentials are not committed.

| Exercise | Headless | TUI |
| --- | --- | --- |
| Python greeting | PASS, 127.562s | FAIL, 220.983s, wait timed out |
| Python invoice | PASS, 126.637s | FAIL, 220.857s, wait timed out |
| Node pagination | FAIL, 125.331s, CLI exit 1 | FAIL, 220.655s, wait timed out |
| Node async | FAIL, 127.107s, CLI exit 1 | FAIL, 220.662s, wait timed out |
| TypeScript total | SKIP, missing `tsc` | SKIP, missing `tsc` |
| Go normalize | SKIP, missing `go` | SKIP, missing `go` |

## What the evidence establishes

- Both Python headless cases reached terminal completion, modified source and
  passed independent sandboxed grading without changing protected tests.
- No TUI matrix task reached the required terminal receipt before its 220s
  wait expired. The harness does not answer arbitrary approvals automatically.
  Logs include waits followed by bash denial/cancellation and post-shutdown
  rollback; unresolved approvals must be distinguished from model failure.
  This run does **not** isolate each timeout's underlying cause.
- Node headless cases exited 1. Retained traces show reads and no successful
  mutating call; final source is unchanged. The captured CLI stdout/error was
  not exported by the harness, so the exact rejection path cannot responsibly
  be attributed solely to the provider or verifier. Standalone Node verifier
  coverage is independently deficient by source inspection (audit M7).
- After all workers finished, each failed workspace matched its original
  editable source and all protected files remained unchanged. This is a
  post-run observation, **not proof of timely settlement at the timeout**.
  Late writes/logs and rollback after UI teardown reinforce lifecycle findings.
- Repeated config-reload callbacks published provider metadata after bus
  shutdown. There is also an OpenAI preset/adapter import error in logs;
  that is not evidence that the explicitly selected Google route fell back.
- TypeScript and Go are prerequisite-blocked. No toolchain was installed and
  no model competence is inferred for those four skipped interface cases.

## Required follow-up

DP-1/2/3: owned callbacks, scoped gates, bounded worker teardown.
DP-5: explicit exact-command approval policy for exercised test commands,
bounded redacted CLI failure artifacts, pending-approval diagnostics, standalone
Node/mixed-stack verification and sandbox/toolchain preflight before paid calls.
DP-10: isolate global reloader/provider state in repeated TUI tests.
Only after these changes should authorized focused live reruns replace this
baseline. Do not weaken completion/verification assertions to turn failures green.

The earlier standalone Google greeting TUI smoke passed once in 128.04s.
That older task/harness pass is not parity evidence for this matrix.
