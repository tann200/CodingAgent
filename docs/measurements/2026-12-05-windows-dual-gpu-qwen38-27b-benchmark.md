# Windows Dual-GPU 12-Task Multi-File Benchmark (`qwen/qwen3.8-27b`, 2026-12-05)

Live run of the 12-task multi-file local coding benchmark
([`scripts/bench_multifile_local.py`](../../scripts/bench_multifile_local.py))
at revision `9bb2367` on Windows with dual heterogeneous NVIDIA Blackwell GPUs,
using LM Studio's bundled CUDA 13 `llama.cpp` runtime (`llama.cpp-win-x86_64-nvidia-cuda13-avx2@2.86.0`).

Raw per-task JSON output:
[2026-12-05-windows-dual-gpu-qwen38-27b-results.json](2026-12-05-windows-dual-gpu-qwen38-27b-results.json).

## Environment

- **Host:** Windows x86_64 (AVX2), 95.9 GiB RAM, Python 3.13.11 (`.venv`), live Windows sandbox enforcement (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`)
- **GPUs:**
  - GPU 0: NVIDIA GeForce RTX 5070 Ti (16 GiB GDDR7, 256-bit, ~896 GB/s)
  - GPU 1: NVIDIA GeForce RTX 5060 Ti (16 GiB GDDR7, 128-bit, ~448 GB/s)
- **Model:** `qwen/qwen3.8-27b` (`Qwen3.8-27B-Q4_K_M.gguf`, 17.74 GB, 27B params, Q4_K_M, MTP speculative decoding)
- **Runtime:** LM Studio CUDA 13.2 `llama.cpp` (`llama-server.exe`, engine v2.86.0 / `llama.cpp` b12973, CUDA driver 621.24 / UMD 13.5)
- **Context / Provider:** `ctx-size=32768`, `parallel=1`, `flash-attn=on`, `spec-type=draft-mtp` (`n-max=3`), CodingAgent `--provider llama_server` (`LLAMA_SERVER_URL=http://127.0.0.1:8080/v1`)

## Dual-GPU Load Tuning (5070 Ti + 5060 Ti Asymmetry)

Because the RTX 5070 Ti has roughly 2× the memory bandwidth and compute of the
RTX 5060 Ti, LM Studio's default 50/50 `--split-mode layer --tensor-split 0`
bottlenecks half the layers on the slower card. Micro-benchmarking 350-token
coding completions (`temperature=0.0`, `ctx-size=32768`, MTP enabled):

| Load configuration | 5070 Ti VRAM | 5060 Ti VRAM | Decode throughput |
|---|---:|---:|---:|
| LM Studio default (`layer` 50/50, FP16 KV, `mmproj`) | 11.1 GiB | 10.1 GiB | 52.5–56.9 tok/s |
| `layer` 75/25, `q8_0` KV, `--no-mmproj` | 13.6 GiB | 5.7 GiB | 57.9–59.5 tok/s |
| `layer` 80/20, `q8_0` KV, `--no-mmproj` | 14.1 GiB | 5.0 GiB | 59.0–59.9 tok/s |
| `layer` 82/18, FP16 KV, `--no-mmproj` | 15.3 GiB | 4.7 GiB | 65.7–69.2 tok/s |
| **`tensor` 67/33, FP16 KV, `--no-mmproj`** *(used)* | **13.3 GiB** | **6.5 GiB** | **71.3 tok/s (+25–36%)** |

Notes:
- `--split-mode row` is unsupported by this hybrid architecture (`device CUDA0 does not support split buffers`).
- FP16 KV cache outperformed `q8_0` KV on Blackwell while keeping 3.0 GiB + 9.8 GiB VRAM headroom.
- `--split-mode tensor --tensor-split 67,33` matched the 2:1 GPU bandwidth ratio and ran both GPUs in parallel.

### Full-Run Server Telemetry (137 LLM calls)

- **Decode speed:** median **77.0 tok/s**, mean **77.3 tok/s**, peak **97.5 tok/s**, min **56.4 tok/s**
- **Prefill speed:** median **468.7 tok/s**, mean **490.9 tok/s**, peak **1,126.2 tok/s**
- **MTP draft acceptance:** median **73.3%**, mean **73.2%**

## 12-Task Multi-File Benchmark Results (`timeout=240s`)

Command:
```powershell
$env:LLAMA_SERVER_URL = "http://127.0.0.1:8080/v1"
.venv\Scripts\python.exe -u scripts\bench_multifile_local.py `
  --harness codingagent --provider llama_server --model qwen/qwen3.8-27b `
  --tasks all --timeout 240 --output docs\measurements\2026-12-05-windows-dual-gpu-qwen38-27b-results.json
```

**Overall result:** **11 / 12 passed (91.7%)** in `2748.34s` total wall time
(compared to **6 / 12 (50.0%)** on the Apple Silicon `qwen3.5:9b` baseline in
[2026-12-03-live-ollama-post-remediation.md](2026-12-03-live-ollama-post-remediation.md)).

| # | Slug | Outcome | Elapsed | CLI Exit | Changed Files | Notes |
|---:|---|---:|---:|---:|---:|---|
| 1 | `cross_module_tax_refactor` | **PASS** | 240.0s | 124 | 4 | 6/6 pytest passed (incl. hidden verify); timed out during post-edit verification loop |
| 2 | `iso_date_utc_pipeline` | **PASS** | 192.9s | **0** | 4 | Clean exit; 2/2 pytest passed |
| 3 | `task_priority_feature` | **PASS** | 240.0s | 124 | 5 | 2/2 pytest passed; timed out during post-edit verification loop |
| 4 | `circular_import_break` | **PASS** | 155.5s | **0** | 1 | Clean exit; 2/2 pytest passed (`sec/tokens.py`) |
| 5 | `circuit_breaker_half_open` | **PASS** | 240.0s | 124 | 2 | 2/2 pytest passed; timed out during post-edit verification loop |
| 6 | `config_deep_merge_env` | **PASS** | 240.0s | 124 | 3 | 2/2 pytest passed; timed out during post-edit verification loop |
| 7 | `cursor_pagination_fix` | **FAIL** | 240.0s | 124 | 4 | Real model bug: `base64.urlsafe_b64decode(..., validate=True)` (`TypeError`; `validate` is only valid on `b64decode`) |
| 8 | `token_bucket_rate_limiter` | **PASS** | 240.0s | 124 | 4 | 2/2 pytest passed; timed out during post-edit verification loop |
| 9 | `markdown_table_splitter` | **PASS** | 240.0s | 124 | 3 | 2/2 pytest passed; timed out during post-edit verification loop |
| 10 | `dag_toposort_cycle_path` | **PASS** | 240.0s | 124 | 2 | 2/2 pytest passed; timed out during post-edit verification loop |
| 11 | `tagged_ttl_cache` | **PASS** | 240.0s | 124 | 3 | 2/2 pytest passed; timed out during post-edit verification loop |
| 12 | `csv_stream_quarantine` | **PASS** | 240.0s | 124 | 3 | 2/2 pytest passed; timed out during post-edit verification loop |

## Bottlenecks & Root-Cause Analysis

### 1. Post-Edit Verification Loop Timeouts (10/12 tasks hit 240s wall cap)
- **Observation:** Only tasks 2 (`192.9s`) and 4 (`155.5s`) exited cleanly with `exit_code: 0`. The other 9 passing tasks all finished correct multi-file edits well before the 240s deadline (passing 2/2–6/6 tests under independent grading) yet kept looping until killed at `240.0s` (`exit_code: 124`).
- **Root cause A — exact-string `--autonomous-approve-bash` mismatch:** [`scripts/bench_multifile_local.py`](../../scripts/bench_multifile_local.py) only allowlists four verbatim bash commands (`pytest`, `pytest -q`, `python -m pytest`, `python3 -m pytest`). Whenever the model invokes a path-scoped or flag variant (e.g., `pytest tests/test_billing.py`, `python -m pytest -q`) or a helper verification script (`verify_priority.py`, `_check_paging.py`, `_smoke.py`), `bash` fails closed with `"Bash requires exact approval via --autonomous-approve-bash; broad tool allowlists do not authorize shell execution."` The model then loops re-reading files and retrying shell variants instead of calling `run_tests` or terminating.
- **Root cause B — bare `pytest` import path in fresh temp workdirs on Windows:** Generated benchmark workdirs do not include `conftest.py` or `pyproject.toml`, so bare `pytest` can fail to import top-level packages (`billing`, `dates`, `tracker`, etc.) unless run as `python -m pytest` or with `PYTHONPATH=.`. On tasks 2 and 8 the model created `conftest.py` to work around this, and on tasks 3, 7, 8, 9, and 11 it wrote ad-hoc check scripts that it could not execute under the bash allowlist. On Task 7 (`cursor_pagination_fix`), being unable to execute `_check_paging.py` prevented the model from catching its `base64.urlsafe_b64decode(..., validate=True)` `TypeError`.
- **Recommended follow-up:**
  - When `bash` denies a test invocation under `--autonomous`, include an explicit hint to use the approved `run_tests` tool instead of retrying blocked `bash` variants.
  - Ensure `run_tests` reliably prepends the workdir to `PYTHONPATH` on Windows and works cleanly with `sys.executable -m pytest`.
  - Allowlist `pytest -q --tb=short` / `python -m pytest -q` (or seed `pyproject.toml`) in `scripts/bench_multifile_local.py` so passing runs exit cleanly instead of burning 150–180s in post-edit retry loops.

### 2. Windows `localhost` IPv6 (`::1`) Fallback Stall & Uncached `/api/v0/models` Probes
- **Observation:** During the initial `--provider lm_studio` smoke test on Task 1 (`http://localhost:1234/v1`), `src.main` spent **~69 seconds** before sending the first chat completion (`23:38:38` → `23:39:47`) and **9–17 seconds** of idle latency between LLM turns while issuing 20+ repeated `GET /api/v0/models` calls. Switching to `http://127.0.0.1:8080/v1` eliminated this delay.
- **Root cause:** [`src/config/providers.json`](../../src/config/providers.json) defaults local providers (`lm_studio`, `ollama`, `llama_server`) to `localhost`, and [`LmStudioAdapter.get_loaded_context_length()`](../../src/core/inference/adapters/lm_studio_adapter.py) performs an uncached `requests.get(f"{api_root}/api/v0/models")` on every call. On Windows, resolving `localhost` attempts IPv6 `::1` first and waits ~2 seconds per TCP connect timeout before falling back to IPv4 `127.0.0.1` whenever the local server binds IPv4-only.
- **Recommended follow-up:**
  - Use `127.0.0.1` instead of `localhost` for loopback defaults in `src/config/providers.json` and adapter fallbacks.
  - Cache `get_loaded_context_length()` per `(base_url, model)` with a short TTL (e.g., 30–60s) and reuse a `requests.Session` for local provider probes.

### 3. Heterogeneous Multi-GPU Default Load in LM Studio (`50/50` Layer Split + `mmproj`)
- **Observation:** LM Studio's default `lms load` launched `llama-server.exe` with `--split-mode layer --tensor-split 0` (equal 50/50 split across RTX 5070 Ti and RTX 5060 Ti) plus `mmproj-Qwen3.8-27B-BF16.gguf`, capping decode speed at **52.5–56.9 tok/s**. Switching to `--split-mode tensor --tensor-split 67,33 --no-mmproj --cache-type-k f16 --cache-type-v f16` raised throughput to **71.3 tok/s** in micro-benchmarks and **77.0 tok/s median (97.5 tok/s peak)** across the full benchmark (**+25–36%**).
- **Root cause:** `lms load` does not expose `--split-mode tensor` or `--tensor-split` for `llama.cpp` (`--engine-config-file` is currently vLLM-only), so mismatched dual-GPU setups default to an even layer split that throttles the faster card behind the slower card's memory bandwidth.
- **Recommended follow-up:** Document the `llama-server` `--split-mode tensor --tensor-split <bandwidth_ratio> --no-mmproj` launch recipe for heterogeneous multi-GPU Windows hosts using `--provider llama_server`.

