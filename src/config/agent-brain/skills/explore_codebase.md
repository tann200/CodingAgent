---
name: explore_codebase
description: Read-only reconnaissance playbook for mapping entrypoints, symbols, and call chains.
triggers: [explore, unfamiliar code, new project, onboarding, understand codebase]
roles: [scout, analyst, planning, coding]
---
# Skill: Explore Codebase

## When to Use
Apply when you need to understand an unfamiliar codebase before making changes, or when a task touches areas you have not mapped yet.

## Strategy
Orient broadly first (structure + history), then find entry points, then trace the specific path your change touches. Batch reads to save turns and summarise before acting.

## Execution Steps

### Phase 1: Orient (2–3 minutes)

Use `glob(pattern="*")` for top-level files. If available, use `git_read(action="log", max_count=10)` for recent history.

Look for: `README.md`, `pyproject.toml`/`package.json`/`Cargo.toml`, `Makefile`, `docker-compose.yml`.

### Phase 2: Find Entry Points

- **Python**: `main.py`, `__main__.py`, `app.py`, `cli.py`
- **TypeScript/JS**: `index.ts`, `main.ts`, `App.tsx`, `server.ts`
- **Go**: `main.go`, `cmd/`
- **Rust**: `src/main.rs`, `src/lib.rs`

Use `glob(pattern="**/main.*")`; if available, use `find_symbol` to look up a named entry point.

### Phase 3: Trace the Relevant Path

Once you know the entry point:
1. Use `grep` to find a symbol's definition and candidate callers.
2. If available, use `lsp(action="references", path=..., line=..., col=...)` at the definition for language-aware references.
3. Read the matching lines to distinguish actual calls from mentions.

### Phase 4: Batch Independent Reads

Request independent `read_file` calls in the same turn, one path per call.

### Phase 5: Summarise Before Acting

Before making any changes, write a one-paragraph summary:
- What the relevant code does
- Which files will be affected
- What the correct approach is

Only then proceed to make changes.
