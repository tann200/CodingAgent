---
name: quality-engineering
description: Risk-based QE, boundary/property tests & mutation mindset.
author: CodingAgent
tags: [quality, testing, qe, tdd, property-testing, mutation, regression, reliability]
compatibility: [CodingAgent]
version: 1.0.0
---

# Skill: Quality Engineering

## When to Use
Load this skill when designing test suites, hardening critical modules, fixing subtle regressions, reviewing PR quality, or verifying that tests genuinely catch defects rather than merely exercising code paths.

## Core Principles
1. **Evidence over intuition**: A passing syntax check or high line coverage is not proof of correctness. Every claim of quality must point to an observed, reproducible test execution.
2. **Test contracts, not internals**: Exercise public APIs, CLI commands, HTTP handlers, or tool dispatch boundaries. Mock external I/O (network, clock, filesystem outside `tmp_path`, third-party providers) — never mock the unit under test.
3. **Red-Green Regression Pinning**: For every bug fix, first write a minimal test that reproduces the defect and fails for the right reason, then apply the smallest surgical fix, then confirm the test passes.

## Risk-Based Test Design Matrix
Before writing tests, partition the input space and failure modes systematically:

1. **Equivalence Classes & Boundaries**:
   - Empty / zero / `None` / whitespace-only / single-element / exact-limit / limit+1 / negative / NaN / infinity.
   - Unicode (emoji, RTL, combining marks, non-ASCII paths), very long strings, malformed encodings.
2. **State & Lifecycle Transitions**:
   - Idempotency (calling twice), out-of-order calls, partial failure mid-operation, rollback/cleanup after exception, resource closure (`with` / file handles / DB connections).
3. **Concurrency & Ordering** (when shared state, async, or files are involved):
   - Race conditions, cancellation mid-flight, timeouts, deterministic tie-breaking on equal sort keys.
4. **Error & Contract Paths**:
   - Assert exact error type/status/code and that partial writes or stale state are NOT left behind on failure.
   - Verify no sensitive data leaks in error payloads or logs.

## Advanced Verification Techniques
- **Property-Based & Fuzz Testing**: For parsers, serializers, planners, state machines, and validators, test round-trip invariants (`decode(encode(x)) == x`), monotonicity, idempotency, and crash-freedom on malformed inputs (use `hypothesis` if installed, or deterministic seeded generators).
- **Mutation-Testing Mindset**: For every critical assertion, mentally (or briefly) ask: *"If I flip `>=` to `>`, invert this `if`, drop a validation check, or return early, does at least one test fail?"* Replace weak assertions (`assert res is not None`, `assert len(x) > 0`) with exact behavioral assertions.
- **Snapshot & Golden Discipline**: Keep golden fixtures small, human-readable, and deterministic (no wall-clock timestamps, random UUIDs, or OS-dependent paths).

## Test Hygiene & Anti-Flake Rules
- **Zero hidden coupling**: No reliance on test execution order, global mutable singletons without cleanup/reset, real wall-clock `sleep()`, live network calls, or external LLM providers in unit/integration tests.
- **Fast feedback loop**: Run targeted tests first (`pytest tests/unit/test_<module>.py -q --tb=short`), then related integration tests, then linter/typechecker (`ruff`, `mypy`, `tsc`, `cargo clippy`, `go vet`).
- **Keep tests synchronized**: Whenever behavior, schemas, CLI flags, or error contracts change, update or remove obsolete tests in the same change — never leave dead or skipped tests hiding regressions.
- **No weakened assertions**: Never delete, loosen, or `xfail` a meaningful failing test just to make CI green; diagnose whether the code or the spec changed.
