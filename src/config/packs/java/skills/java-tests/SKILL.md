---
name: java-tests
description: Write and repair Java UI tests that last, with rules for selectors, waits, data and evidence.
---

# java-tests

## Selectors that last

Choose a selector by what the user sees and the page promises: an id, a
name, a label, or the visible text of a button. In Selenide,
`$(byId("save"))`, `$(byName("email"))`, `$(byText("Save"))`; in plain
Selenium, `By.id`, `By.name`, `By.cssSelector("[aria-label=...]")`. A CSS
class or an XPath breaks when the design changes.

## Wait for a state, not for a time

`Thread.sleep(500)` waits for a guess. Wait for what the test needs:
Selenide's `$(".saved").shouldBe(visible)` or a `WebDriverWait` for an
element or a condition. A fixed wait hides a slow page and fails on a
fast one.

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
it, read the screenshot and the page source of the failed run: Selenide
and Allure attach the screenshot of the failed step, and
`driver.getPageSource()` shows what the page really held. Change the
selector to what the evidence shows, not to what makes the test green.

## A repaired unstable test runs several times

One green run is not a repair. Run the repaired test several times —
repeat the build-tool command — before it counts as repaired. If it is
still unstable, the cause was not found.

## When the product is wrong

The test stays red. The answer is a bug report: steps, expected, seen,
proof. Do not make the test weaker to make it pass.
