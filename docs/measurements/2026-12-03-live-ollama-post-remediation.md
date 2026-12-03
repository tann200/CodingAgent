# Live Ollama Post-Remediation Verification (2026-12-03)

## Environment

- **Host:** macOS (Apple Silicon), live `sandbox-exec` enforcement enabled (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=0`)
- **Provider / Model:** Local Ollama `http://127.0.0.1:11434`, `qwen3.5:9b` (`Q4_K_M`, 9.7B params)
- **Context window:** `num_ctx=32768` (after fixing the Ollama 4096 reload feedback loop below)
- **Note on NVIDIA NIM:** `NVIDIA_API_KEY` is not configured on this macOS host; NVIDIA NIM validation should be run on a host with `NVIDIA_API_KEY` set.

## Production Bug Caught & Fixed During Live Pilot

During the first 3-task multi-file pilot (`tasks 1,2,3`), all three tasks hit a compaction storm (`compact_node: compaction limit exceeded (3 > 2) — routing to finalize`) followed by `rollback_step_transaction` undoing valid model edits.

**Root cause:**
1. `src/config/providers.json` did not define `context_length` for `ollama`.
2. When Ollama happened to have `qwen3.5:9b` loaded at its server default (`context_length: 4096` in `/api/ps`), startup/probe hooks (`inference_loop.py` and `provider_probe.py`) recorded `set_active_context_length(4096, "ollama")`.
3. `resolve_ollama_num_ctx()` fell back to `_load_active_context_length("ollama")` and sent `options.num_ctx = 4096` on every subsequent request, pinning Ollama to 4096 tokens instead of letting Ollama dynamically allocate 32768.

**Fix:**
- Set `"context_length": 32768` for `ollama` in `src/config/providers.json`.
- Honored `CODINGAGENT_OLLAMA_NUM_CTX` / `OLLAMA_CONTEXT_LENGTH` overrides in `src/core/inference/adapters/_ollama_format.py`.
- Preferred configured Ollama `num_ctx` over a smaller stale `/api/ps` value in `src/core/orchestration/inference_loop.py` and `src/core/inference/provider_probe.py`.
- Added unit regression coverage in `tests/unit/test_local_engines_and_kv.py::test_ollama_num_ctx_env_override_and_probe_floor`.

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

### 2. Multi-File Local Benchmark Pilot (`scripts/bench_multifile_local.py`, Tasks 1–3)

Command:
```bash
.venv/bin/python scripts/bench_multifile_local.py \
  --harness codingagent --provider ollama --model qwen3.5:9b \
  --tasks 1,2,3 --timeout 240 --output /tmp/multifile_pilot_20261203.json
```

| Task | Slug | Outcome | Elapsed | Notes |
| --- | --- | --- | --- | --- |
| 1 | `cross_module_tax_refactor` | **PASS** | 240.0s | All 4 files updated (`billing/pricing.py`, `billing/invoice.py`, `billing/cli.py`, `tests/test_billing.py`); hidden verification pytest 3/3 passed (CLI process hit wall timeout during finalization). |
| 2 | `iso_date_utc_pipeline` | **FAIL** | 67.6s | Clean exit (`tool budget exhausted 13/13`); model used `.astimezone(timezone.utc)` on naive `datetime` (local UTC+2 offset -> `10:00:00Z` instead of `12:00:00Z`). |
| 3 | `task_priority_feature` | **PASS** | 124.6s | Clean exit; all 3 source files updated (`tracker/models.py`, `tracker/repo.py`, `tracker/service.py`); hidden verification pytest 2/2 passed. |

**Pilot score:** **2/3 passed** (up from 0/3 before the Ollama `num_ctx` fix).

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
