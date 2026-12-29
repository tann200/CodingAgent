# Day report — the day plan, ticket by ticket

Written after each ticket (day rule 9). One page per ticket at most.
Every command below was run in `C:\Users\Kasutaja\repositories\CodingAgent`
with `.venv\Scripts\python.exe`; the last lines are copied, not retyped.

**Open point on the folder (day rule 1).** The night plan said to work in
`CodingAgent-gpt`; the day plan re-specifies only the branch and the base
(`feat/day-1` from `origin/review/night`) and the owner's instructions named
no folder, so this work is in `CodingAgent` itself, on `feat/day-1`. The
`CodingAgent-gpt` worktree stays on `feat/night-2` and is untouched. If the
owner wants the day work in `CodingAgent-gpt`, the commits can be moved.

## D1 — The reader and the groups, second round (CI-1, CI-2) — done

**What was wrong, measured before changing anything.** All three Allure
group keys ignored `parameters`, so `currency=EUR` (failed) and
`currency=USD` (passed) were one passed-unstable case. JUnit grouped by
`full_name` only, so the same class and name in two suites merged, and only
`rerunFailure`/`flakyFailure` counted as tries. The zip parse excepted
`(ValueError, _Unreadable, ParseError)` — a JSON nested 200,000 levels deep
ended the program with `RecursionError`. `_ADDR_RE` needed three dot
separators, so `shop-db:5432` and `auth.local:8443` were two causes; there
was no URL, `ENOTFOUND`-host or locator normalisation; no ANSI stripping
anywhere; the cause shown was the raw first line of the first case; a lone
finished Allure file was forced into the raw form; folder reads had no
per-file size limit.

**What is different now.**

- Row 1: the identity of a case includes its parameters, sorted; the
  `Retry` parameter and parameters marked `excluded: true` do not
  (`_identity_params` in `report_files.py`, used by all three Allure keys).
- Row 2: the JUnit group key includes the suite name and hostname; `suite`
  is the testsuite name when present; `rerunError` and `flakyError` are
  tries too, and `_merge` counts the marker children as extra tries.
- Row 3: `RecursionError` is caught in the zip parse, in `_read_json_file`
  and in `_read_xml_file`; the deep file is in `unreadable`.
- Rows 4–6: a new host:port pattern (the host must carry a letter, so
  `12:30` is not one), URL reduction to the authority, `ENOTFOUND <host>`,
  and `ERR_CONNECTION_REFUSED/RESET/NAME_NOT_RESOLVED/TIMED_OUT` in the
  hint regexes.
- Rows 7–8: `waiting for locator('X')` and `Locator: locator('X')` are a
  fourth element of the key; a group names its locator.
- Row 9: `_no_ansi` removes colour codes from every text of a case, in
  labels, attachments, message, trace and name — and in the grouping.
- Also: the shown cause is the text of the key (normalised first line,
  locator named, never cut — the locator gets room first, rule 3); a lone
  finished Allure 2/3 file is read by its shape (`_kind_of_content`); a
  file in a folder has the same 20 MB limit as in a zip.

**Tests.** The eleven night tests in each file were not changed and still
pass. New: `test_parameters_belong_to_the_identity`,
`test_the_retry_and_excluded_parameters_do_not_split_a_case`,
`test_junit_two_suites_are_two_cases`,
`test_junit_only_the_four_markers_are_tries`,
`test_deeply_nested_json_is_unreadable_not_fatal`,
`test_no_colour_codes_in_any_text_of_a_case`,
`test_a_finished_allure_file_alone_is_read_as_what_it_is`,
`test_files_in_a_folder_have_the_same_size_limit`,
`test_a_refused_connection_at_two_hosts_is_one_cause`,
`test_an_unknown_host_is_one_cause_wherever_it_happens`,
`test_playwright_net_errors_are_one_cause_with_the_right_hint`,
`test_the_locator_belongs_to_the_key`,
`test_the_cause_is_the_key_not_the_text_of_the_first_case`,
`test_colours_do_not_split_a_group`,
`test_a_long_message_does_not_cut_the_locator` (rule 3).

**Break inputs of my own (day rule 2), eight, each now a test.**
`test_break_crlf_and_lf_are_the_same_cause` (passes as it stands —
`splitlines` treats `\r\n` as one separator),
`test_break_parameter_order_does_not_split_a_case` (sorted identity; a
`None` value becomes the empty string, no crash),
`test_break_three_address_styles_are_one_cause` (IPv4, localhost and a
long hostname are one cause),
`test_break_a_double_quoted_locator_is_the_same_locator` (both quote
styles, one locator),
`test_break_a_windows_path_and_a_linux_path_are_one_cause` (both shapes
become `<path>`),
`test_break_a_colour_in_a_trace_groups_by_the_clean_line`,
`test_break_the_folder_size_limit_is_the_zip_one` (a file of exactly the
limit is read; one byte more is unreadable), and
`test_break_deeply_nested_xml_does_not_stop_the_read`.

**Findings from breaking.** (1) Expat parses nested XML iteratively, so a
200,000-deep XML is *read*, not refused — the `RecursionError` risk is
`json.loads` only; the XML catch stays as defence. (2) A locator appended
to a long cause could be cut at 200 characters; the locator now gets room
first, because it is the part that says what to do (rule 3). (3) My first
size-limit test was one byte over the limit (a comma I forgot to count) —
a test bug, fixed; the code boundary is `>` so the limit itself is read.

**Real-person reading of the printed texts (rule 3).** A cause says what
happened (error type, what changed, which locator); the advice — "check
that the server is up", "check the hostname" — lives in `surroundings`
and is assembled into the overview by D2, which prints the totals and the
unreadable-file count. The `unreadable` list names the files that could
not be read, so a person knows what to look at.

**Merge before the ticket (day rule 6).** `origin/review/night` had moved
`0bcd0b91..59f53dd7` (TUI context-size fix, dead-code and key-store
tests). Fast-forward merge, no conflict in any file I changed.

**Proof.**

```
python -m pytest tests/unit/test_ci_report_files.py tests/unit/test_ci_failure_groups.py
45 passed in 42.91s
python scripts/gates.py lint
all gates passed
python scripts/gates.py types
all gates passed
python -m pytest tests/unit/test_module_sizes.py tests/unit/test_hygiene_invariants.py tests/unit/test_quality_gate_pins.py tests/unit/test_dead_code.py
........................................................                 [100%]
```

**Open for later tickets.** The CI reader has no user-facing command yet,
so its behaviour is described in `docs/GUIDE.md` together with D2
(`codingagent ci report`), the first command a person will run.
