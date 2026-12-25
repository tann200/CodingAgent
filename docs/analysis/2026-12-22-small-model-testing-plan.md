# Small-Model Testing Plan & Face-off Setup (2026-12-22)

Scope: local small-model candidates for CodingAgent testing, the desktop
two-model basalt face-off configuration, and guidance for the MacBook Pro
M1 16GB / M4 48GB test targets.

The candidate table in §1 is a **dated snapshot (Dec 2026)**, not a fixed
roster — models churn fast. The point of this doc is the *swap procedure*
in §4: any new model of any size should plug into the harness and budget
system without code changes.

Fact sources are marked: **[catalog]** = verified against the installed
basalt v0.8.0 docs/catalog on this machine, **[research]** = web research
from Dec 2026 (re-verify before publishing anything based on it).

---

## 1. Candidate models

| Model | Type | Pack size | Basalt pack? | Notes |
| --- | --- | --- | --- | --- |
| Qwen4-35B-A3B | MoE, 40 layers | 34.4 GB (NVFP4) | yes (installed) | Current face-off main model. Native ctx 1,048,576 **[catalog]**. Classifies MEDIUM (35B total) → `standard` policy band. |
| Gemma 4 12B | dense, 48 layers | 14.4 GB (F8 pack, 13.4 GiB) | yes (downloading) | Text only — no vision tower in the 12B pack **[catalog]**. Native ctx 262,144 **[catalog]**. Classifies SMALL (<15B) → no 100K budget floor. |
| Inkling 2 Mini | MoE loop (24 phys. layers × 3 passes) | 19.6 GB (NVFP4-MX8) | yes (downloading) | SHA-256 `28ec7072…041b99` **[catalog]**. Weights ≈16.3 GiB on one card; on 16 GB cards the startup reconciler moves fixed experts to RAM **[catalog]**. ctx 1,024–1,048,576, default 8,192 **[catalog]**. |
| MiniCPM5-15B-A2.5B | MoE | ~9–11 GB at Q4 **[research]** | no | SWE-bench Verified 68.4 **[research]**. Tier quirk: total 15.0 is *not* `< 15.0`, so `classify_model` lands MEDIUM/`standard` — a deliberate tier-system test case. |
| Qwen3.5-9B | dense | — | no | Already configured: strata `smallModel` and LM Studio `qwen/qwen3.5-9b` (this machine) **[config]**. |
| LFM2.5-24B-A2B | MoE (2B active) | — | no | **[research]** — bandwidth-friendly decode; no local pack. |
| Qwen3.5-4B / Gemma 4 E4B | small/nano | — | no | nano-tier candidates for edge tests **[research]**. |

Desktop disk budget: C: had 61 GB free after the Qwen4 pack; the two
downloading packs add ~34 GB total — tight but workable. Clean up before
adding anything else large.

---

## 2. Desktop face-off configuration (drafted, not live)

Draft: `C:/Users/Kasutaja/basalt-v0.8.0-windows-x64/basalt_config.facoff.json`
(the live `basalt_config.json` is untouched — swapping it in and restarting
basalt interrupts any live session, including the one serving this work).

Design, per basalt v0.8 docs **[catalog]**:

- `server.max-loaded-models: 2` — both models stay loaded at once; a request
  for either runs immediately, no swap latency. Two loaded models must never
  share a card, so each entry gets one GPU.
- **Qwen4-35B on GPU 0 alone**: the NVFP4 pack runs on a single 16 GB card —
  experts that do not fit stay in the RAM expert tier with adaptive swaps,
  and the shipped profile was learned on an RTX 5060 Ti **[catalog]**.
  `kv: int8` (recommended for Qwen4), `ple-io: ram`, `max-context: 300000`
  kept per the standing decision (do not raise the headroom).
- **Gemma 4 12B on GPU 1**: 11.5 GiB weights on a 16 GB card; with `kv: fp8`
  about 192,500 ctx fits, so `max-context: 131072` leaves comfortable
  headroom for 3 slots **[catalog]**. `kv: fp8` is the format the Gemma 4
  guide documents; text-only pack, so no `vision` flag.
- Tuning knobs if a start is refused: lower `max-context` (a refused context
  names the largest that fits), or drop `max-running` to 2 on Gemma.
  `fit-max-tokens: true` clamps request `max_tokens` to remaining context on
  both entries.

CodingAgent side (done): `gemma-4-12b` added to the basalt provider's
`models` in `src/config/providers.json` (alias must match the server alias).
Tier behaviour with the new model-dependent budget:

- `qwen4-35b-a3b` → MEDIUM/`standard` → 0.75 fraction, 100K minimum usable
  floor (CTX-BY-MODEL change in `provider_context.py`).
- `gemma-4-12b` → SMALL → 0.60 fraction, no 100K floor; on a 131,072 window
  that is ≈78.6K budget, which is the honest number for a 12B dense model.

Face-off rule (unchanged): compare harnesses, not models — both CodingAgent
and OpenCode point at the same local server
(`http://127.0.0.1:8080/v1`) and the same task set.

---

## 3. MacBook targets

Basalt requires Blackwell (sm_120) CUDA cards, so neither Mac runs basalt
**[catalog]**. On macOS the OpenAI-compatible server is LM Studio (or MLX
server directly); both harnesses talk to it over `/v1`.

- **MacBook Pro M1, 16 GB unified** — bandwidth-limited (~68 GB/s MLX
  **[research]**). Qwen4-35B is out (≥18 GB even at Q4, shared with the OS).
  Realistic targets: Qwen3.5-9B at Q4 (~5–6 GB) or Gemma 4 12B QAT at Q4
  (~7 GB **[research]**) with short contexts (8–16K). Expect slow decode;
  use these for harness-correctness runs, not throughput benchmarks.
- **MacBook Pro M4, 48 GB unified** — can run Qwen4-35B at Q4 (~20 GB) with
  room for a large KV cache; M4 bandwidth is roughly 2× M1's. This is the
  Mac that can mirror the desktop face-off (same weights, same harnesses).

Suggested matrix: desktop = Qwen4-35B + Gemma 4 12B (basalt, this config);
M4 = Qwen4-35B Q4 via LM Studio; M1 = Qwen3.5-9B Q4 via LM Studio. Same
task set and repeats on every cell; record tokens/s from `/metrics` or the
harness trace rather than wall-clock alone.

---

## 4. Swapping a model in (the adjustable part)

No code changes are needed to test a new model — the system reads model
identity from config strings. The procedure:

**With a basalt pack (desktop):**

1. Download the pack: `hf download <repo> <file>.basalt --local-dir models`
   inside the basalt install; check the size against the model guide's
   stated pack size.
2. Add an entry to `basalt_config.json` (or the face-off draft): `alias`
   (any stable name — this is the model id CodingAgent will send), `model`
   path, `gpu`, `kv`, `max-context`, `max-running`. Two models on separate
   cards need `server.max-loaded-models: 2`.
3. Restart basalt at a session boundary (a restart kills live sessions),
   then confirm the alias shows `loaded` in `/v1/models`.

**Without a pack (LM Studio / Ollama / MLX):** add or edit the provider
entry in `src/config/providers.json` (`baseURL`, `defaultModel`, and a
`models` dict key matching the server's model id). For local engines that
need a forced window, set `contextLength` / `num_ctx` as the existing
`lm_studio` and `ollama` entries show.

**What happens automatically (no edits):**

- `classify_model()` derives the tier from the model-id string; the policy
  tier (`nano`/`compact`/`standard`/`frontier`) and the CTX-BY-MODEL
  budget follow: fraction from `_TIER_CONTEXT_FRACTION`, the 100K minimum
  usable floor only for standard+ tiers, and only when the real window
  supports it.
- The first live probe (`set_active_context_length`) overrides the
  pre-probe per-tier default window, so the fallback table only shapes
  budgeting before the server has reported `n_ctx`.
- Verify the outcome in one line before a run:
  `python -c "from src.core.inference.provider_context import get_context_budget; print(get_context_budget(model_tier='<tier>'))"`
  with the provider active — the printed number should match what you
  expect for that model's window and tier.

**Face-off fairness:** keep both harnesses on the same server, same alias,
same task set and repeats; only the harness varies.

---

## 5. Open items

- Verify pack checksums/sizes when the two downloads finish
  (log: `…/Temp/opencode/basalt_small_downloads.log`).
- Swap in `basalt_config.facoff.json` only at a session boundary; confirm
  both models load (`/v1/models` shows `loaded` for each) before any run.
- `max-context: 300000` on Qwen4's single card is untested — if the start
  refuses it, the engine names the largest context that fits; take that
  number rather than forcing it.
- Full schema-2 face-off run (`--tasks all --repeats 3`) is available but
  not yet requested.

---

## 6. Addendum (2026-12-25): engine model-support survey — Qwen3.5-9B verdict

Surveyed both local engines' full release histories for small-class
support, after the Qwen3.5-9B load failure on basalt v0.11.0
(`GDN window kernel not built for this width`).

### 6.1 Basalt (jesdga95/basalt), v0.1.0 (2026-10-29) → v0.11.0 (2026-12-23) + main

Catalog growth by release (from release notes):

| Version | Models added |
| --- | --- |
| v0.1.0–v0.2.1 | Qwen3.8-Flash-Next only |
| v0.3.0–v0.3.3 | + DeepSeek-V4.1 |
| v0.4.0–v0.4.1 | + Qwen3.8-27B (first dense; `qwen35` family) |
| v0.5.0–v0.5.7 | + Qwen4exp build scope; + Inkling-2-Mini (v0.5.5+, packs v0.5.6) |
| v0.6.0–v0.6.2 | + Gemma 4 (v0.6.0); + GLM-5.3-Flash, Qwen3.6-35B-A3B (v0.6.1) |
| v0.7.0–v0.7.3 | + Qwen4-35B-A3B; Qwen3.8-27B UBTree variant |
| v0.8.0 | DeepSeek-V4.1-Flash-1214 packs |
| v0.9.0–v0.11.0 | + Mistral 5 Nano (v0.9.0, pack required); Muse Glimmer, ERNIE 5.5 Flash |

v0.11.0 catalog (`docs/models/models.json`): 14 models — Qwen3.8
Flash-Next, DeepSeek-V4.1-Flash, Qwen3.8-27B, Qwen4-35B-A3B,
Qwen3.6-35B-A3B, Hy4-flash, Inkling-2-Mini, ERNIE-5.5-Flash, Gemma-4-
26B-A4B, Gemma-4-31B, Gemma-4-12B, GLM-5.3-Flash (0 published packs),
Mistral-5-Nano, Muse-Glimmer-1.5-30B.

**Qwen3.5-9B (dense `qwen35`, n_embd=4096) is unservable by every
basalt version.** The decode GDN kernel width guard
(`src/kernels/cuda/gdn_window.cu::dec_gdn_rec_supported`) per tag:
v0.4.0 `{2560, 5120}` → v0.7.0 `{2048, 2560, 5120}` → v0.11.0
`{2048, 2560, 5120}` → main `{2048, 2560, 3072, 5120}` (3072 added
for Ornith/Qwen3.6-class widths). The set only grew; **4096 was never
instantiated** (NJ = n_embd/256 = 16 has no kernel). The `qwen35`
family entry is Qwen3.8-27B (width 5120). No release ever listed a
dense 9B. The only route to this model is building main with the
NJ=16 width patch (staged in `…/Temp/opencode/basalt-main-src`,
blocked on the VS C++ workload install).

### 6.2 Strata (Niko1221/Strata), v0.1.38 (2026-10-03) → v0.2.44 (2026-12-25)

Distinct engine from basalt: MIT, C++, ~69k stars, engine source in-repo
(`engine/`), OpenAI- + Anthropic-compatible API, Windows CUDA 12.9/13
(sm_75–sm_120 + PTX), HIP/SYCL/Metal ports. Support timeline, verified
from release notes: Flash-Next only (v0.1.x; GDN/DeltaNet kernels from
v0.1.38–41) → + Qwen3.6-35B-A3B `qwen35moe` (v0.1.44) → + DeepSeek-V4.1
(v0.2.4) → + Hy4-Flash engine (v0.2.21) → + Ling-3.2-Air (v0.2.25;
Inkling-2-Mini present by then) → Qwen4-35B-A3B by v0.2.28 → +
Muse-Glimmer and Mistral 5 NemoChonk by v0.2.39.

**Qwen3.5-9B is unservable by every Strata version.** The architecture
guard (`engine/include/strata/artifact/model_family.hpp`; the file
appears between v0.2.14 — 404 — and v0.2.25, where it is present;
earlier engines per their release notes ran Flash-Next only, plus
Qwen3.6-35B-A3B from v0.1.44) recognises exactly: `qwen4exp`,
`qwen35moe`, `hy_v4_flash`, `inkling2*`, `bailing_moe_v3*`,
`ling_3_2_air`, `muse-glimmer`. Dense `qwen35` is not a member — a
Qwen3.5-9B GGUF is refused with `model_family_not_supported` ("this is
not a model family Strata knows"). Guard lists verified identical at
v0.2.25 and main; no version ever recognised dense `qwen35`.

### 6.3 Consequences for this machine (2×16 GB, ~52 GB disk)

- The §1 table's Qwen3.5-9B row ("Already configured: strata
  `smallModel` and LM Studio") is **superseded**: the CA `strata`
  provider entry is a label pointing at the basalt `:8080` server
  (which cannot serve the model), and LM Studio is not running
  (`:1234` closed, no process, 2026-12-25).
- CA-side safety for benches: the `basalt` provider (the bench's
  `--ca-provider`) carries **no** `smallModel`; only the inactive
  `strata` entry does, and the `openai_compat` adapter never reads it —
  no hidden Qwen3.5-9B calls can leak into a face-off cell.
- Small-class options, confirmed: **Gemma-4-12B** (dense; 13.4 GiB pack
  on disk, serving proven, fits GPU1 — the chosen face-off model);
  Inkling-2-Mini (basalt pack ≈19.6 GB → expert spill on 16 GB cards;
  Strata's SQ-15 14.35 GB would fit but requires an engine swap);
  GLM-5.3-Flash (no published pack); Mistral-5-Nano (55 GiB pack
  exceeds disk headroom).

---

## 7. Addendum (2026-12-26): gemma KV-starvation incident, parking fix, log audit, qwen4 pivot

### 7.1 Incident — gemma sanity cell (2026-12-25 23:16)

The gemma-4-12B sanity cell (pytest-4497, both harnesses, v3 prompt,
900 s) ended 0.00/0.00 with both cells against the wall. The engine log
(`basalt_facoff3.log`) shows the full chain:

1. Gemma's KV pool was sized at **1142 MiB** (~9k positions): the 13.4 GiB
   pack + drafter + buffers fill GPU1's 16 GB to ~13.1 GiB and the engine
   reserves (~1.5 GiB) cap what is left. The docs' ~192,500-position
   figure (gemma4.md §Memory) assumes a dedicated card with minimal
   reserves. ComfyUI on GPU1 measured **300 MiB** (perf counters) — not
   the bottleneck; left running.
2. Agent conversations outgrew the pool (the CA cell reached 23,697
   positions). The engine's remedy is parking idle/swapped conversations
   into the page-locked RAM tier — but Windows refused the page-locks:
   `page-locked 0 MiB of the 2030–2325 MiB asked (the lock cap or the OS
   refused it)`. qwen4's 24 GiB page-locked conversation-cache tier had
   consumed the machine's lock quota first (partial success 23:11,
   1886/2147 MiB; every ask after: 0 MiB).
3. The gemma entry had **no conversation-cache tier at all** → no
   fallback → a 2-MiB-margin deadlock: slot 1 needed 584 MiB to resume at
   9,274 positions with 582 MiB free, while idle slot 0 held 512 MiB for
   855 s that parking should have released (log 23:32:26; `cannot
   resume` ×13).

### 7.2 Fix (config-only, live since the post-fix restart)

`basalt_config.facoff3.json` (basalt dir; the file is read at start only,
so a restart is required for any config change):

- Both model entries: `"conversation-cache-page-lock": "off"` — the
  documented escape hatch (the tier still works, the OS can swap its
  pages out); stops qwen4's tier from exhausting the lock quota.
- Gemma entry: full cache tier mirroring qwen4's proven pattern —
  4 GiB RAM (`conversation-cache-mib`), 8 GiB disk
  (`conversation-cache-disk-mib`), 2 GiB disk queue.

`serve.config_check` passes; the fail-fast restart script
(`…/Temp/opencode/restart_basalt_facoff3.sh`) brought the stack back
HEALTHY in 5 s; the live session's conversation restored from the disk
cache. Post-restart serving: prompt-cache hit 96%, decode 260–300 t/s,
prefill 0.7–2.1 s at ~100k tokens.

### 7.3 Log audit — full facoff3 log (6,698 lines, all sessions)

Engine-line census: `did not load` ×2 (qwen3.5-9b GDN width — unservable,
§6); `cannot resume` ×13 + `page-locked` ×6 (the §7.1 deadlock window,
all pre-fix); watchdog/restart ×0. The alarming "OOM" count was a grep
artifact — case-insensitive `oom` matches "answer-**room**" in the
thinking-budget lines; zero real OOM events. Every `exception/traceback`
and `error:` hit inside a `req openai` line is a conversation echo of
agent tool output (including the audit's own commands), not a server
fault. The only real server error in the log's history is the qwen3.5-9b
kernel rejection.

### 7.4 Historical all-zero runs explained

`bench_real_issues_gemma_s1.json` (2026-12-25 17:05): 4 instances × 2
harnesses, all 0.00 — run at the old 600 s timeout, pre-v3 prompt, on
the pre-fix stack (the "contaminated" runs). `bench_real_issues_v3_sanity.json`
and `…_s2_sanity.json` (also all 0.00) postdate the v3 prompt but predate
the parking fix.

### 7.5 Pivot — full suite on qwen4 (user decision, 2026-12-26)

Per user direction the full 4-instance face-off now runs on qwen4 (the
harness defaults: `DEFAULT_CA_MODEL = qwen4-35b-a3b`,
`DEFAULT_OPENCODE_MODEL = basalt/qwen4-35b-a3b`, :8080) instead of
waiting on gemma infrastructure: 4 instances × 2 harnesses × 1 repeat,
900 s/cell, v3 prompt, identical model+server both sides. Gemma stays
configured with the parking fix live for a later small-class revisit
(ComfyUI untouched — 300 MiB, not the bottleneck). Session traffic shares
the qwen4 engine during the run (max-running 3); the agent stays idle
while cells run.

## 8. qwen4 full-suite faceoff (2026-12-25 → 26) — results, root causes, fixes shipped

### 8.1 Scorecard

Full 4-instance suite on harness defaults (CA `qwen4-35b-a3b`, OC
`basalt/qwen4-35b-a3b`, shared :8080 engine, 900 s/cell, v3 prompt,
1 repeat; `bench_qwen4_full.json`; tree quiescent during the run; cells
strictly sequential — CA first per instance, never concurrent):

| Instance | CA | OC | Notes |
|---|---|---|---|
| pytest-4497-runxfail-crash | 0.00 | 1.00 | CA fixed the bug correctly, then rolled back (§8.2a) |
| pytest-15471-pytester-env | 1.00 | 1.00 | CA's only win — the 900 s kill skipped finalize, fix survived |
| click-3362-hyphen-wrap | 0.00 | 1.00 | read-before-write false positive + starvation (§8.2b) |
| pytest-440-fixture-finalizer-capture | 0.00 | 1.00 | scratch-file verify failure; recovery starved (§8.2c) |

OC 4/4, CA 1/4. **The settlement guard behaved correctly in all three CA
zeros**: each run legitimately settled `failed` and the fail-closed guard
rolled it back (FU23-H2 pins: `test_frontier_exit.py` asserts budget
exhaustion → failed; SPEC pins rollback-failure reporting). The defects
are upstream of the guard. The guard was *not* changed.

### 8.2 Root-cause chain (all three zero-scoring CA cells stopped at exactly 36 model calls)

- **(a) 4497 — turn-budget starvation.** `error: "Turn budget exhausted
  before task completion."` The agent had fetched the upstream PR diff,
  written a repro, fixed 4 files, and run the repro successfully — then hit
  the standard-tier cap (`runtime_policy.py`, `turn_limit=36`) before
  declaring completion. `failed` → guard rolled back correct work →
  grader saw the pristine repo → 0.00.
- **(b) click-3362 — read-before-write false positive + starvation.** The
  agent created `repro_check_env.py` via write_file; a later write to the
  same file was blocked by both enforcement layers ("You must read ...
  before writing to it") because the guards checked only
  `_session_read_files` and never credited the session's own writes
  (`_session_modified_files`). The run settled failed at the same 36-turn
  cap; rollback destroyed the fix.
- **(c) 440 — scratch-file verification failure + starved recovery.**
  Verify ran (616 ms): the agent's scratch `test_issue440_repro.py`
  violated the pytest repo's *own* ruff config (`I002` future-annotations;
  `FA100`/`I` selected in the workspace pyproject — honest verification,
  no CA config bleed), tests failed, security errored on 1 file →
  `settlement_deferred` → recovery needed turns to clean up and hit the
  same 36-turn cap → `failed` → rollback.

Secondary friction (logged, not fixed here): Windows cells run without
sandbox enforcement (`sandbox_enforced: false`), so bash preflight denies
`&&` and shell operators — CA burned calls working around it; OC is
unaffected.

### 8.3 Fixes shipped (named tests; full canonical gate green before commit)

1. **Read-before-write credits session writes** — both enforcement layers
   now treat `orch._session_modified_files` as known content: a file the
   session itself wrote needs no fresh read before the next write (the
   agent produced the current bytes). Files neither read nor written by the
   session stay blocked — fail-closed unchanged. The pipeline guard moved
   out of `preflight.py` (399 LOC against the 400-LOC pipeline ceiling)
   into the new `pipeline/read_before_write.py` (82 LOC) per the AGENTS.md
   split guidance; preflight is 348 LOC after the split. Tests:
   `tests/unit/test_session_write_read_before_write.py` (preflight +
   guardrails unit pins + end-to-end create→edit replay via `execute_tool`).
2. **Standard-tier turn budget 36 → 48** — faceoff evidence: 3/3 cells
   starved mid-task at 36. 48 keeps strict tier ordering (16/24/48/60) and
   fits the 900 s unattended wall at local decode speeds (~9 s/turn).
   Tests: `tests/unit/test_tier_turn_budget_calibration.py`.

Settlement semantics are unchanged: failed/cancelled runs still roll back.
The fixes remove the upstream failure causes, not the guard. No README /
ARCHITECTURE surface carries the turn table (runtime_policy docstring is
the source of truth and was updated); the record lives here.

### 8.4 Deferred follow-ups

- **AU-10/TG-34 lint repair** (§2 prescription): auto-fix trivially
  fixable lint or downgrade lint-only verification failures instead of
  rolling back verified-good work over scratch-file noise.
- **Write-time formatter vs `old_string` misses**: CA formats written
  content (`formatted: True`; e.g. `'hi'` → `"hi"`), so the model's next
  `old_string` can miss its own file — the §2.2 edit-loop/budget-burn
  pattern recurred in 440's receipts. The closest-match hint exists;
  consider echoing formatter-normalized content after writes.
- **Budget-aware convergence nudge** (§2 prescription): inject
  converge-and-declare guidance as the turn budget nears exhaustion.
- **Verify test-target discovery includes scratch/repro files** — repro
  scripts are designed to fail; consider excluding obvious scratch
  patterns or guiding cleanup before completion.
- **Compact-tier budget revisit** on the gemma re-run (parking fix live).
- **Timeout-survival asymmetry**: killed cells (OC 900 s; CA 15471) keep
  their work because the kill skips finalize, while completed-but-failed
  CA cells lose theirs — bench scoring semantics need a decision for
  symmetric measurement.

### 8.5 Re-run plan

Rerun the full suite on the fixed tree (same flags, tree quiescent).
Expectation: the 4497/click/440 CA cells either complete within 48 turns
or fail for genuine reasons; the rollback-destroyed zeros convert to real
scores. OC baseline (4/4) unchanged.
