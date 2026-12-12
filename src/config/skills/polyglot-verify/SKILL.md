---
name: polyglot-verify
description: Multi-language syntax, type, and test verification suite with zero-overhead compiler invocation across Python, TypeScript/JavaScript, Go, Rust, and C/C++.
author: CodingAgent
tags: [verification, testing, syntax, polyglot, quality]
compatibility: [Claude Code, Cursor, Copilot, CodingAgent, Agensi]
version: 1.0.0
---

# Skill: Polyglot Verification

Apply this skill whenever code in any language has been modified or generated, before declaring a task complete or requesting user review. Proactively detect syntax regressions, broken imports, missing types, and broken test assertions.

## Strategy
Always verify changes locally and hierarchically:
1. **Pre-flight Syntax Check**: zero-dependency compilation/AST parse first (fastest feedback).
2. **Type Diagnostics / Linters**: static type checker and linter execution.
3. **Targeted Test Execution**: run only tests directly related to modified modules before wider regression suites.
4. **Baseline Deduplication**: never fail on preexisting issues in untouched files. Only flag new errors introduced by the current changes.

## Language Protocols

### Python
- **Syntax**: `python -m py_compile <file.py>` (instant AST check).
- **Type Checking**: `python -m mypy <file.py> --ignore-missing-imports`.
- **Linting**: `python -m ruff check <file.py>`.
- **Unit Testing**: `python -m pytest <test_file.py> -q -p no:logging`.

### TypeScript & JavaScript
- **Syntax & Execution**: `node --check <file.js>` for pure JS syntax.
- **Type Checking**: `npx tsc --noEmit` or `tsc --project tsconfig.json --noEmit`.
- **Linting**: `npx eslint <file> --max-warnings 0`.
- **Testing**: `npm test -- <test_spec>`.

### Go
- **Syntax & Types**: `go vet ./...` or `go build -v -o /dev/null ./...`.
- **Testing**: `go test -v -run <TestName> ./...`.

### Rust
- **Fast Syntax & Check**: `cargo check --tests`.
- **Linting**: `cargo clippy -- -D warnings`.
- **Testing**: `cargo test --test <test_name>`.

### C / C++
- **Syntax Verification**: `clang -fsyntax-only <file.c>` or `g++ -fsyntax-only <file.cpp>`.
- **Build / Test**: `make test` or `ctest`.

## Execution Discipline
- If verification fails with a syntax error, do not panic or revert immediately. Read the error line, inspect surroundings, and apply a surgical edit.
- If a test fails, verify whether the test had stale expectations or the implementation had a logic flaw.
- Keep execution confined to the workspace root.
- After fixing, rerun the exact check that failed before moving on.
