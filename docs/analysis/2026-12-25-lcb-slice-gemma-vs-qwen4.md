# LCB slice: gemma-4-12b vs qwen4-35b-a3b — opposite failure signatures

Date: 2026-12-25 · Scope: model-level LiveCodeBench slice (no harness),
15 Codeforces problems (8 easy / 7 medium), both models on the same basalt
server, `max_tokens=8000`, stdin/stdout generation, pass@1 on private tests
(LCB convention). Runner: `bench_research/run_lcb_slice.py` (temp tooling;
non-containerized execution documented as a limitation).

## 1. Headline

| model | pass@1 | easy | medium | mean gen | mean tokens | reasoning share | total wall |
|---|---|---|---|---|---|---|---|
| gemma-4-12b | **12/15** | 8/8 | 4/7 | 57.1 s | 5,282 | 87% (4,577) | 856 s |
| qwen4-35b-a3b | **13/15** | 8/8 | 5/7 | 6.8 s | 1,275 | 82% (1,047) | 102 s |

The pass@1 gap is narrow (12 vs 13), but the **failure signatures are
opposite**, and qwen4 is 8.4× faster in wall time with 4.1× fewer tokens.

## 2. Failure signatures

### gemma-4-12b: budget exhaustion → broken artifacts (detectable at runtime)

- 3 failures: `1883_C` (0/12), `abc301_c` (11/12), `abc301_d` (0/12).
- 2 of 3 hit the 8,000-token cap (`finish=length`): thinking mode consumed
  ~6.7k reasoning tokens, leaving a truncated code fragment (198 chars on
  abc301_d; IndentationError on line 1 — the extracted block was broken).
- Error profile: 12× runtime_error, 2× wrong_answer — failures are
  **loud**: the harness can detect them (nonzero exit, parse error) and
  feed the error back for repair.
- Thinking-mode finding: reasoning tokens are ~87% of completions (mean
  4,577/problem). The effective code budget = 8,000 − reasoning. Mitigation
  options for agentic use: raise the generation cap for gemma, toggle
  thinking off for code-gen turns, or budget-aware prompts. (Gemma's
  reasoning stays internal — no reasoning content on this server, per the
  faceoff config note — so the cost is invisible in output but real in
  latency/tokens.)

### qwen4-35b-a3b: fast, confident, wrong (silent — needs verification-driven feedback)

- 2 failures: `abc301_c` (9/12), `abc302_b` (0/12 in 2.5 s / 380 tokens,
  `finish=stop`).
- Error profile: 11× wrong_answer, 0× runtime_error — failures are
  **silent**: output looks plausible, no exception to feed back. Error-
  driven repair loops cannot help; only test-result-driven feedback can.
- abc302_b is the archetype: a 380-token solution that produced empty
  output on 2 of 3 public cases and an order-inverted variant on the third
  — generated in 2.5 s with full confidence.

### The shared hard problem

`abc301_c` failed for both (gemma 11/12, qwen4 9/12) with complementary
error patterns — the slice's genuine difficulty peak, not a model-specific
weakness.

## 3. Head-to-head

11/15 both pass; qwen4 wins 2 (`1883_C`, `abc301_d` — both gemma cap
spirals); gemma wins 1 (`abc302_b` — qwen4's fast-wrong archetype); both
fail 1 (`abc301_c`).

## 4. Implications for tier-differentiated enforcement (AU-10/TG-34)

The two tiers fail in ways that require **different enforcement designs**:

- **SMALL tier (gemma-class)**: failures are budget-driven and
  runtime-detectable. Enforcement should (a) guard the token budget
  (reasoning share is the dominant consumer — cap it or raise the ceiling),
  (b) use error-feedback repair (the runtime error IS the repair signal),
  (c) detect truncated/finish=length output explicitly and retry with a
  smaller thinking budget rather than grading a broken fragment.
- **MEDIUM tier (qwen4-class)**: failures are silent wrong-answer modes.
  Enforcement should (d) prefer verification-driven feedback (run the
  tests, feed results back) over error-driven repair — there is no error
  to feed back, (e) treat speed+confidence as a risk signal, not a quality
  signal (2.5 s / 380 tokens produced a 0/12 solution).

This complements the faceoff evidence (schema-4 diagnosis §2: gemma's
edit-precision loops, lint noise, hallucinated success claims) with the
budget/spiral dimension that pure agent-task benches do not surface.

## 5. Efficiency note (agentic compounding)

Per-turn generation cost compounds across an agentic run: gemma's mean
57 s / 5.3k tokens per generation vs qwen4's 6.8 s / 1.3k. In the faceoff
this showed as CA-gemma cells running 240–370 s vs OC-gemma 22–78 s (partly
harness, partly generation speed). For the SMALL tier, generation speed is
a first-order UX/cost factor, not a footnote.

## 6. Limitations

- n=15 single slice (Codeforces, stdin/stdout format); not a class ranking.
- `max_tokens=8000` shared across models — this parameterized gemma's
  thinking budget directly (2 cap-hits); a larger cap might flip those
  outcomes (untested).
- Non-containerized execution (per-case temp cwd, 10 s case timeout,
  captured output) — lightweight by design; contest problems need no
  network.
- Single server configuration (basalt, both models loaded on separate
  GPUs); cached_tokens = 0 (single-shot generations, no shared prefix).
- pass@1 on private tests only; public-test behavior reported per-problem
  in `lcb_results.jsonl` (temp).
