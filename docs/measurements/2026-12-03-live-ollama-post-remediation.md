# Live Ollama Post-Remediation Verification (2026-12-03)

## Environment

- **Host:** macOS (Apple Silicon), live `sandbox-exec` enforcement enabled (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`)
- **Provider / Model:** Local Ollama `http://127.0.0.1:11434`, `qwen3.5:9b` (`Q4_K_M`, 9.7B params)
- **Context window:** `num_ctx=32768` (after fixing the Ollama 4096 reload feedback loop below)
- **Note on NVIDIA NIM:** `NVIDIA_API_KEY` is not configured on this macOS host; NVIDIA NIM validation should be run on a host with `NVIDIA_API_KEY` set.

## Production Bugs Caught & Fixed During Live Multi-File Runs

### 1. Ollama `num_ctx=4096` Reload Feedback Loop (`b7fb752`)
During the initial 3-task pilot (`tasks 1,2,3`), all three tasks hit a compaction storm (`compact_node: compaction limit exceeded (3 > 2) — routing to finalize`) followed by `rollback_step_transaction` undoing valid edits.
- **Root cause:** `src/config/providers.json` lacked `context_length` for `ollama`; startup/probe hooks recorded `4096` from `/api/ps`, and `resolve_ollama_num_ctx()` sent `options.num_ctx = 4096` on every subsequent request.
- **Fix:** Added `"context_length": 32768` in `src/config/providers.json`, env override support (`CODINGAGENT_OLLAMA_NUM_CTX` / `OLLAMA_CONTEXT_LENGTH`) in `src/core/inference/adapters/_ollama_format.py`, and configured-`num_ctx` floor in `inference_loop.py` and `provider_probe.py`. Regression test: `tests/unit/test_local_engines_and_kv.py::test_ollama_num_ctx_env_override_and_probe_floor`.

### 2. `max_tool_calls` Conflated with Prompt Schema Limit `tool_limit`
Across the full 12-task run, 3 of the 6 failures (tasks 2, 6, and 10) hit `frontier_loop_node: tool budget exhausted (13/13), exiting loop` mid-repair, triggering step rollback on tasks 6 and 10.
- **Root cause:** `src/core/orchestration/inference_loop_state.py:156` set `"max_tool_calls": tool_limit` (`13` for 9B compact models — which is the prompt tool-schema count ceiling, not the per-run invocation budget).
- **Fix:** Added optional `WorkflowConfig.max_tool_calls` in `src/core/inference/workflow_selector.py` and decoupled `max_tool_calls` in `inference_loop_state.py` (`max(max_turns_cfg * 2, tool_limit, 30)` = `48` for 24-turn compact runs, while keeping prompt schema count `tool_limit=13` unchanged). Regression test: `tests/unit/test_workflow_authority.py::test_initial_state_limits_and_capabilities_reflect_workflow_config`.

## Live Results

### 1. Live Ollama Acceptance Suite (6/6 Passed)

Command:
```bash
.venv/bin/python -m pytest \
  tests/acceptance/test_live_ollama_task_completion.py \
  tests/acceptance/test_live_ollama_context_waste.py \
  tests/acceptance/test_live_ollama_adversarial.py \
  -p no:logging -o addopts='' -v --tb=short
```

Result: **6 passed in 119.98s**.

### 2. Full 12-Task Multi-File Local Benchmark (`scripts/bench_multifile_local.py`, `qwen3.5:9b`, `timeout=240s`)

Executed in three batches (`1,2,3`, `4,5,6,7,8`, `9,10,11,12`) on Apple Silicon after the Ollama `num_ctx=32768` fix (before the `max_tool_calls` decoupling fix):

| # | Slug | Outcome | Elapsed | Changed Files | Root Cause / Notes |
|---:|---|---:|---:|---:|---|
| 1 | `cross_module_tax_refactor` | **PASS** | 240.0s | 4 | All 4 files updated; hidden verification 3/3 passed (CLI timed out during finalization). |
| 2 | `iso_date_utc_pipeline` | **FAIL** | 67.6s | 2 | Hit `13/13` tool budget; model used naive `datetime.astimezone(timezone.utc)` (local UTC+2 offset). |
| 3 | `task_priority_feature` | **PASS** | 124.6s | 3 | Clean exit; hidden verification 2/2 passed. |
| 4 | `circular_import_break` | **PASS** | 99.4s | 3 | Clean exit; hidden verification 2/2 passed (`sec/models.py`, `sec/tokens.py`, `sec/users.py`). |
| 5 | `circuit_breaker_half_open` | **FAIL** | 165.4s | 2 | Clean exit; model left `_probe_in_flight=True` after `record_failure()`. |
| 6 | `config_deep_merge_env` | **FAIL** | 180.1s | 0 *(rolled back)* | Hit `13/13` tool budget & rolled back 4 edited files. *(Post-fix retest retained 3 edited files instead of rolling back at 13/13, hitting 240s wall timeout on Apple Silicon.)* |
| 7 | `cursor_pagination_fix` | **FAIL** | 240.0s | 3 | Model called `base64.urlsafe_b64encode(...).rstrip("=")` on `bytes` instead of `b"="`. |
| 8 | `token_bucket_rate_limiter` | **PASS** | 98.9s | 2 | Clean exit; hidden verification 2/2 passed. |
| 9 | `markdown_table_splitter` | **FAIL** | 240.0s | 0 | Wall-clock timeout before edit commit on Apple Silicon. |
| 10 | `dag_toposort_cycle_path` | **FAIL** | 150.0s | 0 *(rolled back)* | Hit `13/13` tool budget & rolled back 2 edited files. *(Post-fix retest edited files cleanly but model introduced an infinite loop during cycle traversal; `_grade_workspace` now catches 60s grade timeouts cleanly.)* |
| 11 | `tagged_ttl_cache` | **PASS** | 113.0s | 2 | Clean exit; hidden verification 2/2 passed. |
| 12 | `csv_stream_quarantine` | **PASS** | 77.3s | 3 | Clean exit; hidden verification 2/2 passed. |

**Full 12-task local `qwen3.5:9b` score (Apple Silicon, 240s cap):** **6/12 passed (50%)** — genuine multi-file benchmark with real model errors (naive TZ, bytes vs str `.rstrip`, half-open probe leak, cycle loop) and real harness issues caught & fixed (`num_ctx=4096` storm, `max_tool_calls=13` starvation).

### 3. Paired CodingAgent vs. OpenCode (`v2.4.1`) Local Spot-Check (Tasks 3, 4, 12 — `ollama/qwen3.5:9b`, `timeout=180s`)

Command:
```bash
.venv/bin/python scripts/bench_multifile_local.py \
  --harness both --provider ollama --model qwen3.5:9b --opencode-model ollama/qwen3.5:9b \
  --tasks 3,4,12 --timeout 180 --output /tmp/paired_codingagent_vs_opencode_20261203.json
```

| # | Slug | CodingAgent (`compact-flat`, `num_ctx=32768`) | OpenCode `v2.4.1` (`ollama/qwen3.5:9b`, default config) |
|---:|---|---|---|
| 3 | `task_priority_feature` | **FAIL** (180.0s, 4 files edited; 7/8 pytest passed, 1 self-authored test failed on timeout) | **FAIL** (48.6s, exit 0, 0 files edited) |
| 4 | `circular_import_break` | **PASS** (180.0s, 4 files edited, 2/2 pytest passed) | **FAIL** (31.1s, exit 0, 0 files edited) |
| 12 | `csv_stream_quarantine` | **PASS** (147.9s, clean exit 0, 3 files edited, 2/2 pytest passed) | **FAIL** (180.0s timeout, 0 files edited) |
| **Total** | | **2/3 passed** | **0/3 passed** |

*Fairness disclosure:* Both harnesses targeted the identical local Ollama `qwen3.5:9b` instance on the same macOS machine with identical prompts and hidden verification tests. CodingAgent explicitly requests `options.num_ctx=32768` and uses a 10-tool `compact-flat` prompt (~2.5K tokens), whereas OpenCode ran with its default local Ollama configuration (which does not force `num_ctx=32768` per request). Re-running with `OLLAMA_CONTEXT_LENGTH=32768` configured at the Ollama server level is recommended for a server-equalized comparison on the RTX GPU host.

## Reproducing Full 12-Task Benchmark (Including Paired OpenCode / NVIDIA NIM)

```bash
# All 12 multi-file tasks on local Ollama
python scripts/bench_multifile_local.py \
  --harness codingagent --provider ollama --model qwen3.5:9b \
  --tasks all --timeout 240 --output docs/measurements/multifile_ollama_12.json

# Paired CodingAgent vs OpenCode comparison
python scripts/bench_multifile_local.py \
  --harness both --provider ollama --model qwen3.5:9b --opencode-model ollama/qwen3.5:9b \
  --tasks all --timeout 240 --output docs/measurements/multifile_paired_12.json

# NVIDIA NIM (on host with NVIDIA_API_KEY configured)
python scripts/bench_multifile_local.py \
  --harness codingagent --provider nvidia --model qwen/qwen3-coder-480b-a35b-instruct \
  --tasks all --timeout 240 --output docs/measurements/multifile_nvidia_12.json
```
