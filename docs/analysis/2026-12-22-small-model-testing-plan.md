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
