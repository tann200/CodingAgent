---
name: dry
description: Avoid unnecessary code duplication while preventing premature cross-file abstractions.
---

# Skill Name: The DRY Principle (Don't Repeat Yourself)

## When to Use
This skill should be applied when encountering duplicate code blocks, repetitive logic, or opportunities for abstraction. It's essential for improving code maintainability, reducing bugs, and enhancing readability.

## Strategy
The core strategy involves proactively identifying and eliminating redundancy by consolidating similar code into a single, reusable component. This requires careful analysis to ensure that abstractions are appropriate and do not lead to over-engineering.

## Execution Steps
1.  **Redundancy Detection:**
    *   Before implementing new complex functions or classes, use structural search tools (e.g., `grep`) to check for existing similar logic.
    *   Prioritize searching common utility folders (`src/utils`, `helpers`, `lib`, `scripts`) for existing abstractions before creating new ones.
2.  **Scope Adherence (The Sandbox Rule):**
    *   **Local Duplication:** If duplication is found *within* the current target file, extract it into a local helper function or class within that file.
    *   **Cross-file Duplication:** If duplication is detected across multiple files and a shared abstraction is warranted, avoid unrelated rogue refactors; plan a focused sequence of isolated edits (create helper, then update call sites) within the task's scope.
3.  **Avoid Hasty Abstractions (AHA):**
    *   Only consolidate code if the logic genuinely represents the same business domain or core functionality. Avoid abstracting merely "similar-looking" code if their underlying purposes differ, as this can lead to over-engineering and increased complexity.
