# Harness task decomposition & understanding — enforcement comparison

Date: 2026-12-25. Question (owner): *do the other coding harnesses force the
model to understand the task and split it?* Motivation: the owner's
tier-differentiated contract for CodingAgent (TASKLIST AU-10) — get as much
detail as the model needs, then churn away on the task; SMALL tier (9–15B)
gets the full front-load-then-churn treatment, MEDIUM tier stays verbal and
lean; the goal is quality raised through smaller tasks with bigger per-task
success.

## Method

- **OpenCode**: verified against source via this repo's tool catalogue
  (`2026-12-25-opencode-tool-catalog.md`, source-verified 2026-12-25).
- **Other harnesses**: public documentation, source repositories, and
  community evidence accessed 2026-12-25 (Sources below).
- Framework — an **enforcement spectrum**: (1) no mechanism → (2) prompt
  encouragement + todo/plan tool (model decides) → (3) user-gated plan mode
  (real gate once entered; entry is a user/flow choice) → (4) structurally
  forced decomposition (the harness, not the model, guarantees the split).

## Findings

| Harness | Mechanism | Enforcement level |
|---|---|---|
| Aider | none — direct edit/commit loop | (1) no decomposition machinery |
| OpenCode | `todowrite` tool: *"Use it proactively when a task has 3 or more distinct steps… The user sees it as your working plan"* (`tool/todowrite.txt`, repo-catalogue-verified); separate `plan` agent denies edits outside `~/.opencode/plan/*` | (2) + (3) user-switched |
| Claude Code | `TodoWrite`: *"use proactively for complex multi-step tasks (3+ steps)"*; plan mode = *"do not execute yet"* system-prompt injection + approval exit. Community evidence it is NOT enforced: anthropics/claude-code#6968 (proactive planning "undocumented"), Reddit "Can I force CC to use a TODO list?" — forcing is user-added (CLAUDE.md rules; a "TodoWrite Planning" skill requiring a committed numbered todo list before code generation). New Task tool (Jun 2026) adds disk persistence, dependencies, multi-session work | (2) + (3) user-gated |
| OpenAI Codex | `update_plan` — strongest prompt-side wording: *"After understanding the user's task, call…"*, *"Using the tool helps demonstrate that you've understood the task"*; formatting discipline (1-sentence steps, 5–7 words, at most one `in_progress`). Separate Plan Mode emits `<proposed_plan>` — explicitly not the same tool | (2) + (3) user-gated |
| Gemini CLI | `write_todos`: subtask list *"for complex user requests"*; rationale is user visibility + *"less likely to lose track of its current goal"* | (2) |
| GitHub Copilot | IDE plan agent: hard gate — *"does not make any code changes until the plan is reviewed and approved by you"*. Cloud coding agent: plan-first by product flow (explores codebase, forms plan, posts it; user can edit before implementation). Agent mode: only *"consider drafting a plan if a task is large or ambiguous"* | (3); cloud agent (4)-ish plan-first flow |
| Kiro (AWS) | spec-driven workflow: `.kiro/specs/<name>/` → `requirements.md` (EARS `WHEN…THE SYSTEM SHALL…`, user stories + acceptance criteria) → `design.md` → `tasks.md` (dependency graph, execution waves, real-time status). Implementation gated behind the spec chain | (4) structurally forced (opt-in product feature) |
| Anthropic long-running-agent recipe | initializer agent runs first, always: expands the prompt into a JSON feature list with end-to-end verification steps and `"passes": false`; worker sessions pick exactly one not-yet-passing feature (*Effective harnesses for long-running agents*, Nov 2025 — the pattern this repo's autonomy plan §1.1 builds on) | (4) harness-forced — CodingAgent's `ticket-loop` (Phase D) already implements it for unattended mode, E2E-validated 2026-12-23 |

## Three findings

1. **Default interactive = the model's choice everywhere.** Claude Code,
   OpenCode, Codex, and Gemini CLI all rely on "use proactively" wording.
   Users who want forcing add it themselves (CLAUDE.md rules, skills). This
   is exactly the failure mode CodingAgent documented for small tiers:
   TG-27's finding that 9B-class models under-use catalog-style tools, and
   the autonomy plan §1.4 caveat — tiny models do best on *focused* tasks
   (*"that is an argument for the ticket loop"*). Encouragement-tier
   mechanisms silently do not happen on small models.
2. **Forcing lives in three places**: plan-mode gates with hard
   no-edits-until-approved (Copilot IDE plan agent), spec-driven products
   (Kiro's requirements→design→tasks chain), and harness-level initializer
   recipes (Anthropic's — which CodingAgent owns for unattended mode via
   `ticket-loop`). Trend direction (2026) is toward durable,
   dependency-aware tickets: Claude Code's Task tool converges on what the
   Phase A ticket schema already has (`depends_on` DAG, acceptance criteria,
   verify commands).
3. **Nobody gates completion on per-item evidence.** Every harness above
   tracks plan/todo *status*; CodingAgent's ticket system additionally runs
   each ticket's `verify` commands through the validation-authority path
   (revision-bound, fail-closed), and the completion contract refuses
   success receipts without evidence. Kiro tracks tasks.md checkboxes but
   does not gate closure on executed commands. Evidence-gated closure is
   CodingAgent's differentiator; adding interactive forcing would make
   forced-decomposition + evidence-gated-closure a combination none of the
   surveyed harnesses offers.

## Consequences for CodingAgent (recorded as AU-10)

- **Tier-differentiated contract (owner, 2026-12-25)**: SMALL (9–15B) =
  exhaustive front-load — interactive: CONTRA-filtered behavior-changing
  questions one at a time with recommended answers (ask-when-present
  decision); unattended: every qualifying question pre-answered into
  documented assumptions — then churn silently through small focused
  tickets. MEDIUM = verbal clarification, leaner ceremony (leanness
  preserved). Cross-cutting goal: quality up via smaller tasks with bigger
  per-task success.
- **Small-tier front-loading must be harness-driven, not model-driven**:
  TG-27's catalog under-use finding + the Ask-or-Assume result (agents
  fail on underspecified instructions by silently assuming) both apply.
- **Small-task granularity** is the researched sweet spot for 9–15B
  (one feature, one fix, small edits — autonomy plan §1.4); multi-part
  prompts seed per-requirement tickets (S1 initializer + TG-34 audit over
  the ledger).
- **Phase B (grill) lands first** per owner ordering; it feeds S1
  (interactive initializer) and TG-34 (completion audit).

## Sources

- OpenCode tool catalogue: `docs/analysis/2026-12-25-opencode-tool-catalog.md`
  (source-verified; `tool/todowrite.txt`, `plugin/plan.ts`).
- Claude Code: code.claude.com/docs/en/agent-sdk/todo-tracking;
  github.com/anthropics/claude-code#6968; reddit.com/r/ClaudeCode
  "Can I force CC to use a TODO list?"; aibuilderclub.com "TodoWrite vs Task
  in Claude Code" (Jun 2026); mcpmarket.com "TodoWrite Planning" skill.
- OpenAI Codex: github.com/openai/codex `core/src/plan_tool.rs`,
  `core/prompt.md`, `collaboration-mode-templates/templates/plan.md`.
- Gemini CLI: github.com/google-gemini/gemini-cli `docs/tools/todos.md`.
- GitHub Copilot: docs.github.com "Using plan mode in your IDE",
  "Use the GitHub Copilot plan agent" (Visual Studio),
  "Research, plan, and iterate on code changes with Copilot",
  github.blog "From idea to PR: a guide to GitHub Copilot's agentic
  workflows".
- Kiro: kiro.dev/docs/specs, kiro.dev/docs/specs/feature-specs
  (requirements-first workflow).
- Anthropic, *Effective harnesses for long-running agents* (Nov 2025);
  CONTRA arXiv 2610.01769; *Ask or Assume?* arXiv 2603.26233;
  bradford-marais/grill-me (Claude Code skill) — as catalogued in
  `2026-12-22-long-horizon-autonomy-plan.md` §1.
- crabtalk.ai "Plans vs tasks: how AI agents think before they act"
  (Mar 2026) — plan mode as system-prompt injection the model follows
  because it is instructed to.
