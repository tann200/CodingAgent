---
name: bug_report
description: Write a bug report that is a result: steps, proof, and the smallest example.
triggers: [bug, bugs, report, defect, regression, reproduce, crash]
roles: [coding, reviewer, analyst]
---
# Skill: Bug Report

## When to Use
A test is right and the product is wrong: end the run with a bug report, not a fix, when the task allows it. A task that asks for the repair is not finished with a report.

## Strategy
A bug report is a result when it carries proof. Write it so that whoever gets it needs nothing else, and so that the receipt can say "Bug found".

## Execution Steps

1. **Reproduce it.** The steps run from a clean project; the smallest example shows the bug in the fewest lines.
2. **State expected and seen.** What should happen, and what happens — the two sentences that make the bug a fact.
3. **Attach the proof.** A failing test or the captured scenario with its error; say where in the code the bug lives and how bad it is.
4. **File it.** The report carries the seven fields — steps, expected, seen, proof, the smallest example, where in the code, how bad — and is written under `.codingAgent/bugs/`. `codingagent --bugs` lists the reports; `--bugs N` goes on with one.
