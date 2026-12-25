# Token cost, cache stability, and harness comparison — 2026-12-25

Owner goal under examination: "force smaller models through steps, secure and
leaner." This document (1) explains what actually drove CodingAgent's token
cost up in the TG-8 side-by-side against OpenCode, (2) records the TG-9
remediation shipped with this change, (3) compares eight harnesses —
CodingAgent, OpenCode, pi, oh-my-pi, haze, LocalHarness, SmallCode, Coze —
and (4) predicts behavior for smaller models and smaller context windows,
including the requested 9B-model / 64K-context analysis of OpenCode vs
CodingAgent.

Empirical artifacts: `tg8-codingagent-basalt-usage.json` and
`tg8-oc-run-basalt-usage.json` (per-call ring-buffer forensics captured during
the TG-8 comparison runs; both harnesses driven against the same local model
`qwen4-35b-a3b` over an OpenAI-compatible endpoint, same coding task).

## 1. The measured side-by-side (pre-TG-9 CodingAgent vs OpenCode)

| metric | CodingAgent (pre-TG-9) | OpenCode |
|---|---|---|
| model calls | 24 | 8 |
| total tokens | 199,543 | 104,949 |
| prompt tokens | 196,231 | 99,993 |
| cached prompt tokens | 128,317 (65.4%) | 89,625 (89.6% overall; 98.7% over calls 2–8) |
| uncached prompt tokens | 67,914 | 10,368 |
| model wallclock | 33.1 s | 19.2 s |

OpenCode used **1.90x fewer total tokens** on the same task. The gap is not
mainly prompt size — CodingAgent's first prompt was *smaller* (3,328 vs 9,212
tokens; OpenCode ships a heavier system+tools prefix). The gap is turn count
(3x) and cache discipline.

## 2. Cost drivers, in order of impact

### 2.1 Provider prefix-cache invalidation (dominant)

Per-call forensics on the CodingAgent run show six **full cache misses**
(`cached_tokens = 0`) at calls 8, 9, 10, 14, 15, and 23 — despite each call's
prompt differing from the previous one by only +284 to +1,646 tokens. Those
six calls account for **55,116 of the 67,914 uncached tokens (81.2%)**: the
prefix was rewritten, so the provider re-prefilled the entire history. Miss
calls ran 2.3–3.9 s wallclock versus 0.2–0.9 s for hit calls (~5–10x slower);
OpenCode's run had exactly one cold call and then 94–99% hits on every
subsequent call.

Mechanism (pre-TG-9): volatile per-turn state — `<task_progress>`,
`<session_summary>`, `<past_mistakes>`, and the `<engineering_phase>` card —
was rewritten **inside the system message** every turn, and the active-plan
anchor was prepended into a possibly mid-history user message. Any rewrite of
an early message invalidates the provider's prefix cache from that point on.

### 2.2 Turn count (model not batching + harness friction)

24 calls vs 8 for the same task. Contributing factors: no prompt guidance
encouraging batched tool calls; mutations execute one-by-one by dispatch
design (correct, but serializes what a batched model could have issued in one
response); todo friction — 8 `manage_todo` turns in the CodingAgent run,
including one failure+retry.

### 2.3 Blocked attempts are invisible

Read-before-write guard blocks (`src/core/orchestration/pipeline/preflight.py`)
intercept before `ToolExecuteStart`, so a blocked write leaves no trace entry
and no cost record although it consumed a model turn (the TG-8 run logged 4
guard messages vs 24 trace events). Filed as TG-11.

### 2.4 What CodingAgent did better

Smaller first prompt (3.3k vs 9.2k), tier-aware tool caps, and the built-in
quality gates. None of that offsets 3x turns + 81% cache-invalidation waste —
hence TG-9.

## 3. TG-9 remediation (shipped with this change)

- **Byte-stable cacheable prefix.** `msg[0]`/`msg[1]` no longer change across
  turns. Volatile blocks and the engineering-phase card moved out of the
  system message into a trailing `<turn_state>` user reminder appended *after*
  the history (`src/core/context/turn_state_reminder.py`; `turn_state`
  registered in `_STRUCTURAL_PROMPT_TAGS` so forged closers are escaped).
  Relocation is trust-neutral: the blocks are sanitized at fetch
  (`_sanitize_context_block`) before they ever reach the reminder.
- **Trailing plan anchor.** `loop_guards.augment_turn_messages` appends the
  active-plan anchor as a trailing user message instead of prepending into
  mid-history. Reminder tokens are subtracted from the conversation quota so
  the max_tokens invariant holds.
- **Batching guidance** in the static prefix: native `<output_format>` line +
  `<model_constraints>` line ("Batch independent tool calls in one response";
  reads/searches parallel, mutations sequential).
- **Honest completion log** (`run.turns`/`run.tool_calls`; the legacy `rounds`
  key is never incremented — consumers are a separate backlog item, TG-14).
- **Probe skip for explicit routing**: headless runs with explicit
  `--provider`/`--model` reuse the existing `CODINGAGENT_DISABLE_BACKGROUND_PROBES`
  mechanism; operator-set values are never overwritten. Known interaction:
  explicit runs lose live context-window detection → small-tier models fall
  back to the 32,768 tier default instead of the served window. Filed as
  TG-10 (probe only the explicitly selected provider).

Regression coverage: `tests/unit/test_prompt_cache_stability.py` (8 tests:
byte-stability across todo advance, trailing anchor, bootstrap+anchor
coexistence, structural envelope escaping, split/reminder helpers, completion
log counters, probe-skip env semantics, guidance pins) plus updated
`test_quality_profiles.py`, `test_engineering_lifecycle.py`,
`test_message_manager.py`, `test_tool_chain_integration.py`, and the e2e TUI
journeys (task text asserted in any user message — the trailing one is now
`<turn_state>`).

## 4. Harness comparison

Sources: each repo's README/docs as fetched 2026-12-25; OpenCode details from
the local checkout (`C:\Users\Kasutaja\repositories\opencode`) with a
file:line architecture report. A source-level verification pass the same day
checked: oh-my-pi `crates/edit/src/modes/mod.rs` (+ `sloppy/`, `hashline/`
listings); SmallCode `src/api/index.js`, `src/model/profiles.js`,
`src/governor/early_stop.js`, `src/tools/read_tracker.js`,
`src/tools/trust_decay.js`, `src/session/plan_tracker.js`; haze
`src/core/AGENTS.md`; pi `packages/coding-agent/src/core/` listing;
LocalHarness `src/localharness/agent/` listing. Claims marked "(verified …)"
are source-level; the rest are README/docs-level. Note: pi-mono now lives at
`earendil-works/pi` (badlogic redirect).

| harness | locus | context strategy | cache strategy | tool-call handling | small-model posture | safety / gates |
|---|---|---|---|---|---|---|
| **CodingAgent** | terminal/TUI + headless, Python | tier-budgeted prompts; volatile state in trailing `<turn_state>` (TG-9) | byte-stable system prefix post-TG-9; no explicit cache breakpoints | native JSON or markdown blocks; mutations serialized by dispatch | SMALL tier (thinking off, 15-tool cap, 16K output); batching guidance | built-in quality gates, fail-closed sandbox, RBW guard, permission metadata, audit trace |
| **OpenCode** | terminal TUI/server, TS+Go | window − max(15%, 16k) ceiling; precompute-held compaction | byte-stable system prompt + frozen instruction baseline; deltas as `<system-update>` messages; explicit `cache_control` breakpoints (max 4) + affinity headers + warming plugin; todo state never re-injected | assumes reliable JSON tool calling; **all tool calls run in parallel fibers — no mutation serialization** | none specifically: same frontier-oriented prompt for all models; unknown models default to 200K context (`model.ts:205-218`) | permission system, but no built-in engineering-gate pipeline |
| **pi** (earendil-works/pi, ex-badlogic/pi-mono) | minimal terminal harness, TS | small tool surface; little injected state | despite the minimal philosophy the core ships `cache-warmer.ts`, `cache-stats.ts` and a `compaction/` module (`packages/coding-agent/src/core/`) | simple tool loop | "minimal harness" philosophy — leans on the model | minimal by design; explicitly skips plan mode and sub-agents; `project-trust.ts`/`trust-manager.ts` gate project files |
| **oh-my-pi** (can1357/oh-my-pi, Stencil Labs; fork of pi) | terminal TUI/SDK/RPC/ACP, TS + ~80k LOC Rust | per-model tuned prompts; `snapcompact` bitmap-frame context compression; 9 model roles (`smol`/`slow`/`plan`/…) | per-model prompt tuning; time-traveling stream rules inject corrections mid-stream without per-turn context tax (TTSR consumes diff digests — `added_lines()` in `crates/edit/src/modes/mod.rs`) | **five edit engines** (verified `crates/edit/src/modes/mod.rs`): Replace, Patch, ApplyPatch, **Hashline** (content-hash anchors, `enforce_seen_lines`, `max_columns`), **Sloppy** (tolerant parse+apply; `sloppy/apply.rs` is 69KB); every mode except Hashline takes `allow_fuzzy` + `fuzzy_threshold`; `read` returns summarized snippets; LSP wired into writes | strongest small-model edit ergonomics in the group: Grok Code Fast 1 6.7%→68.3% when the edit format stopped "eating the model alive"; Grok 4 Fast −61% output tokens; per-model prompt catalogs | project inputs trusted by design (`--no-extensions`, allowlists); mutating subagents isolated in worktrees |
| **haze** (DenizOkcu/haze) | terminal, Node/TS | per-preset limits + live discovery; fallback 128K hosted / **32K local** (`contextWindowFallbackTokens`/`localContextWindowFallbackTokens`); `context_budget` event every turn + once-per-model warning; model-written compaction with heuristic fallback; older successful tool results compacted, failures+recent evidence verbatim (verified via the repo's own `src/core/AGENTS.md`: `core/agent/` = context accounting, compaction, request assembly, turn budgets, goal policy; `core/agent/contextBudget.ts`) | "appends the exact provider message prefix for prompt-cache reuse" (bounded AI-SDK steps) | Vercel AI SDK tool loop; bounded tool slices | `steeringProfile: "compact"` (smaller slices, earlier validation reminders, compacts at 70% budget); `escalationModel` handoff; 30-min idle-stall window for local servers (vs 5-min hosted) so patient local models aren't aborted | **no sandbox / no command approval** — attended-expert threat model ("shell classification is not a confirmation gate", repo AGENTS.md); secret files hard-blocked in file tools; SSRF-safe fetch with DNS-rebinding closure; untrusted envelopes |
| **LocalHarness** (ahwurm/localharness) | self-hosted runtime for local models | per-agent `context.max_context_tokens` cap with explicit guidance "never set this ABOVE the served window"; `response_reserve` held back at runtime; `agent/gguf_tokenizer.py` counts tokens with the actual GGUF tokenizer | per-agent fresh contexts for helper agents | tools + MCP behind a **permission gate in front of every tool call** (`agent/gate.py` + `gate_types.py`, 144KB combined); `agent/taint.py` taint-tracks untrusted content | purpose-built for local serving (vLLM, llama.cpp, Ollama, LM Studio) or starts a model for you; YAML agent definitions | no account, no telemetry; config from outside the project untrusted by default; plugins (memory, Discord, browser, self-improvement) opt-in. Heaviest safety investment in the field: `shell_classify.py` 262KB, `verdict.py` 116KB, `subagent.py` 131KB, `loop.py` 217KB, `context.py` 140KB — no module-size discipline (contrast: CodingAgent's one-way LOC ratchets) |
| **SmallCode** (bmaltais/smallcode) | terminal-native, optimized for **8B–35B** local models | per-model capability profiles (`src/model/profiles.js`, verified): `context_length` from endpoint auto-detection → profile → 32,768 default; budget-managed, summarized context (vs "dumps everything") | n/a at this scale — small windows | **profile-driven tool formats**: `tool_format` ∈ native/hermes/json/text per model family (qwen3→hermes, deepseek-coder→json, codellama/starcoder→text-only, no tool calling); strict single-match `patch` (search-and-replace, "old_str must match exactly ONE location") | the whole design is compensations for small-model limits: **plan-then-execute tracker** (`session/plan_tracker.js`) re-injects "ACTIVE PLAN (step N of M)" anchors with ✓/→ marks, heuristic-triggered only for multi-step tasks, max 8 steps; **degenerate-behavior governor** (`governor/early_stop.js`): repetition-loop detection (tail-window scan), patch-spiral escalation (4+ failures or 6+ attempts on a file → instructs read→rewrite-from-scratch, forbids further patches), greeting-regression detection; **one-shot actionable write guard** (`tools/read_tracker.js`: first untracked write refused with read-first instructions, flagged second attempt allowed, strict mode opt-in); **per-tool trust decay** (`tools/trust_decay.js`: 3 consecutive fails → schema demote, 5 → dropped from the schema list); claims 87% benchmark with a 4B-active model; ≤4B explicitly out of scope | local-only privacy posture; no enterprise gate pipeline; no sandbox (`execSync` shell with sanitize + path confinement) |
| **Coze** (coze-dev/coze-studio + coze-loop) | visual workflow platform (Go + React) | deterministic workflow graph (FlowGram/Eino) bounds each node's context | graph structure makes prompts per-node stable by construction | each LLM node receives a small, focused prompt; steps enforced by the graph, not the model | the platform *removes* the small model's burden: decomposition is done by the workflow author, not the LLM | platform permissions; not a terminal coding harness |

### Reading the table

- **Cache discipline is the cheap win.** OpenCode, haze, and (post-TG-9)
  CodingAgent all converge on the same insight: keep the prefix byte-stable,
  append deltas at the end. OpenCode goes furthest (explicit breakpoints,
  affinity headers, cache warming, never re-injecting todo state).
- **Mutation serialization splits the field.** OpenCode runs all tool calls in
  parallel fibers; CodingAgent and haze serialize mutators. For small models
  that emit several mutations in one batched response, parallel execution is a
  lost-update risk — serialization is the safer default at 9B.
- **Small-model ergonomics live in the edit format and the parser.** oh-my-pi
  (five engines incl. hashline anchors and a 69KB sloppy-mode applier, all
  with fuzzy thresholds) and SmallCode (profile-driven `tool_format` per model
  family: native/hermes/json/text; strict single-match patch) attack the two
  dominant small-model failure modes: malformed edits and malformed tool-call
  syntax. The sibling project **smolcode** (seanpoyner, on LiteForge) ships
  the most explicit tolerant extractor (native `tool_calls`, Hermes
  `<tool_call>` tags, fenced JSON, bare JSON objects) — don't conflate the
  two similarly-named repos. CodingAgent's native-JSON path assumes the
  provider honors function calling; markdown-block fallback exists but is not
  a tolerant multi-format extractor.
- **Window honesty varies.** LocalHarness documents the served-window rule
  explicitly (and tokenizes with the model's actual GGUF tokenizer); haze
  emits a `context_budget` event and warns when falling back to 32K local;
  SmallCode's profile default is also 32,768 **but endpoint auto-detection
  takes precedence**, so a real 64K server is discovered; OpenCode silently
  assumes 200K for unknown models — the most dangerous default for a real 64K
  local server; CodingAgent's tier default (32,768) is conservative but,
  until TG-10, explicit routing skips the probe that would discover the real
  window — the one place CodingAgent is *less* window-honest than SmallCode.
- **Gate philosophy differs.** CodingAgent is the only one of the eight with
  a built-in engineering-gate pipeline (six-stage runner, evidence-based
  completion, validation-debt tracking). Coze enforces steps deterministically
  outside the model; haze enforces evidence-gated completion inside one goal
  supervisor; the rest leave quality to the model and the user.

## 5. Behavior predictions: smaller models, less context

1. **Turn count explodes without batching guidance.** A 9B model asked to fix
   a bug will interleave todo updates, reads, and single mutations. Every turn
   re-sends the history; without cache hits that is quadratic spend. TG-9's
   guidance + stable prefix targets exactly this.
2. **Cache misses multiply cost non-linearly.** Each prefix rewrite costs a
   full re-prefill. At 64K context a single invalidation near the end of a
   long run can cost more than the model's entire output budget for the task.
3. **Todo/plan re-injection is toxic at small context.** Re-injecting plan
   state into the prefix (or mid-history) burns both cache and window.
   OpenCode never re-injects todo state; CodingAgent moved it to a trailing
   reminder; SmallCode puts the plan in a *file* the model reads on demand.
4. **Tolerant parsing is table stakes.** Below ~14B, strict JSON function
   calling fails often enough that per-model-family tool formats (SmallCode),
   an anchor-based edit format (oh-my-pi hashline/sloppy), or a multi-format
   extractor (smolcode) changes the pass rate more than any prompt change.
5. **Deterministic gates are cheap; model-call gates are expensive.** Gate
   checks that run code (tests, linters) cost zero tokens. Verification that
   calls the model again costs a full turn — at 9B that turn is slow and
   error-prone. Tiering model-call verification off (CodingAgent SMALL tier)
   is defensible for cost but deviates from the built-in-gates principle;
   TG-13 tracks the decision.
6. **Idle-stream tolerance matters locally.** Local inference emits nothing
   during prompt ingestion/hidden reasoning; a 5-minute stall window kills
   healthy runs. haze's class-aware 30-minute local window is the pattern to
   copy.
7. **Degenerate-behavior governors earn their tokens.** SmallCode's
   `EarlyStopDetector` converts three wasted-turn patterns into one-shot
   course corrections with explicit injections: repetition loops (tail-window
   scan → "STOP, take a different approach"), patch spirals (4+ failures or
   6+ attempts on one file → forbids further patches, instructs
   read→rewrite-from-scratch), and greeting regression (model restarts the
   conversation mid-task → "continue where you left off"). Its sibling
   mechanisms are cheaper still: per-tool trust decay removes a broken tool
   from the *schema list* after 5 consecutive failures (saving tokens every
   subsequent turn), and the write guard refuses the first untracked write
   with actionable instructions instead of a hard block. CodingAgent has loop
   guards and cancellation, but spiral→rewrite escalation, greeting
   regression, and schema-list trust decay are concrete borrowable patterns
   (noted for the backlog discussion, not filed as TG rows without owner
   sign-off).

## 6. The requested analysis: 9B model with 64K context

### CodingAgent mechanics at 9B/64K

- 9B lands in the SMALL tier (`src/core/inference/model_tiers.py:231-239`):
  `TierConfig(16384` max output, thinking off, `verification=False`,
  `replan=False)`, 15-tool cap.
- Prompt budget = 0.60 × window (`provider_context.py:377`
  `_TIER_CONTEXT_FRACTION`). With **live 64K detection**: ~39.3K usable.
  With the **32,768 tier default**: ~19.7K — and until TG-10 lands, explicit
  `--provider`/`--model` runs skip the probe that would discover the served
  window, and the repo ships no `config/providers.json` with `context_length`,
  so the conservative fallback is the *common path*. A 9B/64K user gets half
  the window they paid for unless they hand-configure it.
- Mutations dispatch sequentially even when the model batches — safe at 9B.
- Friction costs: todo-gate verify-before-start rejections and RBW-blocked
  attempts each consume a model turn (TG-11/TG-13).

### OpenCode mechanics at 9B/64K

- **Window misdetection is the top risk**: unknown models default to 200K
  context (`packages/core/src/session/.../model.ts:205-218`). A local 9B not
  in the bundled models.dev catalog is assumed to have 200K → OpenCode lets
  history grow far past the served 64K window → provider-side truncation or
  hard overflow errors, with compaction thrashing as the recovery. The user
  must set `contextWindow` manually in config.
- Ceiling when configured honestly: window − max(15%, 16k) → 64K − 16K =
  ~48K usable — *more* headroom than CodingAgent's 39.3K, if detection is
  fixed.
- Byte-stable prompt + ≤4 explicit cache breakpoints: excellent prefix-cache
  behavior on llama.cpp/vLLM (prefix caches are the norm locally).
- **All tool calls run in parallel fibers.** A 9B model that batches three
  `edit` calls in one response gets them executed concurrently — lost-update
  and conflict risk that CodingAgent's sequential dispatch does not have.
- The frontier-oriented system prompt + full tool schemas are re-sent every
  turn; at 64K that is a large fixed tax on a small window (the measured OC
  run started at 9.2K tokens before any history).
- Strict JSON tool-call assumption: at 9B, malformed calls mean retry turns —
  OpenCode has no tolerant multi-format extractor.

### Verdict

| dimension | OpenCode @ 9B/64K | CodingAgent @ 9B/64K |
|---|---|---|
| window handling | wrong by default (200K assumption) — manual config required; honest ceiling ~48K | conservative fallback ~19.7K until TG-10; ~39.3K with detection; never overflows |
| cache behavior | best-in-class discipline (measured 89.6%/98.7%) | byte-stable prefix post-TG-9; no explicit breakpoints yet |
| mutation safety | parallel fibers — risky for batched small-model edits | sequential dispatch — safe |
| small-model adaptation | none (same prompt/tier for all models) | SMALL tier: thinking off, tool cap, batching guidance |
| tool-call robustness | strict JSON expected | native JSON + markdown blocks; no tolerant extractor |
| quality gates | user's responsibility | built-in pipeline; but todo/RBW friction burns small-model turns (TG-11/13) |

**Net:** at 9B/64K, OpenCode will *run* leaner on tokens if the user
manually configures `contextWindow` (its cache discipline is the best
measured), but it is structurally a frontier-model harness: window
misdetection, parallel mutations, heavy prompt, strict parsing. CodingAgent
will behave more predictably on a small model (tier adaptation, safe
dispatch, never overflows) but currently under-budgets the window on explicit
routing (TG-10) and pays todo/RBW turn friction (TG-11/TG-13). For pure
9B/64K *throughput*, the purpose-built niche harnesses win: **SmallCode** is
designed for exactly this band (profile-driven tool formats with endpoint
window detection taking precedence over its 32,768 default, plan anchors,
spiral/repetition/greeting governors, one-shot write guard, trust decay), and
**oh-my-pi's** five edit engines — hashline anchors plus a fuzzy-tolerant
sloppy mode — attack the dominant small-model failure mode (edit-format
breakdown) with measured double-digit pass-rate lifts. CodingAgent's
differentiator remains the built-in quality gate pipeline — the thing none of
the small-harness field offers (LocalHarness comes closest on safety
enforcement, not engineering gates) — at the cost of turn friction that small
models pay for twice.

## 7. Backlog mapping (docs/TASKLIST.md)

- **TG-9** (done, this change): cache-stability remediation.
- **TG-10**: probe only the explicitly selected provider → restore live
  window detection at ~1/N probe cost.
- **TG-11**: RBW-blocked attempt telemetry (trace + cost record; consider
  returning target content with the guard error).
- **TG-12**: mid-history tool-output rewrites (`condense_stale_large_tool_outputs`,
  `prune_tool_outputs`) vs cache — hysteresis/held summaries per OpenCode's
  pattern; measure before changing.
- **TG-13**: todo-gate forgiveness without weakening gates (actionable
  rejection, batched todo updates, revisit SMALL-tier verification/replan).
- **TG-14**: dead `rounds` counter consolidation.

Derived improvement points TG-15…TG-23 (same TASKLIST table; each mapped to
an owner aspiration and a source-verified gap in the comparison field, with
named-test acceptance): TG-15 degenerate-behavior governor extension
(patch-spiral escalation, greeting regression — SmallCode `early_stop.js`;
repetition detection already exists in `loop_guards.py:310`); TG-16 economy
telemetry (cached tokens/hit rate, turns, tool calls, batch rate in the
headless usage payload — measurement base for TG-19); TG-17 tool trust decay
/schema demotion (SmallCode `trust_decay.js`); TG-18 class-aware stream-idle
tolerance (haze local-vs-hosted stall windows); TG-19 cache breakpoints
beyond the static sentinel + optional warming (OpenCode/pi patterns; depends
on TG-16); TG-20 capability-profile wiring for budget hints and
`native_tool_format` tolerance (SmallCode `profiles.js`; complements TG-10);
TG-21 secret-block list breadth audit (haze parity; mechanism already
present); TG-22 exact GGUF tokenizer option (LocalHarness `gguf_tokenizer.py`;
GGUF reader already ships for `local-launch`); TG-23 SMALL-tier prompt-weight
ceiling ratchet. Verified-already-present mechanisms were deliberately NOT
re-filed: repetition detection, Anthropic `cache_control` ephemeral
breakpoint, secret-file hard block, validated-redirect fetch with DNS
pinning, headless status/outcome/receipt envelope, per-model capability
profiles.
