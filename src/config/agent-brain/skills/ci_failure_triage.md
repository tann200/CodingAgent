---
name: ci_failure_triage
description: Triage/fix CI failures.
triggers: [ci, github actions, workflow, failing job, red ci, flaky test, e2e failure, smoke failure]
roles: [debugger, reviewer, operational]
---
# Skill: CI Failure Triage

## When to Use
Apply when a GitHub Actions/CI run fails, is flaky, or blocks merge/push.

## Strategy
Use evidence from the failing job, reproduce locally, fix the root cause, and revalidate before pushing. Do not weaken tests to make CI green.

## Execution Steps

1. **Identify the failing scope.**
   Use `gh run view <id> --json status,conclusion,jobs` and `gh run view <id> --log-failed` (or CI UI) to capture the exact job, test, and error.

2. **Classify the failure.**
   - **Code regression:** deterministic local failure on same command.
   - **Test fragility/flake:** timing/order/environment sensitivity; passes locally but failed in CI or fails intermittently.
   - **Environment/capacity:** missing dependency/service/secret, runner capacity, OS-specific path behavior.
   - **Expected skip/block:** live-provider/policy-gated job with missing credentials (not a product bug).

3. **Reproduce locally with the narrowest command.**
   Run the exact failing test/module first (`python -m pytest ... -q --timeout=... -o addopts=''`). Match OS/Python constraints when relevant.

4. **Fix the root cause.**
   For regressions, fix product code or align tests only when the contract intentionally changed. For flakes, make the assertion/eventual-condition deterministic (wait for real state) without hiding behavior.

5. **Validate and report.**
   Re-run the focused test, then the smallest relevant suite. Push only after green evidence; watch CI and report the run URL/outcome. If blocked by external credentials/capacity, state the blocker explicitly.
