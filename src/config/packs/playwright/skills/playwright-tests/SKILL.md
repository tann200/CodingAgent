---
name: playwright-tests
description: Write and repair Playwright tests that last, with rules for selectors, waits, data and evidence.
---

# playwright-tests

## Selectors that last

Choose a selector by what the user sees and the page promises: a role
(`getByRole`), a label (`getByLabel`), or a test id the project added
(`getByTestId`). A CSS class or an XPath breaks when the design changes;
a role and a label break only when the meaning changes.

## Wait for a state, not for a time

`page.waitForTimeout(500)` waits for a guess. Wait for what the test needs:
`await expect(page.getByText("Saved")).toBeVisible()`, `waitForSelector`,
or a response. A fixed wait hides a slow page and fails on a fast one.

## Own data per test

Each test creates the data it needs and cleans it up, or uses a name no
other test uses. Two tests that share one record fail together and hide
each other's mistakes.

## Page objects as the project has them

Before writing a new helper, look at the page objects the project already
has and extend them. A second way to reach the same page is a second way
to break it.

## Evidence before a selector changes

A selector that stopped matching is a fact about the page. Before changing
it, read the screenshot, the page source and the trace of the failed run:
`npx playwright show-trace <trace.zip>`, the screenshot in `test-results/`,
and the DOM snapshot in the trace. Change the selector to what the evidence
shows, not to what makes the test green.

## A repaired unstable test runs several times

One green run is not a repair. Run the repaired test several times —
`npx playwright test <file> --repeat-each=10` — before it counts as
repaired. If it is still unstable, the cause was not found.

## When the product is wrong

The test stays red. The answer is a bug report: steps, expected, seen,
proof. Do not make the test weaker to make it pass.
