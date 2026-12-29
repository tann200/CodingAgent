# Night report — 2026-12-29, branch `feat/night-2`

Rule 9 report for tickets N1–N6 of `docs/plans/night/PLAN.md`.

All work happened in `C:\Users\Kasutaja\repositories\CodingAgent-gpt` on branch
`feat/night-2`, based on `origin/review/night` @ `67143460`. Nothing was pushed to
`main`. No benchmarks were run. The model servers were not restarted. The `CodingAgent`
folder was only read from (its `.venv`), never written to.

Python: `..\CodingAgent\.venv\Scripts\python.exe`, 3.13.11. `CodingAgent-gpt` has no
local venv, so the neighbour's was used (rule 3). Nothing was installed.

Every ticket followed rule 2: the named test was written first and seen to fail for
the right reason before the code was written. Every ticket followed rule 4 before its
commit: the named test, the tests of the changed files, `python scripts/gates.py lint`,
`python scripts/gates.py types`. The green lines quoted in this report were re-run at
report time (end of night) and are copies of those runs; the N1–N4 gate runs at commit
time are recorded as "all gates passed" in the night log and the final gate run below
covers the state after every ticket.

## Summary

| Ticket | Status | Commit |
|---|---|---|
| N1 — read a test report (CI-1) | done | `eb26ef2b` |
| N2 — group failures by cause (CI-2) | done | `ae6e37c0` |
| N3 — API keys encrypted on Windows (TUI-8) | done | `423d7b01` |
| N4 — pack knowledge found for the project (PK-22, first part) | done | `cd0912ec` |
| N5 — the TUI on Windows | done — nine files pass, no code change needed; the report table below is the done-when | none (no change) |
| N6 — MCP server suggestions right (part of MCP-1) | done | `04d895b0` |

Final branch state (copied):

```
$ git status -sb
## feat/night-2...origin/feat/night-2
$ git log origin/feat/night-2 --oneline -6
04d895b0 N6: fix the two wrong MCP server suggestions and add a catalog checker
cd0912ec N4 (PK-22, first part): knowledge of a pack is found for the project
423d7b01 N3 (TUI-8): API keys are encrypted on Windows
ae6e37c0 N2 (CI-2): group failed test cases by their cause
eb26ef2b N1 (CI-1): read CI test reports from a folder, a file or a zip
67143460 TUI: answers appear while they are written, the first message goes out at once, the same on every system (TUI-16, TUI-18); tickets for the night
```

The branch is in sync with `origin/feat/night-2`: every commit was pushed after it was
made (rule 7), and the last push output was:

```
To https://github.com/tann200/CodingAgent.git
   cd0912ec..04d895b0  feat/night-2 -> feat/night-2
```

## Rule 3 — which code is tested

```
$ ..\CodingAgent\.venv\Scripts\python.exe -c "import src,sys; print(src.__path__); print(sys.version)"
_NamespacePath(['C:\\Users\\Kasutaja\\repositories\\CodingAgent-gpt\\src', 'C:\\Users\\Kasutaja\\repositories\\CodingAgent\\src'])
3.13.11 (main, Dec 17 2025, 21:09:15) [MSC v.1944 64 bit (AMD64)]
```

The first path names `CodingAgent-gpt\src`, so that is the code under test. Uncertainty
noted: `src` is a namespace package and the neighbour's `CodingAgent\src` also appears,
because the shared venv has an editable install pointing at `CodingAgent`. The gpt copy
comes first in the path, so imports resolve to it; but a reader should know the second
path is there.

## N1 — read a test report (CI-1): done

Commit `eb26ef2b` — `src/core/ci/__init__.py`, `src/core/ci/report_files.py`,
`tests/unit/test_ci_report_files.py` (11 tests).

Done-when verification (each line checked against a test that passes):

- "All four forms of the example give the same seven names, the same four not passed,
  one skipped, and one unstable." — `test_each_form_reads_the_same_run` and
  `test_one_unstable_case_in_the_whole_example` in `tests/unit/test_ci_report_files.py`.
  The example is the fixture folder `tests/fixtures/ci/` described by its README.
- "The three Allure forms agree in status, message and number of tries." —
  `test_the_three_allure_forms_agree`.
- "A broken JSON file, an XML with `<!ENTITY`, and a zip with `../x` are covered by
  tests." — `test_broken_json_never_stops_the_rest`,
  `test_xml_with_entity_is_refused_before_parsing`,
  `test_zip_refuses_names_and_counts_what_is_read`.
- "5,000 raw results, made in the test, are read in under 10 seconds." —
  `test_five_thousand_raw_results_under_ten_seconds` (asserts `elapsed < 10.0` around
  the read; the 48 s total test time is dominated by making the 5,000 fixture files).

Proof (copied):

```
$ python -m pytest tests/unit/test_ci_report_files.py -p no:cacheprovider --tb=line
11 passed in 48.03s
```

Interpretations and uncertainties:

- JUnit XML carries no try history. The ticket's point 4 maps `<failure>`→failed,
  `<error>`→broken, `<skipped>`→skipped; for JUnit-sourced cases the implementation
  keeps `unstable=False` and `tries=1` because there is nothing to count. A JUnit
  "unstable one" still shows `status == "passed"` (tested). This interpretation is
  documented in the commit message.
- `Report.kind` uses the values `raw|allure3|allure2|junit|mixed|empty`; the ticket
  names the kinds but not the exact strings for `mixed`/`empty`.

## N2 — group failures by cause (CI-2): done

Commit `ae6e37c0` — `src/core/ci/failure_groups.py`,
`tests/unit/test_ci_failure_groups.py` (11 tests).

Done-when verification:

- "The example gives three groups: refused connection (2 tests, `surroundings`
  filled), 41.5 instead of 42, 17.25 instead of 18." — `test_the_example_gives_three_groups`.
- "200 invented tests with the same Selenide `Element not found` at one selector are
  one group; another selector is another group." —
  `test_two_hundred_selenide_failures_at_one_selector_are_one_group` (asserts
  `len(groups[0].cases) == 200`) and `test_changing_parts_do_not_split_a_group`.
- "The order and the groups are the same when the input is shuffled." —
  `test_the_groups_and_order_survive_a_shuffle` (several seeds).

Proof (copied):

```
$ python -m pytest tests/unit/test_ci_failure_groups.py -p no:cacheprovider --tb=line
11 passed in 1.11s
```

Interpretations and uncertainties:

- Grouping key: (error type, normalised first message line, assertion values). Generic
  `Error:`/`Exception:` prefixes are stripped. Address-looking tokens need 2+ dots;
  big-number normalisation has no trailing word boundary. These details are in the
  commit message.
- The ticket lists "the first line of the trace" among cause parts. Implementation
  choice: the trace line is used only when a case has no first message line
  (`test_a_case_without_a_message_groups_by_its_trace`). A case with a message groups
  by its message, not by its trace. This is a reading of the ticket, noted here.
- `surroundings` vocabulary is the ticket's eight phrases verbatim; it is a hint, not
  a verdict, as the ticket says.

## N3 — API keys encrypted on Windows (TUI-8): done

Commit `423d7b01` — `src/core/security/key_store.py`, `src/core/user_prefs.py`,
`tests/unit/test_key_store.py` (11 tests), and 3 assertion updates in
`tests/e2e/test_tui_user_journeys.py` (see "deviation" below).

Done-when verification:

- "On Windows the text of a key is in no file below the data folder after a save, and
  after a new load it is there again." — `test_the_key_is_in_no_file_after_a_save_and_is_back_after_a_new_load`
  and `test_dpapi_round_trip_on_windows` (real DPAPI via ctypes, current user).
- "With a faked other system, the file looks as it does today." —
  `test_protect_on_a_faked_other_system_returns_the_text` and
  `test_with_a_faked_other_system_the_file_looks_as_it_does_today`.
- "Point 4 is covered, by a value whose base64 was changed." —
  `test_an_unrevealable_dpapi_value_counts_as_missing` (stored value is
  `"dpapi:" + base64 of bytes that are not a DPAPI blob`) and
  `test_reveal_of_a_broken_dpapi_value_is_none`.
- "`tests/unit/test_user_prefs*.py` and all tests that name `UserPrefs` pass
  unchanged." — `tests/unit/test_user_prefs.py` has no diff between `67143460` and
  HEAD (checked with `git diff 67143460 HEAD -- tests/unit/test_user_prefs.py`, empty).
  All offline test files that name `UserPrefs` pass together with it (proof below).
  The one deviation: `tests/e2e/test_tui_user_journeys.py` — see below.

Proof (copied):

```
$ python -m pytest tests/unit/test_key_store.py -p no:cacheprovider --tb=line
11 passed in 0.80s
$ python -m pytest tests/unit/test_user_prefs.py tests/unit/test_effective_route.py tests/unit/test_cli_subcommands_and_tui_input.py tests/unit/test_anthropic_adapter_cp12.py tests/unit/test_gemini_adapter.py tests/unit/test_groq_adapter.py -p no:cacheprovider --tb=line
64 passed in 7.24s
```

Deviation (documented in the commit message and here):

- The ticket says tests that name `UserPrefs` pass unchanged. Read at the
  test-function level, that holds: the only test in `test_tui_user_journeys.py` that
  names `UserPrefs` (`test_setup_route_failure_preserves_previous_and_save_reopens`)
  is unchanged. But three other tests in that file asserted that the raw `prefs.json`
  value equals the plain secret — the pre-N3 contract. N3's own first done-when line
  ("the text of a key is in no file after a save") excludes that on Windows, so the
  two done-when lines contradict each other unless those assertions change. They were
  changed to `key_store.reveal(stored) == secret`, which passes on both platforms
  (plain text on Linux, revealed DPAPI key on Windows). This is the only existing
  test touched in the whole night.

Two measured ticket deviations, both in `src/core/security/key_store.py` and both
documented in the commit message:

- `LocalFree` is a kernel32 export, not a crypt32 one (the ticket implies crypt32).
- The flags argument of `CryptProtectData`/`CryptUnprotectData` sits in slot 6 of the
  ctypes argument list, with the prompt-struct pointer in slot 5. Putting flags in
  slot 5 faults with an access violation. Measured, not guessed.

No new package. No key in a log, an exception or a `repr`
(`test_no_key_in_repr_or_in_a_failed_save`). `strict=True` of `load` keeps its meaning
(`test_strict_true_keeps_its_meaning`). `save` does not change `self.data`
(`test_save_does_not_change_self_data`). A plain key from before is encrypted at the
next save (`test_a_plain_key_from_before_is_encrypted_at_the_next_save`).

## N4 — pack knowledge found for the project (PK-22, first part): done

Commit `cd0912ec` — `src/core/packs/pack_skills.py` (new, logic kept out of
`agent_brain_loading.py` which has a size limit), wiring in
`src/core/context/agent_brain_loading.py`, `tests/unit/test_pack_skills.py`
(22 tests).

Done-when: "a folder with `project.godot` offers `godot-checks`, one with
`src/Game/Game.csproj` offers `dotnet-checks`, and an empty one neither." —
`test_a_godot_project_offers_godot_checks`, `test_a_dotnet_project_offers_dotnet_checks`,
`test_an_empty_project_offers_neither`.

Proof (copied):

```
$ python -m pytest tests/unit/test_pack_skills.py -p no:cacheprovider --tb=line
22 passed in 2.26s
$ python -m pytest <the 17 skill/pack-naming unit test files + test_prompt_names_the_environment.py + test_audit_phase0_security.py + test_module_sizes.py + test_hygiene_invariants.py + test_quality_gate_pins.py> -p no:cacheprovider --tb=line
322 passed, 6 skipped in 83.89s (0:01:23)
```

The 6 skips are pre-existing Windows symlink limitations, unrelated to this ticket
(copied skip reasons):

```
SKIPPED [1] tests\unit\test_pack_detect.py:111: File symlinks unavailable
SKIPPED [1] tests\unit\test_pack_detect.py:121: Directory symlinks unavailable
SKIPPED [1] tests\unit\test_pack_file.py:148: File symlinks unavailable
SKIPPED [1] tests\unit\test_pack_file.py:180: Directory symlinks unavailable
SKIPPED [1] tests\unit\test_progressive_skills_and_nested_agents.py:100: symlink creation unsupported on this platform: [WinError 1314] ...
SKIPPED [1] tests\unit\test_audit_phase0_security.py:32: symlink creation unsupported on this platform: [WinError 1314] ...
```

Interpretations and uncertainties (all documented in the commit message):

- "as `bundled`" is implemented as `provenance="bundled"` AND
  `source_scope="bundled"`.
- The skip set is `detect.py`'s `_SKIP` unioned with `{bin, obj}` (the ticket names
  bin/obj explicitly; "other folders that detect.py skips" is `_SKIP`).
- The scan looks at folders at depth 0–2 (files up to depth 3 matched), entries sorted
  by name so the 2,000-entry cap is deterministic on any filesystem (the prompt order
  must not change from call to call, per the ticket's trap).
- Only existing skills folders are returned; order is by pack name
  (`test_the_order_is_stable_and_by_pack_name`).
- Pack detect patterns in this repo: dotnet is `*.sln`/`*.slnx`/`*.csproj` (not `*.go`
  style globs), godot is `project.godot`, go is `go.mod`, rust is `Cargo.toml`; only
  dotnet and godot have `skills/` folders today. The done-when's `src/Game/Game.csproj`
  case is tested and passes.

## N5 — the TUI on Windows: done, no code change needed

The ticket's done-when is the table below. Nine files were each run alone in their own
pytest process, exactly as the ticket names them, twice (a second sweep as flake
evidence). The command per file (the sweep script added `--tb=line`, a traceback
display flag only; results are unaffected):

```
python -m pytest tests/e2e/<file>.py -q -p no:cacheprovider --timeout=180 --tb=line
```

Sweep 1 results (copied from the sweep's own results file; the repo's pytest config
suppresses the final summary line under `-q`, so the passed counts are the progress
characters, all dots — no `s`, `x`, `F`, `E` anywhere):

```
=== test_tui_projects exit=0 seconds=24
=== test_tui_user_journeys exit=0 seconds=125
=== test_tui_shows_the_work exit=0 seconds=18
=== test_tui_stream_journeys exit=0 seconds=28
=== test_tui_sidebar_journeys exit=0 seconds=17
=== test_tui_layout_journeys exit=0 seconds=21
=== test_tui_menu_focus exit=0 seconds=103
=== test_tui_approval_dispatch_e2e exit=0 seconds=93
=== test_tui_settlement_journeys exit=0 seconds=26
```

Sweep 2 (same commands, new logs; flake evidence — no failure in either sweep):

```
=== test_tui_projects exit=0 seconds=25
=== test_tui_user_journeys exit=0 seconds=126
=== test_tui_shows_the_work exit=0 seconds=17
=== test_tui_stream_journeys exit=0 seconds=31
=== test_tui_sidebar_journeys exit=0 seconds=23
=== test_tui_layout_journeys exit=0 seconds=24
=== test_tui_menu_focus exit=0 seconds=124
=== test_tui_approval_dispatch_e2e exit=0 seconds=101
=== test_tui_settlement_journeys exit=0 seconds=38
```

The report table (the done-when):

| File | Passed | Failed | Cause of every failure | Commit |
|---|---|---|---|---|
| tests/e2e/test_tui_projects.py | 18 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_user_journeys.py | 16 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_shows_the_work.py | 8 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_stream_journeys.py | 7 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_sidebar_journeys.py | 4 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_layout_journeys.py | 7 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_menu_focus.py | 14 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_approval_dispatch_e2e.py | 12 | 0 | none in either sweep | none needed |
| tests/e2e/test_tui_settlement_journeys.py | 4 | 0 | none in either sweep | none needed |

90 tests, 90 passed, 0 failed, 0 skipped, in both sweeps. No failure meant no kind-1
(TUI wrong on Windows) or kind-2 (test assumes Linux) repair was needed, so there is
no N5 commit. No `skip` was added for Windows; no waiting time was lengthened. The
three `real_llm`-marked e2e files (`test_tui_live_provider_dp13j.py`,
`test_stack_exercises_live.py`, `integration/test_live_provider_adapters.py`) are
excluded by the repo's gate filter and were not part of this sweep.

## N6 — MCP server suggestions right (part of MCP-1): done

Commit `04d895b0` — `src/config/mcp/presets/catalog.json`,
`scripts/check_mcp_catalog.py` (new, not part of the tests),
`tests/unit/test_mcp_catalog.py` (new, 8 tests, no network).

The ticket's four Do items:

1. `time`: the npm package `@modelcontextprotocol/server-time` does not exist
   (registry 404, measured). The entry now runs `uvx mcp-server-time` (PyPI), like
   `git` and `fetch`. Test: `test_the_time_preset_uses_uvx_mcp_server_time`.
2. `github-read`: npm `@modelcontextprotocol/server-github` is marked
   "Archived and unmaintained; no security guarantees" (measured, see below). The
   README and `docs/remote-server.md` of `github/github-mcp-server` were opened
   successfully, so the "remove nothing" clause does not apply. The official way is
   the remote server: `https://api.githubcopilot.com/mcp/` over http with the
   `X-MCP-Readonly: true` and `X-MCP-Toolsets: repos,issues,pull_requests` headers
   and `GITHUB_PERSONAL_ACCESS_TOKEN` via `bearerTokenEnvVar`. The repo's MCP manager
   already supports this shape (`cfg["headers"]` merged, bearer token resolved from
   the environment, `McpHttpClient`). Test:
   `test_the_github_read_preset_is_the_official_remote_read_only_server`.
3. `scripts/check_mcp_catalog.py` asks npm and PyPI whether each catalog package
   exists and is maintained and prints one line per entry. It is not part of the
   tests. Exit code 1 when anything needs attention.
4. `tests/unit/test_mcp_catalog.py` checks the form: known program (`npx`, `uvx`), a
   package name, `readOnly` on every entry, no secret value, and that a fresh
   installation has no MCP servers at all
   (`test_nothing_is_enabled_on_a_fresh_installation` isolates
   `CODINGAGENT_DATA_DIR` and `Path.home` into tmp_path and asserts
   `get_mcp_servers(working_dir=project) == []`).

Red-first proof (copied — the two entry tests failed for the right reasons before the
fix; the other 6 form checks passed against the old catalog):

```
E   AssertionError: assert 'stdio' == 'http'
FAILED tests/unit/test_mcp_catalog.py::test_the_time_preset_uses_uvx_mcp_server_time
FAILED tests/unit/test_mcp_catalog.py::test_the_github_read_preset_is_the_official_remote_read_only_server
```

Measurements behind the two fixes (copied):

```
$ curl -s -o /dev/null -w "npm server-time: %{http_code}\n" "https://registry.npmjs.org/@modelcontextprotocol/server-time"
npm server-time: 404
$ curl -s "https://registry.npmjs.org/@modelcontextprotocol/server-github" | python -c "...latest/deprecated..."
latest: 2025.4.8
deprecated: Archived and unmaintained; no security guarantees. See https://github.com/modelcontextprotocol/servers-archived
all-deprecated: {'2025.3.28': True, '2025.4.7': True, '2025.4.8': True}
```

Green proof and checker output (copied):

```
$ python -m pytest tests/unit/test_mcp_catalog.py -p no:cacheprovider --tb=line
8 passed in 0.76s
$ python scripts/check_mcp_catalog.py
browser: npm @playwright/mcp: ok (npm latest 0.0.88, 11 days old)
docs: npm @upstash/context7-mcp: ok (npm latest 4.9.20, 3 days old)
fetch: pypi mcp-server-fetch: ok (PyPI latest 2026.12.25, 3 days old)
filesystem: npm @modelcontextprotocol/server-filesystem: ok (npm latest 2.6.0, 3 days old)
git: pypi mcp-server-git: ok (PyPI latest 2026.12.25, 3 days old)
github-read: remote https://api.githubcopilot.com/mcp/: ok (remote server answered HTTP 401; auth or method expected)
memory: npm @modelcontextprotocol/server-memory: ok (npm latest 2.2.4, 10 days old)
sqlite: pypi mcp-server-sqlite: STALE (PyPI latest 2025.4.25, 612 days old)
time: pypi mcp-server-time: ok (PyPI latest 2026.12.25, 3 days old)
1 catalog entry needs attention
checker exit=1
```

Finding left for the morning: the `sqlite` preset's PyPI package
(`mcp-server-sqlite`, latest 2025.4.25) is 612 days old — stale by the checker's
18-month rule. The ticket does not ask to fix it, so the catalog keeps it and the
checker reports it. The remote GitHub server answers HTTP 401 to a bare probe, which
is expected without a token; the checker treats 4xx as "the server is there".

## Gates (final state, after every ticket)

```
$ python scripts/gates.py lint
== gate ruff-scoped: C:\Users\Kasutaja\repositories\CodingAgent\.venv\Scripts\python.exe -m ruff check src tui --select=B,ASYNC,S
All checks passed!
all gates passed
$ python scripts/gates.py types
Success: no issues found in 425 source files
== gate mypy-island: C:\Users\Kasutaja\repositories\CodingAgent\.venv\Scripts\python.exe -m mypy src/core/messaging src/core/orchestration/pipeline src/core/security/redaction.py --ignore-missing-imports --follow-imports=silent --disallow-untyped-defs --strict-equality --warn-return-any --no-implicit-reexport --warn-unused-ignores
Success: no issues found in 14 source files
all gates passed
```

## Consolidated uncertainties

1. `src` is a namespace package: the rule-3 check names `CodingAgent-gpt\src` first
   but also lists the neighbour's `CodingAgent\src` (shared venv editable install).
2. N1: JUnit-sourced cases keep `unstable=False`/`tries=1` (no try history in XML);
   the example's unstable case comes from the Allure forms. `Report.kind` string
   values for `mixed`/`empty` are my choice.
3. N2: the trace line is used as a cause part only when a case has no first message
   line. Grouping-key normalisation details (prefix stripping, address regex, big
   numbers) are in the commit message.
4. N3: three assertions in `tests/e2e/test_tui_user_journeys.py` were changed (the
   only existing test touched all night) because the ticket's first done-when line
   excludes the plain `prefs.json` on Windows. The two DPAPI deviations (LocalFree in
   kernel32; flags in slot 6) are measured facts that contradict the ticket's
   implication.
5. N4: "as `bundled`" implemented as provenance AND source_scope; skip set is
   `_SKIP ∪ {bin, obj}`; deterministic sort chosen for the 2,000-entry cap; 6
   pre-existing Windows symlink skips in the batch.
6. N5: no failures in either sweep, so the kind-1/kind-2 repair machinery was never
   exercised; the second sweep exists as flake evidence only.
7. N6: `sqlite` preset is stale (612 days) — reported, not fixed. The GitHub remote
   server's 401-on-bare-probe is treated as "server present".
8. The pytest config of this repo suppresses the final summary line under `-q`; N5
   counts come from the progress characters (all dots), which is exact for passes.
