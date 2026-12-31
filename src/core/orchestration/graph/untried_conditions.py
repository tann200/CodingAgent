"""Find the conditions that a change added, so that the model can try them (FA26-49).

A model tests the example from the task and stops.  What it misses often sits behind
a condition it wrote itself: ``if there is no next item: return``.  Those places can be
read from the change, so the harness names them instead of hoping that the model
looks.  The list holds only code from the change, nothing about a particular task.
"""

from __future__ import annotations

import ast
import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Set, Tuple

_MOST = 8
_SOURCE_SUFFIXES = frozenset(
    {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".go", ".rs", ".java", ".kt", ".cs", ".c", ".cc", ".cpp", ".h",
     ".hpp", ".rb", ".php", ".swift", ".scala", ".gd"}
)
_NOT_THE_CHANGE = re.compile(
    r"(?i:(^|/)(tests?|testing|__tests__|specs?)/|(^|/)test_[^/]*$|(_test|\.test|\.spec)\.\w+$)|(^|/)\."
    r"|(?<![\w.])[A-Z]\w*Tests?\.cs$|(^|[./])[A-Z]\w*\.Tests/",
)
_TEST = re.compile(
    r"(?i:(^|/)(tests?|testing|__tests__|specs?)/|(^|/)test_[^/]*$|(_test|\.test|\.spec)\.\w+$)"
    r"|(?<![\w.])[A-Z]\w*Tests?\.cs$|(^|[./])[A-Z]\w*\.Tests/",
)
#: Whole words only: ``template.js`` and ``debugger.py`` are no scratch files.
_SCRATCH = re.compile(r"(^|/)_*(?:(?i:repro(?:duce|duction|ducer)?|scratch|tmp|temp|debug|final_check)(?![a-z])|(?i:try_))[^/]*(/|$)")
#: Written by a tool, long, and nothing to review.
_MADE = re.compile(r"(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|[^/]+\.(lock|min\.js|min\.css|map|svg|csv|log|patch))$", re.IGNORECASE)
_OTHER_LANGUAGES = re.compile(r"^\s*(?:\}\s*)?(if|else\s+if|elsif|unless|guard|catch|rescue|for|foreach|while)\b")


@dataclass(frozen=True)
class Condition:
    """A place where the new code does less, or stops."""

    path: str
    line: int
    code: str
    kind: str  # "leaves", "error", "loop" or "only_if"

    def describe(self) -> str:
        meaning = {
            "leaves": "leaves early",
            "error": "handles an error",
            "loop": "a failure in one round stops the others",
            "only_if": "does nothing otherwise",
        }[self.kind]
        return f"- {self.path}:{self.line} `{self.code}` ({meaning})"


_ORDER = {"loop": 0, "leaves": 1, "error": 2, "only_if": 3}


def added_lines(before: str, after: str) -> Set[int]:
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False)
    return {
        number + 1
        for tag, _a, _b, start, end in matcher.get_opcodes()
        if tag in ("insert", "replace")
        for number in range(start, end)
    }


def _short(text: str) -> str:
    text = " ".join(text.split()).replace("`", "'")
    return text if len(text) <= 110 else text[:107] + "..."


#: Calls that only collect values; a loop of these seldom fails halfway.
_COLLECTS = frozenset({"add", "append", "appendleft", "discard", "extend", "insert", "setdefault", "update"})


def _acts_unguarded(node: ast.AST) -> bool:
    """Whether a loop body calls something for its effect, outside any ``try``."""
    if isinstance(node, (ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.For, ast.AsyncFor, ast.While)):
        return False
    if isinstance(node, ast.Expr):
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(call, ast.Call):
            return not (isinstance(call.func, ast.Attribute) and call.func.attr in _COLLECTS)
    return any(_acts_unguarded(child) for child in ast.iter_child_nodes(node))


def _python_conditions(path: str, source: str, added: Set[int]) -> List[Condition]:
    found: List[Condition] = []

    def visit(node: ast.AST, guarded: bool) -> None:
        line = getattr(node, "lineno", 0)
        if line in added:
            if isinstance(node, ast.If):
                last = node.body[-1]
                if isinstance(last, (ast.Return, ast.Continue, ast.Break, ast.Raise)):
                    found.append(Condition(path, line, _short(f"if {ast.unparse(node.test)}: {ast.unparse(last)}"), "leaves"))
                elif not node.orelse:
                    found.append(Condition(path, line, _short(f"if {ast.unparse(node.test)}:"), "only_if"))
            elif isinstance(node, ast.ExceptHandler):
                name = ast.unparse(node.type) if node.type else ""
                found.append(Condition(path, line, _short(f"except {name}".strip() + ":"), "error"))
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)) and not guarded:
                if any(_acts_unguarded(child) for child in node.body):
                    head = (
                        f"while {ast.unparse(node.test)}:"
                        if isinstance(node, ast.While)
                        else f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}:"
                    )
                    found.append(Condition(path, line, _short(head), "loop"))
        for child in ast.iter_child_nodes(node):
            visit(child, guarded or isinstance(node, ast.Try))

    visit(ast.parse(source), False)
    return found


def find_conditions(path: str, before: str, after: str) -> List[Condition]:
    """The conditions, error handlers and loops that the change from *before* added."""
    added = added_lines(before, after)
    if not added:
        return []
    if path.endswith(".py"):
        try:
            return _python_conditions(path, after, added)
        except (SyntaxError, ValueError, RecursionError):
            return []
    kinds = {"catch": "error", "rescue": "error", "for": "loop", "foreach": "loop", "while": "loop"}
    found = []
    for number, text in enumerate(after.splitlines(), 1):
        match = _OTHER_LANGUAGES.match(text) if number in added else None
        if match:
            kind = kinds.get(match.group(1).lower())
            if kind != "loop":
                found.append(Condition(path, number, _short(text), kind or "only_if"))
    return found


def is_source(name: str) -> bool:
    """Whether *name* is code that the change is about: no test and no scratch file."""
    name = name.replace("\\", "/")
    return (
        Path(name).suffix.lower() in _SOURCE_SUFFIXES
        and not _NOT_THE_CHANGE.search(name)
        and not is_scratch(name)
    )


def is_shown(name: str) -> bool:
    """Whether a reviewer has to see *name*: also pages, styles, settings and documents."""
    name = name.replace("\\", "/")
    return not (_NOT_THE_CHANGE.search(name) or is_scratch(name) or _MADE.search(name))


def is_test(name: str) -> bool:
    return Path(name).suffix.lower() in _SOURCE_SUFFIXES and bool(_TEST.search(name.replace("\\", "/")))


def is_scratch(name: str) -> bool:
    return bool(_SCRATCH.search(name.replace("\\", "/")))


_OWN_NOTE = re.compile(r"(?:^|[\\/])\.codingAgent[\\/](?:TODO\.md|todo\.json|todo_goal\.txt|TASK_STATE\.md|ACTIVE\.md)(?:\.bak[.\d]*)?$")


def is_own_note(name: str) -> bool:
    """HL-10: a note that CodingAgent keeps for itself, such as its list of steps.
    It is no part of the change: a reviewer called it a broken rule of the task."""
    return bool(_OWN_NOTE.search(name))


def files_of_the_run(orchestrator: Any) -> List[Tuple[str, Optional[str]]]:
    """``(name, text before the run)`` of each changed file; ``None``: it is new."""
    manager = getattr(orchestrator, "rollback_manager", None)
    step = getattr(orchestrator, "_step_snapshot_id", None)
    if manager is None or not isinstance(step, str):
        return []
    snapshots, _meta = manager._load_snapshot_data(step)
    return [
        (str(item.path).replace("\\", "/"), str(item.content or "") if item.exists else None)
        for item in snapshots or []
        if not is_own_note(str(item.path))
    ]


def changed_conditions(orchestrator: Any) -> List[Condition]:
    """Compare the files of the running step with their state before it."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    found: List[Condition] = []
    for name, before in files_of_the_run(orchestrator):
        if is_source(name) and (root / name).is_file():
            after = (root / name).read_text(encoding="utf-8", errors="replace")
            found += find_conditions(name, before or "", after)
    return sorted(found, key=lambda c: (_ORDER[c.kind], c.path, c.line))[:_MOST]


__all__ = [
    "Condition",
    "added_lines",
    "changed_conditions",
    "files_of_the_run",
    "find_conditions",
    "is_own_note",
    "is_scratch",
    "is_shown",
    "is_source",
    "is_test",
]
