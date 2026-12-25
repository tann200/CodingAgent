# Potential OpenCode bug: intermittent FileSystem tool failures creating new paths (Windows)

Date: 2026-12-25 · Status: **potential bug report** — observed during
CodingAgent-vs-OpenCode faceoff bench measurement; not yet verified or
filed upstream. · OpenCode **1.19.5** · Platform: **win32 (Windows)**

## Summary

OpenCode 1.19.5's file tools intermittently fail with
`Unknown: FileSystem.makeDirectory (...)` / `Unknown: FileSystem.writeFile
(...)` errors when creating **new** files/directories in an initially empty
workspace on Windows, while shell operations on the same paths (`mkdir`,
`touch`, heredoc redirect) succeed in the same session. Observed in two
independent bench samples (same model, same server, same isolation) with two
error variants. In sample 2, `makeDirectory` failed on directories that
already existed — one created by bash `mkdir` moments earlier, and the
workspace root itself (the cwd).

## Environment

- OpenCode **1.19.5**, invoked as `opencode run --model basalt/gemma-4-12b
  --dir <workspace> --auto <prompt>` (per `scripts/bench_agent_faceoff.py`).
- Model: gemma-4-12b via a local OpenAI-compatible server (basalt,
  `http://127.0.0.1:8080/v1`, ctx 98304, MCP disabled); identical
  model/server on both harness sides of the faceoff.
- Workspace: fresh empty temp dir per run
  (`%TEMP%/opencode/faceoff_workspaces_schema2/<task>_opencode_run1`).
- Isolation: fake home — `HOME`/`USERPROFILE`/`APPDATA`/`LOCALAPPDATA`
  redirected to a scratch dir. OC's tool-output storage confirmed under
  `<fake-home>/.local/share/opencode/tool-output/`.
- Task: "create a wordfreq CLI package" — requires creating new dirs and
  files from an empty workspace.
- Driver: `scripts/bench_agent_faceoff.py` schema-4 (tree-kill timeouts,
  per-cell stdout/stderr artifacts). Samples: first run
  (`bench_gemma_faceoff_s4.json`, tree `bff478e`) and post-fix re-run
  (`bench_creation_rerun.json`, tree `d51e23b`); both 2026-12-25.

## Observed behavior

### Sample 1 — first run (archived artifacts `faceoff_cell_artifacts_archive_s4run1/creation_opencode_run1/`)

Verbatim excerpt (stderr artifact):

```
$ mkdir wordfreq
(no output)                          <- bash mkdir: OK
← Write /wordfreq/__init__.py
Wrote file successfully.             <- write into existing dir: OK (this time)
✗ Write /pyproject.toml failed
Error: Unknown: FileSystem.writeFile (/pyproject.toml)
```

- `pyproject.toml` (new file, parent = workspace root, which exists) →
  `FileSystem.writeFile` fails. The path namespace matches the successful
  write above, so this is not a path-model mismatch.
- Separately, the model later confused path namespaces (issued
  `/tmp/opencode/...` Unix-style paths on Windows; an `Edit` against one
  returned `File ... not found`). That is model-side confusion and is NOT
  counted as tool flakiness (see secondary observations).
- Final workspace: 0-byte `core.py`, wrong API name, no tests. Grader 0.00.

### Sample 2 — post-fix re-run (artifacts `faceoff_cell_artifacts/creation_opencode_run1/`)

Verbatim excerpt (stderr artifact; paths shortened to `<ws>` = workspace):

```
$ mkdir wordfreq
(no output)                          <- bash mkdir: OK
✗ Write <ws>/wordfreq/__init__.py failed
Error: Unknown: FileSystem.makeDirectory (<ws>/wordfreq)
✗ Write <ws>/wordfreq/__init__.py failed   (retry)
Error: Unknown: FileSystem.makeDirectory (<ws>/wordfreq)
$ touch wordfreq/__init__.py
(no output)                          <- bash touch: OK (creates EMPTY file)
✗ Write <ws>/pyproject.toml failed
Error: Unknown: FileSystem.makeDirectory (<ws>)
$ cat <<EOF > pyproject.toml
...                                  <- bash heredoc: OK (model workaround)
```

- `makeDirectory` failed on `wordfreq/` — **a directory bash `mkdir` had
  just successfully created** — twice.
- `makeDirectory` then failed on **the workspace root itself** (the cwd of
  every bash command in the session — it necessarily exists).
- Final model message: "I have created the `wordfreq` package with an
  `__init__.py` file and a `pyproject.toml` file" — `__init__.py` is
  actually **empty** (created by `touch` after the write failures); the
  package is non-functional. Grader: all checks false → 0.00.

## Key observations

1. **Failures target new-path creation only.** Existing-file operations
   never failed: the bugfix cell (existing fixture files, same model /
   server / isolation, 16 tool calls, score 1.00) had zero FileSystem
   errors.
2. **`makeDirectory` appears to fail on directories that already exist**
   (sample 2: bash-created dir ×2, workspace root ×1). Consistent with an
   unhandled EEXIST in OC's directory-creation path — but OC reports only
   `Unknown` without the underlying errno, so this is inference, not
   confirmation.
3. **Shell operations on the same paths always succeeded** (`mkdir`,
   `touch`, heredoc redirect — all three worked in sample 2's session).
   The filesystem is healthy; the failures are inside OC's FileSystem tool
   layer.
4. **Two error variants across the two samples** (`makeDirectory` ×3,
   `writeFile` ×1): 4 of 5 new-path Write attempts in the workspace
   namespace failed across the two creation sessions; intermittent rather
   than one deterministic code path.
5. **Error type is `Unknown`** — OC does not surface the underlying OS
   error, which hampers diagnosis here and would hamper upstream triage.

## Secondary observations (model-side, NOT part of the tool-flakiness claim)

- In both samples gemma-4-12b's final message claimed success despite the
  failed writes (sample 2: claimed `__init__.py` created — it was an empty
  `touch` file). Model verification-discipline issue; recorded in the
  faceoff diagnosis separately.
- Sample 1 also shows the model issuing `/tmp/opencode/...` Unix-style
  paths on Windows (namespace confusion → `File not found` on a later
  Edit). Minor robustness note for OC: such paths were accepted and
  attempted rather than rejected as invalid up front — secondary to the
  main claim.

## Hypotheses (unverified)

- The `FileSystem.makeDirectory` wrapper does not tolerate an existing
  directory (EEXIST) — matches sample 2's failures on existing dirs.
- The fake-home isolation (redirected `USERPROFILE`/`APPDATA`) interacts
  with OC's FS path handling on Windows — untested whether the flakiness
  reproduces without isolation.
- Intermittent backend failures generally (sample 1's `writeFile` vs
  sample 2's `makeDirectory` against the same target file).

## Reproduction sketch

1. Windows, OC 1.19.5, empty temp workspace, fake-home isolation as above
   (or a plain environment — untested which matters).
2. Prompt an agent to create a small package (new dir + new files), e.g.
   the wordfreq creation task in `scripts/bench_agent_faceoff.py`.
3. Expect intermittent `Unknown: FileSystem.makeDirectory` /
   `FileSystem.writeFile` failures on Write calls for new paths, while
   shell `mkdir`/`touch` on the same paths succeed.
4. Frequency here: 4 of 5 new-path Write attempts across 2 sessions;
   unknown in general — treat as "intermittent, high observed rate in this
   setup", n=2.

## Impact on the faceoff

- OC's creation score (0.00 in both samples) is **confounded**: in both
  samples the model was blocked from writing files by harness errors, so
  the score understates model capability on this task (sample 2's model
  found a working bash workaround for `pyproject.toml` on its own).
- For fairness (AU-10/TG-34): harness-side reliability is part of what the
  faceoff measures, but tool bugs that zero a run must be separated from
  model-capability failures in the scoring narrative.
- Symmetry note: CA's bash tool had a Windows path-resolution bug of the
  same bench (the venv-trampoline bare-`python` trap), fixed in `8a1544e`.
  Both harnesses hit Windows path/FS issues in this setup; CA's is fixed
  and tested, OC's is documented here.
- The upcoming real-instance bench reuses the same OC isolation setup — if
  the flakiness reproduces on new-path writes there, it will confound
  those scores too.

## Caveats

- Single machine, single OC version (1.19.5), 2 sessions; frequency and
  breadth unmeasured.
- The fake-home isolation is part of the bench setup; whether the
  flakiness reproduces without it is untested.
- Verbatim logs contain local-machine paths/usernames — sanitize before
  any upstream filing.
- Evidence lives in local temp (not preserved by the repo): per-cell
  artifacts under `%TEMP%/opencode/faceoff_cell_artifacts*` (first run
  archived as `faceoff_cell_artifacts_archive_s4run1`) and the results
  JSONs `bench_gemma_faceoff_s4.json` / `bench_creation_rerun.json`.

## Suggested next steps

1. Pre-flight smoke probe before the real-instance bench: repeated
   Write-into-new-dir calls under the isolation setup to estimate
   frequency (cheap; one small cell). **(Executed in s1 — see Addendum:
   it surfaced a sharper, different failure mode.)**
2. If reproducible: file upstream at OpenCode with sanitized verbatim
   stderr artifacts + version + isolation setup.
3. Keep the confounding note in the faceoff scoring narrative until
   resolved or refuted.

---

## Addendum (2026-12-25, later): s1 preflight — silent write misdirection via MSYS `/tmp` alias paths

The real-issues bench preflight (suggestion #1 above, executed as
`scripts/bench_real_issues.py --preflight-probes 3`) returned
`file_ok=False` on 3/3 probes with **zero** `FileSystem.*` errors — the
flakiness markers above never fired.  Root cause, proven against
artifacts: **the writes silently left the workspace.**

### Evidence (s1 preflight artifacts)

Probe prompt: create `probe_dir/ok.txt` containing `OK`, using the file
tools (no bash).  Workspace: `%TEMP%/opencode/preflight_ws/probe_N`.

- probe_1/2 stderr: bash `mkdir probe_dir` OK (cwd displayed as
  `/tmp/opencode/preflight_ws/probe_1` — the MSYS view of `%TEMP%`), then
  `← Write /tmp/opencode/preflight_ws/probe_1/probe_dir/ok.txt` →
  "Wrote file successfully." → read-back OK.
- The file actually exists at
  `C:\tmp\opencode\preflight_ws\probe_{1,2}\probe_dir\ok.txt` (exactly
  2 bytes: `OK`).  The real workspace contains only the empty `probe_dir`
  created by the bash `mkdir`.
- probe_3: the model issued `← Write /probe_dir/ok.txt` (root-anchored)
  → the file exists at `C:\probe_dir\ok.txt`.

### Mechanism

OC's shell tooling displays `%TEMP%` paths through the MSYS `/tmp` mount
alias; the model copies that display form into Write-tool arguments; OC's
file tools pass such POSIX-style paths to Win32 unresolved, where a
leading `/` resolves against the current drive root (`C:\tmp\...`,
`C:\...`).  The read-back hits the same wrong location, so OC's success
report is honest **within its own path namespace** — the graded workspace
never receives the file.  This upgrades the secondary observation above
("Unix-style paths were accepted and attempted"): on writes they are not
merely attempted but **silently misdirected with a false success
confirmation**.  It is a different failure mode from the flakiness claim
(silent misdirection vs explicit `Unknown` errors); s1 measured 0/3 FS
errors.

### Impact on the s1 real-issues cells

No misdirected edit was observed in the real cells: all 4 OC cells were
pure conversational acknowledgements (zero tool calls — at the time read
as a prompt-compliance issue and addressed via prompt v2; **superseded —
see the truncation addendum below: the prompts arrived as their first
line only**, so the acks were rational responses to fragments), and
`C:\tmp\opencode\real_issues_workspaces` does not exist.  The real-cell
workspaces were nonetheless under `%TEMP%`, so the same trap was live for
any file-tool use.

### Bench-side mitigation (implemented in `scripts/bench_real_issues.py`)

- Workspace base moved outside `%TEMP%` (default
  `%USERPROFILE%\opencode-bench\`): OC's shell then displays
  `/c/Users/...` paths, which round-trip correctly (the faceoff creation
  cells ran from a `C:\tmp`-based base with no observed misdirection).
- Preflight probes now record `misdirected_to` evidence (targeted
  drive-root candidates, never a drive-wide scan) plus stdout tails, so
  future probes adjudicate "never wrote" vs "wrote somewhere else".

### Upstream filing note

This addendum gives a potential upstream filing a second, sharper claim
beside the intermittent FS errors: on Windows, file-tool writes using
MSYS-style paths can silently escape the project directory with a false
success confirmation.  The sanitization caveat above applies (local
paths/usernames in verbatim artifacts).

---

## Addendum (2026-12-25, later): `opencode run` truncates newline-bearing message positionals at the first newline (Windows)

A third — and measurement-critical — claim emerged from the real-issues
bench sanity runs: the "inert OC" responses across three prompt variants
(s1: 4/4 conversational acks; v2 sanity: "Please provide the bug
description or issue number you would like me to fix."; v3 sanity:
"Please provide the bug report you mentioned.") were **not**
prompt-compliance failures.  The OC CLI silently truncated the prompt:
the model never saw anything past the first line of any multi-paragraph
task prompt.

### Evidence (session DB + marker experiments, 2026-12-25)

- v3 sanity OC cell (`ses_d51ef10f4ffeIaJy6WD7xQoImm`; fake home
  `%USERPROFILE%/opencode-bench/oc_bench_fake_home/.local/share/opencode/opencode.db`):
  the argv prompt was 4,699 chars (situation → success criteria →
  guardrails → 3.8 KB issue body).  The stored user-message text part is
  **134 chars — the first sentence only** ("...has a bug. The bug report
  is below.").  The model's reply ("Please provide the bug report you
  mentioned.") is the only rational response to a prompt that promises a
  report below and then contains nothing below it.
- Marker experiment (one argv prompt, five lines across three paragraphs
  with distinct markers): stored part = 26 chars = the first line only;
  every marker on a later line (single `\n`, blank line, or both) was
  absent.  → truncation at the **first newline**, not paragraph
  boundaries.
- Multi-positional experiment (one argv element per line): all content
  arrives, but yargs rejoins with spaces and reintroduces literal quoting
  artifacts (`"First sentence." "Second line." ...`) — unusable for a
  byte-exact prompt.
- Attachment experiment (`--file TASK.md` + one-line instruction): the
  full file content is inlined into the model context (rendered
  `<path>...TASK.md</path><type>file</type>`), every marker visible in the
  reasoning parts, and gemma executed a full agentic loop (glob/grep/read/
  bash/subtask steps, 150+ s).  → byte-exact delivery works.

### Bench-side fix (implemented)

`run_opencode` in `scripts/bench_agent_faceoff.py` now writes the prompt
to `TASK.md` in the per-cell artifacts dir and invokes
`oc run ... "<one-line instruction>" --file TASK.md`.  The instruction
must precede `--file`: yargs array options consume trailing positionals
as file arguments (proven).  `TASK.md` doubles as the sent-content
evidence artifact; run records carry `prompt_delivery:
"file-attachment"`.  Named regression tests: `TestOcPromptDelivery` in
`tests/unit/test_bench_agent_faceoff.py`.  Content parity holds (CA
receives the same bytes inline via `--task`); the one-line instruction is
delivery plumbing, documented as such.

### Impact on earlier readings

- s1 "4/4 acks — prompt-compliance issue" (above): superseded.  The v1
  prompts were multi-paragraph; the model saw their first lines.
- v2 "WORKING RULES did not convert" / v3 "task shape did not convert":
  superseded — neither framing was ever fully delivered.  The faceoff
  bugfix cell's 1.00 was achieved with only its first line ("The
  `textstats` package ... has several bugs.") plus workspace context
  (SPEC.md, failing tests) — a real but fragile success.
- s1 preflight probes: unaffected (their prompt is a single paragraph
  with no newlines — nothing to truncate), so the misdirection findings
  above stand.

### Upstream filing note

Three claims now: (1) intermittent FS `Unknown` errors on new-path
creation; (2) silent MSYS-style-path misdirection with false success;
(3) `run` message positionals silently truncated at the first newline on
Windows (no warning, no error — the stored session diverges from argv).
The sanitization caveat applies to all three.
