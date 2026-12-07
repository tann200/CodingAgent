# Google Gemini 12-Task Multi-File Benchmark (`gemini-3.5-flash-lite`, 2026-12-07)

Live run of the 12-task multi-file coding benchmark
([`scripts/bench_multifile_local.py`](../../scripts/bench_multifile_local.py))
at revision `c2c6ce8` on macOS (Apple Silicon) with live `sandbox-exec` enforcement
(`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`), `--private`, and silent model/provider
fallback disabled (`LLM_MANAGER_ENABLE_MODEL_FALLBACK=0`, `LLM_PROVIDER_FALLBACK_ENABLED=0`).

Raw per-task JSON output:
[2026-12-07-gemini-35-flash-lite-results.json](2026-12-07-gemini-35-flash-lite-results.json).

## Environment & Provider Notes

- **Host:** macOS arm64, Python 3.11.15 (`.venv`), live `sandbox-exec` enforcement (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`)
- **Provider / Model:** Google Gemini via AI Studio OpenAI-compatible API (`gemini-3.5-flash-lite`, free-tier API key)
- **Model probes prior to benchmark:**
  - `gemini-3.6-flash` (previous bundled default): timed out (`ReadTimeout` at 15s and 180s) — replaced with `gemini-3.5-flash` as default in `c2c6ce8`.
  - `gemini-3.5-flash` (`1.36s` probe, passed Task 1) & `gemini-2.5-flash` (`4.46s` probe): hit free-tier `429` quota limits quickly.
  - `gemini-3.5-flash-lite` (`0.64s` probe): selected for full 12-task run.
  - **NVIDIA NIM:** `NVIDIA_API_KEY` is not configured on this macOS host; live `/v1/models` check revealed all 4 previously bundled NVIDIA model IDs were retired, so `src/config/providers.json` and `NvidiaAdapter.DEFAULT_MODEL` were refreshed to live catalog IDs (`nvidia/nemotron-3.5-super-vl-120b-a12b`, etc.) in `c2c6ce8`.

## 12-Task Multi-File Benchmark Results (`timeout=120s`)

Command:
```bash
.venv/bin/python -u scripts/bench_multifile_local.py \
  --harness codingagent --provider gemini --model gemini-3.5-flash-lite \
  --tasks all --timeout 120 \
  --output docs/measurements/2026-12-07-gemini-35-flash-lite-results.json
```

**Overall result:** **10 / 12 passed (83.3%)** in `1,169.5s` total wall time
(**6 / 10** passing tasks exited cleanly with `exit_code: 0`, and **10 / 10 = 100%** of tasks where free-tier API quota permitted edits passed hidden verification).

| # | Slug | Outcome | Elapsed | CLI Exit | Changed Files | Notes |
|---:|---|---:|---:|---:|---:|---|
| 1 | `cross_module_tax_refactor` | **PASS** | 100.36s | **0** | 4 | Clean exit despite 503/429 retries; 5/5 pytest passed |
| 2 | `iso_date_utc_pipeline` | **PASS** | 27.50s | **0** | 2 | Clean exit; 2/2 pytest passed |
| 3 | `task_priority_feature` | **PASS** | 120.00s | 124 | 4 | 5/5 pytest passed; hit 120s cap during free-tier rate-limit/finalization |
| 4 | `circular_import_break` | **PASS** | 120.00s | 124 | 3 | 3/3 pytest passed; hit 120s cap during free-tier rate-limit/finalization |
| 5 | `circuit_breaker_half_open` | **PASS** | 120.00s | 124 | 3 | 4/4 pytest passed; hit 120s cap during free-tier rate-limit/finalization |
| 6 | `config_deep_merge_env` | **PASS** | 91.73s | **0** | 3 | Clean exit; 2/2 pytest passed |
| 7 | `cursor_pagination_fix` | **FAIL** | 119.08s | 1 | 0 | Rate-limit failure: Gemini circuit breaker opened after sustained `429`s |
| 8 | `token_bucket_rate_limiter` | **PASS** | 69.20s | **0** | 3 | Clean exit; 3/3 pytest passed |
| 9 | `markdown_table_splitter` | **PASS** | 120.00s | 124 | 2 | 4/4 pytest passed; hit 120s cap during free-tier rate-limit/finalization |
| 10 | `dag_toposort_cycle_path` | **PASS** | 87.95s | **0** | 3 | Clean exit; 5/5 pytest passed |
| 11 | `tagged_ttl_cache` | **PASS** | 73.68s | **0** | 3 | Clean exit (spent ~50s on a post-commit `429` retry); 5/5 pytest passed |
| 12 | `csv_stream_quarantine` | **FAIL** | 120.00s | 124 | 0 | Rate-limit timeout before any edits were written |

## Key Takeaways & Follow-Up Observations

1. **Bugfixes in `c2c6ce8` eliminated the unpayable-debt loop:** Ignoring pre-execution permission denials in `record_tool_validation_outcome()` and listing exact `--autonomous-approve-bash` commands on denial turned the minimal repair from a 38.7s rollback into an `8.22s` (`exit_code: 0`) pass, and raised clean `exit_code: 0` exits across the 12-task suite to **6/10** passing runs despite aggressive free-tier rate limiting.
2. **Zero code-quality failures on `gemini-3.5-flash-lite`:** Every task where API quota allowed edits (`10/10`) passed all hidden tests (including `cursor_pagination_fix` being skipped solely due to `429` circuit-breaker trips).
3. **Minor post-commit LLM call observed in `stderr_tail`:** Tasks 6, 8, 10, and 11 issued an extra `call_model` *after* `commit_step_transaction` had already committed (costing ~50s on Task 11 when it hit a `429`). Investigating and gating post-commit summary/title LLM calls under `--private` / `--output json` is a clear low-risk speed win.
