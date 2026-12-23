# Comprehensive Coding Agent Audit Instructions

You are performing a **deep technical audit** of a local coding agent system. Your task is to analyze the entire repository and architecture and produce a **comprehensive engineering audit**.

The goal of the audit is to determine whether the system is **robust, safe, deterministic, and production-ready as a local coding agent for LLMs**, and to identify **architectural weaknesses, missing safeguards, and reliability gaps**.

You must audit the system across **ALL major categories used to evaluate coding agents**.

---

# Primary Objective

Perform a **full-spectrum audit** of the system covering:

* Architecture correctness
* Reasoning workflow
* Tool usage and safety
* Planning and execution reliability
* Repository awareness
* Memory and context management
* Safeguards and failure handling
* Evaluation and testing
* Usability and developer experience
* Observability and debugging
* Performance and token efficiency
* Security risks
* Extensibility and maintainability
* Missing capabilities compared to modern coding agents

The final output must identify:

* **Critical flaws**
* **Design weaknesses**
* **Missing safeguards**
* **Incomplete implementations**
* **Over-engineered components**
* **Features that exist but are not integrated**
* **Capabilities missing compared to strong coding agents**

---

# Input Sources

You must analyze:

1. The full repository code
2. The architecture documentation
3. the gap analysis document
4. implementation plans
5. tool definitions & flat toolset YAMLs
6. orchestration logic & 6-stage `AgentRunner` loop (`initialize -> agent_loop -> [approval | verify | compact | finalize]`)
7. role, identity (`SOUL.md`, `LAWS.md`), and skill definitions
8. memory, compaction, and session persistence
9. repository indexing & LSP integration
10. outbound MCP clients (`stdio`, `http`, `sse`, `ws`) and SSRF/nonce-envelope guards
11. evaluation and verification harness
12. CLI (`src/cli/`) and Textual TUI (`tui/tui_src/`) layers
13. shell sandbox (`sandbox.py`, macOS SBPL, Windows isolation) and fail-closed redaction
14. design assessments in `docs/analysis/` — treat them as claims to validate against live
    code, never as trusted inputs

Focus especially on:

* orchestration pipeline
* tool execution
* planning and reasoning
* code modification safety
* repository awareness
* failure recovery

---

# Required Audit Categories

You MUST evaluate the system in the following categories.

---

# 1. Core Architecture

Evaluate whether the high-level architecture is sound.

Check for:

* separation of concerns
* modularity
* clear system boundaries
* orchestration correctness
* graph workflow correctness
* determinism vs uncontrolled LLM behavior
* tight coupling between components
* dead or unused subsystems

Questions to answer:

* Is the architecture logically sound?
* Are components doing too many responsibilities?
* Are critical capabilities missing from the architecture?
* Are there redundant or unused components?

---

# 2. Reasoning & Verification Workflow

Audit the unified 6-stage `AgentRunner` loop (`initialize -> agent_loop -> [approval | verify | compact | finalize]`).

Evaluate:

* 4-tier `ModelRuntimePolicy` (`nano` / `compact` / `standard` / `frontier`) and flat toolset allocation
* KV-cache prefix stability (static vs dynamic prompt boundary, frozen memory, workspace bootstrap)
* in-loop verification, `verification_node`, and revision-bound `ValidationDebtTracker`
* evidence-based completion contracts and named-deliverable enforcement
* context compaction, tool-output reduction, and doom-loop / retry caps
* interactive gates (`approval_node`, `PREV-1` diff preview, `ask_user`, workspace hook SHA-256 trust)

Check whether:

* no retired multi-node / subagent / legacy dead code remains
* tool registry stays minimal and every exposed tool has a contract and live tests
* tests match actual live behavior (no stale tests exercising deleted or mocked-out paths)

---

# 3. Tool System Audit

Evaluate the tool architecture.

Check:

* tool registration
* tool validation
* tool contracts
* argument validation
* failure handling
* idempotency
* execution safety

Look for risks such as:

* unrestricted shell access
* dangerous file operations
* destructive actions
* uncontrolled recursion
* infinite tool loops

Also evaluate:

* tool discoverability
* tool documentation quality
* tool grouping
* tool determinism

---

# 4. Repository Awareness

Audit the system’s ability to understand codebases.

Check:

* code indexing
* symbol graph
* semantic search
* reference tracking
* test mapping
* repository summarization

Determine:

* whether repository intelligence exists
* whether it is actually used during planning
* whether retrieval happens automatically
* whether planning is repo-aware

Identify gaps such as:

* missing retrieval-before-planning
* unused symbol graph
* incomplete indexing coverage

---

# 5. Code Modification Safety

Audit safeguards around editing code.

Check whether the agent:

* reads files before editing
* validates patches
* checks syntax
* runs tests
* verifies linting
* prevents partial corruption
* supports patch rollback

Evaluate whether:

* edits are atomic
* changes are reversible
* validation occurs before writing files

---

# 6. Memory and Context Management

Audit the memory system.

Evaluate:

* task state persistence
* context distillation
* conversation memory
* vector memory
* session store
* execution trace tracking

Check for:

* context window protection
* token budgeting
* memory rot prevention
* stale memory reuse
* cross-task contamination

Identify missing features such as:

* plan persistence
* decision memory
* environment awareness
* retrieval-augmented planning

---

# 7. Failure Handling

Evaluate robustness when things go wrong.

Check for:

* tool failure recovery
* LLM hallucination mitigation
* retry limits
* debug loops
* rollback mechanisms
* crash recovery

Look for missing capabilities such as:

* structured debugging
* error classification
* automated recovery strategies

---

# 8. Safeguards and Security

Evaluate system safety.

Check for:

* filesystem sandboxing
* restricted directories
* command injection risks
* prompt injection resilience
* tool misuse prevention
* workspace isolation

Determine whether:

* the agent can accidentally delete repositories
* the agent can execute dangerous shell commands
* safeguards are enforced at runtime

---

# 9. Evaluation and Testing

Audit the evaluation system.

Check whether the project has:

* deterministic tests
* agent scenario tests
* regression tests
* tool tests
* integration tests
* performance benchmarks

Determine whether the system can reliably measure:

* success rate
* edit accuracy
* tool usage correctness
* failure cases

Identify missing evaluation frameworks.

---

# 10. Observability

Evaluate system observability.

Check for:

* logging
* telemetry
* run tracing
* tool call recording
* performance metrics
* debugging visibility

Determine whether developers can easily diagnose failures.

---

# 11. Performance and Efficiency

Evaluate efficiency.

Check for:

* token budgeting
* unnecessary prompt injection
* excessive context loading
* slow retrieval pipelines
* redundant LLM calls
* tool-dispatch concurrency: wave partitioning (`partition_tool_call_waves`),
  `max_parallel_reads` per tier, and serial barriers that no longer need to be serial
* approval-wait latency and inference-vs-tool-exec wall-clock split

Identify performance bottlenecks.

---

# 12. Usability and Developer Experience

Evaluate how easy the system is to use.

Check:

* CLI usability
* UI clarity
* configuration complexity
* debugging workflow
* onboarding difficulty

Determine whether developers can:

* run the system easily
* understand failures
* extend the system safely

---

# 13. Extensibility

Evaluate future scalability.

Check whether the architecture supports:

* multi-agent expansion
* hub-and-spoke architecture
* new tools
* new workflows
* new reasoning nodes

Identify components that would block future development.

---

# 14. Over-Engineering Analysis

Identify components that are:

* too complex for current needs
* not integrated with the system
* unnecessary for MVP reliability

Examples to check:

* unused advanced memory systems
* dormant research features
* unused agents
* unused toolsets

---

# 15. Missing Capabilities

Compare the system to strong coding agents and identify missing features such as:

* step controller
* repo-aware planning
* deterministic plan execution
* automated debugging loop
* repository intelligence integration
* scenario evaluation framework
* structured plan memory

---

# Required Output Format

Produce a report with the following structure:

1. **Executive Summary**
2. **Architecture Strengths**
3. **Critical Architectural Flaws**
4. **High-Risk Safety Issues**
5. **Major Missing Capabilities**
6. **Workflow Reliability Issues**
7. **Tool System Weaknesses**
8. **Repository Awareness Gaps**
9. **Memory System Evaluation**
10. **Evaluation and Testing Gaps**
11. **Usability Problems**
12. **Performance Bottlenecks**
13. **Over-Engineered Components**
14. **Prioritized Fix List**

---

# Severity Levels

Classify each issue:

Critical
High
Medium
Low

Critical issues are those that could:

* corrupt repositories
* cause infinite loops
* break deterministic execution
* make the agent unreliable.

---

# Final Deliverable

At the end of the report produce a **prioritized engineering roadmap**:

Phase 1 — Critical stability fixes
Phase 2 — Robustness improvements
Phase 3 — Capability improvements
Phase 4 — Advanced features

Each task must include:

* description
* location in the repository
* estimated complexity
* expected impact

---

# Evidence Discipline For Full-Repository Audits (2026-11-28)

The following rules supplement the category list above. They were applied to the
`02998294b4ff20df9ea325863b5dcc44874dc571` audit and MUST be followed for any
later audit that claims to verify the same system.

## 1. Freeze the exact artifact before reading conclusions

1. Start with `git rev-parse HEAD`, `git status --short`, and
   `git rev-list --left-right --count <previous-baseline>...HEAD`.
2. Name both artifacts explicitly:
   - `B:` = committed baseline at the recorded `HEAD`.
   - `T:` = current working tree, including uncommitted and untracked files.
3. A dirty tree is never described as a clean commit. If uncommitted work is
   under audit, its files are listed and conclusions are given separately for
   `B:` and `T:`.
4. Check local branches for unpushed commits with `git branch -vv` and
   `git log --oneline --decorate --all --not --remotes`. A branch fully
   contained in `origin/main` is not reported as unpushed.

## 2. Isolate test evidence when the baseline is not checked out

If the committed baseline must be tested without disturbing the user's dirty
working tree, copy it to a temporary directory outside the repository:

* copy tracked source at the recorded `HEAD` only;
* run tests there with the project virtual environment;
* if a test needs Git metadata, run `git init` plus one local commit **only in
  the temporary copy** and disclose that fact in the report;
* never reset, stash, revert, commit, or clean the user's repository.

## 3. Prefer offline evidence, then disclose blocked evidence

Run, in order:

1. static source and documentation comparison;
2. focused tests for changed modules and production paths;
3. offline unit, integration, acceptance, and e2e suites with provider markers
   excluded;
4. benchmarks only as synthetic measurements, never as live performance proof;
5. live provider tests only with explicit user permission and only against
   providers the user approved.

Every check is **PASS** or **FAIL**. A FAIL reason MUST be exactly one of:

* `defect` (`defekt`) — code, tests, or documentation demonstrably disagree;
* `unverified` (`tõendamata`) — no evidence exists for the claim, but no
  external action was attempted;
* `blocked` (`blokeeritud`) — evidence requires an action the audit was not
  allowed or able to perform.

The English label is canonical in English reports; the token in parentheses is
retained for compatibility with earlier audit reports.

## 4. Evidence type and location are mandatory

Every table row must state:

* evidence type: `static analysis`, `executed test`, or `measurement`;
* exact file and line range or test node ID;
* command and result for executed tests;
* whether the evidence came from `B:` or `T:`.

A claim such as "fixed" is valid only when current source **and** a passing
test support it. A commit message, changelog, or task status alone is not
evidence.

## 5. Mock and scripted-adapter limits MUST be stated explicitly

For each mocked boundary, state both what it proves and what it does not:

* provider mocks and scripted adapters prove payload shape, parsing, framing,
  cancellation, error plumbing, and exit-envelope logic, not model competence,
  real token/VRAM use, or provider latency;
* permission mocks prove configured policy routing and fail-closed harvesting,
  not real OS sandbox enforcement or resistance to adversarial model output;
* storage mocks and temporary SQLite prove schema, validation, redaction, and
  atomic-write logic, not multi-process concurrency or production secrets;
* server `TestClient` proves dependency order, locks, and event filtering, not
  live multi-client HTTP, reverse proxies, or deployment exposure.

Live provider runs must record provider, model, endpoint, test command, result,
and whether any repository mutation occurred. An unreachable local provider is
reported as `blocked` (`blokeeritud`); a reachable provider with a model failure
is `defect` (`defekt`) only when the failure is reproducible in the tested code
path.

## 6. Documentation and Test Freshness are part of the audited artifact

Compare `README.md`, `ARCHITECTURE.md`, `docs/SPEC.md`, and `docs/TASKLIST.md`
against live code. Mark optimistic or stale capability/status claims as
`FAIL — defect` (`defekt`), and update documentation only after the underlying
behavior is verified. Do not restore old documentation claims without validating
every claim against current code.

Verify test freshness alongside every removed, changed, or added feature:
flag tests that only exercise deleted, retired, or unwired code paths as
`FAIL — defect` (`defekt`), and require tests to be updated or removed in lockstep
with code changes.

## 7. Deliverables

The saved report MUST contain:

1. executive decisions for supervised local, unattended, and server use;
2. PASS/FAIL check table with mandatory reason tags and evidence;
3. findings grouped as Critical, High, Medium, Low;
4. a dependency-ordered remediation plan where each task has description,
   file locations, prerequisites, complexity, and impact;
5. an explicit section on mock limitations and live-provider results;
6. a final statement of what was changed versus what remains documented only.

All report and documentation text is written in English. Compliance labels may
retain legacy Estonian tokens in parentheses when an earlier report requires
them, but explanations, evidence, and conclusions are English.
