# CodingAgent vs OpenCode — Tooling Strengths & Gaps Analysis

**Date:** 2026-12-25
**Basis:** two source-verified catalogues compiled the same day —
[CodingAgent tool catalog](2026-12-25-codingagent-tool-catalog.md) (25 registered built-ins, at commit `722738e`) and
[OpenCode tool catalog](2026-12-25-opencode-tool-catalog.md) (48 static built-ins + 36 `browser.*` + dynamic MCP tools, at clone commit `b5c86a1a`) — plus the real-world best-practice sources listed in §8.
Citations below use the catalog documents' internal references (`CA §/O#`, `OC §/7.#`) plus direct file:line where quoted.

---

## 1. Snapshot comparison

| Dimension | CodingAgent | OpenCode |
|---|---|---|
| Built-in tool count | 25 (+ MCP/plugin tools, tier toolsets 10/14/18) | 48 static + 36 `browser.*` (hidden by default) + dynamic MCP |
| Execution model | Single chokepoint: `Orchestrator.execute_tool()` → ~14-stage `tool_execution_pipeline` for every model call (CA §3) | Per-tool plugins + `Permission.assert` pipeline; optional Code Mode `execute` runtime (OC §1, §5.7) |
| Permission model | `PermissionKind` + `TOOL_PERMISSIONS` levels (`read_only < workspace_write < danger < prompt < allow`) + config glob rules, last-match-wins, corrupt-config→DENY (CA §6.2) | V2 ordered `{action, resource, effect}` rules, deny>ask>allow lattice, **default ask**, saved approvals ("Allow always"), org/managed policy that repo config cannot disable (OC §5) |
| OS sandbox | bwrap / macOS SBPL (runtime-probed) / Win32 Job Object; **fail-closed** unenforced opt-out; `sandbox_enforced` receipts (CA §6.3) | None at OS level — containment is permission-based + Code Mode runtime confinement (OC §5.7) |
| Prompt-injection defense | Sanitizer flag → forced approval gates on lethal-trifecta tools; nonce-fenced untrusted envelopes (web, skills, MCP descriptions) (CA §6.4) | Thin in core: browser output marked untrusted, goal objectives enveloped, system-update wrappers XML-escaped; **core tool results unmarked** (OC 7.5) |
| Secret redaction | Systemic: `redaction.py` applied to events, traces, results, bash output, git output, file reads, error paths (CA §6.5) | Rules-based `.env` read-ask default; no systemic result redaction found (OC 7.9) |
| Rollback | `RollbackManager` checksummed snapshots; preimage-capture failure **blocks the write** (CA §6.6) | Diff previews on file writes; no tool-level rollback manager found (not exhaustively searched — see §8 limitations) |
| Wire session attribution | WS-1 (`722738e`): `cas_` token, `X-Session-Id` header always + `session_id` body field gated per entry, fail-closed | Six headers per request (`x-opencode-session-id`, `x-opencode-parent-session-id`, `x-session-affinity`, `X-Session-Id`, `x-parent-session-id`, `x-opencode-session`) + provider-level `affinity` field; **lineage**: affinity = `parentID ?? fork.source ?? id` |
| Audit trail | `permission_audit.jsonl` (args never logged) + execution trace + typed event bus (CA §6.5) | Session store + SQLite permission table; broader audit surface not catalogued |

---

## 2. Axis-by-axis analysis

### 2.1 Tool inventory & discovery

- **CodingAgent:** 25 tools, auto-discovered from `src/tools/` with fail-closed import errors (CA §1). Sessions see tier toolsets (`compact-flat` 10 / `standard-flat` 14 / `frontier-flat` 18); `git_commit`/`git_stash`/`git_restore`/`security_scan` are unlocked on demand via `load_tool_group` — "zero idle schema cost" (`src/tools/tool_group_tools.py:1-6`).
- **OpenCode:** 48 static tools, but the *effective* surface is model- and mode-aware: GPT-5+ gets `patch` instead of `edit`/`write`; `glob`/`grep` hidden under full Code Mode; `websearch` hidden without a provider; `subagent` hidden at depth (OC §1.4-1.5, `tool/model-policy.ts:10-26`).
- **Best practice:** OWASP LLM03:2026 (Excessive Agency) recommends least-agency — minimum tool+permission scope per task.
- **Verdict:** CodingAgent's tier toolsets + on-demand unlocking are the stronger *default-scope* story (smaller idle schema surface). OpenCode's model-aware hiding is a distinct, complementary idea worth noting: it tailors the surface to the model's demonstrated capabilities rather than to the session tier.

### 2.2 Model-facing instructions & schema hygiene

- **CodingAgent:** descriptions are short and often thin — `bash`: "Execute a shell command and return its output."; `grep`: "Regex search in the specified path." (CA §4). Schemas are strict: typed params, `additionalProperties: false`, internal params skipped, dynamic enums, undeclared-field rejection (CA §6.1).
- **OpenCode:** descriptions are long, behavior-rich contracts — `shell` documents timeout→background semantics, truncation behavior, the `OPENCODE_SESSION_ID` env var, and per-mode variants (OC §3.7); `subagent` documents the notification protocol and anti-polling rules (OC §3.12); descriptions adapt per mode (read's Code Mode variant, OC §3.1).
- **Verdict:** OpenCode's instruction quality is materially higher — it pre-empts misuse patterns in the description itself. CodingAgent's strict schemas compensate partially, but several descriptions (`grep`, `git_read`, `load_tool_group`) under-specify return shapes and failure semantics. Low-risk, high-leverage improvement area.

### 2.3 Permission & approval model

- **CodingAgent:** five levels with alias-normalized lookup (deny rules can't be evaded via `shell`/`edit`/`ls` aliases — CA §3 step 0); `danger`/`prompt` → interactive approval with 120 s timeout, denial on timeout (fail-closed); autonomous mode suppresses prompts **only** for an explicit operator allowlist, and bash requires an *exact canonicalized command* entry — wildcards rejected (CA §6.2). Corrupt permission config fails closed to DENY.
- **OpenCode:** default **ask** (no match → ask, `permission/policy.ts:162`); deny>ask>allow lattice; unknown agents get deny-all; unattended sessions convert asks into denials (`permission.ts:322-329`); "Allow always" saves *parsed* patterns (shell scanner derives `git push *`-granular prefixes, OC §5.5-5.6); org/managed policy layer that repository config cannot remove (`plugin/internal.ts:300-302`).
- **Best practice:** Anthropic's reported experience (via Vstorm 2026 summary — secondary sourcing): developers approved ~93% of permission prompts; after sandboxing the tool, prompts fell 84%. Approval fatigue makes ask-gating a weak standalone control; confinement + narrowly-scoped, savable approvals is the durable pattern.
- **Verdict:** both are fail-closed and both fight approval fatigue, differently: CodingAgent via operator allowlists + exact-command bash approvals; OpenCode via parsed save-patterns + a sound lattice. OpenCode's *shell parsing* yields finer-grained "always" decisions than CodingAgent's exact-command entries (which force re-approval for every command variant). CodingAgent's OS sandbox is the stronger confinement half of the Anthropic pattern — OpenCode has no OS-level confinement at all.

### 2.4 Sandboxing & isolation

- **CodingAgent:** real OS enforcement where available (Linux bwrap with `--unshare-net`, macOS SBPL runtime-probed, Windows Win32 Job Object); unenforced execution requires explicit `CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1` and is impossible under autonomous/`SANDBOX_REQUIRE_ENFORCEMENT`; receipts are honest — Windows background tasks report `sandbox_enforced: False` (CA §6.3, O3/O4).
- **Known CodingAgent gap (O4):** the Windows Job Object path gives process-tree cleanup, UI isolation, private TEMP — but **no FS/network enforcement** (`src/tools/_bash_exec.py:227-229`). On the platform many users run, `bash` isolation is weaker than the receipt implies (the receipt is honest about it).
- **OpenCode:** no OS sandbox; containment = permission policy + Code Mode runtime (no imports/direct fs/timers outside full mode; Bun APIs still policy-routed — OC §5.7, 7.7).
- **Verdict:** CodingAgent is ahead on the confinement axis (fail-closed + honest receipts), with the Windows FS/network gap as the one material weakness. The Anthropic data point (§2.3) says confinement beats approval volume — this axis matters more than any single approval rule.

### 2.5 Prompt-injection defense

- **CodingAgent:** defense in depth — `sanitize_tool_result` sets `_prompt_injection_detected`; recent detections force approval gates on the lethal-trifecta mutating set (bounded, TTL'd, fail-closed); web/skill/MCP content is nonce-fenced in untrusted envelopes with escaped closers (CA §6.4, O10).
- **OpenCode:** core tool results (file reads, websearch hits, MCP resources, shell output) are **not** wrapped or injection-scanned; only browser output, goal objectives, and system-update wrappers carry markings (OC 7.5). Defense rests on permissions + model judgment.
- **Best practice:** OWASP Agentic Top 10 2026 ASI01 (Prompt Injection) and ASI02 (Tool Misuse and Exploitation — "misusing legitimate tools through unsafe chaining, ambiguous instructions, or manipulated tool results"); ASI08 (Cascading Failures). CSA Agentic MCP guide: indirect injection via tool results is a primary vector.
- **Verdict:** this is CodingAgent's clearest comparative strength. OpenCode's core-injection surface is the gap an ASI02-style chaining attack would exploit first; CodingAgent's envelope+watch coupling (detection → forced gate) is exactly the "detections with teeth" pattern the CSA guidance recommends.

### 2.6 Output controls & recovery

- **CodingAgent:** `RESULT_MAX_CHARS = 8_000` base with per-tier caps up to 48k; bash caps (16 384 stdout / 6 000 stderr chars); `read_tool_output` handle store (32 entries, 4 MiB, 512 KiB/entry) is the recovery path for truncated output (CA §3, §4.10).
- **OpenCode:** page caps (read: 2 000 lines/50 KiB, 2 000-char oversized-line excerpts); shell large results spill to a file with truncated preview; `ToolOutput` budget with 7-day retention (OC §3.1, §3.7).
- **Verdict:** comparable maturity; both distinguish "truncated" from "complete" and provide recovery. CodingAgent's per-tier caps are a nice fit for small-model contexts; OpenCode's spill-to-file is friendlier for very large outputs.

### 2.7 Audit & observability

- **CodingAgent:** permission audit JSONL (decision+reason, args deliberately never logged), execution trace with redacted args, typed event bus, session store persistence — all redaction-filtered (CA §6.5).
- **OpenCode:** session message store + SQLite permission table + saved-approval provenance; a comparable structured audit trail was not catalogued (out of scope).
- **Verdict:** CodingAgent's redaction-first audit design is stronger for secret hygiene (CSA inventory guidance; AGENTS.md security rules). OpenCode's per-request wire headers (§2.8) are stronger for *external* attribution.

### 2.8 Session identity & routing ("is routing code-level or practice?")

- **Practice (evidence):** coding agents do not route — gateways/servers do, and they consume wire-visible session ids. llmgateway.io sticky routing recognizes `session-id` header, `x-session-affinity` header, `prompt_cache_key` body field, `user` body field (in that order); OpenRouter uses a body `session_id` *directly* as the sticky routing key. OpenCode issue #73420 documents the inverse failure: openai-compatible gateways lose prompt-cache affinity when the body field isn't emitted.
- **OpenCode:** six headers on every model request + a provider-level `affinity` field for AI-SDK cache routing; the distinctive part is **lineage**: `affinity = parentID ?? fork?.sessionID ?? id` (`packages/core/src/session/affinity.ts`) — child and forked sessions keep the parent's cache group warm. IDs are `ses_` + 26-char base62 time-ordered (`packages/schema/src/session-id.ts`).
- **CodingAgent (WS-1, `722738e`):** `cas_`-prefixed token derived per-turn from `orch._current_task_id`; `X-Session-Id` header always when a token exists (OpenCode-proven channel, safe for strict providers); `session_id` body field gated per entry and fail-closed (Basalt opted in; live-verified: the token was retained verbatim in Basalt's monitor). Sticky per session, isolated per instance, no globals.
- **Verdict:** WS-1 closes the *visibility* gap (every agent-message path is now attributable on the wire; the only non-attributed traffic is background distillation, which has no session by definition). The remaining conceptual gap is *lineage*: OpenCode's parent/fork affinity grouping has no CodingAgent analog (delegates share `_current_task_id` within one orchestrator, which approximates it). Lineage only matters when a multi-backend proxy or cache-sensitive provider sits in front — today Basalt is a single server that manages its own slots. If a gateway is ever introduced, `x-session-affinity` is a one-line addition in `wire_session.py`.

### 2.9 Extensibility & supply chain

- **CodingAgent:** MCP tools (origin-tracked, can't overwrite builtins, descriptions envelope-escaped + truncated to 500 chars, default level `prompt`), plugin tools (capped at 50), skills with nonce-fenced envelopes; SSRF validator family shared with outbound MCP (CA §1, §6.4).
- **OpenCode:** MCP tools get **one blanket decision each** — action `<server>_<tool>`, resource `"*"`, `save "*"` (OC §4.7, 7.10): "always" approves all future calls regardless of input, so a server that changes tool behavior (CSA "rug pull") keeps its approval. No description escaping/truncation equivalent was catalogued.
- **Verdict:** CodingAgent's MCP hygiene (escaping, truncation, prompt-level default, URL validation) is stronger against tool-poisoning/rug-pull vectors; OpenCode counters with the org/managed policy layer (repo config can't disable enforcement). Both leave per-argument MCP granularity on the table — an industry-wide gap, not a differentiator.

### 2.10 Recovery & failure honesty

- **CodingAgent:** `RollbackManager` with checksummed snapshots; preimage-capture failure blocks the write (`rollback_preimage_unavailable`); timeout results distinguish `tool.timeout` from `tool.outcome_unknown` with explicit "do NOT re-run blindly" guidance; idempotency is an allowlist so new tools default to non-idempotent; `lsp_rename` has an honest-failure-receipt contract (CA §3.13, §6.6, O7).
- **OpenCode:** diff previews on file writes; reject-with-message returns `CorrectedError` so the model can self-correct (OC §5.6); structured tool errors. No tool-level rollback manager was found.
- **Verdict:** CodingAgent is ahead — revertibility-by-construction plus the outcome-unknown contract addresses ASI08-style cascading failures (a timed-out mutating tool silently re-run is exactly that failure mode).

---

## 3. CodingAgent gap list (ranked, with suggested remediations)

| # | Gap | Severity | Evidence | Suggested remediation |
|---|---|---|---|---|
| G1 | Windows sandbox is process-tree-only (no FS/network enforcement) | Medium-High | CA O4 (`_bash_exec.py:227-229`) | Keep honest receipts; evaluate WSL2-bwrap-as-default or a restricted-token/AppContainer backend; document the platform caveat in README security section |
| G2 | `git_commit(add_all=True)` stages internal `.codingAgent/` artifacts | Medium | CA O6; eval F2 (`git_tools.py:184-196`) | Exclude the agent context dir from the `add_all` pre-scan/stage set (secret refusal already exists; extend to internal artifacts) |
| G3 | Permission-table drift: `security_scan`, `check_background_task` lack `TOOL_PERMISSIONS` entries → silent `workspace_write` default | Low | CA O5 (`tools_config.py:44-45,118-132`) | Add explicit entries + a contract test that every registered tool has a level entry (the Kind↔Level tables should not be able to diverge silently) |
| G4 | No session lineage/affinity semantics beyond shared task id | Low-Medium | §2.8; OC `affinity.ts` | Only actionable if a gateway/multi-backend appears; then add `x-session-affinity` (parent-task grouping) in `wire_session.py` |
| G5 | Thin tool descriptions on several tools (`grep`, `git_read`, `load_tool_group`, …) | Low | CA §4 vs OC §3 instruction quality | Borrow OpenCode's behavior-contract style: document return shape, failure modes, and truncation semantics in the description |
| G6 | `web_search` relies on deprecated `duckduckgo_search` path | Low | CA §4.23; eval F5 | Monitor; the HTML fallback already exists |
| G7 | Hygiene: dead `WORKDIR_SAFE_TOOLS` constant; `apply_patch`→legacy `edit_file` dual naming | Low | CA O8/O9 | Remove or re-wire the dead constant; add a doc note on the `edit_file` alias duality |

**Backlog mapping** (TASKLIST §Tooling gap tasks (TG), added 2026-12-25):
G1 → DP-11 (existing, blocked on hosts/policy decision — the catalogue analysis
confirms the gap, no duplicate card); G2 → TG-1; G3 → TG-2; G5 → TG-3;
G6 → TG-7 (monitor); G7 → TG-6; G4 deferred until a gateway/proxy exists.
OpenCode-strength adoptions: behavior-rich descriptions → TG-3; explicit-action
carve-out + unattended-receipt clarity → TG-4; shell-parsed saved approvals →
TG-5. Owner decision (2026-12-25): with medium-class models token conservation
is no longer the dominant constraint, but adoptions stay token-conservative.

## 4. CodingAgent strengths to preserve (comparative)

1. **Single chokepoint pipeline** with ~14 ordered fail-closed stages and alias normalization before policy (CA O1) — OpenCode's per-tool assert model has no equivalent universal stage list, and its opt-in asserts leave several tools ungated at call time (OC 7.4).
2. **Uniform 7-step pre-write contract** + hardlink-laundering/dangling-symlink defenses (CA O2).
3. **Fail-closed OS sandbox with honest receipts** (CA O3) — OpenCode has no OS-level confinement.
4. **Systemic redaction** across events/traces/results/outputs (CA §6.5).
5. **Nonce-fenced untrusted envelopes + injection watch with teeth** (CA O10) — the ASI01/ASI02 answer OpenCode's core lacks (OC 7.5).
6. **Rollback-by-construction + outcome_unknown contract** (CA §6.6, O7) — the ASI08 answer.
7. **Tier toolsets with on-demand group unlocking** — smallest idle schema surface.

## 5. OpenCode strengths worth adopting (candidate list, not commitments)

Owner decision (2026-12-25): adopt these strengths token-conservingly — with
medium-class models (e.g. qwen4-35b-a3b on Basalt) token conservation is no
longer the dominant constraint, but the adoptions stay compact: behavior
contracts as one-liners rather than prose, dependency hiding instead of richer
schemas, reuse of existing analysis for approval granularity. Backlog:
TG-3/TG-4/TG-5 (TASKLIST §Tooling gap tasks).

1. **Behavior-rich tool descriptions** (§2.2) — cheapest user-visible quality win.
2. **Shell parsing for granular saved approvals** (`git push *` instead of exact-command entries) — directly addresses approval fatigue (Anthropic 93%→84% data point).
3. **Explicit-action carve-out**: high-impact actions require an allow rule that *names* them; blanket allow cannot grant (OC 7.3, `policy.ts:84-90`) — applicable to CodingAgent's `git_commit`/`security` group unlocking.
4. **Unattended→deny**: asks with nobody present become denials (OC §5.4 step 9). CodingAgent already matches these semantics through three mechanisms — autonomous mode suppresses prompts only for explicit allowlist entries (empty allowlist = fail-closed denial), `ask_user` returns a structured error in autonomous/headless mode, and the interactive gate's 120 s timeout denies by default (CA §6.2). The adoption delta is receipt clarity: OpenCode's denial message names the cause ("nobody is present to give it") so the model adapts instead of retrying — folded into TG-4. Update (owner decision, 2026-12-25): the escape hatch for long unattended runs is TG-8's explicit permissive opt-in (`--autonomous-permissive` / `CODINGAGENT_AUTONOMOUS_PERMISSIVE` / TUI autonomy switches) — implemented; denial remains the fail-closed default, the opt-in is operator-settable only, and all command-safety layers stay intact.
5. **Model-aware tool surface** (OC 7.8) — tailor tools to model capabilities, not just session tier.
6. **Sound whole-action hiding**: hide a tool only when denial is *guaranteed* for all resources (OC §5.9) — avoids silent capability loss from narrow deny rules.
7. **Session lineage affinity** (§2.8) — contingent on a gateway existing.

## 6. Where OpenCode is weaker (context for the comparison)

- Core prompt-injection surface unmarked/unscanned (OC 7.5) — ASI01/ASI02 exposure.
- Per-tool asserts opt-in; `cd`, `cancel`, `classify`, several `opencode.*`/`automation.*` tools never call `permission.assert`, so narrow deny rules aren't enforced at call time (OC 7.4).
- MCP blanket decisions + `save "*"` — rug-pull exposure (OC 7.10; CSA guidance).
- `.env` protection is rules-based only; a stacked blanket-allow session permission removes the ask; shell/Code Mode `.env` handling unverified (OC 7.9).
- Documentation drift: official docs describe a `webfetch` tool that no longer exists in source (OC 7.1) — a reminder that catalogue docs must be re-verified against code, per this repo's AGENTS.md documentation rules.

## 7. Session/routing conclusion (answers the standing question)

Routing is **not** done in the coding agent's code — it is gateway/server-level practice driven by wire-visible session ids (llmgateway.io, OpenRouter, OpenAI `prompt_cache_key`). The agent's job is to send a stable, attributable id on every request. CodingAgent now does exactly that (WS-1: header always, body field gated per entry, live-verified against Basalt); OpenCode does the same plus lineage-based cache grouping. For a single-server setup like Basalt, attribution is the whole win; affinity semantics become relevant only when a proxy or multi-backend routing enters the picture.

## 8. Method & limitations

- Both catalogues were compiled read-only from source on 2026-12-25; every claim carries a `path:line` citation in the source documents. OpenCode was inspected as a shallow clone (single squashed commit `b5c86a1a`) — historical claims (e.g. the `webfetch` removal commit) are unverifiable there.
- OpenCode catalogue §8 lists its own unverified items (patch grammar text, shell `.env` handling, ripgrep constants, compaction-agent runtime permissions); this analysis does not assert beyond them.
- The Anthropic 93%/84% sandbox statistic is secondary sourcing (Vstorm 2026 summary of Anthropic's reported experience) — treat as directional, not exact.
- Research sources fetched 2026-12-25: OWASP GenAI Security Project (Agentic Top 10 2026 — ASI01/ASI02/ASI08; LLM Top 10 2026 — LLM03 Excessive Agency), Cloud Security Alliance Agentic MCP Security Best Practices v1, OpenCode official docs (tools/permissions, V2), llmgateway.io sessions/routing docs, OpenRouter prompt-caching guide, opencode issue #73420.
- CodingAgent evaluation history referenced: `docs/measurements/2026-12-22-basalt-tool-evaluation.md` (findings F1-F5) and the WS-1 commit `722738e`.
