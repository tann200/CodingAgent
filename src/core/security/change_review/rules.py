"""S9: the rules of a project, enforced or advice.

A rule is a sentence and, where possible, a check.  It is stored for the
user, beside the profile, in the preferences of the user — a file in the
project cannot answer for the user.  The kinds that are enforced: a file
that must not change (refused in ``Orchestrator.execute_tool`` before the
edit, with the rule as the reason; shell commands are covered by the check
of changed files after them), no new package without asking, a command that
must pass before "done", text or a call not allowed in new lines, a new
address that needs a test, and most lines of a new file or function.
Everything else is advice, and the list says which is which.

A sentence becomes a check with one call to the model, and the user sees it
before it counts (``propose_rule`` and ``shown_line``).  What does not fit
a kind stays advice; nothing is forced into a kind.  The other enforced
kinds are steps in ``quality_steps``: an open one ends as **Not finished**.
The user can allow an exception for one task (``allow_exception``); the
model cannot, and the receipt names it (``rules_receipt_note``).

``AGENTS.md``, ``CLAUDE.md``, ``.cursorrules`` and the like: the rules found
in them count only after a yes (``import_rules``), with a hash of the file.
When the file changes, only what is new is shown (``pending_rules``).  A
rule from such a file can only forbid more: it cannot allow a command, turn
a check off, or name a command that then runs by itself — a command always
needs its own yes, shown in full.

This module is the rule itself — its kinds, its storage, its check, the
refusal before the edit and the exceptions.  ``rule_enforcement`` is the
other half: the model proposal, the import, and the steps of
``quality_steps``.
"""

from __future__ import annotations

import fnmatch
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

#: The kinds that are enforced.  Everything else is advice.
NEVER_CHANGE = "never_change"
NO_NEW_PACKAGE = "no_new_package"
COMMAND_PASSES = "command_passes"
NO_NEW_TEXT = "no_new_text"
NEW_ADDRESS_NEEDS_TEST = "new_address_needs_test"
SIZE = "size"
ADVICE = "advice"
ENFORCED_KINDS = frozenset({NEVER_CHANGE, NO_NEW_PACKAGE, COMMAND_PASSES, NO_NEW_TEXT, NEW_ADDRESS_NEEDS_TEST, SIZE})

#: The tools that change files — the rule of a file that must not change is
#: checked against all of them before the edit.
_CHANGING_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "edit_code_block",
        "multiedit",
        "apply_patch",
        "create_file",
        "delete_file",
        "rename_file",
        "lsp_rename",
        "move_file",
    }
)

# ---------------------------------------------------------------------------
# Storage — beside the profile, in the preferences of the user.
# ---------------------------------------------------------------------------


def _entry(root: Any) -> Dict[str, Any]:
    from src.core.security.change_review import profiles

    entry = profiles.project_entry(root)
    return entry if isinstance(entry, dict) else {}


def _stored_rules(entry: Mapping[str, Any]) -> List[Dict[str, Any]]:
    found = entry.get("rules")
    if not isinstance(found, list):
        return []
    return [dict(one) for one in found if isinstance(one, dict) and str(one.get("text") or "").strip()]


def rules_of(root: Any) -> List[Dict[str, Any]]:
    """The rules of this project, as stored for the user."""
    return _stored_rules(_entry(root))


def _exceptions(entry: Mapping[str, Any]) -> List[Dict[str, Any]]:
    found = entry.get("exceptions")
    if not isinstance(found, list):
        return []
    return [one for one in found if isinstance(one, dict)]


def add_rule(root: Any, text: str, *, kind: str = ADVICE, check: Optional[Dict[str, Any]] = None, source: str = "user") -> Dict[str, Any]:
    """Store one rule for the user.  A rule that cannot be stored raises: a
    rule that was not stored is not called stored (S8 review, point 2 — the
    change is applied on the file's fresh content inside the locked
    read-modify-write).  The same text replaces the rule it repeats."""
    from src.core.security.change_review import profiles
    from src.core.user_prefs import update_prefs

    sentence = str(text or "").strip()[:400]
    if not sentence:
        raise ValueError("a rule is a sentence")
    kind = str(kind or ADVICE)
    if kind not in ENFORCED_KINDS and kind != ADVICE:
        kind = ADVICE

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(profiles._entry_from_data(data, root))
        rules = [one for one in _stored_rules(entry) if str(one.get("text") or "") != sentence]
        rules.append(
            {
                "text": sentence,
                "kind": kind,
                "check": dict(check) if isinstance(check, dict) else {},
                "source": str(source)[:100],
                "added": date.today().isoformat(),
            }
        )
        entry["rules"] = rules
        profiles._put_entry_in_data(data, root, entry)
        return data

    saved = update_prefs(_apply, strict=True)
    stored = [one for one in _stored_rules(saved if isinstance(saved, dict) else {}) if str(one.get("text") or "") == sentence]
    return dict(stored[0]) if stored else {"text": sentence, "kind": kind, "check": dict(check or {}), "source": source}


def remove_rule(root: Any, text: str) -> bool:
    """Remove one rule; ``False`` when it was not there.  A removal that
    cannot be stored raises — it is not called removed."""
    from src.core.security.change_review import profiles
    from src.core.user_prefs import update_prefs

    sentence = str(text or "").strip()
    if not any(str(one.get("text") or "") == sentence for one in rules_of(root)):
        return False

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(profiles._entry_from_data(data, root))
        entry["rules"] = [one for one in _stored_rules(entry) if str(one.get("text") or "") != sentence]
        profiles._put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply, strict=True)
    return True


def rules_listing(root: Any) -> str:
    """What ``/rules`` shows: every rule with its kind — the list says which
    is enforced and which is advice."""
    rules = rules_of(root)
    if not rules:
        return "No rules of this project. Add one with /rules."
    lines = ["Rules of this project:"]
    for number, rule in enumerate(rules, 1):
        kind = str(rule.get("kind") or ADVICE)
        label = "enforced" if kind in ENFORCED_KINDS else "advice"
        lines.append(f"{number}. [{label}] {rule.get('text')}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The check of a kind — what is broken, and what the user sees.
# ---------------------------------------------------------------------------


def validate_check(kind: str, check: Any) -> str:
    """Why the check of *kind* is broken; ``""`` when it is fine.  A broken
    rule is open: a run with it never says "done"."""
    holder = check if isinstance(check, dict) else {}
    if kind == NEVER_CHANGE:
        paths = holder.get("paths")
        if not isinstance(paths, list) or not paths or not all(isinstance(one, str) and one.strip() for one in paths):
            return "the paths to protect are missing or not a list of texts"
    elif kind == COMMAND_PASSES:
        if not str(holder.get("command") or "").strip():
            return "the command that must pass is missing"
    elif kind == NO_NEW_TEXT:
        pattern = holder.get("pattern")
        if not isinstance(pattern, str) or not pattern.strip():
            return "the text that is not allowed is missing"
        try:
            re.compile(pattern)
        except re.error as exc:
            return f"the pattern {pattern!r} does not compile ({exc})"
    elif kind == SIZE:
        for key in ("max_file_lines", "max_function_lines"):
            value = holder.get(key)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value <= 0):
                return f"{key} must be a positive whole number"
    elif kind in (NO_NEW_PACKAGE, NEW_ADDRESS_NEEDS_TEST, ADVICE):
        return ""
    else:
        return f"the kind {kind!r} is not known"
    return ""


def shown_line(rule: Mapping[str, Any]) -> str:
    """The line the user sees before the rule counts — what the check really
    does, in the words of the plan: "Never change files below ``legacy/``.
    Enforced before each edit."  Nothing of the model is taken as worded."""
    kind = str(rule.get("kind") or ADVICE)
    raw = rule.get("check")
    check: Dict[str, Any] = raw if isinstance(raw, dict) else {}
    broken = validate_check(kind, check)
    if broken:
        return f"Rule broken: {broken}. It does not count until it is fixed."
    if kind == NEVER_CHANGE:
        places = ", ".join(f"`{one}`" for one in check.get("paths") or [])
        return f"Never change files below {places}. Enforced before each edit."
    if kind == NO_NEW_PACKAGE:
        return "No new package without asking. Checked before the run ends."
    if kind == COMMAND_PASSES:
        return f"`{check.get('command')}` must pass before the run ends. Checked before the run ends."
    if kind == NO_NEW_TEXT:
        return f'No "{check.get("pattern")}" in new lines. Checked before the run ends.'
    if kind == NEW_ADDRESS_NEEDS_TEST:
        return "A new address needs a test. Checked before the run ends."
    if kind == SIZE:
        limit = check.get("max_file_lines") or 200
        return f"At most {limit} lines in a new file. Checked before the run ends."
    return f"{rule.get('text')}. Advice — listed, not enforced."


# ---------------------------------------------------------------------------
# The refusal before the edit — a file that must not change.
# ---------------------------------------------------------------------------


def _norm(text: Any) -> str:
    value = str(text or "").replace("\\", "/").strip()
    if not value:
        return ""
    trailing = value.endswith("/")
    try:
        value = os.path.normpath(value).replace("\\", "/")
    except (OSError, ValueError):
        pass
    value = value.casefold().lstrip("/")
    if trailing and value and not value.endswith("/"):
        value += "/"  # normpath drops the trailing slash; the pattern keeps it
    return value


def _path_matches(target: Any, patterns: Any) -> bool:
    """Whether *target* is one of the protected *patterns*.  Upper and lower
    case are one (Windows); ``legacy/`` protects the folder and everything
    below it; ``legacy/**`` too; ``*.lock`` is a glob."""
    folded = _norm(target)
    if not folded or not isinstance(patterns, list):
        return False
    for pattern in patterns:
        shape = _norm(pattern)
        if not shape:
            continue
        if shape.endswith("/**"):
            shape = shape[:-2].rstrip("/") + "/"
        if shape.endswith("/"):
            if folded.startswith(shape) or ("/" + shape) in ("/" + folded):
                return True
        elif fnmatch.fnmatch(folded, shape):
            return True
    return False


def _target_paths(name: str, args: Mapping[str, Any], root: Any) -> List[str]:
    """Every path this tool call changes, relative to the project when it can
    be told.  A rename changes two: the one it leaves and the one it enters."""
    base = Path(str(root or "."))
    out: List[str] = []
    for key in ("path", "file_path", "src_path", "old_path", "new_path", "dst_path", "dest"):
        value = args.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.replace("\\", "/")
        try:
            candidate = Path(text)
            resolved = (candidate if candidate.is_absolute() else base / candidate).resolve()
            relative = str(resolved.relative_to(base.resolve())).replace("\\", "/")
            out.append(relative if not relative == "." else text)
        except (OSError, ValueError):
            out.append(os.path.normpath(text).replace("\\", "/"))
    return out


def rule_refusal(orch: Any, name: str, args: Any) -> Optional[Dict[str, Any]]:
    """S9: the refusal before the edit.  A tool that changes files into a
    place a ``never_change`` rule protects is refused, with the rule as the
    reason.  A broken ``never_change`` rule fails closed: every edit is
    refused until the rule is fixed, because the place it protects cannot be
    told.  Shell commands are not refused here — they are covered by the
    check of changed files after them (``open_rule_requests``)."""
    if name not in _CHANGING_TOOLS:
        return None
    root = str(getattr(orch, "working_dir", "") or ".")
    task_key = str(getattr(orch, "_current_task_id", "") or "")
    protected = [one for one in rules_of(root) if str(one.get("kind")) == NEVER_CHANGE]
    if not protected:
        return None
    targets = _target_paths(name, args if isinstance(args, dict) else {}, root)
    for rule in protected:
        text = str(rule.get("text") or "")
        raw = rule.get("check")
        check: Dict[str, Any] = raw if isinstance(raw, dict) else {}
        broken = validate_check(NEVER_CHANGE, check)
        if broken:
            return {
                "ok": False,
                "error": f'Project rule is broken: {broken} — "{text}" cannot be enforced. Fix or remove the rule.',
                "error_code": "project_rule_broken",
            }
        for target in targets:
            if not target or not _path_matches(target, check.get("paths")):
                continue
            if has_exception(root, text, task_key):
                continue
            return {
                "ok": False,
                "error": f'Rule of this project: "{text}". {target} must not change (enforced before each edit).',
                "error_code": "project_rule",
            }
    return None


# ---------------------------------------------------------------------------
# The exceptions — the user's, for one task; the model cannot; the receipt names it.
# ---------------------------------------------------------------------------


def has_exception(root: Any, rule_text: str, task_key: str) -> bool:
    if not task_key:
        return False
    return any(
        str(one.get("rule") or "") == str(rule_text) and str(one.get("task") or "") == task_key
        for one in _exceptions(_entry(root))
    )


def allow_exception(root: Any, rule_text: str, task_key: str) -> None:
    """The user allows one rule for one task.  The model cannot do this — no
    tool stores an exception; only the window does.  Ten stand at most."""
    from src.core.security.change_review import profiles
    from src.core.user_prefs import update_prefs

    rule = str(rule_text or "").strip()[:400]
    task = str(task_key or "").strip()[:200]
    if not rule or not task:
        raise ValueError("an exception is a rule and a task")

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(profiles._entry_from_data(data, root))
        items = [
            one
            for one in _exceptions(entry)
            if not (str(one.get("rule") or "") == rule and str(one.get("task") or "") == task)
        ]
        items.append({"rule": rule, "task": task, "since": date.today().isoformat()})
        entry["exceptions"] = items[-10:]
        profiles._put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply, strict=True)


def rules_receipt_note(root: Any, task_key: str) -> str:
    """What the receipt says about the rules: the exceptions the user allowed
    for this task, named.  Empty when there are none."""
    if not str(task_key or "").strip():
        return ""
    excepted = [
        str(one.get("rule") or "")
        for one in _exceptions(_entry(root))
        if str(one.get("task") or "") == str(task_key)
    ]
    if not excepted:
        return ""
    return " Rule excepted by the user for this task: " + "; ".join(f'"{text}"' for text in excepted) + "."




__all__ = [
    "ADVICE",
    "COMMAND_PASSES",
    "ENFORCED_KINDS",
    "NEVER_CHANGE",
    "NEW_ADDRESS_NEEDS_TEST",
    "NO_NEW_PACKAGE",
    "NO_NEW_TEXT",
    "SIZE",
    "add_rule",
    "allow_exception",
    "has_exception",
    "remove_rule",
    "rule_refusal",
    "rules_listing",
    "rules_of",
    "rules_receipt_note",
    "shown_line",
    "validate_check",
]
