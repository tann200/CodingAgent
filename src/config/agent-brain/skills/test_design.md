---
name: test_design
description: Design a test: which level, which cases, how to name.
triggers: [test, tests, testing, unit test, integration test, coverage, test design, cases]
roles: [coding, reviewer, tester]
---
# Skill: Test Design

## When to Use
Write or review a test: a new behaviour, a bug (see the `bug_report` skill), or a coverage gap.

## Strategy
A test is a claim with a boundary: it states what must hold, and it fails when it does not. Design the claim before writing the code.

## Execution Steps

1. **Which level.** Unit for one function or module with no I/O; integration for the seam between components; e2e for the user's path. The cheapest level that proves the claim wins, and a bug belongs to the level of the bug, not the level of the fix.
2. **Which cases.** The happy path, the boundaries (empty, one, many, the maximum), the failures (invalid input, the missing file, the cancelled run), and the regression: every bug carries the test that proves it, red before the repair.
3. **How to name.** The name states the claim: what is tested, under what condition, what must happen — `test_subject_condition_expectation`. A test that proves little (a tautology, a mock of itself, an assertion on a constant) is replaced, not kept.
4. **Make it fail first.** A new test must fail without the change and pass with it; a test that passes either way proves nothing.
