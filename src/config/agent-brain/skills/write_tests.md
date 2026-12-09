---
name: write_tests
description: TDD & QE test playbook: red test, boundaries, green fix.
triggers: [test, unit test, pytest, coverage, TDD, regression, quality, property test]
roles: [reviewer, operational, debugger, tester]
---
# Skill: Write Tests

## When to Use
Apply when adding tests, implementing a new feature/module, or fixing a bug (pin the bug with a failing regression test first). For comprehensive risk-based/property/mutation strategies, also load `load_skill("quality-engineering")`.

## Strategy
Tests are executable specifications. A strong test exercises the real public contract and fails if the underlying logic is broken or mutated.

## Execution Steps

1. **Locate existing tests before creating a new file.**
   - Run `glob("tests/**/*<module_name>*")` to check for an existing test suite and match local fixture/naming conventions.

2. **Follow AAA (Arrange, Act, Assert) and descriptive naming.**
   - Name tests `test_<unit>_<behavior>_<condition>` (e.g. `test_parse_config_rejects_path_traversal`).
   - Keep one clear behavioral contract per test with exact assertions (avoid weak `assert result is not None` checks).

3. **Test through the real boundary.**
   - Call public functions, CLI entrypoints, or `Orchestrator.execute_tool()`. Mock only external I/O, clocks, or network boundaries — never mock the logic under test.

4. **Cover essential partitions & negative security cases.**
   - **Happy path**: canonical input -> exact expected output/side effects.
   - **Boundary values**: empty, zero, `None`, single item, max-size, Unicode/special chars.
   - **Error & rollback paths**: invalid inputs fail cleanly without leaving partial files or corrupted state.
   - **Security negatives** (when handling paths, commands, URLs, auth, or secrets): test traversal, injection, unauthorized access, and secret redaction (construct synthetic keys via runtime concatenation, never raw provider key literals).

5. **Keep tests fast, isolated, and deterministic.**
   - Use `tmp_path` and `monkeypatch`; avoid `time.sleep()`, live network calls, or execution-order dependence.

6. **Run & verify after editing.**
   - Run targeted tests via `bash` (`python -m pytest <test_path> -q --tb=short`) and confirm red -> green for bug fixes before finishing.
