# Schema-3 harness comparison: CodingAgent vs OpenCode — faceoff + multifile — 2026-12-25

Owner directive: *"run different comparison benchmarks against opencode again,
identify gaps, analyse them and fix them."* This document records the
schema-3 re-run (first battery after the TG-9/15/16/18/23 remediation batch),
the per-task and aggregate results, the failure-mode analysis for both
harnesses, the gaps identified on the CodingAgent side, and the fixes shipped
with this change.

Empirical artifacts (kept for forensics):

- `%TEMP%/opencode/bench_results/faceoff_schema3.json` — 4 tasks × 2 harnesses
  with per-run scores, check matrices, stdout/stderr tails, workspace file
  snapshots, and CA usage envelopes.
- `%TEMP%/opencode/bench_results/multifile_schema3.json` — 12 tasks × 2
  harnesses with pass/fail, pytest tails, changed-file lists, usage envelopes.
- `%TEMP%/opencode/bench_results/combined_forensics.json` — merged CA envelope
  + OpenCode DB session forensics (per-call token series) produced by the
  extraction pass described in §6.

## 1. Setup and fairness controls

| control | value |
|---|---|
| model (both sides) | `basalt/qwen4-35b-a3b` via `http://127.0.0.1:8080/v1` (server health verified pre-run) |
| CodingAgent | repo @ `422a9dd` (includes TG-9 prefix stability, TG-15/16 governors + usage envelope, TG-18 timeout policy, TG-23 ceiling ratchet) |
| OpenCode | CLI 1.19.5, `opencode run --dir <workspace> --auto --model basalt/qwen4-35b-a3b`; config defines only the `basalt` provider → same 8080 server |
| OC workspace pinning | `--dir` added in `422a9dd` (without it OC attached to the live desktop project — wrong-repo edits) |
| timeouts | faceoff `--timeout 420`, multifile `--timeout 300`; batteries run sequentially (shared model server) |
| OC capture | read-only SQLite forensics on `~/.local/share/opencode/opencode.db` (schema-3); CA capture = parse of the TG-16 headless JSON result envelope |
| out of scope | `local_paired` / `invoice` batteries (macOS/Ollama-only; Ollama down — 8080 is the only backend) |

Schema-3 note: OpenCode CLI `run` sessions persist to the **legacy `session`
table (v1)**; the desktop app uses `session_v2`. The first schema-3 capture
implementation queried `session_v2` only and recorded `session: None` for
every CLI bench run while the data sat in v1. Fixed in this batch (§6, G4).

## 2. Faceoff results (4 tasks, identical prompt per harness)

| task | CA score | OC score | CA elapsed | OC elapsed | CA calls / prompt (cache%) | OC calls / prompt (cache%, calls 2+) |
|---|---|---|---|---|---|---|
| creation | **1.00** | 0.17 | 68.3 s | 31.5 s | 17 / 125,619 (34%) | 5 / 340,621 (~100%) |
| analysis | **1.00** | 0.00 | 45.9 s | 46.4 s | 16 / 171,891 (25%) | 3 / 202,031 (~99%) |
| documentation | **1.00** | 0.33 | 60.9 s | 23.7 s | 19 / 184,643 (28%) | 5 / 338,398 (~100%) |
| bugfix | **1.00** | 1.00 | 42.7 s | 21.6 s | 18 / 111,995 (44%) | 10 / 693,131 (~100%) |
| **total** | **4.00 / 4** | 1.50 / 4 | 217.8 s | 123.1 s | 70 / 594,148 (31.4%) | 23 / 1,574,181 (82.8%) |

CA wins all four tasks; OC's average score is 0.375. OC exited 0 on every
run — no crashes, no timeouts: the score gaps are work-quality gaps, not
harness failures.

### 2.1 OC faceoff failure modes (from JSON check matrices + stdout tails)

- **creation (0.17)** — OC's own test suite passed (`own_tests: true`) but
  every hidden contract check failed: `package_import`, `hidden_tests`,
  `cli_top2`, `cli_stdin`, `readme`. OC built a plausible `wordfreq` package
  that does not match the specified API/CLI surface (and its README missed
  the required content). Classic self-consistent-but-wrong-contract pattern.
- **analysis (0.00)** — OC produced a complete defect audit **on stdout**
  (the tail shows file/function-precise findings) but never wrote
  `ANALYSIS.md`; the workspace snapshot contains only the four original
  files. The prompt explicitly required the file; the grader (correctly, per
  the task spec) scores persisted artifacts. Substantive work done, not
  persisted → zero. Instruction-following gap on OC's side.
- **documentation (0.33)** — OC wrote everything into `README.md`
  (`readme_exists` ✓, `code_blocks_compile` ✓) but did not create the
  separate API-doc artifact the task required (`api_doc_exists` ✗ and the
  three content checks ✗).
- **bugfix (1.00)** — full pass; the one task where OC's terse
  edit-in-place style matched the grader exactly.

### 2.2 What this says about the harnesses

OC is fast (23–46 s/task) and terse, but on multi-artifact or contract-strict
tasks it (a) under-delivers artifacts, (b) drifts from the specified API/CLI
surface, and (c) validates only against its own tests. CA is ~1.8× slower on
this battery (more calls, far more output tokens — §4) but satisfied every
contract.

## 3. Multifile results (12 tasks)

| id | slug | CA | OC | CA elapsed | OC elapsed | CA prompt (cache%) | OC prompt tokens |
|---|---|---|---|---|---|---|---|
| 1 | cross_module_tax_refactor | **P** | F | 52 s | 60 s | 148,124 (35%) | 550,763 |
| 2 | iso_date_utc_pipeline | **P** | P | 49 s | 41 s | 121,608 (38%) | 414,435 |
| 3 | task_priority_feature | **P** | F | 27 s | 39 s | 66,189 (57%) | 480,122 |
| 4 | circular_import_break | **P** | P | 35 s | 33 s | 79,163 (51%) | 478,872 |
| 5 | circuit_breaker_half_open | **P** | P | 44 s | 42 s | 73,596 (47%) | 501,254 |
| 6 | config_deep_merge_env | F | F | 19 s | 47 s | 34,411 (67%) | 646,999 |
| 7 | cursor_pagination_fix | **P** | F | 57 s | 27 s | 161,133 (34%) | 549,439 |
| 8 | token_bucket_rate_limiter | **P** | P | 50 s | 30 s | 181,101 (32%) | 562,741 |
| 9 | markdown_table_splitter | **P** | F | 55 s | 54 s | 81,156 (46%) | 1,384,373 |
| 10 | dag_toposort_cycle_path | **P** | F | 80 s | 36 s | 90,239 (48%) | 632,204 |
| 11 | tagged_ttl_cache | **P** | P | 45 s | 27 s | 80,078 (43%) | 558,232 |
| 12 | csv_stream_quarantine | **P** | F | 78 s | 30 s | 213,994 (32%) | 698,534 |
| | **totals** | **11/12** | **5/12** | 591.6 s | 466.8 s | 1,330,792 (39.9%) | 7,457,968 (89.0%) |

### 3.1 OC multifile failure modes (pytest tails)

| task | failure signature | pattern |
|---|---|---|
| 1 | hidden-test **collection ERROR** | broke module structure (import-level damage) |
| 3, 7 | `DID NOT RAISE ValueError` | required validation/error path not implemented |
| 6, 9, 10, 12 | value `AssertionError`s | happy path only; edge/coercion requirements missed |

OC under-implements multi-requirement specs: it ships the main path, skips
validation and edge coercion, and occasionally damages module structure. Its
elapsed times on failures (27–60 s) show it did not iterate against the
visible tests to convergence.

### 3.2 CA's single failure — task 6 `config_deep_merge_env`

The prompt has **three numbered requirements**: (1) recursive
`deep_merge` without base mutation, (2) `coerce_env` bool/int parsing,
(3) `load_config` deep-merging layers **and applying `APP__SECTION__KEY` env
vars via `coerce_env`**. Changed files: `cfg/coerce.py`, `cfg/merge.py` —
CA completed requirements 1–2 and **never touched `cfg/loader.py`**, so
requirement 3 was never wired. The hidden verify expects
`APP__DB__POOL_SIZE=8` → `pool_size: 8` and `APP__DEBUG=True` → `debug:
True`; neither appeared. Two contributing factors:

1. The visible test suite (`test_flat`) covers only flat merge — running it
   could not have caught the missing env application.
2. CA's completion validation logged `Final state verified reads: []` — the
   evidence-based completion contract did not audit the prompt's numbered
   requirements against the final state.

OC also failed task 6 (changed 4 files, hidden assertion failed) — the task
is genuinely hard for this model — but CA's failure mode (a whole
requirement silently dropped) is a harness-observability gap worth filing
(G1 → TG-34).

## 4. Token economics — aggregate comparison

| metric (multifile totals) | CA | OC |
|---|---|---|
| LLM calls | 186 | 106 |
| total prompt volume | 1,330,792 | 7,457,968 |
| cached prompt tokens | 531,092 (39.9%) | 6,637,621 (89.0%) |
| **uncached (full-prefill) tokens** | **799,700** | **820,347** |
| output tokens | 114,532 | 19,978 (+42,066 reasoning) |
| avg prompt per call | ~7.2 K | ~70 K |

Three findings:

1. **Full-prefill volume is a tie** (799.7 K vs 820.3 K). OC's 5.6× larger
   total prompt volume is dominated by *cached re-reads* of its heavy
   system+tools prefix: a trivial `Reply with exactly: OK` probe against the
   same OC install measures **~67,000 input tokens on the first call**
   (verified 2026-12-25, `oc_probe_ws`/`oc_probe_pure`), and every subsequent
   call re-reads that prefix from cache (~100% hit from call 2). CA's prompt
   stack is an order of magnitude smaller per call.
2. **CA's cache hit rate (31–40%) trails OC's (83–89%)** even post-TG-9.
   TG-9 eliminated the pre-TG-9 full-miss pathology (six `cached_tokens=0`
   calls from volatile system-message rewrites — see
   `2026-12-25-token-cost-cache-stability-and-harness-comparison.md` §2.1),
   but the aggregate rate is still far below OC's. Because CA's per-call
   context is ~10× smaller, the same absolute prefix churn costs CA
   proportionally more. Root cause cannot be decomposed from aggregate
   counters — the TG-16 envelope carries no per-call series (G2 → TG-32
   telemetry shipped with this batch; TG-33 files the root-cause
   investigation).
3. **CA output verbosity is 5.7× OC's** (114.5 K vs 20.0 K output tokens;
   output is the most expensive token class). CA's model writes fuller tool
   payloads (full-file writes vs OC's targeted edits) and more prose.
   G3 → TG-35 (prompt-engineering lever; interacts with the one-way tier
   ceilings, so it is filed, not rushed).

Wallclock: OC is faster per battery (467 s vs 592 s multifile; 123 s vs
218 s faceoff) because it makes fewer, terser calls. Reliability-adjusted
the verdict is unambiguous: CA 4.00/4 + 11/12 vs OC 0.375/4 + 5/12.

## 5. Gap register (CA side)

| id | gap | severity | disposition |
|---|---|---|---|
| G1 | Multi-part prompt completion: a numbered requirement can be silently dropped; completion validation does not audit per-requirement (task 6) | P2 | **TG-34 filed (open)** — options recorded; no prompt-budget-risking change rushed in |
| G2 | Cache-economics observability: aggregate-only cache counters; hit-rate gap vs OC not decomposable | P2 | **TG-32 delivered with this batch** (per-call cache series in tracker + envelope + named tests); root cause → **TG-33 filed (open)** |
| G3 | Output-token verbosity 5.7× OC in tool payloads/prose | P3 | **TG-35 filed (open)** — interacts with tier ceilings (TG-23 ratchet) |
| G4 | Bench forensics queried `session_v2` only; every CLI-run OC capture recorded `session: None` | P2 | **Fixed with this batch** — v1-first + v2-fallback + table-presence guard + per-call extraction; 11 named tests (`tests/unit/test_bench_agent_faceoff.py`) |
| G5 | CI `e2e-mock` red on `422a9dd` (ubuntu/py3.11); local Windows/py3.13 repro under stress diagnosis | P1 | see §7 — diagnosis + fix recorded there |

OC-side observations (§2.1, §3.1) are recorded for completeness and bench
calibration; they are not CodingAgent gaps.

## 6. Schema-3 forensics tooling fixes (G4)

`scripts/bench_agent_faceoff.py`:

- `_oc_db_forensics` now queries the v1 `session`/`message`/`part` layout
  first (what `opencode run` writes), falling back to `session_v2`; a
  `_tables_present` guard skips layouts whose tables are absent instead of
  letting one `OperationalError` sink the whole capture.
- v1 assistant-message rows carry per-call `tokens` dicts
  (input/output/reasoning/cache{read,write}) → `per_call` series in the
  forensics record, enabling cache-chain analysis (first-call cold cost vs
  steady-state hit rate) that session aggregates cannot show.
- `_parse_ca_result_envelope` (TG-16 side) extracts the headless result line;
  last result line wins; malformed JSON lines skipped.
- `db_path` parameter added for testability.

Named regression tests: `tests/unit/test_bench_agent_faceoff.py` (11 tests —
v1 extraction with per-call tokens, v2 typed counts, v1-preference, time
window, case-insensitive directory fallback, missing DB, corrupt DB,
envelope parsing ×4). The v1/v2 split was discovered by re-reading the live
OpenCode DB after the schema-3 runs recorded `session: None` everywhere; the
fixed helper reproduces the lost forensics for those exact runs
(e.g. faceoff creation OC: 5 calls, 273,418 cache-read tokens, 100% chain
hit from call 2).

## 7. CI e2e-mock diagnosis (G5)

**Verdict: load-sensitive test-window flake in the sidebar journey — not the
TG-18 timeout sim, not a production regression.**

Evidence chain:

1. CI logs for the failing `e2e-mock` job are not fetchable unauthenticated
   (403); the check annotation only says exit code 1. Diagnosis therefore
   rests on local reproduction.
2. Local full-suite repro (Windows/py3.13, exact CI command) reproduced one
   failure: `test_tui_sidebar_journeys.py::test_sidebar_provider_usage_and_
   new_session` — `assert await _wait_until(pilot, lambda: bool(turns),
   timeout=5)` expired: **no request reached the fake chat endpoint within
   5 s** of the first prompt.
3. The "Task was canceled" log line that follows is a *consequence*, not the
   cause: the only setter of the orchestrator cancel event is
   `Orchestrator.close()` (`orchestrator.py:598`), reached when the failed
   test's `run_test` context tears the app down. The graph was still in its
   early stage (no LLM call yet) when teardown cancelled it.
4. The original prime suspect — the TG-18 timeout simulation in
   `test_tui_stream_journeys.py` — was **exonerated** by a 5× stress loop of
   that file: 7 passed × 5, zero failures.
5. Measured latency mechanism: the failing run's log shows user-message
   submit at 07:29:03 and `run_agent_once` start at 07:29:07 — a ~4 s
   bridge-worker warmup (first-run lazy imports under full-suite load), with
   graph initialize adding more before the first HTTP POST. The 5 s arrival
   window covers none of that headroom on a cold process; CI's ubuntu
   runners are slower per-core, which is consistent with the CI red while
   warm local runs (and `e2757cc`'s CI run) stayed green. The window was
   always too tight; load decides the outcome.

**Fix shipped with this batch:** the first-request arrival wait widened
5 s → 12 s in the three journeys that assert it (`test_tui_sidebar_journeys`,
`test_tui_user_journeys`, `test_tui_stream_journeys`), with the cold-start
budget recorded in a comment at each site. 12 s matches the stream fixture's
server-side hold budget (`release.wait(15)`); a request that has not arrived
within 12 s of the first prompt is a genuine failure (warm arrival is < 1 s),
so real regressions still fail fast-ish, and the per-test worst case
(12+8+8+3+3 s of waits) stays far inside the CI `--timeout=120`.

## 8. Reproduction

```bash
# faceoff battery (CA + OC, identical model)
.venv/Scripts/python.exe scripts/bench_agent_faceoff.py \
  --harness both --timeout 420 --workdir-base "$TEMP/opencode/faceoff_workspaces_schema3" \
  --out "$TEMP/opencode/bench_results/faceoff_schema3.json"

# multifile battery
.venv/Scripts/python.exe scripts/bench_multifile_local.py \
  --harness both --timeout 300 \
  --out "$TEMP/opencode/bench_results/multifile_schema3.json"

# combined forensics extraction (OC DB re-read with the fixed helper)
.venv/Scripts/python.exe "$TEMP/opencode/bench_analysis_extract.py"
```

OC session forensics are best-effort read-only captures from
`~/.local/share/opencode/opencode.db`; they never raise into the bench.
