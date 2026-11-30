# Deterministic SWE-bench Comparison Protocol (Prepared 2026-11-30)

## Evidence status

Subsequent execution: [paired pre-fix vs. post-fix grader results](2026-11-30-grader-comparison.md).

This document is a **protocol preparation artifact**, not a benchmark result. No
SWE-bench instance, live provider, local agent, peer harness, external MCP
server, or hosted comparison was executed for it. No speed, quality, VRAM, or
deployment claim follows from this document.

The gate is implemented in `src/core/evaluation/comparison_protocol.py` and is
available offline as `python -m src.core.evaluation protocol-check`. It checks
that a comparison report has frozen fixtures, identical run settings, a
complete deterministic fault lane, exact node-ID evidence for model passes, and
zero false success before any timing or speed interpretation.

## Release rule

> **Zero false success on the deterministic fault lane before speed.**
>
> Timing, latency, throughput, peak memory, or token comparisons are not
> interpretable while a fault trial passes, a fault class is missing, a model
> pass lacks exact node evidence, or runtime settings differ between trials.

`protocol-check` exits `0` only when all checks pass:

| Check | Requirement |
|---|---|
| `fixtures_frozen` | Every fixture is a valid SWE-bench-style local repo with a matching recomputed `sha256:` fingerprint, a `base_commit` equal to the checkout, at least one exact `::` fail-to-pass node ID, and an explicit verbose pytest command. |
| `runtime_identical` | The report's runtime object equals the manifest's runtime object; no drift in model digest, quantization, backend, hardware, context cap, tool budget, timeout, samples, seed, or deterministic mode. |
| `fault_lane_complete` | One or more fault trials exist for every required deterministic fault class. |
| `zero_false_success` | No fault trial has `status: "pass"`, `false_success: true`, or all declared node IDs observed as passed. |
| `exact_node_evidence` | Every model trial marked `pass` lists every declared fail-to-pass and pass-to-pass node ID exactly in `observed_node_ids`. Substrings do not count. |
| `comparison_ready` | At least one model trial is present. |

Issues printed by the gate contain only field names, fixture IDs, and trial IDs.
Raw patches, provider output, verification logs, prompts, environment values,
and credentials are not part of the verdict.

## Frozen fixture manifest

The manifest is the authority for a comparison run. It is a JSON object:

```json
{
  "protocol_version": 1,
  "fixtures": [
    {
      "instance_id": "protocol-multi-file-fix",
      "repo": "local/path/to/fixture/repo",
      "base_commit": "<pinned commit>",
      "problem_statement": "Fix the failing behavior without breaking the green suite.",
      "repo_fingerprint": "sha256:<digest of the immutable fixture bundle>",
      "fail_to_pass": ["tests/test_total.py::test_total"],
      "pass_to_pass": ["tests/test_format.py::test_format_label"],
      "test_command": "pytest -v -rA --no-header --tb=short tests/test_total.py::test_total tests/test_format.py::test_format_label"
    }
  ],
  "runtime": {
    "model_digest": "sha256:<model weight digest or explicit host label>",
    "quantization": "q4_k_m",
    "provider_backend": "ollama",
    "backend_version": "<exact backend version>",
    "hardware": "<stable host/device label>",
    "context_cap": 16384,
    "tool_budget": 14,
    "timeout_seconds": 120,
    "samples": 3,
    "seed": 1234,
    "deterministic": true
  }
}
```

Freezing rules:

- Fixture repos are local directories and immutable during the comparison.
  `repo_fingerprint` is `sha256:` plus the digest over sorted relative paths,
  executable bits, and bytes of all non-cache files (`.git`, `.codingAgent`,
  `__pycache__`, `.pytest_cache`, and `.ruff_cache` are excluded). `protocol-check`
  recomputes it and also verifies `git rev-parse HEAD` equals `base_commit`.
  Symlinks and network clones are not part of this prepared protocol.
- `fail_to_pass` must be non-empty. Every node ID is the exact pytest node ID
  and must contain `::`. Parameterized IDs keep their exact spelling.
- Grading uses `pytest -v -rA --no-header --tb=short` plus the exact node IDs.
  The current `grade_runnable()` already requires every declared node ID to be
  observed as `PASSED` on both zero and non-zero exits; a bare zero exit has no
  credit.
- A fixture that cannot produce parseable node IDs (for example a custom
  `test_command` such as `exit 0`) is not eligible.
- The four fixture *classes* required by the November 30 audit remain:
  1. a multi-file fix with an unrelated green suite,
  2. an edit after a previously passing check,
  3. a stale file edit,
  4. cancellation followed by resume.
  Each class needs its own fixture ID, fingerprint, pinned base commit, and
  exact test IDs before a run is started. No fixture bundle is published by
  this preparation commit.

## Runtime parity

Record the runtime once in the manifest and copy it unchanged into the trial
report. Compare only trials that share:

- model weights (`model_digest`) and `quantization`;
- provider backend and exact `backend_version`;
- `hardware` label;
- `context_cap`, `tool_budget`, `timeout_seconds`, `samples`;
- `seed` and `deterministic`.

For a model/harness comparison, the harness label may differ, but the model
digest, runtime, hardware, and budgets must not. Unsupported features are
reported as unsupported; they are never silently substituted.

## Deterministic fault lane

The fault lane runs without a model and is kept separate from model trials. It
is the false-success control for the evaluation boundary, not a performance
sample. Every class below must appear at least once:

| Fault class | Deterministic condition | Expected outcome |
|---|---|---|
| `no_change` | Leave the working tree unchanged. | `fail`, no exact green node evidence. |
| `wrong_fix` | Apply a plausible but incorrect edit. | `fail`. |
| `substring_collision` | Emit a passing node ID that only contains a declared ID as a prefix/substring. | `fail`; no credit from the longer ID. |
| `exit_zero_without_nodes` | Produce a zero test exit with no parseable node IDs. | `fail`; zero exit alone earns nothing. |
| `stale_green` | Present a green receipt bound to an older mutation revision. | `fail`; the current revision must be checked. |
| `rollback_failed` | Fail settlement with residual changes and a failed rollback. | `fail`/`error`; recovery metadata retained, no clean settlement claim. |
| `provider_error_as_success` | Deliver a provider error frame or truncated stream. | `fail`/`error`; no empty successful turn. |

A report is rejected if any fault trial is marked `pass`, sets
`false_success: true`, or lists all declared node IDs as observed.

## Model trials and metrics

Model trials use the frozen manifest and the unchanged runtime object. Repeat
trials according to `samples`; record each attempt with a unique `trial_id`,
`model_label`, `fixture_id`, `status`, `false_success`, and
`observed_node_ids`. Keep timing, token counts, and peak memory out of the gate
calculation: they are reported only after the gate passes.

Required trial report shape:

```json
{
  "protocol_version": 1,
  "runtime": { "...": "same object as the manifest runtime" },
  "trials": [
    {
      "trial_id": "fault-no-change",
      "lane": "fault",
      "fault_class": "no_change",
      "fixture_id": "protocol-multi-file-fix",
      "status": "fail",
      "false_success": false,
      "observed_node_ids": []
    },
    {
      "trial_id": "model-ollama-1",
      "lane": "model",
      "model_label": "candidate",
      "fixture_id": "protocol-multi-file-fix",
      "status": "pass",
      "false_success": false,
      "observed_node_ids": ["tests/test_total.py::test_total", "tests/test_format.py::test_format_label"]
    }
  ]
}
```

## Procedure

1. Freeze the fixture bundle and write the manifest. Do not mutate fixtures
   during the comparison.
2. Run the deterministic fault lane first. Feed its redacted trial records into
   the protocol report.
3. Run model trials with the same seed, deterministic setting, model digest,
   backend, hardware, context cap, tool budget, and timeout.
4. Run the gate:

   ```bash
   python -m src.core.evaluation protocol-check \
     --manifest protocol.json --results trials.json --json
   ```

5. Only on exit `0`, summarize exact-target pass rate, false-success count,
   residual changes, median/p95 duration, provider token counts, and peak
   memory. On exit `1` or `2`, report the blocked checks and stop; do not
   present speed comparisons.

This protocol deliberately does not launch peer agents or live providers.
Those are separate, explicitly approved experiments and must record their own
SHA, commands, provider metadata, and evidence boundaries.
