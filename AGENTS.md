# CodingAgent Contributor Guide

## Source Of Truth

- Treat the live implementation and tests as authoritative.
- `docs/SPEC.md` defines the mandatory engineering specification and non-negotiable system invariants that must be followed for all changes.
- `docs/TASKLIST.md` tracks the prioritized remediation and gap-closure tasks derived from system audits.
- `docs/audit/audit-instructions.md` defines the audit scope and required report structure.
- `README.md` (the start), `docs/GUIDE.md` (everything else) and `ARCHITECTURE.md` describe the current implementation and must be updated when behavior, commands, boundaries, or safety guarantees change.
- Do not restore deleted historical documentation without validating every claim against current code.

## Environment

- Python 3.11 or newer is required.
- Install development dependencies with `python -m pip install -e '.[dev]'`.
- The installed command is `codingagent` and maps to `src.main:main`.
- Use `python -m pytest`, `python -m ruff`, and `python -m mypy` so the active environment is explicit.
- Run the related tests while you work, and one full run at the end: `python -m pytest tests/unit tests/e2e -n auto --dist loadfile` takes about a quarter of the time. A test uses `tmp_path` as its project, never `/tmp` itself.
- `pyproject.toml` is the dependency source of truth. `requirements.txt` supports a legacy startup script and may differ.

## Development Commands

```bash
python scripts/gates.py          # full offline gate: 3 ruff + 2 mypy + pytest
python scripts/gates.py lint     # the three ruff gates only
python scripts/gates.py types    # the two mypy gates only
python scripts/gates.py pytest   # the full offline pytest suite only
python scripts/gates.py --list   # inspect the frozen command table
```

`scripts/gates.py` is the single gate entry point (DP-14 item 10): it owns
the canonical command table — frozen by `tests/unit/test_quality_gate_pins.py`,
so changing a gate is a deliberate two-file edit (table + pin) — and the CI
quality job calls the same table for its lint and type steps, so local and CI
verdicts cannot drift. The pytest gate covers the five offline suites (unit,
integration, integration_real, acceptance, e2e) with the CI unit-job marker
filter (excludes `real_llm`, `strata`, `basalt`,
`quarantine`); `tests/benchmarks` stays a CI-only scope.

The repo-wide mypy gate and the strict-island mypy gate are both exit-code
gates: the island (typed core: messaging, pipeline, redaction) additionally
fails on untyped defs, `Any` returns, implicit re-exports, and stale
`type: ignore` comments. There is no error-count budget for either command.
The scoped `B,ASYNC,S` ruff gate (bugbear + asyncio + bandit-style security
over `src/` and `tui/`) is likewise an exit-code gate; its legacy deferrals
live in `pyproject.toml` `[tool.ruff.lint.per-file-ignores]` and must not be
widened silently. Focused work may still call `python -m ruff`/`-m mypy`
directly; the gates.py table is the canonical full-gate definition.

Run focused tests for every changed module. Do not require a live provider for ordinary tests. Mark or isolate network and provider-dependent tests.

Local pre-commit hooks (`.pre-commit-config.yaml`, pinned revisions) mirror the three ruff gate verdicts — the ruff hook rev must equal the dev-dependency ruff version — plus file hygiene; run `pre-commit install` once per clone and `pre-commit run --all-files` before pushing. CI remains the authoritative gate; secret scanning stays a CI job (full-history gitleaks).

## Architecture Rules

- Keep `src/main.py` as the dispatch boundary. Keep Textual UI code under `tui/` and do not import UI modules into core orchestration; TUI presentation modules must talk to backend/CLI services only through `AgentBridge` / `BridgeUiServicesMixin`.
- Model-controlled calls must go through `Orchestrator.execute_tool()` and `tool_execution_pipeline.py`. Do not call registered tool functions or `ToolRegistry.call()` from a new agent integration.
- New mutating tools require explicit permission metadata, workspace confinement, read-before-write behavior where applicable, input validation, audit/trace events, and rollback behavior or an explicit non-revertible contract.
- New shell paths must use the shared bash security and sandbox facilities. Do not add raw `subprocess` execution for model-generated input.
- A program from the project — the project's interpreter, its test runner and its build tools — starts only through the sandbox path (`src.tools.sandbox.run_sandboxed`), never a raw `subprocess`: a program of the project must not reach the real project outside the sandbox (SEC-3, review of 2026-12-30).
- On Windows a program given by its name is looked for in the current folder first, and that is the project: its `git.exe` or `node.exe` would run instead of the system one (SEC-4, review of 2026-12-31). CodingAgent sets `NoDefaultCurrentDirectoryInExePath` for its own name-based calls (`windows_programs.never_from_the_current_folder`, called from `main()`); the sandboxed shell commands are scrubbed of it and keep the rule of Windows. A fixed-argv harness call resolves its program by whole path (`windows_programs.trusted_program`) or avoids the name entirely (`_winapi.CreateJunction`, never `cmd /c mklink`).
- Preserve cancellation, timeout, token-budget, and loop-limit behavior in graph changes.
- Module-size limits are one-way ratchets and must stay green: `src/core/orchestration/pipeline/` modules ≤ 400 LOC, graph node files ≤ 600 LOC, all other `src/`/`tui/tui_src/` modules ≤ 800 LOC with per-file legacy ceilings (e.g. `src/tools/_bash_safety.py` at 990). Ceilings may only be lowered by splitting a module — never raised — and new monoliths are forbidden.
- Use typed event definitions in `src/core/messaging/` for cross-component communication rather than direct UI coupling.
- Treat provider responses, repository content, memory, web/MCP content, and hook output as untrusted input.

## Security Rules

- Never commit or log API keys, OAuth tokens, passwords, credentials, private keys, or raw sensitive tool output.
- CI scans the full git history with a version-pinned gitleaks against `.gitleaks.toml`. Allowlist entries must stay path-AND-shape scoped (`condition = "and"`, concrete `paths` + `regexes`) to triaged false positives (synthetic test fixtures, detection code, indexer digests); never add a global or broad suppression. Adding a synthetic secret to tests is a two-file edit: scoped config entry + `tests/unit/test_quality_gate_pins.py` inventory pin, same commit.
- Do not put secrets into prompts, session stores, execution traces, logs, or exports.
- Fail closed when a permission, sandbox, validation, or workspace-boundary dependency cannot enforce its contract.
- Revalidate or block redirect targets for any network-fetch or remote MCP client implementation; validate both initial and final destinations.

## Documentation Rules

- Update `docs/GUIDE.md`, and `README.md` where the start changes, when installation, commands, configuration, or operational safety changes.
- Update `ARCHITECTURE.md` when a runtime path, component boundary, graph selection, persistence mechanism, or trust boundary changes.
- Update the latest audit report (`docs/audit/2026-12-02-full-engineering-audit.md` or newer) only when resolving or reassessing an audit item; include source evidence and tests.
- Keep documentation factual. State limitations rather than presenting unfinished or disabled systems as available capabilities.

## Current High-Risk Areas

- All model tiers run the unified 6-stage `AgentRunner` loop (`initialize -> agent_loop -> [approval | verify | compact | finalize]`).
- Shell sandboxing fails closed by default; unconfined opt-out requires explicit override (`CODINGAGENT_SANDBOX_ALLOW_UNENFORCED=1`). macOS SBPL and Windows isolation remain high-attention areas.
- Evidence-based completion contracts and revision-bound `ValidationDebtTracker` guard completion, but prompt classification and verifier receipts must remain robust against adversarial inputs.
- Outbound MCP clients (`stdio`, `http`, `sse`, `ws`) and web fetch paths require strict SSRF, redirect, and nonce-envelope containment.
- Read paths, logs, CLI/TUI exports, and traces require strict fail-closed secret redaction.

Any change in these areas needs focused regression coverage and a review of the audit report.
