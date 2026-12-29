---
name: ci_failure_triage
description: Triage/fix CI failures from GitHub Actions, Jenkins, Allure, or JUnit reports.
triggers: [ci, github actions, workflow, failing job, red ci, flaky test, e2e failure, smoke failure, jenkins, allure, junit, test report]
roles: [debugger, reviewer, operational]
---
# Skill: CI Failure Triage

## When to Use
Apply when a CI run fails, is flaky, or blocks merge/push — GitHub Actions, Jenkins, or any job that produces a test report (Allure results or report folder, JUnit XML).

## Strategy
Use evidence from the failing run, reproduce locally, fix the root cause, and revalidate before pushing. Do not weaken tests to make CI green. Say "the cause is X" only with proof: the report line, the local run, or the code that shows it.

## Execution Steps

1. **Identify the failing scope.**
   For GitHub Actions use `gh run view <id> --json status,conclusion,jobs` and `gh run view <id> --log-failed` (or the CI UI). For Jenkins or a local report, go to step 2. Capture the exact job, test, and error.

2. **Read the test report with `test_report`.**
   Point `source` at the report: a folder (`allure-results`, `test-results`, `playwright-report`), one `junit*.xml` file, a zip downloaded from the CI server, or the http(s) address of one Jenkins build. For a Jenkins address the user's saved settings are used: `codingagent ci add ADDRESS` saves the address, the user name and the API token (the token is asked for without showing it, or comes from `CODINGAGENT_JENKINS_TOKEN`); `codingagent ci test` says who is signed in and whether jobs can be read; `ci remove` forgets them. The token travels only to the saved server, never in the address. The answer is an overview: every total, the failure groups largest first, and how many files could not be read. Work the largest group first — it explains the most tests. `group=<number>` gives the cases of one group; `test=<name>` gives the full message and trace of one test. `status=` and `team=` narrow the view. When the address is a **master** build that starts several teams, pass `teams=True`: the answer gives one line per team (result, failed, broken, total, address) and says which model was found — downstream jobs or pipeline stages — then the failure groups over all teams, each naming the teams it spans. A team with no report, never started, broke off, still running, or unreadable is named, not silently green.

3. **Classify the failure.**
   - **Code regression:** deterministic failure on the same command, locally and in CI.
   - **Test fragility/flake:** timing/order/environment sensitivity; passes locally but failed in CI or fails intermittently. The report marks extra tries and unstable tests — an unstable pass is a warning, not a fix.
   - **Environment/capacity:** missing dependency/service/secret, runner capacity, OS-specific path behavior, refused or reset connections.
   - **Expected skip/block:** live-provider/policy-gated job with missing credentials (not a product bug).
   The report's "surroundings" are hints, not a verdict — confirm before believing them.

4. **Place the failure in the code.**
   The group answer gives each case's suite (the test file) and name. Read that file around the failing line. Decide what the failure touches: product code, the test itself, or a fixture/service.

5. **Reproduce locally with the narrowest command.**
   Run the exact failing test/module first (`python -m pytest ... -q --timeout=... -o addopts=''`, or the project's test runner for that one test). Match OS/Python constraints when relevant. A report claim you cannot reproduce is a hypothesis, not a cause.

6. **Fix the root cause.**
   For regressions, fix product code or align tests only when the contract intentionally changed. For flakes, make the assertion/eventual-condition deterministic (wait for real state) without hiding behavior.

7. **Validate and report.**
   Re-run the focused test, then the smallest relevant suite. Push only after green evidence; watch CI and report the run URL/outcome. If blocked by external credentials/capacity, state the blocker explicitly. When reporting a failure you did not fix, include the report evidence: totals, the group's cause, and one full message/trace.
