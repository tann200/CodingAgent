# SM-7 — where CA's output tokens go (measured on the SM-3 rerun data)

**Ticket.** TASKLIST, SM-7 / P1: "Write less output per task. Implements
TG-35." The SM-7 card's first step: "Measure first on the SM-3 data:
split CA output into reasoning, full-file writes, edits and prose. Work
only on the largest part." This record is that measurement; the delivery
note is in TASKLIST and NIGHT-5.

**Status.** Measured 2027-01-02 (night shift, `feat/night-5`). The
largest part is the prose+reasoning residual; the one prompt change the
measurement licenses (the card's "shorten the final report") is delivered
in `operational.md`. The reasoning share is not prompt-reachable — its
lever is the thinking budget (FA26-30 / SM-8 territory, owner decides).

## 1. Data sources

| Item | Value |
|---|---|
| Run data | `C:/Users/Kasutaja/opencode-bench/bench_qwen4_abliterated_dev_r3_rerun_results.json` — the full 72-run SM-3 rerun record (24 cells, revision `1ed0a5be`, started 2027-01-01T04:35).  The live `..._r3_results.json` is the stale partial (8 cells, 03:51). |
| CA per-run tokens | `cells[].runs[].harness.usage.output_tokens` — present for 25 CA runs. |
| OC per-run tokens | `cells[].runs[].harness.forensics.tokens_output` — present for 33 OC runs. |
| Tool-call payloads | Per-run execution traces (`real_issues_workspaces/*_codingagent_*/.codingAgent/execution_trace.json`, `session.db` `tool_calls` as fallback) — 22 of the 25 CA runs with usage have tool-call data. The qwen4 workspaces of pytest-4497 / pr14987 / rich-3953 were overwritten by the later GLM failing-3 cells; tqdm's are empty. |
| Role selection | `classify_model("...qwen4-35b-a3b...")` → MEDIUM (14–70B); `_select_role_for_tier` gives MEDIUM the base role → `src/config/agent-brain/roles/operational.md` (421 words before this ticket). The bench run's `runs/*.jsonl` start event confirms `role: operational`. |

## 2. The split (22 measured cells, 555,832 output tokens total)

Payload sizes are `len(json.dumps(args))` per tool call, divided by 4
(≈ tokens; the escaped-JSON form is what the model emits).  The residual
is everything the model generated beyond tool arguments.

| Category | Tokens | Share | Calls / note |
|---|---|---|---|
| Full-file writes (`write_file`) | 22,400 | 4.0% | 91 calls, ~985 chars each |
| Edits (`edit_file_atomic`) | 26,364 | 4.7% | 136 calls, ~775 chars each |
| Other tool args (`bash` 440 calls / 86.4K chars, `read_file`, `grep`, `delete_file`, ...) | 27,116 | 4.9% | |
| **Residual: prose + reasoning** | **479,951** | **86.3%** | not separable in these artifacts |

**Reasoning cannot be isolated from prose** in the rerun data: there is
no Basalt log for the rerun window (all `basalt_logs_*` are Dec 27 or the
December faceoff hashes), `per_call_cache` carries only prompt-side
tokens, and `session.db` `messages` holds session-boundary messages only
(click run1: one assistant message, 1,228 chars ≈ the final answer).
Per-turn arithmetic says reasoning dominates: ~36 turns and ~26.1K
output tokens per cell ≈ 725 tokens/turn, against ~100 tokens/turn of
tool arguments — the difference is per-turn thinking plus minimal
narration (the role file already mandates zero preamble).

## 3. The ratio (context for TG-35)

- CA: 652,883 output tokens over 25 cells with usage — mean 26,115.
- OC: 375,116 over 33 cells — mean 11,367.
- **CA ≈ 2.3× OC** — improved from the 5.7× of the schema-3 era
  (2026-12-22, TG-35), still above OC.  The schema-3 attribution
  ("full-file write payloads and prose") no longer holds: write
  payloads are 4.0% of current output.

## 4. Decision — work only on the largest part

The largest part is the prose+reasoning residual (86.3%).  Within it:

- **Reasoning** (the dominant share) is not prompt-reachable — the lever
  is the thinking budget (FA26-30: Basalt never receives the small-tier
  setting; SM-8 experiments, owner decides).  Recorded as the next
  lever, not delivered here.
- **Per-turn prose** is already disciplined (`operational.md`: zero
  preamble, no tool narration, single-pass edits).
- **The final report** is the card's "shorten the final report"
  candidate — the one change the measurement licenses inside the
  largest part's family.  Delivered: `operational.md` Completion
  section now caps the final answer at eight lines ("what changed
  (file:line), checks run, what is left"), replacing the soft "reply
  concisely" sentence; the duplicated "say in your answer what you
  ran" instruction goes with the cap owning it.  421 → 418 words
  (word-for-word, the SM-7 trap: "remove words when you add some").
  MEDIUM has no token-ceiling pin (the TG-23 ratchet covers
  compact/small/frontier only), and the role/prompt test batch stays
  green.

The card's other candidates — small edits instead of full-file writes,
edit hints for large rewrites — target the measured smallest parts
(payloads already average under 1K chars) and are not done.  The
`operational-frontier.md` variant keeps its wording: one change at a
time, and the measured tier is MEDIUM.

## 5. Verification status

- Named tests: `tests/unit/test_sm7_output_discipline.py` (4 pins: cap
  present, soft sentence replaced, duplicate gone, word ratchet).
- The effect on output tokens is **not yet measured on a run**: the
  keep-rule/benchmark replay needs the owner (SM rules — no benchmark
  without the owner; the dev-set rerun is the vehicle).  Until then the
  record stands on the measurement above, and the cap is a prompt
  change only (no behaviour switch).
