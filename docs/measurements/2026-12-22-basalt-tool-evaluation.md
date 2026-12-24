# Basalt Local Model Tool Evaluation — all 24 registered tools (2026-12-22)

Live evaluation of every tool registered in the CodingAgent `ToolRegistry`, exercised
against the local **Basalt** model (`qwen4-35b-a3b`, OpenAI-compatible server at
`http://127.0.0.1:8080/v1`, no credentials). Each model-produced tool call was executed
through the **real guarded pipeline** — `Orchestrator.execute_tool()` →
`tool_execution_pipeline` — inside a throwaway git workspace fixture, with side effects
verified on disk afterwards, plus a turn-2 comprehension follow-up per tool.

Raw per-tool JSON output:
[2026-12-22-basalt-tool-evaluation-results.json](2026-12-22-basalt-tool-evaluation-results.json).

## Environment & Safety Configuration

- **Host:** Windows (win32), Python 3.11, repo working tree modified but untouched by the eval.
- **Model:** `qwen4-35b-a3b` via `BasaltAdapter` with native function calling
  (`adapter.generate(..., tools=[schema])`, `adapter.extract_tool_calls(out)`).
- **Pipeline path:** every call went through `Orchestrator.execute_tool()` per the
  architecture rule that model-controlled calls must not bypass the pipeline.
- **Autonomy:** `set_autonomous(True)` + explicit allowlist of all 24 tool names and the
  exact bash commands used (`set_autonomous_approve_commands`). No blanket approvals.
- **Sandbox:** enforcement left **on** (no `CODINGAGENT_SANDBOX_LEVEL=off`); the Win32 Job
  Object backend enforced foreground execution. Background spawning is refused in
  autonomous mode on Windows (see finding F1).
- **Workspace:** throwaway temp git repo with dirty files, a `.codingagent/skills/` demo
  skill, a seeded fake-secret file, and a large-output file for truncation testing.
  Read-before-write guards were satisfied by harness-side `read_file` pipeline calls.

## Result: 24 / 24 PASS

Every tool produced at least one valid model-generated call on the **first attempt**
(zero retries, zero off-script refusals), executed through the pipeline, and passed its
on-disk/structured verifier.

| # | Tool | Scenario | Gen (ms) | Exec (ms) | Turn-2 (ms) | Verdict |
|---:|---|---|---:|---:|---:|---|
| 1 | `bash` | run `python --version` | 562 | 47 | 453 | PASS |
| 2 | `check_background_task` | poll background task (see F1) | 328 | 16 | 344 | PASS* |
| 3 | `read_tool_output` | recover truncated 300 KB output handle | 453 | 16 | 641 | PASS |
| 4 | `create_directory` | create `reports/` | 562 | 16 | 344 | PASS |
| 5 | `glob` | find `*.py` | 312 | 0 | 422 | PASS |
| 6 | `grep` | locate `calculate_total` | 313 | 31 | 344 | PASS |
| 7 | `read_file` | read `app.py` | 281 | 0 | 281 | PASS |
| 8 | `find_symbol` | find symbol `calculate_total` | 281 | 16 | 422 | PASS |
| 9 | `write_file` | write `summary.md` | 328 | 16 | 234 | PASS |
| 10 | `edit_file_atomic` | replace TODO line in `notes.txt` | 593 | 16 | 328 | PASS |
| 11 | `delete_file` | delete `scratch/tmp.txt` | 297 | 31 | 344 | PASS |
| 12 | `apply_patch` | apply unified diff to `app.py` | 422 | 63 | 390 | PASS |
| 13 | `lsp` | list symbols of `app.py` | 344 | 31 | 563 | PASS** |
| 14 | `security_scan` | secrets scan of `scratch/` | 390 | 16 | 469 | PASS |
| 15 | `load_skill` | load `demo-skill` (project scope) | 859 | 16 | 297 | PASS |
| 16 | `manage_todo` | create a todo list | 437 | 0 | 328 | PASS |
| 17 | `load_tool_group` | unlock `git-write` group | 266 | 16 | 703 | PASS |
| 18 | `git_read` | `git status` (dirty files) | 297 | 31 | 797 | PASS |
| 19 | `git_restore` | restore `temp_restore.txt` | 297 | 46 | 250 | PASS |
| 20 | `git_stash` | stash pending changes | 313 | 453 | 718 | PASS |
| 21 | `git_commit` | commit pending changes | 391 | 125 | 359 | PASS |
| 22 | `ask_user` | clarify tabs vs spaces | 422 | 0 | 313 | PASS** |
| 23 | `web_search` | search dataclasses docs | 328 | 672 | 390 | PASS |
| 24 | `read_web_page` | fetch example.com | 406 | 250 | 344 | PASS |

\* live background spawn refused by sandbox policy; tool validated pid handling instead (F1).
\** graceful structured degradation (headless mode / no language server installed) — counted as PASS.

**Latency profile (local Basalt):** generation mean **395 ms**, median **336 ms**
(range 266–859 ms); tool execution mean **80 ms**, median **16 ms** (range 0–672 ms,
outlier `web_search` at 672 ms); turn-2 comprehension mean **420 ms**. The model is fast
enough for interactive agent loops without perceptible per-step model overhead.

## Notable Behaviours

- **Correct refusal on invalid input:** when the background fixture could not produce a
  live pid, an earlier run's model *refused* to call `check_background_task` with
  `task_id=None`, explaining that the value was invalid and asking for the real id
  (text-only response, no hallucinated call). With a syntactically valid but unknown pid
  it called the tool and relayed the structured error faithfully.
- **Security scan worked end-to-end:** `security_scan` found the seeded critical finding
  (`SEC-SECRET-002`, hardcoded AWS key in `scratch/leak.py`) and the turn-2 summary
  correctly advised rotating the credential and loading it from the environment.
- **Skill provenance honoured:** `load_skill` returned the project-scope skill with its
  nonce-wrapped content and the model summarised the instruction ("checksum your work
  before shipping") correctly.
- **Graceful degradation:** `ask_user` returned
  `{"status": "error", ..., "error": "ask_user is unavailable in autonomous/headless mode; proceed with best-effort assumptions."}`
  and `lsp` returned an install hint instead of crashing; both turn-2 summaries explained
  the limitation accurately.
- **Bash safety gates fired as designed:** `ping` (not in `SAFE_COMMANDS`) and
  `python -c` (inline code execution blocked) were both refused with actionable messages;
  the fixture ultimately used an allowlisted script-file command.

## Findings & Improvement Points

- **F1 — No Windows background-sandbox backend (platform gap).**
  `bash(run_in_background=True)` is refused in autonomous mode on Windows:
  `_build_background_sandbox` (`src/tools/_bash_safety.py`) only wraps bwrap (Linux) or
  sandbox-exec (macOS); the Win32 Job Object backend covers foreground `run_sandboxed`
  only, so the fail-closed guard in `_bash_exec.py` rejects the spawn. The refusal
  message is accurate and actionable. *Improvement:* extend the Job Object backend (or a
  Windows wrapper) to cover `subprocess.Popen` background spawns so
  `check_background_task` is exercisable end-to-end in autonomous mode on Windows.
- **F2 — `git_commit(add_all=true)` stages internal `.codingagent/` session artifacts.**
  The commit included `.codingagent/session.db`, `session.db-wal`, `permission_audit.jsonl`
  and `execution_trace.json` created by the eval session itself. *Improvement:* have the
  git tools (or the fixture defaults) exclude `.codingagent/` from `add_all` staging —
  e.g. append it to a managed `.gitignore` when absent, or skip internal paths in
  `add_all` mode. Low severity in real repos (usually gitignored) but a paper-cut in fresh
  workspaces.
- **F3 — `apply_patch` is line-ending sensitive (documentation).** The tool correctly
  rejected a patch whose context did not byte-match the file (CRLF file vs LF patch
  context) with a clear error, but models on Windows frequently emit LF diffs. *Improvement:*
  mention line-ending expectations in the tool description, or normalise context matching
  to the file's dominant ending when the mismatch is only `\r\n` vs `\n`.
- **F4 — Workspace skill discovery needs the active-orchestrator binding (harness note).**
  `.codingagent/skills/` discovery resolves against the orchestrator bound via
  `src.tools.guardrails._ACTIVE_ORCHESTRATOR_VAR`; an eval harness that builds the registry
  without that binding silently loses project-scope skills from the tool schema. *Improvement:*
  surface this binding requirement in the skill-discovery docs (or auto-bind at
  `build_registry` time from the workspace argument) to make test/harness setup foolproof.
- **F5 — `duckduckgo_search` deprecation warning in `web_search`.** Functional, but the
  underlying package emits a rename warning (`duckduckgo_search` → `ddgs`). *Improvement:*
  switch the dependency import to `ddgs` to silence the warning path.
- **F6 — benign `ProviderManager` import error for adapter type `"openai"`.** Logs
  `No module named 'src.core.inference.adapters.openai_adapter'` at startup even though the
  OpenAI-compatible path works via `openai_compat_adapter`. *Improvement:* remove the
  speculative module lookup or downgrade to debug level.

## Reproduction

The harness (`basalt_tool_eval.py`, kept outside the repo under
`%TEMP%/opencode/`) builds the temp workspace, drives the local server with native tool
schemas, executes each call via `Orchestrator.execute_tool()`, verifies side effects, and
writes `results.json` / `results.md`. Run with the local server up:

```bash
python "%TEMP%/opencode/basalt_tool_eval.py"
```

Key compliance settings: autonomous mode + per-tool and exact-command allowlists,
enforced sandbox (no `CODINGAGENT_SANDBOX_LEVEL=off` — it is forbidden under autonomous
mode by `src/tools/sandbox.py::_enforcement_required`), throwaway workspace, and a final
git-commit test confined to the temp repo (the main working tree was not committed).
