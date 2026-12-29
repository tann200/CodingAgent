---
name: playwright-checks
description: Type-check a Playwright project and run one test or the related tests here.
---

# playwright-checks

## Type check

`npx tsc --noEmit` checks the types without building. If the project has its
own script (`npm run typecheck`), use that one.

## Run one test

`npx playwright test <file> --grep "<title>"` runs one test by its file and
title. The title is one argument: quotes, `$`, `(` and umlauts stay as they
are, and no shell re-reads them. The package manager of the project reaches
the local Playwright — `npx` for npm, `pnpm exec playwright test ...` for
pnpm, `yarn playwright test ...` for yarn; the lock file names the manager.

## Run the related tests

After a change, run only the test files for the code you changed, not the
whole suite. A project that is part of a larger one is read on its own: its
lock file and config decide, not the repository above it.

## Allure 3

With Allure 3 in the project, run through `allure agent -- <command>` so the
local run keeps the full record of Allure.

## What is not the fault of the code

No network and no browser are not a failure of the code. A test that needs a
browser, a server or a grid names that environment; say so, do not repair the
test for it.
