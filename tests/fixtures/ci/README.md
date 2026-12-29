# One test run, four forms

Made on 2026-12-29 by running seven invented Playwright tests, each with one more try, with allure-playwright 3.17.0,
Allure 3.34.1 and Allure 2.46.2. Nothing in it comes from a real project; only the folder name was replaced.

| Folder | What it is |
|---|---|
| `allure3-results/` | raw results: 12 files `*-result.json`, one for every try, and the attachments |
| `allure3-report/` | finished report of Allure 3, without its program files: `data/test-results/`, `data/attachments/`, `widgets/` |
| `allure2-report/` | finished report of Allure 2, without its program files: `data/test-cases/`, `data/attachments/` |
| `junit.xml` | the same run as JUnit XML |

The truth: 7 tests, 4 failed, 2 passed (one of them, "unstable one", only at the second try), 1 skipped.
"login works" and "address is saved" failed for the same reason, a refused connection, at two addresses.
"total is right" and "total with discount" are two different wrong amounts.
JUnit calls a thrown exception `error` where Allure says `failed`.
