"""SM-6 — one "what else does this affect?" check before finishing.

Experiment, off by default: ``CODINGAGENT_FINISH_CHECK=1``.

Small models fix the reported case and stop.  The SM-4 known case
(click-3362, twice) scored 0.2 because eight failed tests were sibling
paths of the same change and were never exercised.  This module asks
once, with facts filled in by code — never another model call — before
accepting a completion declaration:

* only MUTATING tasks, only when a source file actually changed;
* only with at least four turns left and nothing asked yet this run;
* only when there is something to say: other places that use the changed
  code, or test files that mention it and were not run;
* never turns a finished run into a failed one: the message rides the
  existing incomplete-turn nudge path (append-only, FA26-F4) and the
  model may finish again — the second declaration is accepted.

"Changed functions" are the top-level functions and classes defined in
each changed source file (``ast``), an over-approximation kept
deliberately: the point is to surface sibling call-sites, and the token
cap keeps the noise down.
"""

from __future__ import annotations

import ast
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

#: Experiment switch.  Off by default until the keep-rule decides.
FINISH_CHECK_ENV = "CODINGAGENT_FINISH_CHECK"

#: Verdict error code; the loop node rides it through the nudge path.
FINISH_CHECK_ERROR_CODE = "finish_check_sent"

#: The card's gate: only ask when the run can still act on the answer.
_MIN_TURNS_LEFT = 4

_TRUTHY = frozenset({"1", "true", "yes", "on"})

_SOURCE_SUFFIXES = frozenset(
    {
        ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx",
        ".go", ".rs", ".java", ".kt", ".rb", ".php", ".c", ".cc",
        ".cpp", ".h", ".hpp", ".cs", ".swift", ".scala", ".sh", ".sql",
    }
)

#: Directories skipped when scanning the workspace.
_SKIP_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", ".venv", "venv", "node_modules",
        "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
        "dist", "build", ".tox", ".codingAgent", ".idea", ".vscode",
    }
)

_MAX_SCAN_FILES = 2500
_MAX_FILE_BYTES = 512 * 1024
_MAX_CHANGED_FILES = 2
_MAX_NAMES_PER_FILE = 4
_MAX_OTHER_PLACES = 5
_MAX_OPEN_TESTS = 3
#: The card's message budget: under 120 tokens.
_MAX_MESSAGE_CHARS = 520
_MAX_MESSAGE_WORDS = 110


def finish_check_enabled() -> bool:
    """True when ``CODINGAGENT_FINISH_CHECK`` is set to a truthy value."""
    return os.environ.get(FINISH_CHECK_ENV, "").strip().lower() in _TRUTHY


def is_source_file(name: Any) -> bool:
    """True for paths with a source-code extension."""
    return Path(str(name)).suffix.lower() in _SOURCE_SUFFIXES


def _resolve_source_path(raw: Any, workdir: Path) -> Optional[Path]:
    """Return *raw* as an existing file path, or ``None``."""
    text = str(raw or "").strip()
    if not text:
        return None
    p = Path(text)
    if not p.is_absolute():
        p = workdir / p
    try:
        if p.is_file():
            return p
    except OSError:
        return None
    return None


def _defined_surface(path: Path) -> List[str]:
    """Top-level function/class names defined in *path*.

    An over-approximation of "changed functions" (module docstring).
    Never raises: an unparseable file simply has no surface.
    """
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except (OSError, SyntaxError, ValueError):
        return []
    names: List[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(str(node.name))
    return names[:_MAX_NAMES_PER_FILE]


def _relative(p: Path, workdir: Path) -> str:
    try:
        return p.relative_to(workdir).as_posix()
    except ValueError:
        return str(p)


def _is_test_file(name: str) -> bool:
    stem = Path(name).stem
    return stem.startswith("test_") or stem.endswith("_test")


def _scan_workspace(
    workdir: Path, names: List[str], changed: set
) -> Tuple[List[str], List[str]]:
    """One walk of *workdir*: other places using *names*, and test files
    that mention *names*.  Capped; never raises."""
    others: List[str] = []
    tests: List[str] = []
    scanned = 0
    try:
        for root, dirnames, filenames in os.walk(workdir):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fname in sorted(filenames):
                if scanned >= _MAX_SCAN_FILES:
                    return others, tests
                full = Path(root) / fname
                rel = _relative(full, workdir)
                if rel in changed:
                    continue
                scanned += 1
                try:
                    if full.stat().st_size > _MAX_FILE_BYTES:
                        continue
                    content = full.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if not any(name in content for name in names):
                    continue
                if _is_test_file(fname):
                    if len(tests) < _MAX_OPEN_TESTS:
                        tests.append(rel)
                elif len(others) < _MAX_OTHER_PLACES:
                    others.append(rel)
    except OSError:
        pass
    return others, tests


def _history_text(history: Optional[List[Dict[str, Any]]]) -> str:
    """Serialize *history* once, to test what the run already executed."""
    if not history:
        return ""
    try:
        return json.dumps(history, default=str)
    except (TypeError, ValueError):
        return " ".join(
            str(m.get("content") or "")
            for m in history
            if isinstance(m, dict)
        )


def _render(
    files: List[str],
    names: List[str],
    others: List[str],
    tests: List[str],
    instruction: str,
) -> str:
    lines: List[str] = []
    touched = ", ".join(f"`{f}`" for f in files)
    if names:
        defined = ", ".join(f"`{n}`" for n in names)
        lines.append(f"Before finishing: your change touched {touched}, which defines {defined}.")
    else:
        lines.append(f"Before finishing: your change touched {touched}.")
    if others:
        lines.append("Other places that use them: " + ", ".join(f"`{o}`" for o in others) + ".")
    if tests:
        lines.append(
            "Tests that mention them and were not run: "
            + ", ".join(f"`{t}`" for t in tests)
            + "."
        )
    lines.append(instruction)
    return "\n".join(lines)


def build_finish_check_message(
    files: List[str],
    names: List[str],
    others: List[str],
    tests: List[str],
) -> str:
    """Render the check message under the token cap.

    Every fact is code-filled; there is no model call.  When the full
    lists overflow the cap, items are dropped in order of decreasing
    usefulness (other places, then open tests, then names) before the
    mandatory instruction line is ever touched.
    """
    instruction = (
        "Check whether the same bug affects these. Run the listed tests. Then finish."
    )
    for o_count in range(len(others), -1, -1):
        for t_count in range(len(tests), -1, -1):
            for n_count in range(len(names), -1, -1):
                message = _render(files, names[:n_count], others[:o_count], tests[:t_count], instruction)
                if (
                    len(message) <= _MAX_MESSAGE_CHARS
                    and len(message.split()) <= _MAX_MESSAGE_WORDS
                ):
                    return message
    return _render(files, [], [], [], instruction)[
        :_MAX_MESSAGE_CHARS
    ].rsplit(" ", 1)[0]


def maybe_finish_check(
    *,
    task_type: str,
    modified_files: Any,
    workdir: Optional[str],
    turns_remaining: Optional[int],
    orchestrator: Any,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Optional[str]:
    """Return the check message when the run should be asked once.

    ``None`` means "send nothing": the switch is off, the task is not a
    code change, no source file changed, too few turns are left, the
    check was already sent this run, or nothing can be said (no other
    place uses the changed code and no test that mentions it is open).

    Marks *orchestrator* ``_finish_check_sent`` only when it returns a
    message, so a silent non-send never consumes the once-per-run
    allowance.  Never raises.
    """
    try:
        if not finish_check_enabled():
            return None
        if task_type != "mutating":
            return None
        if turns_remaining is None or turns_remaining < _MIN_TURNS_LEFT:
            return None
        if orchestrator is None or getattr(orchestrator, "_finish_check_sent", False):
            return None
        if not workdir:
            return None
        base = Path(str(workdir))
        if not base.is_dir():
            return None

        changed: set = set()
        files: List[str] = []
        names: List[str] = []
        for raw in modified_files or ():
            p = _resolve_source_path(raw, base)
            if p is None or not is_source_file(p):
                continue
            rel = _relative(p, base)
            if rel in changed:
                continue
            if len(files) >= _MAX_CHANGED_FILES:
                break
            changed.add(rel)
            files.append(rel)
            names.extend(n for n in _defined_surface(p) if n not in names)
        if not files or not names:
            # No source file changed, or nothing to point the model at.
            return None

        others, tests = _scan_workspace(base, names, changed)
        history_text = _history_text(history)
        if history_text:
            tests = [
                t
                for t in tests
                if Path(t).name not in history_text and t not in history_text
            ]
        if not others and not tests:
            # The card's trap: nothing else uses the code and no test is
            # open — send nothing.
            return None

        message = build_finish_check_message(files, names, others, tests)
        try:
            orchestrator._finish_check_sent = True
        except Exception:
            pass
        logger.info(
            "finish_check: asking once before completion (%d changed file(s))",
            len(files),
        )
        return message
    except Exception as exc:
        logger.debug("finish_check: skipped (non-fatal): %s", exc)
        return None
