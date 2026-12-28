# Full Engineering Audit: qwen4 Faceoff Findings F1-F8 and Delta Since DE26 (FA26)

**Date:** 2026-12-26. **Auditor:** Claude. **Code changes:** none (read-only on code; this report and the FA26 tasks in `docs/TASKLIST.md` were written).
**Spec:** `docs/audit/audit-instructions.md`. **Handoff:** `docs/audit/2026-12-26-claude-audit-handoff.md`.
**New finding prefix:** `FA26-*`. F1-F8 keep their feedstock ids.

## Artifact freeze

| Item | Value |
|---|---|
| `B:` | `f70eb1eb19b0d5e2e88707afb618ca0d519e5a03` on `main`; `origin/main` is the same commit (nothing unpushed on main) |
| `T:` | Same as `B:` at audit time. The git index equals the HEAD tree (0 differing entries). On-disk size and mtime match the index for all 855 tracked `src/` and `tests/` files, plus 12 sampled root/docs/scripts/tui files. No untracked files in `src/` or `tests/` |
| Measured revision | Faceoff ran on `f82a8d9`. The delta to `B:` is `5ec3f23c` (F1/F2 fixes) plus two docs commits |
| Previous full audit | DE26 at `85771be`; `85771be..B:` = 44 commits, 267 files, +14,852/-7,221 |
| Other refs | `backup/local-win-pre-pull` = `b54706b` (unique stale commit, disclosed in DE26); one stash, `5fcbf1a` |

**Method limits.** The link to the Windows host allowed file reads only, no shell. `git status`, the gate and the
probes therefore ran on a Linux clone of `B:` (Python 3.13.18), and `T:` was matched through index metadata, not
`git status`. Nothing was executed on Windows in this audit. Windows claims rest on code plus the recorded run logs.

**Evidence added beyond the feedstock.** The engine log `basalt_facoff3.log` covers all eight cells, including the
killed one. It records prompt, cached and generated tokens per request plus raw model output. The engine source
(`basalt-main-src`) documents the cache-resume rule. That tree is `main`, not the installed v0.11.0, so the rule is
cross-checked against the measured values.

---

## 1. Executive Summary

> **Correction (2026-12-26, after the rerun started):** the first run's scores (OC 4/4, CA 1/4) are not a valid
> comparison. OpenCode downloaded the upstream fix in all four cells, and CodingAgent did in 4497. This audit first
> missed that. See section 15.

**The faceoff result is dominated by defects the feedstock did not identify.** F1 (turn cap) and F2
(read-before-write) are real, but they were mostly symptoms. If the benchmark is rerun on `B:` as it stands, the
main causes are still present.

1. **Every CA cell ran its tests with the wrong Python (FA26-1, High).** On Windows, `bash()` passes
   `.venv/Scripts/python.exe` to the spawn as a relative path. `CreateProcess` resolves it against CodingAgent's own
   working directory, so the agent executed `CodingAgent\.venv` (pytest 9.0.3), not the workspace build. The agents
   noticed and spent roughly a third to a half of their turns on it. OC runs with `cwd=ws` and is unaffected, so the
   **comparison was not like for like**.
2. **Verification also uses CodingAgent's interpreter, on every OS (FA26-2, High).**
3. **F4 is confirmed, and the hypothesis on record is refuted.** The system and task messages are byte-identical
   every turn. The break is at the *end* of the prompt: the trailing `<turn_state>` message (TG-9) is absent from
   the next request. This engine can resume only from checkpoints, so it falls back to the 2,708-token root. A
   second breaker, rolling tool-output pruning, starts at about 40k tokens and must be fixed too.
4. **The 15471 timeout is now attributed (FA26-3, High).** One model call generated **200,919 tokens in about
   452 s**, half the 900 s budget. CA sends no output cap. That oversized turn then **erased the entire
   conversation history (FA26-4, High)**.
5. **440 never contained a fix.** Its modified files were two scratch scripts and a pytest cache file. The recorded
   "rollback of a verified-good fix" did not happen, so a lint repair alone would not have changed its score.
6. **Deleting a scratch file makes autonomous verification fail permanently (FA26-5, High).** The run cannot
   recover, however many turns it has.

| Use | Decision |
|---|---|
| Supervised local | **Acceptable**, provided CodingAgent is started from the project directory and the project shares its environment. Otherwise treat "tests passed/failed" as unproven until FA26-1/2 are fixed |
| Unattended | **Not recommended** until FA26-1 to FA26-5 are fixed. The run can test the wrong code, spend its budget in one call, forget its work, or fail because it cleaned up |
| Server / long-lived | **Not recommended.** FU23-H3/H4/H5 are recorded as fixed, but multi-client operation has no live evidence and the items above also apply |

No Critical finding: failures are fail-closed (work is rolled back, not corrupted). FA26-1 is closest to the bar.

## 2. PASS/FAIL Check Table

| # | Check | Verdict | Reason | Type | Evidence (`B:` unless stated) |
|---|---|---|---|---|---|
| 1 | Ruff (3 gates) and mypy (2 gates) | PASS | - | executed test | `scripts/gates.py lint types` -> "all gates passed" (360 + 13 files) |
| 2 | Offline pytest suite, canonical filter | FAIL | `blocked` | executed test | 5,855 passed, 26 failed, 54 skipped, 441.87 s on a host without `bwrap`. See section 11. **Not a green gate; rerun it on the Windows host** |
| 3 | Bench-command tests are host independent | FAIL | `defect` | executed test | `test_bench_agent_faceoff.py::TestOcPromptDelivery` (2 tests) fail when OpenCode is not installed (FA26-9) |
| 4 | F1: tiers 16/24/48/60, qwen4 -> standard | PASS | - | executed test | `test_tier_turn_budget_calibration.py` |
| 5 | F1: "48 turns fits the 900 s wall" | FAIL | `defect` | measurement | True for averages (worst 8.9 s/turn -> 426 s); false for the tail (one call = 452 s) |
| 6 | F2: session-written file is not blocked | PASS | - | executed test | `test_session_write_read_before_write.py` |
| 7 | F2: "only credits bytes the agent itself produced" | FAIL | `defect` | executed test | Probe P4; `frontier_dispatch.py:413-436` |
| 8 | F3: scratch lint blocks settlement | FAIL | `defect` | static + measurement | `verification_node.py` status loop; 440 receipt |
| 9 | F4: prefix reuse in real runs | FAIL | `defect` | measurement + executed test | Section 4; hit rates 0.077 / 0.130 / 0.124 |
| 10 | F5: backslash paths reach the allowlist intact | FAIL | `defect` | executed test | Probe P2; `_bash_exec.py:221` |
| 11 | F6: killed run leaves a receipt | FAIL | `defect` | static + measurement | 0-byte stdout; no deadline option in `src/cli/` |
| 12 | F8: write receipt matches disk | FAIL | `defect` | executed test | Probe P7: diff shows pre-format text |
| 13 | Agent executes the interpreter that was validated | FAIL | `defect` | static + measurement | FA26-1 |
| 14 | Verification uses the workspace environment | FAIL | `defect` | executed test | Probe P6; `_verification_formatters.py:403-435` |
| 15 | Output is bounded per model call | FAIL | `defect` | measurement | `max_tokens_raw=None/None` on every CA request |
| 16 | History survives one oversized turn | FAIL | `defect` | executed test + measurement | Probe P3; 15471 `msgs=70 -> 3` |
| 17 | Cleanup of scratch files can verify | FAIL | `defect` | executed test | Isolated `verification_node` run, FA26-5 |
| 18 | Settlement guard (pinned) | PASS | - | executed test | `test_frontier_exit.py`; `test_full_runner_safety_flows.py`. Not touched, no change proposed |
| 19 | ARCHITECTURE prefix-cache claim | FAIL | `defect` | measurement | `ARCHITECTURE.md:256-261` says prefix caches "survive" updates |
| 20 | Benchmark rerun on the fixed tree | FAIL | `blocked` | - | Owner confirmation required; no shell on the host |
| 21 | Windows re-execution of FA26-1 | FAIL | `blocked` | - | Shown by run logs, not re-run here |

## 3. Architecture Strengths

Re-checked at `B:` where stated; the rest is carried from DE26 and was not re-traced.

- The unified loop, cumulative turn accounting and fail-closed settlement held in all three settled cells.
- Type and lint gates are green, including the strict island. Module ratchets pass.
- Tool surface is small and consistent: 25 registered tools; toolsets of 10/14/18.
- No `shell=True` in executable source. Bash denials now tell the model how to proceed.
- TG-9 did make the head of the prompt stable: system and task messages are identical across a whole run.
- Receipts and TG-32 per-call cache telemetry are what made this diagnosis possible.

## 4. F4: KV-Cache Prefix (confirmed; High)

### Mechanism

1. `ContextBuilder.build_prompt` appends `<turn_state>` as the last user message (`context_builder.py`, TG-9 block).
   It is built per request and **never stored in history**.
2. Request *k* is `[system, task, history, turn_state]`. Request *k+1* is `[system, task, history, assistant,
   tool, turn_state']`. They diverge where `turn_state` was.
3. qwen4 keeps recurrent state, so the engine cannot rewind to an arbitrary token. It resumes only from saved
   checkpoints: the end of the system prompt, and the last turn ends (`docs/running.md`, "up to three checkpoints").
   The turn checkpoint is cut just before the final assistant header (`prompt_parts.hpp::turn_boundary`), so it
   **contains** `turn_state` and never matches the next request.
4. Only the root survives: 2,708 tokens (tools + system). It becomes 2,810 when a 12th tool is added.

On an engine that can rewind token by token, the same design costs only the small tail. That is why TG-9 looked
correct.

### Proof

The real `frontier_loop_node` was driven with a scripted model. The captured requests were rendered with the engine's
own qwen4 encoder and the checkpoint rule applied (12 requests, synthetic history):

| Variant | Uncached / total tokens | Hit rate | First divergence |
|---|---|---|---|
| As shipped | 90,537 / 116,838 | **0.225** | `<\|im_start\|>assistant` where `turn_state` was, about 200 tokens from the end |
| Reminder removed | 15,779 / 114,410 | 0.862 | after the turn checkpoint |
| Reminder kept in history, sent only when it changes | 16,727 / 121,349 | **0.862** | after the turn checkpoint |

This refutes the hypothesis on record (timestamps, ids, memory or bootstrap rendered early).

### Second breaker

`prune_tool_outputs` (`tool_output_truncation.py:46-103`) protects about 40k tokens and replaces older results as the
window slides. Past that point it rewrites one more early message **every turn**. With the reminder already fixed,
uncached tokens jumped from about 4.2k to **38.6k-39.6k per call**. `condense_stale_large_tool_outputs` adds
further rewrites from 50% of the budget. Neither result is persisted.

### Smaller breaker

`check_background_task` is added to the tool list mid-run (`runtime_policy.py:731-737`). Tools render first, so the
whole prompt is re-read once. Measured: `cache_read = 0` at 4497 call 12.

### Cost

| Cell | Prompt read time | Share of run | Hit rate |
|---|---|---|---|
| 4497 | 94.1 s | 29% of 319.5 s | 0.077 |
| click-3362 | 80.2 s | 37% of 214.6 s | 0.130 |
| 440 | 61.8 s | 29% of 211.7 s | 0.124 |

F4 is a large cost, but it did not cause any of the zeros. A shared session was active on the server at times, so
individual timings include some contention.

### Fix offer F4 (do both parts)

- **A. Append-only reminder.** Store `turn_state` in history when it is sent, and send a new one only when its
  content changes. Tell the model the latest one wins. Compaction may drop superseded reminders.
  *Files:* `context_builder.py`, `turn_state_reminder.py`, `frontier_loop_node.py` (599/600 LOC, so the logic must go
  in a helper), and the plan anchor in `loop_guards.py:407-413`, which has the same defect.
- **B. Prune in batches.** When the high-water mark is crossed, prune down to a low-water mark once and persist it.
  *Files:* `tool_output_truncation.py`, `tool_output_pruning.py`, `frontier_turn_helpers.py` (599/600 LOC).
- **C. Stable tool list.** Expose `check_background_task` from turn 1.
- *Test:* `tests/unit/test_prompt_append_only_prefix.py`. It captures consecutive requests from the real loop and
  asserts that request *k* up to its last assistant header is a prefix of request *k+1*, including past 40k tokens
  (at most one break per prune event).
- *Complexity:* M. *Impact:* expected to remove most of the 29-37% prompt-read share. *Risk:* stale reminders
  accumulate slightly (+4% tokens in the trace above).
- *Server workaround considered:* `--prompt-cache-every`. The engine docs require every expert in the expert cache
  for this model, and the log shows 17.4 GiB of experts in RAM, so it does not apply here.

## 5. New Findings (High)

### FA26-1: `bash()` runs a different interpreter from the one it validated (Windows)

- **Code:** Gate 5 resolves the path against the workdir (`_security.py:286-314`). The spawn receives the raw string
  (`_bash_exec.py:221` -> `_sandbox_windows.py`, `subprocess.Popen(cmd, cwd=...)`). Windows resolves a relative
  executable against the parent's directory, not `cwd`. `_rewrite_bare_python` handles only bare names. The background
  path (`spawn_windows_background`) has the same flaw. POSIX is unaffected, so Linux CI cannot see it.
- **Trigger:** the bench starts CA with `cwd=REPO_ROOT` (`bench_real_issues.py:340`), and that repo has a `.venv`.
- **Measured:** in all four CA cells, `sys.executable` or a module path printed `CodingAgent\.venv`.

| Cell | Turns discussing the wrong interpreter (text match, approximate) | First noticed at turn |
|---|---|---|
| 4497 | 12 of 35 | 24 |
| 15471 | 12 of 36 | 8 |
| click-3362 | 16 of 36 | 8 |
| 440 | 19 of 36 | 12 |

- **Safety angle:** the confinement check approves one file and another is executed.
- **Grading is not affected:** the grader uses an absolute path (`bench_real_issues.py`, `venv_py = ws / ...`).
- **Fix:** after all gates, if `argv[0]` contains a separator and is relative, replace it with the absolute path that
  Gate 5 validated. Apply before both spawn paths and before `_rewrite_bare_python`. Do not resolve symlinks in the final path, or the venv is lost.
- *Test:* `tests/unit/test_bash_relative_executable_resolution.py` asserts the argv handed to the runner is absolute
  and inside the workdir when the process cwd differs and also has a `.venv`. Add one Windows-only real spawn.
- *Complexity:* S. *Impact:* very high.

### FA26-2: verification tests run in CodingAgent's environment, not the project's (all OSes)

- `_resolve_pytest_command_and_env` returns `[sys.executable, "-m", "pytest"]` whenever CodingAgent has pytest
  (`_verification_formatters.py:403-435`). A workspace `.venv` is never considered (probe P6).
- **Effect:** false failures (440's scratch test crashed inside CA's own `pytest_asyncio`) and possible false passes.
  For a `src/`-layout project, the installed copy is tested instead of the edit.
- Related: `workspace_bootstrap.py:37-38` looks only for `.venv/bin/python`, so on Windows the model is told to use
  `python`, which `_rewrite_bare_python` maps to CodingAgent's interpreter.
- **Fix:** one shared resolver: workspace venv (both layouts, confined by `is_workspace_venv_python`), then
  `sys.executable`. Use it for verification, bootstrap text and bare `python`. Record the interpreter in the receipt.
  An untrusted workspace's venv is repository-controlled code, so gate it on workspace trust and sandbox policy. If the
  venv lacks pytest, report `skipped` or `unverified`, never a silent fallback.
- *Test:* `tests/unit/test_workspace_interpreter_resolution.py`. *Complexity:* M. *Prerequisite:* FA26-1.

### FA26-3: no output cap; one call used half the time budget

- Every CA request in the log shows `max_tokens_raw=None/None`, so the server allowed up to 299,992 tokens.
- 15471 request 29: **200,919 tokens at 444 t/s**, 00:14:30 to 00:22:05. The text is about 109,000 words with only
  2,558 distinct 12-word sequences: a reasoning loop about the wrong interpreter (FA26-1).
- Nothing could stop it. Requests are not streamed, the local timeout is 600 s per attempt, and
  `detect_degenerate_repetition` checks only visible content after the turn, for consecutive identical lines.
- **This attributes the 15471 timeout**, which the feedstock called impossible.
- **Fix:** always send a per-tier output cap (suggest 16,384 for standard; OC sent 16,384 on this server) and treat
  `finish_reason=length` through the existing truncated-turn path. Second step: stream local calls and stop on
  repetition, including in reasoning.
- *Files:* `runtime_policy.py` (806/810 LOC), `frontier_turn_helpers.py`, `openai_compat_adapter.py`, `loop_guards.py`.
- *Test:* `tests/unit/test_model_call_output_cap.py`. *Complexity:* S for the cap, M for streaming. *Impact:* high.

### FA26-4: one oversized turn erases the whole conversation

- `truncate_conversation_to_quota` walks from newest to oldest and **stops at the first group that does not fit**
  (`message_assembly.py:138-148`). If the newest group is too large, nothing is kept. No warning is logged, because the
  FU23-H5 warning covers only a zero quota.
- **Probe P3:** 10 of 10 messages kept normally; **0 of 12** once one large reasoning turn is newest.
- **Measured:** after the runaway call, 15471 went from `msgs=70` to `msgs=3`. The agent then wrote "I haven't made any
  edits" although its fix was on disk.
- **Fix:** remove reasoning from any group larger than a quarter of the quota. If the newest tool turn still does not
  fit, shorten its contents. Never break call/result pairs. Log a warning on any drop.
- *Test:* `tests/unit/test_oversized_turn_preserves_history.py`. *Complexity:* S-M. *Impact:* high.

### FA26-5: deleting a scratch file blocks verification for the rest of an autonomous run

- `_session_modified_files` keeps deleted paths. `scan_files_for_verification` accepts only **one** confirmed deletion,
  the last action (`static_scanner.py:668-705`). Every other deleted file counts as `missing`, and autonomous mode turns
  that into `error` (`verification_node.py`, `require_complete=is_autonomous()`).
- **Isolated proof** (real `verification_node`; all other checks ok or skipped):

| Autonomous | Scratch deleted earlier | Passed |
|---|---|---|
| no | yes | True |
| yes | no | True |
| yes | yes | **False** (`missing: 1`) |

- **This is 440's `security: error, missing: 1`.** It was the agent's own cleanup, not a security problem. F3's
  "clean up before declaring" advice would trigger this defect.
- **Fix:** record successful, audited `delete_file` paths for the session and pass the full set as confirmed
  deletions. Re-creating a file removes it from the set. Deletions with no audited record stay blocking.
- *Files:* `post_hooks.py` (386/400 LOC), `static_scanner.py` (760/800), `verification_node.py` (598/600).
- *Test:* `tests/unit/test_verification_after_scratch_cleanup.py`, including an unaudited deletion that must still
  fail. *Complexity:* S-M. *Impact:* high.

## 6. Verdicts on F1-F8

| Id | Verdict | Severity | Key correction |
|---|---|---|---|
| F1 | Confirmed, fix verified; not the root cause | High -> **Medium** residual | The cap was hit largely because turns went to FA26-1 |
| F2 | Confirmed, fix works; credit is too wide | **Medium** residual | It was not click's terminal cause |
| F3 | Lint block confirmed; the 440 story is wrong | **Medium** | No fix existed to roll back; three checks failed, not one |
| F4 | Confirmed; hypothesis refuted | **High** | Section 4 |
| F5 | Confirmed, exact line found | **Medium** | POSIX `shlex.split` removes the backslashes |
| F6 | Confirmed | **Medium** | SIGTERM handling cannot work on Windows |
| F7 | Decided by the owner | - | Two scores, see section 8 |
| F8 | Confirmed and slightly worse | **Low** | The receipt diff contradicts the file on disk |

### F1: turn budget (shipped)

- Ordering, pins and tier mapping pass.
- 4497 was not "one declaration away". Its last action was another reproduction attempt against the workspace source.
  Whether its fix was correct is unknown, because it was rolled back before grading.
- **Offer (convergence nudge):** at 80% of the turn budget, add one append-only reminder: finish, verify, declare. It
  must follow F4-A or it adds a new cache break, and respect the TG-23 ceilings.
  *Test:* `tests/unit/test_turn_budget_convergence_nudge.py`. *Complexity:* S. *Impact:* medium.

### F2: read-before-write credit (shipped)

- **Verified:** both layers agree; the set is reset per task (`task_lifecycle.py:57`), so there is no cross-session
  bleed; the dispatch context variable is set around execution and again inside the worker (`dispatch.py:248-322`).
- **Gap:** `record_bash_mutations` adds every file that changed during a bash call. Probe P4: `config.py`, never read,
  is blocked; after a script rewrites it, a blind `write_file` is **allowed**. No control test covers this.
- **Label error:** click's reported reason is the last tool error. At the cap, `finalize_frontier_exit` keeps an earlier
  error over "Turn budget exhausted" (probe P5). `run.budget_exhausted` is set, but the receipt hides it.
- **Offer:** credit a separate `_session_authored_files` map of path to content hash, written only by successful file
  tools. Require the current hash to match, which also catches outside edits. Report budget exhaustion as the primary
  reason, with the last error as detail.
  *Files:* `post_hooks.py`, `read_before_write.py`, `guardrails.py`, `task_lifecycle.py`, `frontier_exit.py`.
  *Test:* `tests/unit/test_authored_content_credit.py`. *Complexity:* S-M. *Impact:* medium.

### F3: scratch files in verification

- **What happened in 440:** the receipt lists `_check_import.py`, `test_issue440_repro.py` and
  `.pytest_cache/.../lastfailed`. No source file was modified. Lint, tests and security all failed.
- **Offer, in this order:**
  1. Compute the set of failing checks from the original results. **Repair is allowed only if that set is exactly
     `{linter}`**, with security `ok` and complete. Any security `fail`, `error` or gap blocks repair.
  2. For session-modified files with fixable findings, run `ruff check --fix` (safe fixes only) inside the open
     transaction, then **rerun all checks** on the new revision. Accept only the fresh result.
  3. Findings that remain only in files created this session, untracked at baseline and not named in the task, become
     advisory and appear in the receipt. Findings in source files still fail.
  4. A session-created test outside the project's configured `testpaths` is advisory. Inside `testpaths` it counts.
  5. Scratch files are **always** included in the security scan.
- *Files:* new `graph/nodes/lint_repair.py`; `verification_helpers.py` (561/600); minimal hook in
  `verification_node.py`.
- *Test:* `tests/unit/test_lint_only_repair_gate.py`, with a case proving that lint plus security error is never
  repaired. *Complexity:* M. *Prerequisites:* FA26-2, FA26-5. *Impact:* medium.
- *Reference error:* the docs cite "AU-10/TG-34". TG-34 in `TASKLIST.md:519` is the multi-part requirement audit, not
  lint repair. This item needs its own task id.

### F5: Windows bash friction

- **Cause:** `shlex.split(r'.venv\Scripts\python.exe')` returns `.venvScriptspython.exe` (`_bash_exec.py:221`).
- **Offer:** on Windows only, when the unquoted first token contains backslashes and names an existing file under the
  workdir, convert that token's separators to `/` **before Gate 1**, so every gate sees the same string. Do not
  switch to `posix=False` and do not rewrite arguments. For other backslash commands, name the forward-slash form in the
  denial. Keep the operator block. `_bash_safety.py` is at 981/990 LOC, so the helper belongs in `_security.py`.
- *Test:* `tests/unit/test_bash_windows_separator_normalization.py`, including escapes such as `\;`.
  *Complexity:* S. *Impact:* medium. Ship with FA26-1.

### F6: receipt on kill

- The harness uses `taskkill /T /F` on Windows and SIGKILL elsewhere (`bench_agent_faceoff.py:752-771`). Neither can be
  caught, so a signal handler would write nothing.
- **Offer A:** after each turn, atomically rewrite a small redacted progress file: turn, last tool, modified files,
  elapsed time, current call start. Marked `terminal: false`. No prompt or tool output.
- **Offer B:** `--max-wall-seconds`: CA stops itself shortly before the limit and finalizes normally. This changes F7
  behaviour. Not chosen (section 8).
- *Test:* `tests/integration/test_progress_receipt_survives_kill.py`. *Complexity:* S (A), M (B). *Impact:* medium.

### F8: formatter and receipt

- Probe P7: `write_file` returned `formatted: true` and a diff containing `print('hi')`; the disk has `print("hi")`.
- **Offer:** compute the diff after formatting, and add a short `formatter_changes` diff when it altered the text.
  *File:* `src/tools/_file_io.py`. *Test:* `tests/unit/test_write_receipt_matches_disk.py`. *Complexity:* S.
  *Impact:* low.

## 7. New Findings (Medium and Low)

- **FA26-6 (Medium): the "review" card tells a fixing agent to stop editing.** After any successful file edit,
  including a scratch file, `next_phase = "review"` (`frontier_loop_node.py`). The card says "For review-only work,
  report findings without editing." In 440 the model wrote that it would report findings "rather than editing", ended
  its turn with a text report, and triggered verification before any fix existed. **Offer:** use the card without that
  sentence unless the request itself is a review; do not switch phase for scratch-only edits.
  *Files:* `quality_phase.py`, `SKILL.md` card text. *Test:* `tests/unit/test_review_phase_card_scope.py`.
  *Complexity:* S. *Impact:* medium.
  Resolved in `39a54723` (2026-12-29). Evidence: the card no longer carries the
  unconditional sentence — it scopes report-only guidance to review-only
  requests and tells an agent that just edited to keep fixing (`SKILL.md`,
  still within the profile word-count budgets). `phase_after_tools` keeps the
  current phase for a successful edit of a scratch file of the run, decided
  workspace-relative so system `Temp`/`tmp` path segments do not count
  (`quality_phase.py`; the working dir is passed from `frontier_loop_node.py`).
  The literal "show the sentence only when `ordinary_phase` is review" was not
  possible: the implement→review token is pinned by
  `test_only_a_real_edit_asks_for_a_review` and both loop files are at their
  600-line ceilings. Test: `tests/unit/test_review_phase_card_scope.py`
  (5 cases, incl. an absolute-path regression in the pytest workspace shape).
- **FA26-7 (Low): tool results nest failure under success.** A failed `edit_file` returned
  `{"ok": true, "result": {"status": "error"}}` (probe P7). `is_tool_result_failure` handles it; other readers may not.
  *Offer:* normalise at the pipeline boundary. *Test:* `tests/unit/test_tool_result_ok_consistency.py`. *Complexity:* M.
- **FA26-8 (Low): documentation is optimistic.** `ARCHITECTURE.md:256-261` and the `turn_state_reminder.py` docstring
  say the cacheable prefix survives every turn. Correct them together with F4. *Complexity:* S.
- **FA26-10 (Low): `FileDeleted` is never published.** `delete_file` is registered with `side_effects=["write"]`, so the
  write branch of `_record_file_side_effects` (`post_hooks.py`) catches it and the later delete branch is unreachable.
  The TUI subscribes to this event (`_bridge_subscriptions.py:80`) and gets `FileModified` instead.
  *Test:* `tests/unit/test_file_deleted_event.py`. *Complexity:* S.
- **FA26-9 (Low): two bench tests need OpenCode installed.** `build_opencode_cmd` returns `None` without it.
  *Offer:* stub the binary lookup in `test_bench_agent_faceoff.py`. *Complexity:* S.

**Carried over from DE26, re-checked in source and still open:** DE26-8 (misleading "bypassed" log,
`_workspace_guard.py:53`), DE26-16 (`inference_loop_rounds.py:140`), DE26-17 (`except TypeError` retry around dispatch,
`frontier_loop_node.py:516`).

## 8. F7: Owner Decision (2026-12-26)

Killed cells keep their work; settled-but-failed cells lose it. The owner chose a version of option B:

1. **Headline score:** grade the final disk state, keep timeouts in the total, and label them. This is the current
   scoring (recorded as OC 4/4, CA 1/4; see section 15 for why those scores are not valid) and matches usual practice: public Harbor job data shows timed-out Terminal-Bench runs
   being graded.
2. **Second score for CA:** also grade a copy of the work taken just before rollback. This separates "could not solve
   it" from "solved it but did not deliver it".

The rollback rule is unchanged. 440 would score 0 on both, because it had no fix.

| Option considered | Result |
|---|---|
| A. Leave timeouts out of the headline | Rejected. This was the audit's first suggestion; it goes against usual practice |
| **B. Two scores** | **Chosen**, task FA26-F7 |
| C. CA stops itself before the limit | Not chosen |
| D. Keep as is, only annotate | Covered by the headline rule |

## 9. Category Coverage

| # | Category | Result at `B:` | Depth |
|---|---|---|---|
| 1 | Architecture | Sound; loop files sit at 598-600 of 600 LOC, so every fix needs a helper | Partial re-check |
| 2 | Reasoning and verification | FA26-2/5/6, F3, F4 | Deep |
| 3 | Tool system | FA26-1, F5, F8, FA26-7 | Deep on bash/write |
| 4 | Repository awareness | No new finding. Retrieval runs before the loop (`frontier_loop_node.py:252`); quality not measured | Light |
| 5 | Modification safety | F2 residual; rollback behaved as designed | Deep on the guard |
| 6 | Memory and context | FA26-4, pruning churn | Deep on assembly |
| 7 | Failure handling | FA26-3/4/5; reason label hides budget exhaustion | Deep |
| 8 | Security | FA26-1 check/use mismatch, F2 credit. Windows cells ran unsandboxed | Targeted, no full security pass |
| 9 | Evaluation | Rerun is confounded until FA26-1/2 are fixed; n=1 | Deep on bench |
| 10 | Observability | F6; server log was needed to attribute 15471 | Deep |
| 11 | Performance | F4 costs 29-37% of run time | Deep |
| 12 | Usability | Wrong-interpreter failures give no hint to the user | Light |
| 13 | Extensibility | No new finding; DE26 stands | Not re-audited |
| 14 | Over-engineering | Unreachable `infinite_loop` branch remains | Light |
| 15 | Missing capabilities | Output governor, workspace environment resolver, self-deadline | - |

## 10. Index to the Required 14 Sections

| Required section | Where |
|---|---|
| 1 Executive Summary | 1 |
| 2 Architecture Strengths | 3 |
| 3 Critical Architectural Flaws | None Critical; nearest are FA26-1 and FA26-2 (section 5) |
| 4 High-Risk Safety Issues | FA26-1 check/use mismatch (5); F2 credit (6) |
| 5 Major Missing Capabilities | 9, row 15 |
| 6 Workflow Reliability Issues | FA26-3/4/5 (5); FA26-6 (7) |
| 7 Tool System Weaknesses | F5, F8 (6); FA26-7 (7) |
| 8 Repository Awareness Gaps | 9, row 4 |
| 9 Memory System Evaluation | FA26-4 (5); pruning (4) |
| 10 Evaluation and Testing Gaps | 11, 13; FA26-9 (7) |
| 11 Usability Problems | 9, row 12 |
| 12 Performance Bottlenecks | 4 |
| 13 Over-Engineered Components | 9, row 14 |
| 14 Prioritized Fix List | 12 |

## 11. Mock Limits, Gate Result and Live-Provider Data

- **Offline suite:** 26 failures on a host with no sandbox backend. In isolation 25 fail, so one is order dependent.
  With `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`, 8 remain. Two more were caused by an `ANTHROPIC_BASE_URL` set in the
  audit environment. Four still report a sandbox refusal or a bash/edit step that did not run, consistent with the
  missing backend. The last two are FA26-9. No failure was traced to `5ec3f23c`, but **this is not a
  green gate**; a run on the owner's host is required before any implementation commit.
- **F4 experiment:** scripted model, stubbed tool execution, tool schemas and provider lookup; real prompt assembly and
  loop. It proves message layout and divergence, not real latency. The cache rule was applied by the experiment, not by
  a live engine. The live log independently shows the same root-only reuse.
- **Verification probe:** real node with a stub orchestrator and patched autonomy flag. It proves the decision logic,
  not end-to-end settlement.
- **Faceoff data:** real provider, model `qwen4-35b-a3b`, `http://127.0.0.1:8080/v1`, one run per cell. It says
  nothing about other models or servers. **This audit made no live model calls.**

## 12. Prioritized Fix List and Roadmap

Each fix needs its named test, a green `python scripts/gates.py`, clean pre-commit, and a commit and push per task.

### Phase 1: critical stability (before the benchmark rerun)

| Order | Task | Location | Prerequisite | Complexity | Impact |
|---|---|---|---|---|---|
| 1 | FA26-1 absolute executable + F5 separators | `_bash_exec.py`, `_security.py` | - | S | Very high |
| 2 | FA26-2 workspace interpreter for verification | `_verification_formatters.py`, `workspace_bootstrap.py` | 1 | M | High |
| 3 | FA26-3 output cap | `runtime_policy.py`, `frontier_turn_helpers.py` | - | S | High |
| 4 | FA26-4 keep history on an oversized turn | `message_assembly.py` | - | S-M | High |
| 5 | FA26-5 confirmed deletions | `static_scanner.py`, `post_hooks.py`, `verification_node.py` | - | S-M | High |

### Phase 2: robustness

| Order | Task | Location | Prerequisite | Complexity | Impact |
|---|---|---|---|---|---|
| 6 | F4 A+B+C append-only prompt | context builder, loop helpers, pruning | 4 | M | High (speed) |
| 7 | FA26-6 review card scope | `quality_phase.py`, `SKILL.md` | - | S | Medium |
| 8 | F3 lint-only repair | new `lint_repair.py`, `verification_helpers.py` | 2, 5 | M | Medium |
| 9 | F2 authored-content credit + exit reason | `read_before_write.py`, `guardrails.py`, `frontier_exit.py` | - | S-M | Medium |
| 10 | F6-A progress receipt | task receipt, loop helper | - | S | Medium |

### Phase 3: capability

| Order | Task | Location | Prerequisite | Complexity | Impact |
|---|---|---|---|---|---|
| 11 | Streaming repetition stop | adapter, `loop_guards.py` | 3 | M | Medium |
| 12 | F1 convergence nudge | loop helper | 6 | S | Medium |
| 13 | F8 receipt after formatting | `_file_io.py` | - | S | Low |
| 14 | FA26-7/8/9/10, DE26-8/16/17 | as listed in section 7 | FA26-8 with 6 | S-M | Low |

### Phase 4: advanced

| Order | Task | Location | Prerequisite | Complexity | Impact |
|---|---|---|---|---|---|
| 15 | F7 two-score bench (owner decision, section 8) | `bench_real_issues.py`, pre-rollback export | - | M | Medium |
| 16 | Windows CI job with a real spawn from a different cwd | `.github/workflows/ci.yml` | 1 | M | Medium |
| 17 | Repeats (`--repeats 2` or more) for variance | bench run | Phase 1 | S | Medium |

**Tracking:** all tasks are in `docs/TASKLIST.md`, section "Faceoff audit fixes (FA26)", assigned to qwen. That table
holds the current status and order.

**Design check:** four Phase 1 designs (FA26-1, -3, -4 and -5) were tried in a scratch copy of `B:`.
Unit and integration suites: 5,578 passed, 5 failed; those 5 also fail on unmodified `B:` on that host. Lint and type
gates passed. Nothing was run on Windows, and the scratch copy is not part of the repository.

## 13. Benchmark Rerun

**Not run.** It waits for the owner's confirmation that no fixing is in flight, and this session has no shell on the
host.

**Recommendation: do not rerun on `B:`.** With FA26-1 present, CA would again test the wrong pytest and click. A result
at 48 turns would measure how well the model works around that defect. Finish Phase 1 first, then use the handoff section
5 command unchanged. If a baseline on `B:` is wanted anyway, label it as confounded.

After the rerun, check: (1) no `CodingAgent\.venv` in any CA cell output; (2) no CA request without an output cap;
(3) `cache_read` still near 2,708 unless F4 has shipped; (4) no `msgs` collapse in the server log.

## 14. Changed Versus Documented

- **Changed:** this report was added, and `docs/TASKLIST.md` gained the FA26 section. No source, test or configuration
  file was modified.
- **Documented only:** every fix offer above; none is implemented.
- **Corrections to earlier records**, left unedited: feedstock 2.1 ("one completion-declaration away"), 2.2
  (attribution impossible), 2.3 (F2 terminal), 2.4 and F3 ("verified-good fix"), F4 hypothesis; and small-model plan
  8.2(a) ("fixed 4 files": the receipt shows one source file and three scratch files).

## 15. Addendum: Phase 1 Review and Partial Rerun (2026-12-26)

**Revision:** `f378dc95`. **Rerun:** started 03:49, 5 of 8 cells finished when this was written.

### Phase 1 review

- FA26-1, -F5, -2, -3, -4 and -5 match their cards. Lint and type gates pass. Unit and integration suites on the Linux
  audit host: 5,624 passed, 3 failed; all 3 are known failures of that host.
- In the live run, CA used the workspace interpreter in 4497 and every CA request there carried the 16,384-token cap.
- One existing test was edited (`test_validation_authority_and_loop_guards.py`). Only its setup changed, to mark the
  workspace as trusted; the assertions are the same. Acceptable.
- Gap: FA26-14 (deletion marker is not cleared when a file is re-created).

### The benchmark leaks the answer (FA26-12)

| Cell | OpenCode, first run | OpenCode, rerun | CodingAgent |
|---|---|---|---|
| 4497 | PR 15056 and fix commit | current `main` source with the fix | PR 15056, both runs |
| 15471 | PR 15474 | PR 15474 | no fix fetched in the first run; base-commit file only in the rerun |
| click-3362 | PR 3902 and its updated tests | not finished | none seen |
| 440 | fix commit `dd9510d` | not finished | none seen in the first run |

*Evidence:* OpenCode `stderr.log` per cell (`WebFetch` and `curl` lines) and raw model output in `basalt_facoff3.log`.

### Partial rerun results

| Cell | CA | OC | Why CA did not score 1.0 |
|---|---|---|---|
| 4497 | 0.0 | 1.0 (leaked) | FA26-11: stale "last failed" entry; fix rolled back |
| 15471 | 0.0 | 1.0 (leaked) | FA26-11 and FA26-13: also blocked by an `eval()` already in pytest; fix rolled back |
| click-3362 | 0.2 | not finished | Settled and committed normally. 2 of 10 target tests passed, 187 of 187 others passed. A real miss |

### New findings

- **FA26-11 (High): stale "last failed" entries fail verification.** `run_tests(use_last_failed=True)` collects the
  whole repository, so one test file that cannot be imported is an error. The run also rewrites the tracked `lastfailed`
  file, which then fails the revision check. Reproduced with the real `verification_node`. A prototype fixed all four
  test cases with no new functional failures; it exceeded a module-size limit, which the card addresses.
- **FA26-12 (High, benchmark validity):** see above. With a dead proxy, CA's web tool failed and a local endpoint stayed
  reachable. OpenCode was not tested.
- **FA26-13 (High): existing code blocks verification.** Any high-severity finding in a touched file blocks, even if
  it was there before the edit. This also pushes the agent to change unrelated code. The fix changes a security rule
  and needs the owner's approval.
- **FA26-14 (Low):** see the Phase 1 review.

**Next run:** only after FA26-11 and FA26-12, with FA26-13 done or declined, and for both agents.
