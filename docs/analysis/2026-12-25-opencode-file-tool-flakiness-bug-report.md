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
   frequency (cheap; one small cell).
2. If reproducible: file upstream at OpenCode with sanitized verbatim
   stderr artifacts + version + isolation setup.
3. Keep the confounding note in the faceoff scoring narrative until
   resolved or refuted.
