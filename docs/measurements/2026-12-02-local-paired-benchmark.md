# Paired local Ollama invoice benchmark: CodingAgent vs. OpenCode (2026-12-02)

This report measures whether the Deliverables 1–4 changes in the
[local-first proposal](https://github.com/tann200/CodingAgent/blob/c104e7f/docs/archive/2026-12-01-local-first-tui-and-configuration.md)
turned CodingAgent's earlier local Ollama `qwen3.5:9b` timeouts into verified
terminal completions, and pairs CodingAgent against **OpenCode v2.4.1** on the
exact same frozen fixture, hardware, and local model digest.

Raw allowlisted trial records are in
[2026-12-02-local-paired-trials.jsonl](2026-12-02-local-paired-trials.jsonl);
the benchmark driver is
[`scripts/bench_local_paired.py`](../../scripts/bench_local_paired.py).

## Summary

A **timed success** requires all four conditions before the 180 s deadline:
independent `pytest` judge passes **5/5** exact node IDs (including the two
held-out tests in [invoice-v1-held-out.patch](fixtures/invoice-v1-held-out.patch)),
harness exit code `0`, truthful terminal success status, and no timeout.

| Harness & revision | Timed successes | Timeouts | Independent 5/5 trees | False-zero exits (exit 0 with <5/5) | Resident Ollama `n_ctx` after run | Successful wall time |
|---|---:|---:|---:|---:|---:|---|
| CodingAgent `7d77092c` *(2026-12-01 baseline)* | **0/3** | 3/3 | 3/3 *(killed at 180 s)* | 0/3 | 32,768 | — *(none completed)* |
| **CodingAgent `f64a6158`** *(2026-12-02)* | **2/3** | **0/3** | **2/3** *(1 rolled back cleanly)* | **0/3** | **16,384** | **71.1 s, 82.3 s** *(n=2)* |
| OpenCode `v2.4.1` (`b0cda2010b`) | **0/3** | 1/3 | 0/3 | 2/3 *(0 tool calls, 0 edits)* | **4,096** *(reloaded by `/v1`)* | — *(none completed)* |

## Per-trial observations (rotating order, 3 rounds)

| Round | Harness | Wall time | Process | Outcome / settlement | Independent judge | Resident `n_ctx` | Tokens (in / out) | Key phase clocks |
|---:|---|---:|---|---|---|---|---:|---|
| 1 | CodingAgent `f64a6158` | 82.26 s | exit 0 | `success` / `commit_requested` | **5/5** (`prices.py`, `invoice.py`) | 16,384 | 26,636 / 803 | 8 calls (`79.76 s`), last-edit `31.26 s`, verify `692 ms`, settle `0.05 ms`, flush `0.20 ms`, shutdown `1.17 ms` |
| 1 | OpenCode `v2.4.1` | 180.02 s | killed (`-9`) | timeout | 2/5 *(unchanged)* | 4,096 | 0 / 0 | 0 steps, 0 tool calls |
| 2 | OpenCode `v2.4.1` | 49.12 s | exit 0 | `stop` *(no edits)* | 2/5 *(unchanged)* | 4,096 | 2,050 / 303 | 1 step, 0 tool calls, 583 text chars |
| 2 | CodingAgent `f64a6158` | 129.29 s | exit 1 | `blocked` / `rolled_back` (`mutation_failed`) | 2/5 *(rolled back)* | 16,384 | 67,605 / 1,500 | 17 calls (`127.45 s`), last-edit `35.37 s`, settle `3.34 ms`, flush `0.26 ms`, shutdown `0.97 ms` |
| 3 | CodingAgent `f64a6158` | 71.10 s | exit 0 | `success` / `commit_requested` | **5/5** (`prices.py`, `invoice.py`) | 16,384 | 29,954 / 716 | 9 calls (`68.34 s`), last-edit `68.76 s`, **last-edit-to-flush `1.24 s`**, verify `502 ms`, settle `0.04 ms`, shutdown `1.03 ms` |
| 3 | OpenCode `v2.4.1` | 158.91 s | exit 0 | `stop` *(no edits)* | 2/5 *(unchanged)* | 4,096 | 4,100 / 2,360 | 2 steps, 0 tool calls, 271 text chars |

## What the phase clocks and diagnostics proved

1. **Two real CodingAgent waits were exposed and fixed during benchmark calibration:**
   - `_check_permission_mode_guard` (`src/core/orchestration/pipeline/permissions.py`) previously rejected `bash` under `--permission-mode workspace_write` even when `--autonomous --autonomous-approve-bash "pytest -q test_invoice.py"` explicitly approved that verbatim workdir-bound command. Fixing this in `f64a615` eliminated the 90–180 s permission-rejection loop while keeping unapproved commands, non-autonomous mode, and `read_only` mode fail-closed.
   - `classify_terminal_outcome` (`src/core/orchestration/task_receipt.py`) previously rejected `verification: "partial"` even when `tests: passed` and only optional `syntax` was `skipped`; `2e20d8f` fixed this while remaining fail-closed on `"not_run"`, `"unknown"`, `"failed"`, and `"error"`.
   - Once fixed, CodingAgent moved from **0/3 timed successes (3/3 timeouts at 180 s)** on `7d77092c` to **2/3 timed successes (71.1 s and 82.3 s)** with **0/3 timeouts** and **0/3 false successes**. On Sample 3, total post-edit verification, settlement, flush, and shutdown took **`1.24 s`** (`verification_ms: 502 ms`, `settlement_ms: 0.04 ms`, `result_flush_ms: 0.19 ms`, `shutdown_ms: 1.03 ms`).
   - On Sample 2, when the model emitted a failing mutation/bash sequence, CodingAgent refused to claim success, rolled back cleanly in `3.34 ms`, and exited `1` with `outcome: blocked`.

2. **Why OpenCode `v2.4.1` scored 0/3 on default local Ollama (fair reporting):**
   - Before every trial, Ollama was explicitly unloaded and preloaded with `qwen3.5:9b` at `num_ctx: 16384`.
   - CodingAgent uses Ollama's native `/api/chat` with `options.num_ctx` and kept Ollama resident at **`16,384`** across all three trials.
   - OpenCode `v2.4.1`'s built-in Ollama plugin (`@opencode/ai/providers/openai-compatible`) calls `/v1/chat/completions` without `num_ctx`, causing Ollama `0.40.18` to reload `qwen3.5:9b` at its default **`4,096`** context window on all three trials (the same failure mode observed with LocalHarness in the [2026-11-30 pilot](2026-11-30-local-peer-pilot.md)). With only 4,096 tokens available, OpenCode's prompt/tools did not yield a single tool call (`tool_calls: 0` across all 3 runs), yet Samples 2 and 3 exited `0` (`stop`) with zero files modified.
   - This is an out-of-the-box local Ollama integration finding, not a claim about OpenCode when backed by a cloud provider or an Ollama server started with a higher server-wide `OLLAMA_CONTEXT_LENGTH`.

3. **Nested macOS `sandbox-exec` finding (separate observation):**
   - Wrapping the entire CodingAgent process in an outer macOS `sandbox-exec` (`--outer-sandbox`) causes macOS to reject CodingAgent's inner `sandbox-exec` probe with `sandbox_apply: Operation not permitted` (exit 71). Under `--autonomous`, CodingAgent fails closed rather than running unconfined shell commands. The scored trials above therefore ran both harnesses directly on macOS in fresh isolated `HOME`/`TMPDIR`/`work` directories (letting CodingAgent's own native macOS `sandbox-exec` enforce on shell/verification calls), while the independent pytest judge always ran inside a separate network-denied `sandbox-exec`.

## Offline fault matrix & held-out evaluation gate

Before making any speed comparison, the offline 7-class fault lane (`no_change`,
`wrong_fix`, `substring_collision`, `exit_zero_without_nodes`, `stale_green`,
`rollback_failed`, `provider_error_as_success`) and four held-out local task
categories (repository navigation, stale edits, cross-file regressions, and
interruption/recovery) were verified in
[`tests/unit/test_held_out_local_eval.py`](../../tests/unit/test_held_out_local_eval.py)
through `validate_protocol_report` (`protocol-check`):
- `zero_false_success: true`, `fault_lane_complete: true`, `exact_node_evidence: true`, `speed_eligible: true`.

## Run conditions and limits

- **Host:** Apple M1 Pro (16 GB), macOS arm64, Python 3.11.15.
- **Model:** Ollama `0.40.18`, `qwen3.5:9b` Q4_K_M, digest `6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7`, preloaded at `num_ctx: 16384` before every launch.
- **Fixture:** Frozen `invoice-v1` at commit `cdc906effe62e6eda4cc29c6002ba6036fa542d4` with the two held-out tests in [invoice-v1-held-out.patch](fixtures/invoice-v1-held-out.patch).
- **Launches:**
  - CodingAgent `f64a6158`: `--provider ollama --model qwen3.5:9b --private --autonomous --permission-mode workspace_write --autonomous-approve edit_file edit_file_atomic write_file apply_patch run_tests --autonomous-approve-bash "pytest -q test_invoice.py" --output json`.
  - OpenCode `v2.4.1`: `opencode run --standalone --archived --auto --format json -m ollama/qwen3.5:9b`.
- **Sample size:** `n=3` per harness on one task (`n=2` completed repairs for CodingAgent). These numbers demonstrate eliminated timeouts and truthful failure handling on this fixture; they are not general benchmark percentiles.
