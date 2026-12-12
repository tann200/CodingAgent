# Historical plan: Python Viability, Tool Surface, and MCP Ergonomics After LangGraph

**Date:** 2026-11-29
**Status:** Research, implementation, and verification plan. Runtime code was changed in the logged phases; this document records the decisions and evidence.
**Scope:** Reassess Python as the implementation language now that LangGraph was removed; define a bounded model-facing tool surface; simplify the most common MCP setup; compare against the projects used in the prior QE/escalation analysis.

**Implementation log (2026-11-29):** Phase 1 documentation/comment cleanup is complete. Phase 2 is complete: explicit effective tool budgets, MCP exposure gating, one-group-per-turn limiting, config-declared MCP registration reporting through `context-report --include-mcp`, budget reporting in `doctor`, and focused offline tests are implemented. Phase 3 is complete: canonical `mcp.servers` with `mcpServers`/`.mcp.json` import, `${workspaceFolder}` interpolation, one `http` transport mapping, reviewed presets, expanded `mcp` CLI with headless fail-closed confirmation, TUI trust-and-add confirmation, redacted live manager status, canonical `mcp__<server>__<tool>` names with hidden legacy aliases, per-tier MCP caps, and the inbound `tools/list` description fix. Phase 4 is complete: exact-command autonomous bash approval, deterministic advisory quality profiles, and default-off confirmed one-shot model escalation are implemented. The repository has no CI workflow file, so the offline unit-test command is the enforceable gate. Final offline verification: `5048 passed, 1 skipped, 19 deselected, 3 subtests passed`; real local MCP stdio/HTTP/SSE/WS transport acceptance tests passed; ruff, scoped mypy, and `git diff --check` were clean. No live provider, external MCP server, reverse proxy, or public-exposure claim is made by these offline checks.

## 1. Executive recommendation

Python remains the most viable language for the next development phase, but the reason has changed.

LangGraph was an early reason to choose Python, but it is no longer the runtime. The current justification is now:

1. **Sunk implementation surface is large and safety-critical.** Live source is approximately `94,316` LOC across `297` Python files under `src/` plus `13,208` LOC across `54` Python files under `tui/`; tests add another `86,942` LOC across `480` files. A language rewrite would have to reproduce permissions, sandboxing, rollback, provider adapters, session storage, compaction, LSP integration, TUI, server, and evaluation semantics.
2. **The hard parts are policy and integration, not state-graph compilation.** The native `AgentRunner` already executes the six-stage state machine directly. The remaining work is deterministic enforcement, bounded context, tool contracts, provider compatibility, and MCP trust handling. Python already has mature libraries for these.
3. **The comparison projects do not show a universal winner.** zerostack is Rust/tokio; LocalHarness is Python; haze is TypeScript/Ink; smallcode is Node JavaScript; oh-my-pi and Pi are TypeScript/Node/Bun ecosystems, with oh-my-pi adding a Rust core. Their advantages come from small cores, explicit policy, and bounded tool/workflow surfaces, not from one language.
4. **A rewrite should be triggered by measured constraints, not by the absence of LangGraph.** Reconsider Python only if startup time, memory footprint, single-binary distribution, or provider-specific performance becomes a hard product requirement and survives measurement against the current implementation.

For the near term:

- **Keep Python and the six-node native state machine.**
- **Keep model-facing tools at 10 / 14 / 18 by tier**, with dynamic gating and progressive disclosure rather than adding more visible tools.
- **Treat MCP as a trust boundary and an ergonomics problem.** Add one-command common presets, but keep user scope default, workspace scope explicit, secrets out of config, and untrusted workspace config unable to loosen permissions.
- **Do not add QA, review, plan, or escalation graph nodes.** Add policy modules and evidence, not topology.

## 2. Local implementation facts

### 2.1 Runtime and packaging

- Entry point: `codingagent = "src.main:main"` in `pyproject.toml`.
- Requires Python `>=3.11`.
- Wheel packages are `src/` and `tui/`.
- Core runtime dependencies are deliberately modest: `requests`, `httpx`, `textual`, `openai`, `python-dotenv`, `typing-extensions`, `PyYAML`, `pydantic`, and `tomli`.
- Optional extras isolate heavier or less universal capabilities: `dev`, `analytics`, `server`, `anthropic`, `tokenizer`, `semantic`, and `otel`.
- `aiohttp` is only in `dev`, used by SSE/WS MCP transport acceptance tests; ordinary runtime paths do not need it.

### 2.2 Orchestration after LangGraph

`ARCHITECTURE.md` describes the live topology as:

```text
initialize -> agent_loop -> [approval | verify | compact | finalize] -> END
```

Important properties:

- `src/core/orchestration/runner.py:AgentRunner` executes the state machine directly in Python.
- There is no LangGraph `StateGraph` compilation or channel serialization step on the live path.
- `NodeOutputSchema` validation, linear history reduction, `recursion_limit`, and redacted crash snapshots remain deterministic.
- All 2026 model tiers share the same topology.
- Quality guidance is prompt-only: `src/config/skills/engineering-lifecycle/SKILL.md`, rendered by `src/core/context/quality_cards.py` and selected by `src/core/orchestration/graph/quality_phase.py`.
- Deterministic nodes still own verification, settlement, permissions, cancellation, budgets, and completion evidence.

This means Python is no longer carrying LangGraph-specific complexity. It is carrying application complexity and ecosystem integration, which would be expensive to reproduce elsewhere.

### 2.3 Current model-facing tool surface

`ARCHITECTURE.md` and the YAML files document three canonical flat toolsets:

| Tier | Toolset | Visible tools | Intended model class |
|---|---|---:|---|
| `nano` / `compact` | `compact-flat` | 10 | `<8.5B`, `9-14B` |
| `standard` | `standard-flat` | 14 | `15-70B` dense and MoE |
| `frontier` | `frontier-flat` | 18 | frontier models |

Exact model-facing names:

- `compact-flat`: `read_file`, `read_tool_output`, `glob`, `grep`, `edit_file_atomic`, `write_file`, `delete_file`, `bash`, `ask_user`, `load_skill`.
- `standard-flat`: all ten above plus `find_symbol`, `manage_todo`, `git_read`, `read_web_page`.
- `frontier-flat`: all fourteen above plus `delegate_task`, `lsp`, `web_search`, `load_tool_group`.

`src/core/orchestration/graph/runtime_policy.py` maps `nano` and `compact` to `compact-flat` with `tool_limit=10`, `standard` to `standard-flat` with `tool_limit=14`, and `frontier` to `frontier-flat` with `tool_limit=18`. The registry contains more executable aliases and legacy tools than the model sees; that is intentional. Aliases such as `read`, `write`, `edit`, `shell`, and `fs.read` normalize before permission lookup so deny/approval rules cannot be bypassed, and legacy aliases such as `edit_file`, `multiedit`, and `run_tests_legacy` remain executable but hidden with `schema_visibility="alias_only"`.

Dynamic conditional gating narrows or extends the live surface:

- `git_read` only in a git workspace.
- `lsp` only when a configured server binary is on `PATH`.
- `read_tool_output` only when the bounded `ToolOutputStore` holds an evicted handle.
- `check_background_task` only after a background bash task exists.
- `load_tool_group()` unlocks `git-write`, `memory`, and `ast` groups on later turns; `memory` is skipped in private mode.
- MCP tools with `origin="mcp"` are appended when permitted and registered; they default to `PermissionLevel.PROMPT`.
- Lethal-trifecta checks and role/explore allowlists still fail closed for restricted roles.

One important implementation detail: `resolve_effective_tool_schemas()` truncates the YAML list to `tool_limit` and then appends dynamic extras **after** that cap. Therefore the effective model-facing count can exceed the advertised 10/14/18. The current `runtime_policy.py` docstring also reports stale counts (`12/12/18/25`) that disagree with the YAML and constants (`10/10/14/18`). Both need correction.

### 2.4 Measured schema/context cost

`codingagent context-report` was run locally against this repository using its deterministic `~4 chars/token` estimate. These are **offline estimates**, not provider tokenizer results.

| Tier | Tools | Tool-schema estimate | Total static upfront estimate | `%` of 16k | `%` of 32k |
|---|---:|---:|---:|---:|---:|
| `compact-flat` | 10 | 1,159 tokens | 2,479 tokens | 15.13% | 7.57% |
| `standard-flat` | 14 | 1,711 tokens | 4,264 tokens | 26.03% | 13.01% |
| `frontier-flat` | 18 | 2,267 tokens | 4,820 tokens | 29.42% | 14.71% |

Tool schemas alone grow by about `138` tokens per added tool on average from `compact` to `frontier` (`2,267 - 1,159 = 1,108` for 8 extra tools). The largest schemas in `frontier-flat` were `manage_todo` (`216`), `delegate_task` (`193`), `lsp` (`188`), `bash` (`179`), and `grep` (`156`).

Interpretation:

- Ten tools are a reasonable floor for small local models: enough to read, edit, search, run commands, ask the user, and load one skill.
- Eighteen tools are not inherently excessive for frontier models, but each tool has both token cost and decision cost. Tool schemas should be earned by demonstrated task need.
- The bigger context pressure in this repository comes from instruction files and skill catalogs, not from tool schemas alone.

## 3. Comparative analysis

### 3.1 Language decision matrix

The right question is no longer “does the framework require Python?” It is “which language minimizes total cost while meeting the runtime constraints that actually matter here?”

| Criterion | Weight for this project | Python | TypeScript / Bun / Node | Rust | Go |
|---|---:|---|---|---|---|
| Existing implementation reuse | Very high | Strong: ~94k LOC `src/` + ~13k LOC TUI already work | Weak: near-total rewrite | Weak: near-total rewrite | Weak: near-total rewrite |
| Provider SDK and HTTP integration | High | Strong: `requests`, `httpx`, `openai`, `anthropic`, Gemini/Groq paths | Strong: mature fetch/SDK ecosystem | Medium: bindings or hand-written clients | Medium: hand-written clients |
| MCP/LSP integration examples | High | Strong enough via JSON-RPC/HTTP and local process control | Strong in many agent projects | Medium; more plumbing | Medium; more plumbing |
| TUI | Medium | Strong: Textual is already deeply integrated | Strong: Ink/React-style alternatives | Strong: ratatui | Strong: Bubble Tea |
| Async orchestration | High | Adequate: native asyncio runner is stable | Strong | Strong | Strong |
| Typed contracts and validation | Medium | Medium: Pydantic + mypy help but are not compiler-enforced | Medium: TypeScript types | Strong | Medium/strong |
| Cold start and RSS | Low-to-medium today | Weakest | Medium | Strongest | Strong |
| Single-binary distribution | Low today | Weak | Medium | Strong | Strong |
| Contributor ergonomics for this repo | High | Strongest: existing tests, fixtures, scripts, docs | Weak without migration | Weak without migration | Weak without migration |

Conclusion: Python wins on total cost and integration breadth. Rust wins if the product becomes a low-memory single binary. TypeScript wins if the project were being started fresh around an npm-distributed harness. None of those conditions currently overrides the existing Python implementation.

### 3.2 Project-by-project analysis

#### 3.2.1 zerostack — Rust as the resource-floor reference

**Documented facts.** zerostack is a single-crate Rust/tokio project. Its README reports a `26MB` binary, `~16MB` average RAM, `~24MB` peak RAM, `0.0%` idle CPU, and `~1.5%` CPU while using tools. Its architecture explicitly chooses a custom crossterm TUI “no ratatui” to keep binary size small, a current-thread tokio runtime by default, type-erased enums rather than trait objects, and compile-time feature gates for MCP and LSP. Distribution is through Cargo, Homebrew, and shell installers; Windows support is explicitly untested.
Sources: [README](https://github.com/gi-dellav/zerostack/blob/main/README.md), [ARCHITECTURE](https://github.com/gi-dellav/zerostack/blob/main/ARCHITECTURE.md), [Cargo.toml](https://github.com/gi-dellav/zerostack/blob/main/Cargo.toml).

**Implication.** This is the strongest evidence that a very small CLI agent is possible, but the result comes from Rust plus deliberate architecture: no workspace, no heavyweight TUI framework, current-thread runtime, feature-gated extras. Python should not claim a comparable footprint. It can copy the discipline: keep one small runtime loop, gate optional features, and publish measured RSS/CPU rather than arguing from language reputation.

#### 3.2.2 LocalHarness — direct Python precedent

**Documented facts.** LocalHarness requires Python `>=3.12` and installs via `uv`. It describes “a small core” with optional plugins toggled by one command, “no account and no telemetry,” and “one permission gate” in front of every tool call. Its site replay labels sessions at `0.1s startup`; no binary-size or RSS figure was found. The terminal channel uses Rich plus `prompt_toolkit`; channels are async-first. It uses one OpenAI-compatible client for local runtimes, YAML agent definitions, SQLite memory, `pluggy` hooks, and MCP servers. Its security docs are explicit that the default is unconfined and “there is still no OS sandbox.”
Sources: [README](https://github.com/ahwurm/localharness/blob/main/README.md), [pyproject.toml](https://github.com/ahwurm/localharness/blob/main/pyproject.toml), [site](https://localharness.dev/), [terminal.py](https://github.com/ahwurm/localharness/blob/main/src/localharness/channels/terminal.py), [SECURITY.md](https://github.com/ahwurm/localharness/blob/main/SECURITY.md), [hooks spec](https://github.com/ahwurm/localharness/blob/main/docs/specs/09-hooks-plugins.md).

**Implication.** This is the clearest precedent that Python is viable for a serious local coding agent. Python is not just glue here; it implements the loop, memory, channels, plugins, providers, and terminal UX. For this project, Python-native advantages are Pydantic/YAML config, SQLite memory, async events/cancellation, `httpx`/OpenAI adapters, and plugin ergonomics. The cost is distribution and footprint. Do not copy LocalHarness’s allow-by-default or unconfined assumptions.

#### 3.2.3 haze — TypeScript and Ink with local-aware behavior

**Documented facts.** haze is a Node `>=22.13` TypeScript ESM CLI using React + Ink for the TUI and Vercel AI SDK for OpenAI-compatible providers. Its README says it has no sandbox or command approval layer and is for attended use by an experienced developer on a single-user machine. It supports MCP and LSP, with LSP presets for several languages. Its changelog distinguishes local inference timeouts from hosted ones: loopback/local servers receive `30 minutes`, hosted endpoints keep `5 minutes`; `streamIdleTimeoutMs` ranges from `1s` to `24h`. A single-task Harbor benchmark reports `17/17` verifier tests for four harnesses, with haze reporting the fewest input tokens and zero stalls; this is not a general ranking.
Sources: [README](https://github.com/DenizOkcu/haze/blob/main/README.md), [AGENTS.md](https://github.com/DenizOkcu/haze/blob/main/AGENTS.md), [CHANGELOG](https://github.com/DenizOkcu/haze/blob/main/CHANGELOG.md).

**Implication.** haze shows that local-loop behavior matters more than language: patient local timeouts, bounded retries, evidence-gated completion, token-aware context handling, and prompt-cache stability. These map directly onto the Python `AgentRunner`. Do not copy its lack of sandboxing.

#### 3.2.4 smallcode — JavaScript with deterministic routing

**Documented facts.** smallcode is Node `>=18` JavaScript, optimized for `8B-35B` local models. It uses regex/structural classification before model calls: the architecture says a `respond` classification injects zero tools, saving “around `800` tokens,” and two-stage routing is used on contexts under `16k`. Its self-reported comparison claims `87% (87/100)` on Gemma 4 E4B, with caveats about model size and task scope. It supports Ollama, LM Studio, OpenAI-compatible providers, and built-in plus external MCP; LSP is explicitly absent. Python appears only in a supporting scraper pipeline.
Sources: [README](https://github.com/Doorman11991/smallcode/blob/master/README.md), [COMPARISON](https://github.com/Doorman11991/smallcode/blob/master/COMPARISON.md), [package.json](https://github.com/Doorman11991/smallcode/blob/master/package.json), [ARCHITECTURE](https://github.com/Doorman11991/smallcode/blob/master/ARCHITECTURE.md), [RAG docs](https://github.com/Doorman11991/smallcode/blob/master/docs/rag-harness.md).

**Implication.** This is the clearest warning that small-model success is driven by prompt/tool-budget engineering, not implementation language. The Python equivalent is to use deterministic phase selection and tool budgeting before the model sees a prompt, which this project already does with `quality_phase.py` and flat toolsets.

#### 3.2.5 oh-my-pi — TypeScript ergonomics over a native Rust core

**Documented facts.** oh-my-pi is TypeScript + Bun with a Rust N-API core. Its README advertises `60+ providers`, `31 built-in tools`, `14 LSP ops`, `28 DAP ops`, and `~80k lines of Rust core`. Its site says native implementations link ripgrep, glob, and find into the process to avoid fork-exec round trips. Extensions are TypeScript modules using the same tool API, slash-command registry, hotkey table, and TUI primitives. It supports interactive, one-shot, RPC, and ACP entry points, requires Bun `1.4.4+` for its SDK, and discovers MCP config from `.omp/mcp.json` and `~/.omp/agent/mcp.json` among other project conventions.
Sources: [README](https://github.com/can1357/oh-my-pi/blob/main/README.md), [omp.sh](https://omp.sh/), [SDK docs](https://github.com/can1357/oh-my-pi/blob/main/docs/sdk.md), [MCP config](https://github.com/can1357/oh-my-pi/blob/main/docs/mcp-config.md).

**Implication.** The hybrid pattern validates native hot paths and stable extension APIs, not a full rewrite. For Python, the analogous move is to keep tool execution centralized and use Python libraries instead of shelling out where practical. Add native acceleration only after profiling proves a bottleneck.

#### 3.2.6 upstream Pi — minimal core, maximal extensibility

**Documented facts.** Pi requires Node `>=22.19`. Its README calls it “a minimal, extensible agent harness” and says it skips sub-agents and plan mode. Its contributor guide says PRs that bloat the core will likely be rejected. It provides differential-rendering TUI, JSONL session history with branching, interactive/print/RPC/SDK modes, TypeScript extensions, and MCP as a supported piece of the harness. RPC is JSON records over stdin/stdout and is recommended for language-independent integrations.
Sources: [README](https://github.com/earendil-works/pi/blob/main/README.md), [CONTRIBUTING](https://github.com/earendil-works/pi/blob/main/CONTRIBUTING.md), [changelog](https://pi.dev/changelog), [How Pi Works](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/how-pi-works.md), [RPC docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/rpc.md), [MCP post](https://earendil.com/posts/you-said-no-mcp/).

**Implication.** Pi is the closest conceptual match to removing LangGraph: keep the core minimal and push optional capability to extensions/packages. For Python, expose stable events/tool APIs and JSON/RPC surfaces, but do not move workflow machinery into the core loop.

### 3.3 Synthesis

The field has three viable strategies:

1. **Rust resource floor** — zerostack: best published footprint, narrower extension ecosystem.
2. **TypeScript/JavaScript/Node/Bun ecosystems** — haze, smallcode, oh-my-pi, Pi: strongest UI/extension/provider packaging, heavier runtime assumptions.
3. **Python harness** — LocalHarness and this project: strongest fit for YAML config, SQLite memory, typed adapters, plugin ergonomics, and local-model tooling; weaker binary size and startup.

Published numbers are not apples-to-apples: models, hardware, tasks, and measurement methods differ. The honest position is that Python is viable if startup/RSS are acceptable, not that it is as efficient as Rust. If a future requirement is a low-memory single binary, rewrite only after measurement; otherwise copy the architectural discipline rather than the language.

### 3.4 Tool-surface and MCP lessons from the same projects

- **zerostack** uses explicit modes (`restrictive`, `standard`, `readonly`, `guarded`, `yolo`) with session-scoped approval memory and per-tool/path rules. Mode changes are operator actions through CLI, config, or `/mode`; no agent-callable escalation tool is documented. Verification guidance is prompt-based, with hooks and CI as enforcement. There is no graph DSL.
  Sources: [README](https://github.com/gi-dellav/zerostack/blob/main/README.md), [ARCHITECTURE](https://github.com/gi-dellav/zerostack/blob/main/ARCHITECTURE.md), [SECURITY](https://github.com/gi-dellav/zerostack/blob/main/SECURITY.md), [CONFIG](https://github.com/gi-dellav/zerostack/blob/main/docs/CONFIG.md).
- **LocalHarness** puts a code-enforced gate in front of every tool call, including helper agents. One workspace trust question plus a blacklist defines its default `auto` behavior; approvals are one-shot and stored machine-level in `~/.localharness/`. Project config can tighten but not loosen permissions. Critic panels are bounded and evidence-producing, but the docs admit they were exercised with fake models rather than proven on live models.
  Sources: [README](https://github.com/ahwurm/localharness/blob/main/README.md), [SECURITY](https://github.com/ahwurm/localharness/blob/main/SECURITY.md), [metaharness docs](https://github.com/ahwurm/localharness/blob/main/docs/metaharness.md).
- **haze** explicitly has no sandbox or command approval layer. Its useful patterns are an explicitly configured `escalationModel` used at most once, structured validation outcomes (`passed | failed | stale | absent | not_applicable`), red-green matching, stop rejection when evidence is incomplete, and a bounded logical-goal supervisor.
  Sources: [README](https://github.com/DenizOkcu/haze/blob/main/README.md), [workState.ts](https://github.com/DenizOkcu/haze/blob/main/src/core/agent/workState.ts), [goalPolicy.ts](https://github.com/DenizOkcu/haze/blob/main/src/core/agent/goalPolicy.ts), [goalSupervisor.ts](https://github.com/DenizOkcu/haze/blob/main/src/cli/commands/streaming/goalSupervisor.ts).
- **smallcode** uses regex/structural classification before model calls; a `respond` classification injects zero tools and saves about `800` tokens. Cloud escalation is opt-in and triggers only after local retry plus decomposition, but its documented `confirm = true` setting appears displayed without being enforced in the inspected escalation path. Its verifier, bounded repair, and definition-of-done contract are stronger than its confirmation enforcement.
  Sources: [ARCHITECTURE](https://github.com/Doorman11991/smallcode/blob/master/ARCHITECTURE.md), [smallcode.toml](https://github.com/Doorman11991/smallcode/blob/master/smallcode.toml), [escalation.js](https://github.com/Doorman11991/smallcode/blob/master/bin/escalation.js), [governor.js](https://github.com/Doorman11991/smallcode/blob/master/bin/governor.js), [contract_guard.js](https://github.com/Doorman11991/smallcode/blob/master/src/session/contract_guard.js).
- **oh-my-pi** exposes more tools (`31` built-in tools plus LSP/DAP operations) but organizes them through tool cards, approval tiers (`read`, `write`, `exec`), session/persistent grants, critical-command overrides, and fail-closed behavior when no interactive UI is available. Its default `yolo` mode is not suitable for this project. Review and advisor features are advisory; no mandatory deterministic test/lint gate is documented.
  Sources: [README](https://github.com/can1357/oh-my-pi/blob/main/README.md), [approval-mode.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/approval-mode.md), [slash-command-internals.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/slash-command-internals.md), [advisor-watchdog.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/advisor-watchdog.md), [mcp-config.md](https://github.com/can1357/oh-my-pi/blob/main/docs/mcp-config.md).
- **upstream Pi** keeps the core minimal and moves permission gates, reviewers, and workflow behavior to extensions. MCP is built in, with deferred tool loading in the broader Pi ecosystem. This is the cleanest argument for keeping a small native loop and treating optional tools as packages rather than core schema inflation.
  Sources: [README](https://github.com/earendil-works/pi/blob/main/README.md), [security docs](https://docs.pi.dev/latest/security), [extensions docs](https://docs.pi.dev/latest/extensions), [MCP post](https://earendil.com/posts/you-said-no-mcp/).

The common pattern is not “more tools” or “no tools”. It is a small visible surface, deterministic routing before the model call, explicit trust modes, and evidence-gated completion.

### 3.5 Tool counts and exposure controls in the comparison projects

| Project | Built-in surface | Exposure control | Lesson |
|---|---:|---|---|
| Pi | 8 built-ins; **4 enabled by default** | `codemode`, `deferred`, `direct`, `hidden`; `tool_search`; 3,000-token inline declaration budget | Count matters less than whether schemas are declared every turn. |
| zerostack | 8 core tools | `--tools`, `--no-tools`, permission modes, `/btw` read-only side channel | Small coherent core is enough when routing is deterministic. |
| LocalHarness | 11 always-registered plus conditional tools | One permission gate on every call; untrusted-content readers do not get host-mutating tools | Structural separation is stronger than tool-count tuning alone. |
| haze | 29 built-ins | Exact-name groups (`git-read`, `git-write`, `git-network`, `graph`, `lsp`) and request-based addition | Large catalogs are usable if only relevant names enter the prompt. |
| smallcode | 36 live tools (26 base + 2 provider + 8 compound) | Two-stage category routing on `<=16k`; `respond` injects zero tools | Deterministic pre-model routing can offset a large registry. |
| oh-my-pi | 31 tool factories | `tools.commands: true` demotes discoverable tools to bash commands with generated `--help` | Keep essentials visible; move the rest behind discovery. |

Sources: [Pi settings](https://github.com/earendil-works/pi/blob/741ea775cbcedc2ba0cc464936a8e116eab4e18d/packages/coding-agent/docs/settings.md#L49), [Pi MCP](https://github.com/earendil-works/pi/blob/741ea775cbcedc2ba0cc464936a8e116eab4e18d/packages/coding-agent/docs/mcp.md#L204-L247), [zerostack builder.rs](https://github.com/gi-dellav/zerostack/blob/3060f27da181b76fd67663cdc62dcba06d2bbfdd/src/agent/builder.rs#L341-L447), [LocalHarness built-ins](https://github.com/ahwurm/localharness/blob/acbda6e7d87d54ec8539c2ad236c283707632028/src/localharness/tools/builtin/__init__.py#L41-L65), [hazeTools.ts](https://github.com/DenizOkcu/haze/blob/d3efff156864d71ca07f74aa136f10dae9457e01/src/llm/hazeTools.ts#L15-L24), [toolGroups.ts](https://github.com/DenizOkcu/haze/blob/d3efff156864d71ca07f74aa136f10dae9457e01/src/llm/toolGroups.ts#L4-L16), [smallcode tools.js](https://github.com/Doorman11991/smallcode/blob/624970cce81657fd2751ee7f11ba85f35f2bb5c3/bin/tools.js), [two_stage_router.js](https://github.com/Doorman11991/smallcode/blob/624970cce81657fd2751ee7f11ba85f35f2bb5c3/src/tools/two_stage_router.js#L1-L12), [oh-my-pi settings](https://github.com/can1357/oh-my-pi/blob/cd6154cc75af80ac117b3b9bc4e20e0884ae5886/docs/settings.md#L712).

Our `10 / 14 / 18` tiering sits between the small cores and the large-but-controlled catalogs. That is appropriate because the same runner serves local small models and frontier models. The improvement needed is not a smaller baseline; it is explicit exposure control so optional schemas do not silently become always-on.

## 4. Tool-surface plan

### 4.1 Principle

The model should see the **smallest sufficient toolset**, not the largest convenient registry. The registry may keep legacy aliases for compatibility, but the model-facing schema surface must stay canonical and tiered.

Current shape is sound:

- `compact-flat` (10 tools) is the small-model floor.
- `standard-flat` (14 tools) adds navigation, todo, unified git reads, and web reading.
- `frontier-flat` (18 tools) adds delegation, LSP, web search, and `load_tool_group`.

Do not increase these baselines merely because a capability exists. A new always-visible tool must either replace an existing tool, prove a measurable task-success gain, or be unlocked through `load_tool_group`.

### 4.2 Proposed tool budget policy

Add a single policy module, for example `src/core/orchestration/graph/tool_budget.py`, that makes the budget explicit rather than scattering counts through prompts and YAML.

Proposed defaults:

| Tier | Max visible built-ins | Max schema tokens (`context-report` estimate) | Extra tools |
|---|---:|---:|---|
| `compact` | 10 | 1,300 | none; explicit tier increase only |
| `standard` | 14 | 1,900 | opt-in group, one at a time |
| `frontier` | 18 | 2,500 | opt-in group, one at a time |

These are guardrails against regressions, not provider SLAs. The token numbers follow the existing deterministic `~4 chars/token` estimator and should be re-measured whenever a schema changes.

Rules:

1. **Budget the effective set, not just the YAML list.** Dynamic extras (`git_read`, `lsp`, `read_tool_output`, `check_background_task`, unlocked groups, MCP tools) must be counted in the final schema set. The current append-after-cap behavior should be changed so `tool_limit` remains a real ceiling unless a policy explicitly raises it.
2. **Fail closed on budget breach.** If the effective set exceeds its schema-token budget, `codingagent doctor` and unit tests report it; hot reload must not silently bypass it.
3. **One group at a time.** `load_tool_group` may unlock `git-write`, `memory`, `ast`, or an MCP group, but should not stack all groups into one prompt by default.
4. **Group expiration.** Unlocked groups expire at task end or after a bounded number of turns; the model can reload them if still needed.
5. **MCP tools count toward the same budget.** External tools are not free because they arrive from another process. Preserve the internal `server/tool` registry key with `origin="mcp"`, but expose a model-facing `mcp__<server>__<tool>` name with a collision-safe suffix, following Pi and haze. Existing names remain executable aliases during migration.
6. **No duplicate semantics.** Two tools that differ only by naming wrapper should not both be visible. Keep one canonical primitive and register aliases as `alias_only`.
7. **Read-first affordances.** Prefer one structured read tool with parameters over many specialized read tools, provided the schema stays compact.
8. **Delegation is not universal.** `delegate_task` should remain frontier-only or explicitly enabled; it is expensive and creates additional trust boundaries.
9. **Fix stale count documentation.** `runtime_policy.py:5-8` should state `10/10/14/18`, matching the YAML files and constants.

### 4.3 Exposure modes, not just counts

Adopt a Pi-like exposure vocabulary, implemented through the existing tool pipeline rather than new graph nodes:

| Mode | Meaning | Current analogue |
|---|---|---|
| `direct` | Schema declared every turn; earns its place in the baseline. | `compact-flat` / `standard-flat` / `frontier-flat` tools. |
| `deferred` | Discoverable by name or category, injected only when selected. | `load_tool_group`; proposed `<server>/catalog`. |
| `codemode` | Callable through a generic executor with generated help, not declared as a separate schema. | Proposed only if measured; it must replace, not supplement, a direct schema. |
| `hidden` | Registered but unavailable until an explicit trust/group unlock. | Alias-only tools, private-mode `memory`, unapproved MCP tools. |

Do not add all four as new model-facing tools at once. Start with `direct`, `deferred`, and `hidden` using existing mechanisms. Add a `codemode`/`tool_search` equivalent only if an evaluation shows that the current `load_tool_group` surface is insufficient.

### 4.4 Tool-quality checklist for any new tool

Before a tool becomes model-facing, require:

- one-sentence purpose that a small model can understand;
- parameter schema with no ambiguous enums or free-form catchalls;
- explicit permission metadata and workspace confinement;
- deterministic output cap or reducer;
- redaction of secrets in output, traces, and errors;
- read-before-write behavior where applicable;
- rollback contract or explicit non-revertible contract;
- positive and negative unit tests at the tool/pipeline boundary;
- an entry in `context-report` budget tests;
- a documented reason why it cannot be an existing tool or an unlocked group.

### 4.5 Evaluation

Add offline evaluation scenarios that compare:

- task success with baseline toolset vs expanded toolset;
- average tool-schema tokens per tier;
- wrong-tool call rate;
- duplicate tool calls;
- repair-loop count;
- total model turns.

Use scripted adapters for CI. Live local Ollama or llama.cpp tests stay separately marked and excluded from offline filters. Cloud live tests remain opt-in and must not be required for ordinary development.

## 5. MCP plan

### 5.1 Current implementation, verified against code

CodingAgent already has a substantial MCP foundation:

- CLI surface: `codingagent mcp` with `list --json`, `status --json`, and `add <name> <cmd...>`. Dispatch is in `src/main.py`; implementation is in `src/cli/mcp_cmd.py`. `add` validates names, rejects shell metacharacters, writes through the shared config resolver, and asks for a session restart.
- Config chain: bundled defaults → user config → `<workdir>/<context>/config.json` → `config.local.json` → `settings.json` → `settings.local.json`. MCP-specific readers use only the first four layers. `get_mcp_config()` defaults to `timeout_seconds=30` and `auto_register_tools=True`; `get_mcp_servers()` normalizes `cmd` into `command`/`args`, tags source, strips workspace `trusted: true`, and lets workspace entries override same-name global entries while retaining `source="workspace"`.
- Transports: the manager supports `stdio`, `http`, `sse`, `ws`, and `websocket`. HTTP Streamable uses `httpx`; SSE and WebSocket use optional `aiohttp`; stdio uses a JSON-RPC client with scrubbed environment and bounded stderr/line limits.
- Trust: `deferred_init.is_trusted()` and `McpServerManager` refuse workspace-sourced servers across all transports unless explicitly trusted via flags/environment. Remote URLs pass SSRF/obfuscation validation and redirects are rejected. MCP tools default to `PermissionLevel.PROMPT`.
- Registration: tools are registered as `server/tool` with `origin="mcp"`; outputs are wrapped in nonce-fenced `<mcp_result>` envelopes; `tools/list_changed` refreshes registrations; a dedicated persistent loop owns startup/shutdown; tool-call arguments and results pass through `redact_data()`.
- Testing: unit coverage exists for client behavior, manager status/auth, trust, env scrubbing, SSRF, envelopes, and correlation; real local transport acceptance tests cover stdio, HTTP, SSE, and WS.

The gap is not transport support. The gaps are **setup ergonomics, config honesty, visibility control, and consistency**.

### 5.2 Concrete inconsistencies to fix

1. `docs/SPEC.md:39` lists `.mcp.json` as workspace config, but no loader reads it. Current MCP config lives under the `mcp` / `mcpServers` keys in the resolver layers. Either implement `.mcp.json` through the resolver or remove the claim.
2. `mcp add` supports only stdio `cmd`; URL/header/env/transport setup must be hand-written.
3. `create_mcp_client()` maps `http://` to SSE while `McpServerManager` maps `http` to HTTP Streamable. Pick one canonical transport mapping.
4. TUI `/mcp status` reads `orch._mcp_clients`, but the manager stores `_clients`; live status cannot display connected servers.
5. `runtime_policy.py` appends MCP and group tools after `tool_limit`, so the effective count can exceed the advertised cap. Unknown/MCP tools also default to active unless filtered.
6. `runtime_policy.py:5-8` documents stale tool counts (`12/12/18/25`).
7. `context-report` recognizes only three toolset names, not the separate `nano` tier mapping.
8. `docs/SPEC.md:42` says “explicit user trust confirmation”; the live behavior is flag/environment-based with no interactive prompt.
9. Inbound `MCPStdioServer.tools/list` uses attribute access on dict registry entries, so descriptions are always empty.
10. Config `headers` and `env` values are stored plaintext if written to workspace config; secret references have no documented schema.

### 5.3 Target UX

Extend the existing `mcp` command rather than replacing it:

```bash
codingagent mcp init --preset common --scope user
codingagent mcp list --json
codingagent mcp inspect filesystem
codingagent mcp status --live --json
codingagent mcp doctor --json
codingagent mcp enable filesystem --scope workspace
codingagent mcp disable fetch
codingagent mcp remove memory
```

Behavior:

- Keep `list`, `status`, and `add`; add `init`, `inspect`, `doctor`, `enable`, `disable`, and `remove`.
- `--preset common` prints a catalog and enables a conservative subset only after confirmation.
- `--scope user` is default. Workspace scope requires an explicit flag and confirmation.
- `--dry-run` prints the exact config shape, command, args, transport, env **names**, and tool allowlist without starting anything.
- `--json` returns a redacted view suitable for scripts.
- Headless mode must pass explicit flags such as `--yes --scope user --preset filesystem`; without them, it fails closed.
- TUI `/mcp status` must read manager state, not a non-existent orchestrator field.

Also support Pi/zerostack-style one-command registration for the common cases:

```bash
codingagent mcp add github-read \
  -- npx -y @modelcontextprotocol/server-github \
  --toolsets repos,issues,pull_requests \
  --read-only \
  --expose deferred \
  --test

codingagent mcp add docs \
  --url https://example.com/mcp \
  --bearer-token-env-var DOCS_TOKEN \
  --expose codemode \
  --test
```

Required properties:

1. No hand-written JSON for the common case.
2. Environment-variable indirection, never literal secrets in config.
3. Immediate connectivity test before save.
4. Scope, toolsets, read-only annotation, and exposure mode chosen at registration time.
5. Stable `mcp__<server>__<tool>` model-facing names with collision handling.

GitHub’s MCP server documentation states the core rationale directly: “Enabling only the toolsets that you need can help the LLM with tool choice and reduce the context size” ([github/github-mcp-server](https://github.com/github/github-mcp-server/blob/main/README.md#L444-L468)).

### 5.4 Preset catalog

Start with small, well-understood presets rather than enabling everything:

| Preset | Recommended scope | Default visibility | Notes |
|---|---|---|---|
| `filesystem` | workspace | read-only tools first | Confined to the selected workspace; write tools require explicit enable. |
| `git` | workspace | read-only | Local history and diff inspection; no push or destructive operations by default. |
| `github-read` | user | deferred, toolset-limited | Enable only `repos`, `issues`, `pull_requests` as needed; no write/admin toolsets. |
| `docs` / `context7` | user | codemode or deferred | Documentation lookup with bearer token from env; fetched content is untrusted. |
| `browser` / `playwright` | workspace | opt-in | Useful but heavy; never part of `common` default. |
| `issues` / `errors` | user | opt-in | Issue tracker or error monitor integration; read-only by default. |
| `sqlite` | workspace | read-only query | Writes require explicit opt-in and a workspace-confined path. |
| `fetch` / `web` | user | single read tool | Treat all fetched content as untrusted; enforce SSRF/redirect checks. |
| `time` | user | read-only | Tiny, deterministic, useful for local context. |
| `memory` | user | opt-in | Do not enable by default; memory content is untrusted and may persist. |

`common` should mean a reviewed subset, not “every installed server”. Prefer `filesystem + git + docs` as a lightweight default. Offer `github-read` as a one-command opt-in because it is common and benefits heavily from toolset limiting. Never auto-enable servers merely because a related API key is present; the zerostack Exa auto-default is a warning example.

### 5.5 Config shape

Make `mcp.servers` canonical while accepting `mcpServers` as an import alias. Implement `.mcp.json` through the same resolver if the spec keeps claiming it.

```json
{
  "mcp": {
    "servers": {
      "filesystem": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "${workspaceFolder}"],
        "transport": "stdio",
        "scope": "workspace",
        "enabled": true,
        "tools": ["list_directory", "read_file"],
        "exposure": "deferred",
        "readOnly": true
      },
      "docs": {
        "url": "https://example.com/mcp",
        "transport": "http",
        "scope": "user",
        "enabled": true,
        "exposure": "codemode",
        "readOnly": true,
        "bearerTokenEnvVar": "DOCS_TOKEN"
      }
    }
  }
}
```

Rules:

- `${workspaceFolder}` is resolved by CodingAgent, not by the server.
- Secret values are referenced by environment-variable name (`env`, `bearerTokenEnvVar`), never embedded in config.
- `toolsets`, `tools`, `exposure`, and `readOnly` are policy hints enforced by CodingAgent, not by trusting the server.
- `mcp inspect` and `mcp doctor` print env **names**, never values.
- Unknown keys fail closed instead of being forwarded silently.
- Workspace config may tighten a user server but may not loosen user/global policy.
- Project-local config cannot start remote servers when the workspace is untrusted.
- Existing `cmd` configs continue to normalize to `command`/`args`; `streamable_http` is accepted as an alias of `http`.

### 5.6 Tool visibility and trust

Preserve the internal `server/tool` registry key with `origin="mcp"`, but expose model-facing names as `mcp__<server>__<tool>`. Normalized-name collisions receive a stable hash suffix, following Pi; a server tool may never shadow a canonical built-in, following haze. Old `server/tool` names remain executable aliases for compatibility.

Default policy:

- `compact`: at most 3 MCP tools visible.
- `standard`: at most 6 MCP tools visible.
- `frontier`: at most 10 MCP tools visible.
- Unknown MCP tools are hidden until explicitly allowlisted by a preset or group unlock.
- Additional tools are discoverable through `mcp__<server>__catalog` or `load_tool_group("mcp")`, not injected eagerly.
- Destructive or credential-bearing server tools always require explicit approval and are never auto-allowlisted by a preset.
- Server output remains untrusted regardless of scope or user trust; every result stays inside the nonce-fenced envelope.
- The narrow Context7 `CONTEXT7_API_KEY` injection should remain host-specific and be documented as a redacted special case.
- WebSocket remains supported by the existing client, but none of the six comparison projects documents WS as a first-class MCP transport. Do not include WS in presets; label it as an optional/undocumented transport unless a specific server documents a bridge.

### 5.7 Implementation surface

Likely files:

- `src/cli/arg_parser.py`, `src/cli/mcp_cmd.py`, and `src/main.py` for command extension.
- `src/config/mcp/presets/*.json` for reviewed presets.
- `src/core/mcp/config.py` for preset validation, interpolation, scope resolution, and redaction.
- `src/core/mcp/manager.py`, `mcp_client.py`, `mcp_http_client.py`, `mcp_sse_client.py`, and `mcp_ws_client.py` for transport consistency and visibility filtering.
- `src/core/config_loader.py` for canonical `mcp.servers`, `mcpServers` import alias, and optional `.mcp.json` support.
- `src/core/orchestration/graph/runtime_policy.py` and `src/core/orchestration/graph/tool_budget.py` for effective-set budgeting.
- `src/tools/_registry.py` for internal MCP registration, model-facing `mcp__...` aliases, collision suffixes, and allowlist metadata.
- `src/core/orchestration/graph/tool_budget.py` for `direct` / `deferred` / `codemode` / `hidden` exposure accounting.
- `tui/tui_src/ui/_slash_session_commands_mixin.py` for live manager-backed status.
- `src/core/orchestration/mcp_stdio_server.py` for correct descriptions.
- `README.md`, `ARCHITECTURE.md`, and `docs/SPEC.md` for factual config/trust documentation.

### 5.8 Acceptance criteria

- A new user can run one command and start a safe filesystem preset.
- A common remote server can be added in one command with toolsets, exposure mode, env-var secret reference, and immediate `--test`.
- `mcp doctor` shows server, scope, transport, enabled state, exposure mode, visible tool count, and errors without leaking secret values.
- Workspace config cannot enable a server or tool denied by user/global policy.
- No server is auto-enabled merely because an API key is present.
- Headless setup without explicit confirmation fails closed.
- MCP tools are counted in `context-report` tool-schema budgets and cannot bypass `tool_limit`.
- Model-facing MCP names are `mcp__<server>__<tool>`, collision-safe, and never shadow built-ins; old names still resolve.
- `http` has one canonical transport mapping in both factory and manager; WS is not part of presets.
- TUI `/mcp status --live` shows real manager state.
- Real local transport acceptance tests continue to pass.
- Offline tests do not require external MCP servers or network access.

## 6. Implementation phases

### Phase 0 — Lock in the evidence

No runtime changes. Add this plan document and a short ADR-style decision note if desired.

Deliverables:

- this plan;
- decision matrix for Python vs rewrite;
- tool budget baselines captured from `context-report`;
- MCP preset catalog reviewed against primary sources.

Gate: document review only.

### Phase 1 — Make the language decision explicit

Deliverables:

- remove stale active-code comments that still say “LangGraph pipeline” where the live implementation is `AgentRunner`;
- keep historical audit wording intact unless an audit item is formally reassessed;
- add a short “Why Python remains the implementation language” section to `ARCHITECTURE.md` or `README.md`;
- add rewrite trigger thresholds to `docs/SPEC.md` only if they become enforceable.

Gate: docs and comments factual; no behavior change.

### Phase 2 — Tool budget guardrails

Deliverables:

- `tool_budget.py` policy module;
- fix `runtime_policy.py` docstring counts to `10/10/14/18`;
- move dynamic extras inside the effective-set budget instead of appending after `tool_limit`;
- default unknown/MCP tools to hidden until allowlisted;
- tests for per-tier effective counts and schema-token ceilings;
- `context-report` includes MCP tools once registered and recognizes the `nano` mapping;
- `doctor` reports budget breaches;
- CI offline gate enforces budgets.

Gate: focused tests pass; no effective tier set exceeds baseline budget.

### Phase 3 — MCP setup UX and consistency

Deliverables:

- reviewed preset JSON files;
- CLI commands from section 5.3, including one-command `mcp add` with `--toolsets`, `--read-only`, `--expose`, and `--test`;
- canonical `mcp.servers` plus `mcpServers` import alias;
- `.mcp.json` support through the resolver, or spec correction if not implemented;
- one canonical `http` mapping in factory and manager;
- config interpolation and redaction helpers for env/header/bearer-token env references;
- exposure modes (`direct`, `deferred`, `codemode`, `hidden`) counted by the tool budget;
- model-facing `mcp__<server>__<tool>` aliases with collision suffixes and legacy-name compatibility;
- explicit interactive trust confirmation in TUI and fail-closed headless behavior;
- manager-backed TUI `/mcp status --live`;
- correct descriptions in inbound `MCPStdioServer.tools/list`;
- scope/trust enforcement and budgeted MCP tool registration;
- docs quickstart.

Gate: offline unit tests + existing real local transport acceptance tests pass.

### Phase 4 — Optional policy follow-up (complete)

Implemented after the tool/MCP plan stabilized, keeping trust-boundary changes separate:

- **Scoped command-level bash approval** (`src/tools/command_approval.py`): autonomous bash execution now requires an exact canonical command entry via `--autonomous-approve-bash` or newline-separated `CODINGAGENT_AUTONOMOUS_APPROVE_BASH`. Broad tool allowlists (`--autonomous-approve bash` or `*`) no longer suppress bash gates. Canonicalization uses NFKC + control stripping + `shlex.split`/`shlex.join`; wildcards and malformed shell are rejected. Approval digests bind the canonical command and resolved workdir. The tier-3 bash safety gate and pipeline permission gate both use the exact-command check. Evaluation scenarios that previously auto-approved broad `bash` now approve only `run_tests`/`delegate_task`.
- **Quality profiles** (`src/core/context/quality_profiles.py`, `src/core/context/quality_cards.py`): advisory-only `minimal / standard / strict` profiles control how much installed-bundle guidance is injected. Tier defaults are `nano/compact -> minimal`, `standard -> standard`, `frontier -> strict`. Trusted overrides come from `UserPrefs`, bundled provider config, or an explicit orchestrator attribute; workspace config keys are filtered. Profiles never change phase selection, permissions, verification, settlement, or report shape. Cards are omitted rather than truncated when over budget.
- **Model escalation** (`src/core/inference/model_escalation.py`): default-off, trusted opt-in only (`cli`, `tui`, `user_config`), requiring explicit target provider+model and `--confirm-escalation`. One confirmed use per run; no credential/fallback inference; no graph node or model-callable tool; no persistent default change. Run-scoped overrides are consumed through `resolve_provider_and_model()` and cleaned up in `inference_loop.py`; history is normalized before a provider/model switch; reasons are redacted and digests bind run/session/target. Workspace config cannot enable escalation.

Gate: offline unit + integration + acceptance + e2e tests, ruff, scoped mypy, and `git diff --check` all pass. No live-provider escalation behavior is claimed.

### Phase 5 — Measurement and rewrite decision gate

Collect:

- cold start time;
- steady-state RSS;
- prompt/tool-schema token budget per tier;
- tool-call error rate;
- task success by tier;
- repair-loop count;
- provider adapter maintenance cost.

Revisit the language choice only if a measured threshold is breached for two consecutive release cycles. The first offline baseline is recorded in `docs/measurements/2026-11-29-phase5-baseline.md`; provider-scoped task success, tool-call error, repair-loop, and steady-state metrics remain unmeasured and are not claimed by that baseline.

## 7. Risks, non-goals, and decision gates

### Risks

| Risk | Mitigation |
|---|---|
| Too few tools cause repeated failure loops. | Add eval scenarios that measure wrong-tool and retry rates before removing a tool. |
| Dynamic extras silently exceed `tool_limit`. | Budget the final effective schema set and add regression tests for MCP/group extras. |
| MCP presets become a new source of bloat. | Keep presets conservative; cap visible tools; require `doctor` output. |
| Config/spec drift continues. | Add tests tying documented config keys to the resolver and manager behavior. |
| Workspace config escalates trust. | Machine/user scope wins; workspace can only tighten; reject unknown keys. |
| MCP tools shadow built-ins or collide. | Model-facing `mcp__...` names with collision suffixes; legacy aliases only at resolution. |
| An API key silently adds a server. | No auto-enable from credentials; presets require explicit registration. |
| Undocumented transport becomes a false guarantee. | Keep WS client but exclude it from presets and label it optional/undocumented. |
| Secret leakage through MCP args or traces. | Env-name references only; redacted `inspect`/`doctor`/telemetry. |
| Hidden tools confuse the model. | Expose a catalog/group loader with explicit names and short descriptions. |
| Token estimates differ from provider tokenizers. | Treat estimates as guardrails, not SLAs; re-measure with provider telemetry when available. |
| Rewrite pressure returns after removal of LangGraph. | Use measured rewrite triggers; avoid language churn for architectural taste. |

### Non-goals

- No rewrite to Rust, Go, TypeScript, or Bun in this plan.
- No new LLM review or QA graph node.
- No automatic permission escalation.
- No automatic model escalation merely because credentials exist.
- No enabling all MCP server tools by default.
- No claim that loopback transport tests certify external reverse-proxy or public deployment security.

### Decision gates

1. **Python stays** unless measured startup/memory/distribution constraints justify a rewrite.
2. **Effective tool counts stay at 10 / 14 / 18** unless an eval demonstrates a net task-success gain.
3. **MCP presets stay opt-in and conservative** until real usage shows a safe default set.
4. **Deterministic gates remain authoritative**; model guidance never promotes failed or skipped verification.

## 8. Sources

### Internal implementation evidence

- `pyproject.toml:1-18,59-67` — Python version, dependencies, console entry point, wheel packages.
- `ARCHITECTURE.md:41,55-79,102-118` — native six-stage runner, flat toolsets, MCP trust boundaries, provider and server details.
- `src/config/toolsets/compact-flat.yaml:1-13`, `standard-flat.yaml:1-17`, `frontier-flat.yaml:1-21` — exact model-facing tool lists.
- `src/config/toolsets/loader.py:60-65,115-190` — toolset loading, validation, role mapping.
- `src/core/orchestration/graph/runtime_policy.py:115-189,540-664` — tier limits, dynamic gating, MCP/group injection, post-cap extras.
- `src/tools/_registry.py:50-92,162-232,446-563,699-837` — registry discovery, aliases, schema visibility, OpenAI schemas, central execution.
- `src/tools/tool_group_tools.py:14-80` — `git-write`, `memory`, and `ast` groups.
- `src/cli/context_report_cmd.py:24-28,91-151` — deterministic `ceil(chars/4)` token estimate and report shape.
- `src/core/config_loader.py:101-190,394-501` — config precedence and MCP readers/writers.
- `src/cli/mcp_cmd.py:19-115` — current `mcp list`, `status`, and `add` behavior.
- `src/core/mcp/manager.py:6-11,140-204,272-304,310-426,488-560` — transports, persistent loop, refresh, trust, lifecycle.
- `src/core/mcp/mcp_client.py:45-47,133-209,250-288,290-340,479-550` — stdio client, env scrubbing, tool registration, transport factory.
- `src/core/mcp/mcp_http_client.py`, `mcp_sse_client.py`, `mcp_ws_client.py` — HTTP Streamable, SSE, and WebSocket clients.
- `src/tools/web_tools.py:226-266` — MCP URL SSRF validation.
- `src/core/orchestration/deferred_init.py:34,54-125` — trust gate and deferred initialization.
- `src/core/orchestration/tool_execution_pipeline.py:117-187` — redaction of tool arguments and results.
- `tests/unit/test_mcp_client.py`, `test_mcp_manager.py`, `test_mcp_security.py`, `test_transport_untrusted_boundary.py` — offline MCP coverage.
- `tests/acceptance/test_real_mcp_stdio_transport.py`, `test_real_mcp_http_transport.py`, `test_real_mcp_sse_ws_transport.py` — real local transport probes.

### External primary sources

- zerostack: [README](https://github.com/gi-dellav/zerostack/blob/main/README.md), [ARCHITECTURE](https://github.com/gi-dellav/zerostack/blob/main/ARCHITECTURE.md), [SECURITY](https://github.com/gi-dellav/zerostack/blob/main/SECURITY.md), [CONFIG](https://github.com/gi-dellav/zerostack/blob/main/docs/CONFIG.md), [Cargo.toml](https://github.com/gi-dellav/zerostack/blob/main/Cargo.toml).
- LocalHarness: [README](https://github.com/ahwurm/localharness/blob/main/README.md), [SECURITY](https://github.com/ahwurm/localharness/blob/main/SECURITY.md), [pyproject.toml](https://github.com/ahwurm/localharness/blob/main/pyproject.toml), [terminal.py](https://github.com/ahwurm/localharness/blob/main/src/localharness/channels/terminal.py), [metaharness docs](https://github.com/ahwurm/localharness/blob/main/docs/metaharness.md), [site](https://localharness.dev/).
- haze: [README](https://github.com/DenizOkcu/haze/blob/main/README.md), [AGENTS.md](https://github.com/DenizOkcu/haze/blob/main/AGENTS.md), [CHANGELOG](https://github.com/DenizOkcu/haze/blob/main/CHANGELOG.md), [workState.ts](https://github.com/DenizOkcu/haze/blob/main/src/core/agent/workState.ts), [goalPolicy.ts](https://github.com/DenizOkcu/haze/blob/main/src/core/agent/goalPolicy.ts), [goalSupervisor.ts](https://github.com/DenizOkcu/haze/blob/main/src/cli/commands/streaming/goalSupervisor.ts).
- smallcode: [README](https://github.com/Doorman11991/smallcode/blob/master/README.md), [ARCHITECTURE](https://github.com/Doorman11991/smallcode/blob/master/ARCHITECTURE.md), [COMPARISON](https://github.com/Doorman11991/smallcode/blob/master/COMPARISON.md), [smallcode.toml](https://github.com/Doorman11991/smallcode/blob/master/smallcode.toml), [escalation.js](https://github.com/Doorman11991/smallcode/blob/master/bin/escalation.js), [governor.js](https://github.com/Doorman11991/smallcode/blob/master/bin/governor.js).
- oh-my-pi: [README](https://github.com/can1357/oh-my-pi/blob/main/README.md), [approval-mode.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/approval-mode.md), [hooks.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/hooks.md), [slash-command-internals.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/slash-command-internals.md), [advisor-watchdog.md](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/advisor-watchdog.md), [mcp-config.md](https://github.com/can1357/oh-my-pi/blob/main/docs/mcp-config.md), [site](https://omp.sh/).
- Pi: [README](https://github.com/earendil-works/pi/blob/main/README.md), [CONTRIBUTING](https://github.com/earendil-works/pi/blob/main/CONTRIBUTING.md), [changelog](https://pi.dev/changelog), [security](https://docs.pi.dev/latest/security), [extensions](https://docs.pi.dev/latest/extensions), [RPC](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/rpc.md), [MCP post](https://earendil.com/posts/you-said-no-mcp/).

### Pinned tool/MCP research snapshots

- [zerostack@3060f27](https://github.com/gi-dellav/zerostack/tree/3060f27da181b76fd67663cdc62dcba06d2bbfdd), [LocalHarness@acbda6e](https://github.com/ahwurm/localharness/tree/acbda6e7d87d54ec8539c2ad236c283707632028), [haze@d3efff1](https://github.com/DenizOkcu/haze/tree/d3efff156864d71ca07f74aa136f10dae9457e01), [smallcode@624970c](https://github.com/Doorman11991/smallcode/tree/624970cce81657fd2751ee7f11ba85f35f2bb5c3), [oh-my-pi@cd6154c](https://github.com/can1357/oh-my-pi/tree/cd6154cc75af80ac117b3b9bc4e20e0884ae5886), [Pi@741ea77](https://github.com/earendil-works/pi/tree/741ea775cbcedc2ba0cc464936a8e116eab4e18d).
- MCP setup and exposure specifics: [zerostack CONFIG](https://github.com/gi-dellav/zerostack/blob/3060f27da181b76fd67663cdc62dcba06d2bbfdd/docs/CONFIG.md#L884-L1006), [LocalHarness mcp_cmd.py](https://github.com/ahwurm/localharness/blob/acbda6e7d87d54ec8539c2ad236c283707632028/src/localharness/cli/mcp_cmd.py#L442-L579), [haze mcp.ts](https://github.com/DenizOkcu/haze/blob/d3efff156864d71ca07f74aa136f10dae9457e01/src/llm/mcp.ts#L8-L19), [smallcode mcp_client.js](https://github.com/Doorman11991/smallcode/blob/624970cce81657fd2751ee7f11ba85f35f2bb5c3/src/tools/mcp_client.js#L206-L237), [oh-my-pi mcp-config.md](https://github.com/can1357/oh-my-pi/blob/cd6154cc75af80ac117b3b9bc4e20e0884ae5886/docs/mcp-config.md#L15-L28), [Pi mcp.md](https://github.com/earendil-works/pi/blob/741ea775cbcedc2ba0cc464936a8e116eab4e18d/packages/coding-agent/docs/mcp.md#L5-L32).
- Toolset-limiting rationale: [github/github-mcp-server README](https://github.com/github/github-mcp-server/blob/main/README.md#L444-L468).
