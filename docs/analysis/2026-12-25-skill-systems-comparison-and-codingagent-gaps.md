# Skill-Systems Comparison & CodingAgent Skill Gaps (2026-12-25)

Companion to `2026-12-25-token-cost-cache-stability-and-harness-comparison.md`.
Method: three parallel research streams — local source exploration of
CodingAgent (`agent_brain_loading.py`, `skill_tools.py`, `context_builder.py`,
`static_prompt_parts.py`, `frontier_turn_helpers.py`, CLI `skill_cmd.py`) and
OpenCode (local checkout, `packages/core/src/skill*.ts`, `config/plugin/skill*.ts`,
`permission/policy.ts`), plus remote source-level verification of pi, oh-my-pi,
haze, LocalHarness, SmallCode (and the smolcode sibling) and Coze via raw
repo/docs fetches. Claims below are source-level unless marked README/docs-level.

## 1. Comparison matrix

| | CodingAgent | OpenCode | pi | oh-my-pi | haze | LocalHarness | SmallCode |
|---|---|---|---|---|---|---|---|
| **Format** | `<name>/SKILL.md` bundle or flat `<name>.md`; frontmatter parsed: name, description only | `SKILL.md` dir (Claude-compatible) + top-level `.md`; frontmatter name/description/metadata/autoinvoke | Agent-Skills-spec dir; name ≤64 ch, description ≤1024 ch | `SKILL.md` one-level layout; provider-dependent strictness; managed ≤64,000 B | `SKILL.md` + YAML frontmatter (name/description required); body = instructions, never executes code | Agent-Skills-spec dir | flat `.md` + `trigger`/`keywords` frontmatter |
| **Discovery** | project `.codingagent/skills`, `.agents/skills`, `.claude/skills` → user `~/.codingagent/skills` → bundled (precedence: project wins) | config roots `<root>/skill[s]`, `.claude/skills`, `.agents/skills`, config paths/URLs, MCP, plugins; BFS depth ≤6 | `~/.pi/agent/skills`, `.pi/skills`, `~/.agents/skills`, `.agents/skills` (ancestor walk) | 9 priority providers (.omp 100 → managed 5), custom dirs, plugins, Skillshare lockfile | `~/.haze/skills` + `<cwd>/.haze/skills` + plugins; project wins collisions with visible shadow notice | project `.localharness/skills` + `.agents/skills` → `~/.localharness/skills` → bundled (names unclaimable) → external plugins | `.smallcode/skills` → `~/.config/smallcode/skills` → bundled |
| **Model exposure** | `<available_skills>` compact catalog in static prefix + `load_skill` tool (dynamic name enum) | `skill` tool + catalog in prompt instructions; `<skill_content>` for user-invoked | XML `<available_skills>` in system prompt; model reads the file itself; `/skill:name` | prompt catalog + `skill://` URIs in every FS tool + `/skill:name`; subagent allowlists | single `skill` catalog tool (≤40 entries × 200 chars) + `/<name>` commands | one line per skill + `skill` tool + `/<name>`; embedding cue w/ memory plugin | `/skill use` inject; `auto`/`match` keyword triggers |
| **Default enforcement** | phase card (engineering-lifecycle) injects stage guidance; SE/QE skills are catalog-only | built-in `opencode`/`report` skills; model-family prompt overrides | none bundled | `autoloadSkills` frontmatter (opt-in) | plugin skills labeled third-party; `/skills` wizard | bundled setup skill; protected paths | 6 bundled dev-methodology skills (brainstorming, debugging, tdd, …); `trigger: auto` always injected |
| **Custom-add flow** | drop file in scope dir; CLI `skill list/show/export/validate` | drop folder; file watcher hot-reloads (100 ms debounce) | hand-author | `manage_skill` tool + `learn`→promote pipeline (default off); `/skills learned` | `/skills` wizard, model-generated with deterministic fallback | `/skill-creator`, one approval per file | `/skill add` interactive |
| **External-skill trust** | project scope: nonce-fenced `<project_skill>` envelope + symlink confinement + redaction + catalog escaping; user/bundled: redaction only | config-based: managed policy `skill.use` deny; MCP skills labeled untrusted + version-pinned approvals + digest verification; default-`ask` permission on invoke | human-review warning only; invalid skills warn, not block | repo-trust model; `manualSkills` hide; provenance frontmatter for managed; symlink/hardlink checks | **mechanical**: untrusted envelope (project + plugin kits) + variant-tolerant tag escaping + real-path confinement + secret-path policy + bounded loading + receipt-listed plugin ownership | fenced as "project's own text" ("a marker, not a sandbox"); skills dirs are protected paths in the approval gate; named gaps documented | none |
| **Size limits** | **none** (whole-file read) | instructions ≤512 KiB; skill scan depth ≤6; no SKILL.md body cap; tool samples ≤10 supporting files | name/desc caps only | managed SKILL.md ≤64,000 B | SKILL.md ≤256 KB; refs ≤50 KB each, ≤20 refs, ≤200 KB aggregate; catalog ≤40×200 | 200 KiB frontmatter check (only bound) | none found |

Coze is orthogonal (workflow platform: plugins/workflows/resources, no
Agent-Skills concept — README-level). Note: the famous multi-format tolerant
tool-call extractor belongs to **smolcode** (seanpoyner, LiteForge), not
bmaltais/smallcode; SmallCode's skill system is the flat-file one above.

## 2. CodingAgent today (verified)

**Strengths — already best-in-class in places:**
- Five discovery scopes with project-wins precedence and case-variant dedup
  (`agent_brain_loading.py:177-233`); two file layouts supported.
- Progressive disclosure done right: compact catalog (~15 tok/skill) in the
  static prefix + `load_skill` tool with a dynamic name enum; small tiers
  collapse bundled skills to one line (`context_builder.py:543-545`).
- Real trust machinery for project skills: nonce-fenced `<project_skill>`
  envelope with forged-closer escaping, symlink confinement via `safe_resolve`,
  secret redaction at discovery and read, catalog name/description escaping
  (M-H3), `sanitize_prompt_text` on injected bodies
  (`agent_brain_loading.py:253-264`, `untrusted_envelopes.py`,
  `static_prompt_parts.py:364-373`).
- User ergonomics: TUI `/skills`, `/<skill-name> <request>` invocation,
  palette listing; CLI `skill list/show/export/validate`; export to
  `.claude`/`.cursor`/`.agensi` layouts.
- 19 built-in skills incl. a strong SE/QE set: engineering-lifecycle,
  quality-engineering, polyglot-verify, security-testing, write_tests,
  atomic-edit-rollback, tool-authoring-safety, git-safe-review, code_review,
  debug_checklist, refactor, dry, stuck, context_hygiene, explore_codebase,
  ci_failure_triage, runtime_incident, security_review, agent-runner-workflow.

**Verified gaps (with the field contrast):**
1. **No size bounds** — `read_skill_content` reads the whole file
   (`agent_brain_loading.py:255`); a malicious 50 MB SKILL.md is fully read,
   redacted, and injected. Haze caps at 256 KB with per-reference and
   aggregate budgets and fails loudly (CI-04); OpenCode caps instructions at
   512 KiB; oh-my-pi caps managed skills at 64 KB.
2. **Trust asymmetry** — only `provenance == "project"` gets the envelope
   (`agent_brain_loading.py:258`); user-scope (`~/.codingagent`) skills are
   redacted but unenveloped. Haze's rule is the right one: third-party
   content stays third-party *even when installed globally* (plugin kits).
3. **Frontmatter is name/description only** — `triggers`, `roles`, `author`,
   `tags`, `compatibility`, `version` in bundled files are silently ignored;
   no auto-injection path (SmallCode's `trigger: auto|match` + keywords;
   oh-my-pi's `autoloadSkills` with provenance-only template).
4. **No enable/disable, no catalog bound** — every discovered skill always
   enters the catalog; haze has settings-based enable/disable
   (`skillSettings.ts`), a 40-entry × 200-char catalog cap justified by
   per-request schema travel, and a visible shadow notice on collisions.
5. **No external-source sandbox** — any directory in the 5 scopes is
   trusted-as-project; no allowlist/signature/receipt (haze's receipt-listed
   plugin ownership; OpenCode's managed policy `skill.use` deny + digest-
   verified MCP skills with version-pinned approvals).
6. **No skill-specific audit events** — `load_skill` rides the generic tool
   pipeline audit only; provenance of what was loaded into context is not
   traceable per run.
7. **`active_skills` is dead in production** — hardcoded `[]` on every live
   path (`frontier_turn_helpers.py:97`, `init_cmd.py:243`); the always-on
   injection machinery exists (sanitized, cached) but nothing fills it. This
   is the hook a default-enforcement design would use.
8. **Rough edges** — F4: workspace-scope `load_skill` depends on the
   active-orchestrator binding (`skill_tools.py:37-48`); without it project
   skills are silently invisible (measured 2026-12-22). No authoring doc.

## 3. Mapping to the owner aspirations

**A. "Best software engineering and quality engineering skills enforced by
default."** CA's SE/QE skills exist but are catalog-only: the model decides
whether to `load_skill`. The enforcement that *does* exist is structural —
the graph's quality gates (validation authority, completion contract, phase
card from engineering-lifecycle) — which no harness in the field matches.
The gap is the middle: for small models (the catalog collapses to one line,
and 9B-class models under-use catalog tools), the *guidance* of the critical
skills should reach the prompt without a model decision. Options (decision
needed, TG-27): (a) widen the phase card to embed the 3–5 critical rules of
`write_tests`/`polyglot-verify`/`atomic-edit-rollback` per engineering stage;
(b) auto-load a pinned critical set into `active_skills` at run start for
SMALL/MEDIUM tiers (the dead parameter is exactly this hook, sanitized);
(c) status quo + TG-13 forgiveness. Constraint: the SMALL-tier prompt ceiling
ratchet (TG-23, 977 tok) must stay green — budget the added text or raise
the ratchet deliberately in the same change.

**B. "Custom skills should be easy to add."** Mostly true today (drop-in +
CLI validate/export). Field-best additions worth borrowing: authoring doc
(page missing), a create-with-approval helper (LocalHarness `/skill-creator`
one-approval-per-file; haze model-generated wizard with deterministic
fallback), trigger/keyword frontmatter for opt-in auto-injection (SmallCode),
and the F4 binding fix so project skills are never silently invisible.

**C. "Trust sandboxes for external skills to avoid malicious skill adding."**
CA's project envelope is already mechanically strong (haze-comparable
escaping + confinement). The missing layers, in priority order: size bounds
+ bounded loading (TG-24); user-scope envelope parity (TG-25); enable/disable
+ catalog cap + shadow notices (TG-26); optional external-source allowlist
with provenance receipts (TG-30, the haze/OC pattern — deliberately opt-in
because CA has no package manager to hang receipts on yet).

## 4. Filed improvement points

TG-24…TG-30 rows in `docs/TASKLIST.md`, each with named-test acceptance.
Dependencies: TG-27 interacts with TG-13 and the TG-23 ceiling ratchet;
TG-28 depends on TG-26 (enable/disable must exist before auto-injection can
be gated per skill); TG-30 is independent.
