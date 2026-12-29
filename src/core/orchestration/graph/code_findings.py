"""Coding principles that can be read from a change, without a model (FA26-49).

Only clear cases: each finding names a line that the change added.  Matters of taste
are left to the linter of the project and to the reader.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, List, Set

from src.core.orchestration.graph.untried_conditions import added_lines, files_of_the_run, is_source
from src.core.quality.weak_tests import weak_test_problems

_MOST = 6
_LONGEST_FUNCTION = 80
_LEFTOVER = re.compile(
    r"\b(?:TODO|FIXME|XXX)\b|\b(?:breakpoint|pdb\.set_trace)\s*\(|^\s*debugger\b|\bconsole\.log\s*\(\s*['\"]?debug",
    re.IGNORECASE,
)


def _is_silent(handler: ast.ExceptHandler) -> bool:
    broad = handler.type is None or (isinstance(handler.type, ast.Name) and handler.type.id in ("Exception", "BaseException"))
    return broad and all(isinstance(s, (ast.Pass, ast.Continue)) for s in handler.body)


def find_code_problems(path: str, before: str, after: str) -> List[str]:
    added: Set[int] = added_lines(before, after)
    lines = after.splitlines()
    found = [
        f"- {path}:{number} unfinished or debug code: `{lines[number - 1].strip()[:80]}`"
        for number in sorted(added)
        if _LEFTOVER.search(lines[number - 1])
    ]
    if not path.endswith(".py"):
        return found
    try:
        tree = ast.parse(after)
    except (SyntaxError, ValueError, RecursionError):
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.lineno in added and _is_silent(node):
            found.append(f"- {path}:{node.lineno} hides every error: catch the expected one, or report it")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno in added:
            size = (node.end_lineno or node.lineno) - node.lineno + 1
            if size > _LONGEST_FUNCTION:
                found.append(f"- {path}:{node.lineno} `{node.name}` has {size} lines: split it into parts with one job each")
    return found


def code_problems(orchestrator: Any) -> List[str]:
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    found: List[str] = []
    for name, before in files_of_the_run(orchestrator):
        if is_source(name) and (root / name).is_file():
            found += find_code_problems(name, before or "", (root / name).read_text(encoding="utf-8", errors="replace"))
    # Q2: a test of the run that proves little is worse than a leftover TODO,
    # so it comes first, at most three, worst first (weak_test_problems).
    return (weak_test_problems(orchestrator) + found)[:_MOST]


__all__ = ["code_problems", "find_code_problems"]
