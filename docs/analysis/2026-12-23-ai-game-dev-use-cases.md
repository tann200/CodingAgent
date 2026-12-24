# AI Game-Build Use Cases — "Hours to Playable" Research Note

**Date:** 2026-12-23
**Status:** Research only (user decision 2026-12-23). No design or implementation
changes made. The "game-capable deltas" in §7 are observations for a future
decision, **not** planned or implemented features. Related:
`2026-12-22-long-horizon-autonomy-plan.md` (Mode A/B design), and the still-open
plugin-ization review of the ticket system.

**Question investigated:** users on this project's low-VRAM local stack want to
close the gap between frontier-model "game in hours" claims and what is achievable
here. This note collects the primary-source evidence, the mechanics behind the
fast builds, the honest failure cases, and what the local-hardware picture looks
like.

---

## 1. Verified use cases (claims → evidence)

| Claim | Model / tool | Time | Evidence quality |
|---|---|---|---|
| **Deckroad** — endless runner × deckbuilder, 12 cards, daily challenge, procedural music, zero asset files | Claude (Apr 2026) | 3 h prompting | Live game on itch.io + dev post with full workflow ([itch.io/t/6213388](https://itch.io/t/6213388/deckroad-vibe-coded-with-claude-in-3-hours-runner-deckbuilding-with-zero-assets)) |
| **Neon Rain** — 3D anti-grav racer, 4 districts, music, SFX, 24 s trailer, published to Netlify, built unattended from a phone | Claude Opus 5.5 via Idea Maker AI (Nov 2026) | 2.5 h unattended | Live game + writeup including the full 1,651-word brief ([ideamaker.ai/en/blog/vibe-coding-game](https://ideamaker.ai/en/blog/vibe-coding-game)) |
| Simon Willison's 4 games (spot-the-difference from one prompt, *Battle Drones*, an RPG) | Claude Code (Oct 2026) | < 4 h own time each, "plus many more hours of Claude Code running on its own" | Quoted in the BizStack survey (§2) |
| *Battle Drones* shipped state: 12 major iterations | Claude Code | — | 321 agent commits (same survey) |
| iPhone word game by a non-programmer | Cursor + Xcode (May 2025) | 7 h first time → 90 min on redo | Live App Store app + writeup ([medium.com/@wolfe.maykut_19364](https://medium.com/@wolfe.maykut_19364/vibe-coding-how-i-built-an-ai-powered-iphone-game-in-just-7-hours-no-programming-required-457cbcf6ea66)) |
| Vertical shooter, 16 small deliveries, 12 passing tests | Claude | < 3 h | [r/aigamedev post](https://www.reddit.com/r/aigamedev/comments/1xhng0j/) — fetch-blocked, search snippet only |
| Voxel RTS, fully playable, from scratch | **Qwen3.8 27B, local** | a couple of days | [r/LocalLLM post](https://reddit.com/r/LocalLLM/comments/1w5baa2/rts_game_fully_built_with_qwen38_27b) — snippet only |
| Unity car-race demo | DeepSeek V4 Flash lead + **Qwen 3.6 A35B as vision subagent** (capture → see failure → targeted fix) | demo | [local-ai.cc/game-demos](https://local-ai.cc/game-demos) |
| Browser shooter with cutscenes, by a writer | ChatGPT ($20/mo) | ~10 days, ~$15 total | BizStack survey (§2) |
| **Counterpoint:** surf game, 5 versions in 3 days, then abandoned | Claude Code | 3 days | GitHub repo ([akdarrah/surfing](https://github.com/akdarrah/surfing)) + honest writeup ([akdarrah.com](https://akdarrah.com/posts/i-built-a-game-with-ai-and-gave-up-on-it)) |
| **Squirrel View** — 30 s procedural forest film, zero external assets (code-drawn meshes, hair curves, textures, synthesized audio; Blender Cycles path tracing) | Opus 5.6, one prompt, "10 h 40 m on MAX" (tokens unstated) | 10 h 40 m agent time + ~4 h render | [github.com/Zambrini/squirrel-view-opus-5-6](https://github.com/Zambrini/squirrel-view-opus-5-6) — README fetched 2026-12-23; single commit, process claims unverifiable from repo |
| **Dune II–inspired RTS** — Meng To (@MengTo) | **Opus 5.6**; Tripo3D for 3D models, Seedream for target/target images (user reports Seedream "extremely good at 3D", little steering needed) | 15 h wall-clock, **289m tokens** (user-shared, Threads 2026-12; thread fetch-blocked, secondary coverage only) | Social post; MengTo's pattern of long unattended frontier runs is corroborated by the 2D MMORPG (36 h, $2,175) and $10k-token three.js game reports |

Market context (same survey): Roblox reported ~500k users trying prompt-to-game
with 70k+ published; itch.io's new-game pages/day roughly doubled (3k→6k,
Aug–Oct 2026). The "hours" claims are reproducible patterns, not marketing fluff.

## 2. Primary sources

- BizStack, *AI Vibe Coding Games in 2026* —
  https://medium.com/cagris-biz-stack/ai-vibe-coding-games-in-2026-what-works-what-breaks-what-ships-7bff89a062bf
- AlterLab GameForge `game-vibe-code` SKILL.md (a public, production-shaped agent
  loop for games) —
  https://github.com/AlterLab-IEU/AlterLab_GameForge/blob/main/skills/workflows/game-vibe-code/SKILL.md
- ai-game.dev, *Local LLMs for Game Development 2026* —
  https://ai-game.dev/blog/local-llm-for-game-development
- Codex + Ollama local-model experiment —
  https://mrfuture.com/2026/10/codex-ollama-local-llms
- Failure-mode threads: r/aigamedev "Question for real game devs", HN
  https://news.ycombinator.com/item?id=48538729, r/vibecoding "vibe coding games
  is 10x harder than apps".

## 3. What makes "hours" builds possible

The pattern is consistent across every verified case; it is not "the model is
magic":

1. **Long, specific briefs beat one-liners.** Neon Rain's prompt was 1,651 words:
   game loop, quality bar (60 fps, <300 draw calls), *and* a working agreement —
   "Work on your own until it is finished. Do not stop to ask me questions; make
   sensible decisions, write them in JOB.md and keep going." Willison's starter:
   `Build a mobile-friendly three.js game where...`
2. **Human hours ≠ wall-clock hours.** Willison spent <4 h *of his own time* per
   game "plus many more hours of Claude Code running on its own". The agent runs
   unattended; the human spot-checks. This is structurally the same as the Mode A
   design in the autonomy plan.
3. **Self-verification loop.** Key art drawn first → every phase checked against a
   screenshot → `render_game_to_text()` state hooks → Playwright scenarios
   asserting full action chains. The agent proves its own work before the human
   looks. The GameForge skill encodes the same discipline: one feature per
   iteration with a pass/fail check, Playwright screenshots, commit at every green
   check, and "distrust 'all tests pass' without output".
4. **Constraints that fit model strengths.** Browser games (three.js/Phaser are
   heavily represented in training data), **zero external assets** — Deckroad drew
   everything with code (Phaser graphics API + Web Audio oscillators) because
   "when you can't use sprites, you lean into what code does well".
5. **Small iterations, always playable.** One feature per iteration, playable
   within the first hour, never broken longer than one iteration, commit at every
   green check.
6. **Division of labor: agent writes code, human judges fun.** Feel numbers live
   in a tuning file the human plays with; no script judges fun.

## 4. Where the claims are inflated

- **"Playable ≠ fun" is the single most repeated finding.** r/aigamedev: "vibe
  coded games always have atrocious GD"; HN: fun requires trial-and-error with
  actual humans in the loop.
- **The hours hide iteration.** Battle Drones = 321 commits. Wolfe's "7 hours"
  became ~17 in his own Type-A afterword. Akdarrah's conclusion: "Prompting is
  not the bottleneck anymore... The bottleneck was me." Taste/spec, not
  generation, is the constraint; "fun" and level design resist specification.
- **Long-session drift is real.** Quest bugs (character moved by another event),
  replay desync from cross-browser `Math.sin()` differences, silent breakage when
  pasting screenshots ("looked right, wrong event names").
- **The frontier-model advantage is partly harness, not just weights** — spec
  files, screenshot verification, fresh context per feature, commit-per-green.
- **Token burn is the real currency of long unattended runs.** The Dune II RTS
  report (15 h × 289m tokens ≈ 5.4k tokens/s sustained, aggregate incl. cache)
  shows what "15 hours unattended" costs at frontier scale. The same discipline
  on local hardware (quality-first, cost secondary per the 2026-12-23 decision)
  transfers structurally — fresh context per ticket, artifact-based judging,
  verify-before-done — but the per-token ceiling on a 35B-A3B local model means
  ticket granularity and verification receipts matter *more*, not less.

## 5. Local-hardware picture (relevant to this machine)

The gap between frontier claims and local stacks is smaller than the hype
suggests:

- A **local Qwen 27B** built a fully playable voxel RTS in a couple of days
  (r/LocalLLM; snippet-level evidence only).
- The Unity demo used **DeepSeek V4 Flash as lead + Qwen 3.6 A35B as a vision
  subagent** — the harness (capture → see failure → targeted fix) did the heavy
  lifting.
- Codex + Ollama (gpt-oss-20b) reported results "comparable" to cloud models for
  a small adventure game.
- What local models lose on raw reasoning, the winning workflows compensate for
  with: tight specs, small iterations, screenshot/state verification, and fresh
  context per feature.

## 5b. What 280m tokens is worth locally (user question, 2026-12-23)

Reference point: the frontier Dune II RTS example cost 289m tokens in 15 h of
server-side parallelism. The same budget on this rig (5070 Ti + 5060 Ti,
32 GB VRAM, qwen4-35b-a3b Q4) has a different shape:

- **Wall-clock is the binding constraint, not tokens — measured, not guessed.**
  Basalt `/metrics` (2026-12-23, NVFP4, 2 slots, int8 KV, MTP speculation):
  single-stream decode **~140–240 tok/s** (median ~177 over the last 12
  requests; best recorded 572 tok/s batched), dual-slot aggregate up to
  **~400–480 tok/s**, prefill 1.4–4.3k tok/s (best 10.9k) with
  **prefix-cache hit_rate 1.0** on recent traffic (216k prompt → 213k
  reused). Both GPUs saturated (93%/76% util, ~15/16 GB VRAM each) — no
  headroom for more parallelism. Cumulative: 20,247 requests, **2.30b prompt
  tokens served, 96.8% cache-reused**, ~42 h decode time — the rig has
  already generated ~25m output tokens lifetime, so a 280m budget is ≈ 11×
  its entire history. 280m output tokens ≈ **18–23 days single-stream,
  ~8–12 days with 2-slot parallel tickets** (measurements taken while the
  server was hot — queue depth 8, GPU0 93%; dedicated runs sit at the top of
  the ranges).
- **Token-per-work estimates with proper workflows:** a scoped ticket (one
  feature + tests + verify receipt, fresh context) costs 30k–150k tokens
  including retries. 35B-class models burn a **2–4× waste factor** vs frontier
  on hard reasoning; the mitigation is structural (small tickets,
  deterministic verify, artifact judging), not budget. 280m ≈
  **1,500–3,000 verified tickets**.
- **Achievable menu:** a polished three.js/Phaser game is ~50–150 tickets
  ≈ 10–30m tokens even with the waste factor. A Dune-II-inspired **2D** RTS
  (base building, unit control, fog, economy — well-represented logic) is
  plausibly 20–50m; 280m is ~10× that headroom (deeper game, or game +
  tooling + polish loops).
- **Honest gap:** no local Seedream/Tripo-quality 3D asset generation.
  Routes: hosted asset APIs called as agent *tools* (fits the plugin design),
  or code-drawn/pixel assets (Deckroad pattern, strong for 35B models).
  "Fun" still requires human playtesting; frontier-grade single-shot reasoning
  on hard algorithmic work remains out of reach.
- **Wall-clock lever:** prefix-cache affinity (static prompt boundary, fresh
  subprocess per ticket) is what keeps prefill cost down and makes the run
  affordable in wall-clock terms.

## 6. Convergence with the existing Mode A design

The autonomy plan (`2026-12-22-long-horizon-autonomy-plan.md`) independently
converged on the same patterns the field validated:

| Field pattern | Existing design |
|---|---|
| Spec before code, pass/fail done-criteria | Tickets with `acceptance_criteria` + `verify` |
| Fresh session per feature (avoids context rot) | One fresh headless subprocess per ticket |
| "Continuity lives in files, not memory" (`progress.md` handoff) | Goal sidecar + artifact-based judging |
| After 2 failed corrections: fresh context + smaller prompt | Retry budget with rejection details |
| Interview → spec → critique → build | Conditional interview → design doc → risk gate |
| Never raise the ceiling; split monoliths | LOC ratchets |

## 7. Game-specific deltas if this direction is ever pursued (NOT implemented)

These are observations from the research, recorded for a future decision:

1. **Visual verification receipts** — today `verify` is command-based only; games
   need run → capture frames → vision-check against the brief (the
   DeepSeek+Qwen pattern).
2. **A game-goal template** — hook sentence, core verb, done-criteria, build
   order, "don't stop to ask questions" contract (the 1,651-word brief
   structure).
3. **"Always playable" invariant** — the build must run after every ticket, not
   just at the end.
4. **Feel/tuning boundary** — numeric constants in a file the human plays with;
   the agent proposes ranges, never guesses final feel blind.
5. **Plugin/skill fit** — a game-building *workflow* is plugin/skill material;
   the *principles* (spec-first, verify-before-done, small iterations) stay core
   at macro and micro scale. This connects to the open plugin-ization review of
   the ticket system.

## 8. Open questions

- Whether to prove the patterns on local hardware first (a small game goal
  through `ticket-loop` on basalt) after the pending E2E fixes (driver encoding,
  lenient-parse tests) land — deliberately not started per the 2026-12-23
  research-only decision.
- How the plugin-ization outcome (ticket system as opt-in plugin) changes the
  packaging of a game workflow plugin.
- Splitting hybrid ticket auto-add (auto-add during run vs post-plan proposal)
  remains undecided.
