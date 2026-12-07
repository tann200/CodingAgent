# NVIDIA NIM 12-Task Multi-File Benchmark (`nvidia/nemotron-3.5-super-vl-120b-a12b`, 2026-12-07)

Live run of the 12-task multi-file coding benchmark
([`scripts/bench_multifile_local.py`](../../scripts/bench_multifile_local.py))
at revision `d7ebb38` on macOS (Apple Silicon) with live `sandbox-exec` enforcement
(`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`), `--private`, and silent model/provider
fallback disabled (`LLM_MANAGER_ENABLE_MODEL_FALLBACK=0`, `LLM_PROVIDER_FALLBACK_ENABLED=0`).

Raw per-task JSON output:
[2026-12-07-nvidia-nemotron-35-super-120b-results.json](2026-12-07-nvidia-nemotron-35-super-120b-results.json).

## Environment & Provider Notes

- **Host:** macOS arm64, Python 3.11.15 (`.venv`), live `sandbox-exec` enforcement (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`)
- **Provider / Model:** NVIDIA NIM (`https://integrate.api.nvidia.com/v1`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, API key stored in `~/.coding_agent/prefs.json` `0o600`)
- **Pre-benchmark 5-model smoke probe:**
  - `nvidia/nemotron-3.5-super-vl-120b-a12b`: `1.0s` (`ok=True`) — selected
  - `nvidia/nemotron-3.5-lightning-30b-a3b`: `1.24s` (`ok=True`)
  - `z-ai/glm-5.3-flash`, `moonshotai/kimi-k3.1-pro`, `mistralai/mistral-large-4-1t-a52b`: `ReadTimeout` at `20s`

## 12-Task Multi-File Benchmark Results (`timeout=180s`)

Command:
```bash
.venv/bin/python -u scripts/bench_multifile_local.py \
  --harness codingagent --provider nvidia \
  --model nvidia/nemotron-3.5-super-vl-120b-a12b \
  --tasks all --timeout 180 \
  --output docs/measurements/2026-12-07-nvidia-nemotron-35-super-120b-results.json
```

**Overall result:** **11 / 12 passed (91.7%)** in **`543.52s`** total wall time
(**mean `45.3s` / median `41.7s` / fastest `18.86s`**, **`12 / 12` clean `exit_code: 0` exits**, **`0 / 12` timeouts**, **zero post-commit LLM calls**).

| # | Slug | Outcome | Elapsed | CLI Exit | Changed Files | Notes |
|---:|---|---:|---:|---:|---:|---|
| 1 | `cross_module_tax_refactor` | **PASS** | 36.46s | **0** | 4 | Clean exit; 3/3 pytest passed |
| 2 | `iso_date_utc_pipeline` | **PASS** | 75.54s | **0** | 4 | Clean exit; 2/2 pytest passed |
| 3 | `task_priority_feature` | **PASS** | 18.86s | **0** | 3 | Clean exit; 2/2 pytest passed |
| 4 | `circular_import_break` | **PASS** | 90.67s | **0** | 5 | Clean exit; 7/7 pytest passed |
| 5 | `circuit_breaker_half_open` | **PASS** | 24.22s | **0** | 2 | Clean exit; 2/2 pytest passed |
| 6 | `config_deep_merge_env` | **PASS** | 25.82s | **0** | 3 | Clean exit; 2/2 pytest passed |
| 7 | `cursor_pagination_fix` | **PASS** | 59.94s | **0** | 3 | Clean exit; 2/2 pytest passed |
| 8 | `token_bucket_rate_limiter` | **PASS** | 46.13s | **0** | 2 | Clean exit; 2/2 pytest passed |
| 9 | `markdown_table_splitter` | **PASS** | 54.74s | **0** | 3 | Clean exit; 2/2 pytest passed |
| 10 | `dag_toposort_cycle_path` | **FAIL** | 46.08s | **0** | 3 | Genuine model bug: `NameError: name 'CycleError' is not defined` in `dag/graph.py:43` (missing import from `dag.errors`) |
| 11 | `tagged_ttl_cache` | **PASS** | 37.38s | **0** | 2 | Clean exit; 2/2 pytest passed |
| 12 | `csv_stream_quarantine` | **PASS** | 27.68s | **0** | 3 | Clean exit; 2/2 pytest passed |

## Cross-Provider 12-Task Summary

| Provider & Model | Revision | Passed | Clean `exit_code: 0` | Timeouts | Total Wall Time | Primary Limiter |
|---|---|---:|---:|---:|---:|---|
| Local Ollama `qwen3.5:9b` (macOS 16 GB) | `f1a90f8` | 6/12 (50.0%) | 7/12 | 3/12 | — | 9B reasoning errors & pre-fix tool budget |
| Local `llama-server` `qwen/qwen3.8-27b` (Windows Dual-GPU) | `9bb2367` | **11/12 (91.7%)** | 2/12 *(pre-fix)* | 10/12 *(pre-fix)* | 2,748.3s | Pre-`c2c6ce8` debt-poisoning & verification loop |
| Google Gemini `gemini-3.5-flash-lite` (free tier) | `c2c6ce8` | 10/12 (83.3%) | 6/12 | 5/12 | 1,169.5s | Free-tier `429` rate limits + pre-`d7ebb38` post-commit LLM call |
| **NVIDIA NIM `nvidia/nemotron-3.5-super-vl-120b-a12b`** | **`d7ebb38`** | **11/12 (91.7%)** | **12/12 (100%)** | **0/12 (0%)** | **543.5s** | Single missing-import model bug on Task 10 |

## Key Validation Proof
- **Zero harness timeouts & zero post-commit LLM stalls:** Every single task exited cleanly (`exit_code: 0`) within `< 1s` of `commit_step_transaction`, proving the combined `bb50c0e` + `c2c6ce8` + `d7ebb38` fixes completely eliminated the post-edit verification loops, unpayable blocked-bash debt, and post-commit `compact_callback` stalls.
