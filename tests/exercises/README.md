# Shared headless/TUI coding exercises

`catalog.py` is the single source for the request, starting repository,
editable source files, and verification commands. `harness.py` seeds and grades
the same exercise for either interface. Reference solutions stay in this test
package; they are not copied into the agent workspace.

| Exercise | Stack / requirement | Exercise type |
| --- | --- | --- |
| `python-greeting` | Python + pytest | Simple regression fix |
| `python-invoice` | Python + pytest | Multi-file quantity/tax calculation |
| `node-pagination` | Node | Boundary conditions, input immutability |
| `node-async` | Node | Async ordering, empty input, rejection propagation |
| `typescript-total` | Node + locally installed `tsc` | Strict compilation, optional values and zero |
| `go-normalize` | Locally installed Go | Whitespace normalization and empty input |

These are small dependency-free language/runtime exercises, **not** coverage of
React, Django, databases, deployment, or all interactive agent workflows.
No npm/pip/go dependency installation is performed. Missing toolchains are
explicit skips, not passes. Grading fails closed when the verifier sandbox
cannot enforce its policy; no unconfined grading fallback is used.

## Validate the catalog offline

```bash
python -m pytest tests/unit/test_shared_exercises.py tests/unit/test_polyglot_verification.py \
  tests/e2e/test_stack_exercises_offline.py \
  -p no:logging --timeout=90 -o addopts='' -q
```

For each installed stack, the initial fixture must fail its verifier and the
reference repair must pass. Separate tests check test tampering, unchanged
source, credential-free verifier environments, workspace overwrite refusal,
and headless CLI argument compatibility. This validates the fixtures/grader,
not the ability of a live agent to solve the exercises. The offline stack
test scripts the model only, then checks the actual CLI and Pilot receipts
and independently grades the files. Controlled verifier tests also exercise
missing tools, failed commands and stale revisions without installing tools.

## Run actual agent tasks (explicit paid opt-in)

Uses Google `gemini-3.5-flash-lite` by default; set
`CODINGAGENT_EXERCISE_MODEL` to select another Google model. The Google key is
resolved from `GEMINI_API_KEY`, `GOOGLE_API_KEY`, or existing user preferences,
then kept in memory/environment. Do not put keys in command arguments.

```bash
# Both interfaces: 6 exercises × 2 interfaces = 12 cases before toolchain skips.
CODINGAGENT_RUN_STACK_EXERCISES=1 python -m pytest \
  tests/e2e/test_stack_exercises_live.py -p no:logging \
  --timeout=300 -o addopts='' -q --junitxml=exercise-results.xml

# Only headless, only a chosen exercise:
CODINGAGENT_RUN_STACK_EXERCISES=1 python -m pytest \
  tests/e2e/test_stack_exercises_live.py -k 'headless and python-invoice' \
  -p no:logging --timeout=300 -o addopts='' -q

# Only TUI, JavaScript exercises:
CODINGAGENT_RUN_STACK_EXERCISES=1 python -m pytest \
  tests/e2e/test_stack_exercises_live.py -k 'tui and node' \
  -p no:logging --timeout=300 -o addopts='' -q
```

The original `tests/e2e/test_tui_google_live.py` entrypoint and
`CODINGAGENT_RUN_GOOGLE_TUI=1` opt-in remain available, now delegating to the
shared `python-greeting` TUI exercise.

## Pass criteria and reporting

- **Headless:** actual `python -m src.main` subprocess, successful exit, and
  terminal JSON `status=completed` (or `complete`) and `receipt.outcome=success`.
- **TUI:** real Textual app/Pilot and AgentBridge, keyboard submission,
  assistant history, and rendered terminal receipt with `outcome=success`.
- **Both:** at least one editable source changed; original tests/configuration
  unchanged; all fixed verification commands pass in the shared sandbox.
  CLI and TUI receive exactly the same request and fixture.
- Preferences, history, sessions and HOME are redirected into a disposable
  test directory. Verifiers and git setup do not inherit API credentials.
  Background probes and model/cross-provider fallback are disabled.
- JUnit properties identify exercise, stack, interface, provider, default
  model or override, phase, category, final revision and independent grade.
  The revision is a SHA-256 digest of catalog inputs, not a Git commit.
  Grading runs on a fresh copy even for an incomplete turn; a changed
  revision invalidates the grade. Setup skips record `not_run`.

The drivers do **not** automatically approve arbitrary shell requests or
always-allow tools. Pending Pilot approvals stop the turn as `blocked_approval`.
Other categories include `timeout`, `missing_toolchain`, `verifier_failed`
and `incomplete_turn`. A changed file alone is insufficient for a pass.
Use existing approval/cancellation TUI tests for those separate workflows.

Avoid running both the legacy smoke entrypoint and the new matrix if you do
not want to pay for a duplicate greeting exercise. Live collection without
the opt-in skips every case. Passing headless tests does not establish TUI
success or vice versa. The [December 12 result](../../docs/measurements/2026-12-12-google-cli-tui-exercises.md)
was **2 passed, 6 failed, 4 skipped**; only Python headless cases completed.
That historical run predates the new verifier and receipt checks.
