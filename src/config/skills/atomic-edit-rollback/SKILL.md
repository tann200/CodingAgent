---
name: atomic-edit-rollback
description: Surgical, fault-tolerant file mutation with pre-write syntax validation, exact-match replacement, and deferred rollback recovery.
author: CodingAgent
tags: [editing, safety, atomic-write, rollback, refactoring]
compatibility: [Claude Code, Cursor, Copilot, CodingAgent, Agensi]
version: 1.0.0
---

# Skill: Atomic Edit & Rollback Recovery

Apply this skill whenever editing code or configuration files. It prevents clobbering existing code, avoids introducing syntax errors, and guarantees clean rollbacks when failures occur.

## When to Use
Before any `write_file`, `edit_file_atomic`, `edit_by_line_range`, `multiedit`, or `apply_patch` call on an existing file.

## Core Rules

1. **Read-Before-Write Invariant**
   - Never write or edit an existing file without reading it first in the current session.
   - Verify the exact lines, indentation, quote style, and trailing newlines surrounding the target block.

2. **Atomic Precise Replacements**
   - Prefer exact string replacement (`old_string` -> `new_string`) over full-file overwrites.
   - Include 2-4 surrounding context lines so `old_string` is unique within the file.
   - Preserve existing formatting exactly.

3. **Pre-Write Verification**
   - Validate proposed content in memory before committing to disk.
   - Check AST/syntax validity for the target language. If a syntax error is detected, reject the write and adjust the replacement.
   - Confirm the write stays inside the workspace and does not touch secret files, `.git` internals, or symlinks that escape confinement.

4. **Deferred Rollback & Surgical Retry**
   - If a multi-step task fails on step N, do not discard progress from steps 1..N-1.
   - Inspect the exact diagnostic, apply a surgical fix, then retry.
   - Execute rollback only when the recovery budget is exhausted or the user requests cancellation.

## Failure Mode Checklist

| Symptom | Root Cause | Remedy |
|---------|------------|--------|
| `old_string not found` | Whitespace mismatch or stale file state | Re-read with `read_file` to capture fresh content. |
| `SyntaxError: unexpected EOF` | Truncated edit or unclosed delimiter | Ensure closing braces/parens are present in `new_string`. |
| Read-before-write violation | File not inspected in session | Call `read_file` before any edit/write tool. |
