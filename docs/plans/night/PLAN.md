# Work for a night, 2026-12-29

For qwen4 in OpenCode, on the owner's Windows computer. The tickets do not depend on each other, except N2 on N1.
Do them in this order. A ticket that does not work out after three honest tries is left, with a note; the next one starts.

## Rules for every ticket

1. Work only in `C:\Users\Kasutaja\repositories\CodingAgent-gpt`, on the branch `feat/night-2`. Never on `main`, never in the folder
   `CodingAgent`: the owner's TUI runs from there.
2. Read `AGENTS.md` first. Write the named test first and see it fail for the right reason. Then the code. One commit per ticket.
3. Python: `.venv\Scripts\python.exe` of this folder, or `..\CodingAgent\.venv\Scripts\python.exe` when there is none. Install nothing.
   Check once that the right code is tested: `python -c "import src,sys; print(src.__path__)"` must name `CodingAgent-gpt`.
4. Before each commit: the named test, the tests of the files you changed, `python scripts/gates.py lint`, `python scripts/gates.py types`.
   Not the whole test suite.
5. Do not change an existing test to make it pass. Do not raise a size limit, add an ignore for a linter, or weaken a safety rule.
6. If the code is not as the ticket says, write down what you found and stop that ticket. Do not guess.
7. Commit messages in simple English: what was wrong, what is different now, which test shows it. Push the branch after every ticket.
8. Never print, log or commit a real API key. Do not open files in the user's data folder; tests use temporary folders.
9. At the end write `docs/plans/night/REPORT.md`: for each ticket done, partly done or left; what you were unsure about; every command you
   ran as proof, with its last lines copied, not retyped. "Not done" is a good answer. A wrong "done" is not.

## N1 — Read a test report (CI-1)

**Why:** the owner wants to ask "what failed and why?" about Allure reports of several teams.

**Files:** new `src/core/ci/__init__.py`, new `src/core/ci/report_files.py`, new `tests/unit/test_ci_report_files.py`.
Real examples with a description of the truth: `tests/fixtures/ci/README.md`. Read it first.

**Do**

1. `read_report(path) -> Report`. `path` is a folder, a file or a `.zip`. Recognize the kind by what is in it, not by its name:
   `*-result.json` (raw), `data/test-results/*.json` (Allure 3), `data/test-cases/*.json` (Allure 2), JUnit XML (root `testsuite` or
   `testsuites`). A folder above them works too.
2. Frozen dataclasses. `TestCase`: `name`, `full_name`, `suite`, `status` (`failed`, `broken`, `passed`, `skipped`, `unknown`), `message`,
   `trace`, `duration_ms`, `start_ms`, `labels` (dict of lists), `history_id`, `tries` (number), `unstable` (passed after a failed try),
   `attachments` (name, type, path inside the report). `Report`: `kind`, `cases`, `unreadable` (paths), `total_files`.
3. Several tries of one test are one case with the result of the last try. Raw: same `historyId`, latest `start`. Allure 3: leave out
   `isRetry: true` and count them. Allure 2: leave out `hidden: true` and count them.
4. JUnit: `<failure>` is `failed`, `<error>` is `broken`, `<skipped>` is `skipped`.
5. A file that cannot be read is listed in `unreadable`. It never stops the rest.

**Traps**

- The content is foreign. XML: refuse a document with a `<!DOCTYPE` or `<!ENTITY` before parsing; no new package.
- Zip: read from the archive, unpack nothing. Refuse names with `..`, a drive or a leading slash. At most 50,000 files, 20 MB per file, 500 MB
  together, counted by what is really read.
- Follow no links out of the folder. Open attachments never; only name them.
- Text can be bytes in another encoding: `utf-8` with `errors="replace"`.

**Done when**

- All four forms of the example give the same seven names, the same four not passed, one skipped, and one unstable.
- The three Allure forms agree in status, message and number of tries.
- A broken JSON file, an XML with `<!ENTITY`, and a zip with `../x` are covered by tests.
- 5,000 raw results, made in the test, are read in under 10 seconds.

## N2 — Group failures by cause (CI-2)

**Files:** new `src/core/ci/failure_groups.py`, new `tests/unit/test_ci_failure_groups.py`.

**Do**

1. `group_failures(cases) -> list[Group]` for cases with `failed` or `broken`. `Group`: `cause` (first line of the message, at most 200
   characters), `cases`, `surroundings` (words that led to it, or empty).
2. The key: the type of the error, the first line of the message with changing parts replaced (addresses and ports, UUIDs, hex ids, times,
   dates, paths, numbers of four and more digits), and the first line of the trace that is not in `node_modules`, `java.`, `jdk.`,
   `org.junit`, `org.testng`, `com.codeborne.selenide` or `site-packages`.
3. An assertion keeps its expected and received values in the key: two different wrong amounts are two causes. A connection that was refused at
   two addresses is one cause, wherever in the tests it happened.
4. `surroundings`: refused or reset connection, unknown host, time limit of a connection, out of memory, session not created, HTTP 502, 503,
   504. It is a hint, not a verdict.
5. The largest group first, then the earliest start.

**Done when**

- The example gives three groups: refused connection (2 tests, `surroundings` filled), 41.5 instead of 42, 17.25 instead of 18.
- 200 invented tests with the same Selenide `Element not found` at one selector are one group; another selector is another group.
- The order and the groups are the same when the input is shuffled.

## N3 — API keys are encrypted on Windows (TUI-8)

This computer runs Windows, so it can really be tested here. Claude reviews it before the merge.

**Files:** new `src/core/security/key_store.py`, `src/core/user_prefs.py`, new `tests/unit/test_key_store.py`.

**Do**

1. `protect(text) -> str` and `reveal(stored) -> str | None`. On Windows with DPAPI for the current user through `ctypes`
   (`CryptProtectData`, `CryptUnprotectData` in `crypt32`, `LocalFree`; the flag `CRYPTPROTECT_UI_FORBIDDEN`), stored as `dpapi:` and base64.
   On other systems `protect` returns the text unchanged; the file is readable only for its owner there already.
2. `UserPrefs.load` reveals every `providers.*.api_key`, `UserPrefs.save` protects it. In memory the key stays plain, so no other file changes.
   `save` must not change `self.data`.
3. A plain key from before is read, and encrypted at the next save.
4. A `dpapi:` value that cannot be revealed, such as after a copy to another computer: the key counts as missing, one log line names the
   provider and never the value, and the next save keeps the stored value unless a new key was set.

**Traps:** no new package. No key in a log, an exception or a `repr`. `strict=True` of `load` keeps its meaning.

**Done when**

- On Windows the text of a key is in no file below the data folder after a save, and after a new load it is there again.
- With a faked other system, the file looks as it does today.
- Point 4 is covered, by a value whose base64 was changed.
- `tests/unit/test_user_prefs*.py` and all tests that name `UserPrefs` pass unchanged.

## N4 — Knowledge of a pack is found (PK-22, first part)

**Why:** `src/config/packs/*/skills/` holds skills for .NET and Godot, but nothing reads them.

**Files:** `src/core/context/agent_brain_loading.py`, new `src/core/packs/pack_skills.py`, new `tests/unit/test_pack_skills.py`.

**Do**

1. `pack_skill_dirs(workdir) -> list[Path]`: the `skills` folders of the packs whose `detect` pattern matches a file of the project. Look at the
   top folder and two levels below it, without `node_modules`, `.git`, `bin`, `obj` and other folders that `src/core/packs/detect.py` skips.
   At most 2,000 entries are looked at.
2. `discover_skills` puts these folders after the user's folders and before the bundled ones, as `bundled`. A skill of the user or the
   project with the same name wins, and `skills.disabled` works.
3. A project without a matching pack: the list of skills is exactly as before.

**Traps:** a pack never comes from the project folder. The list of skills is part of the prompt, so its order must not change from call to
call. `agent_brain_loading.py` has a size limit; put the logic into the new file.

**Done when** a folder with `project.godot` offers `godot-checks`, one with `src/Game/Game.csproj` offers `dotnet-checks`, and an empty one neither.

## N5 — The TUI on Windows

The owner: "ensure that the TUI doesn't have any special requirements and is as platform agnostic as possible."

**Files:** what the failures show, in `tui/tui_src/ui/`; tests only where a test itself assumes Linux.

**Do**

1. Run each file on its own and write down the result:
   `python -m pytest tests/e2e/test_tui_projects.py -q -p no:cacheprovider --timeout=180`, then the same with `test_tui_user_journeys.py`,
   `test_tui_shows_the_work.py`, `test_tui_stream_journeys.py`, `test_tui_sidebar_journeys.py`, `test_tui_layout_journeys.py`,
   `test_tui_menu_focus.py`, `test_tui_approval_dispatch_e2e.py`, `test_tui_settlement_journeys.py`.
2. For each failure find the cause first: run it alone three times, then read the code. Say which of the three it is: the TUI is wrong on
   Windows, the test assumes Linux, or it fails only sometimes under load.
3. Repair the first kind, one commit per cause, with a test that fails before. For the second kind repair the assumption and keep what the test
   proves. The third kind goes into the report only, with the numbers.

**Traps:** a longer waiting time is no repair. No `skip` for Windows.

**Done when** the report has a table: file, passed, failed, cause of every failure, commit.

## N6 — Suggestions for MCP servers are right (part of MCP-1)

Only when time is left.

**Files:** `src/config/mcp/presets/catalog.json`, new `scripts/check_mcp_catalog.py`, new `tests/unit/test_mcp_catalog.py`.

**Do**

1. `time`: the npm package does not exist. The server is `mcp-server-time` on PyPI, started with `uvx`, as `git` and `fetch` are.
2. `github-read`: its npm package is marked as unmaintained. Find the present official way in the README of `github/github-mcp-server`, with
   only tools that read. If you cannot open the page, remove nothing and write it into the report.
3. `scripts/check_mcp_catalog.py` asks npm and PyPI whether each package exists and is maintained, and prints one line for each. It is not part
   of the tests, which use no network.
4. The test checks the form: known program (`npx`, `uvx`), a package name, `readOnly`, no secret value, and that nothing is on in a new
   installation.
