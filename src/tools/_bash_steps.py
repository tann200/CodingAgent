"""Run simple command chains without a shell (FA26-19).

Without an enforcing OS sandbox (always the case on Windows) any unquoted shell
operator is refused, because the text would reach a shell.  Models use a few of
them all the time: ``a && b``, ``a ; b``, ``| tail -20`` and ``2>&1``.

This module never starts a shell.  It splits such a line into simple commands,
and ``bash()`` runs each one on its own.  Every command passes exactly the checks
it would pass as a separate call, and all are checked before the first one runs.
So a chain can do nothing that the same commands could not do one by one.
Filters (``head``, ``tail``, ``grep``, ``wc -l``) are applied here to the captured
text; no process is started for them.

On when the user runs without a sandbox (``"sandbox": "optional"``, FA26-66).
``CODINGAGENT_COMMAND_CHAINS=1`` or ``0`` decides otherwise.  When off, every unquoted
operator is refused.

Everything else stays refused: writing to files, reading from files, background
jobs, ``||``, newlines, substitution, grouping and pipes into other programs.
"""

from __future__ import annotations

import os
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.tools.sandbox_setting import counts_without_sandbox

_STDERR = re.compile(r"2>(?P<to>&1|\s?/dev/null)(?=\s|$|[|;&])")
_UNSUPPORTED = frozenset("<>`(){}\n\r")
_MAX_STEPS = 8
_MAX_GREP_LINE = 2_000

Filter = Callable[[List[str]], List[str]]


@dataclass
class Step:
    command: str
    needs_success: bool = False  # joined with "&&" to the step before it
    filters: List[Filter] = field(default_factory=list)
    stderr: str = "keep"  # keep | merge | drop


def enabled_steps(command: str) -> Optional[List[Step]]:
    """``parse_steps``, or None while the operator has not opted in."""
    return parse_steps(command) if chains_enabled() else None


def chains_enabled() -> bool:
    chosen = os.environ.get("CODINGAGENT_COMMAND_CHAINS", "")
    return chosen == "1" or (not chosen and counts_without_sandbox())


def parse_steps(command: str) -> Optional[List[Step]]:
    """Split *command*; None unless every part of it is supported."""
    pieces = _split(command)
    if pieces is None:
        return None
    steps: List[Step] = []
    for joiner, text, stderr in pieces:
        text = text.strip()
        if not text:
            return None
        if joiner == "|":
            made = _make_filter(text)
            if made is None or not steps or stderr != "keep":
                return None
            steps[-1].filters.append(made)
        else:
            steps.append(Step(text, needs_success=joiner == "&&", stderr=stderr))
    plain = len(steps) == 1 and not steps[0].filters and steps[0].stderr == "keep"
    return None if plain or len(steps) > _MAX_STEPS else steps


def _split(command: str) -> Optional[List[Tuple[str, str, str]]]:
    """Quote-aware split into ``(joiner, text, stderr)``."""
    pieces: List[Tuple[str, str, str]] = []
    joiner, stderr, current, quote = "", "keep", "", ""
    i = 0
    while i < len(command):
        char = command[i]
        if quote:
            current += char
            if char == "\\" and quote == '"' and i + 1 < len(command):
                current += command[i + 1]
                i += 1
            elif char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
            current += char
        elif char == "\\":
            if i + 1 >= len(command) or command[i + 1] in "\r\n":
                return None
            current += command[i:i + 2]
            i += 1
        elif char == "2" and (not current or current[-1].isspace()) and (
            found := _STDERR.match(command, i)
        ):
            stderr = "merge" if found["to"] == "&1" else "drop"
            i = found.end() - 1
        elif char in _UNSUPPORTED or command.startswith(("||", "|&", "$("), i):
            return None
        elif char in ";|&":
            if char == "&" and command[i:i + 2] != "&&":
                return None
            pieces.append((joiner, current, stderr))
            joiner = "&&" if char == "&" else char
            stderr, current = "keep", ""
            i += len(joiner) - 1
        else:
            current += char
        i += 1
    if quote:
        return None
    pieces.append((joiner, current, stderr))
    return pieces


# -- filters ----------------------------------------------------------------


def _make_filter(text: str) -> Optional[Filter]:
    try:
        argv = shlex.split(text)
    except ValueError:
        return None
    if not argv:
        return None
    name, args = argv[0], argv[1:]
    if name in ("head", "tail"):
        count = _line_count(args)
        if count is None:
            return None
        if name == "head":
            return lambda lines: lines[:count]
        return lambda lines: lines[-count:] if count else []
    if name == "cat" and not args:
        return lambda lines: lines
    if name == "wc" and args == ["-l"]:
        return lambda lines: [str(len(lines))]
    if name == "grep":
        return _make_grep(args)
    return None


def _line_count(args: List[str]) -> Optional[int]:
    if not args:
        return 10
    found = re.fullmatch(r"-(?:n ?)?(\d{1,6})", " ".join(args))
    return int(found[1]) if found else None


def _make_grep(args: List[str]) -> Optional[Filter]:
    flags, before, after = "", 0, 0
    patterns: List[str] = []
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if around := re.fullmatch(r"-([ABC])(\d{0,4})", arg):  # lines around a match
            count = around[2] or (rest.pop(0) if rest else "")
            if not re.fullmatch(r"\d{1,4}", count):
                return None
            before = int(count) if around[1] in "BC" else before
            after = int(count) if around[1] in "AC" else after
        elif arg.startswith("-") and not patterns:
            flags += arg[1:]
        else:
            patterns.append(arg)
    if len(patterns) != 1 or set(flags) - set("ivEFnc"):
        return None
    source = patterns[0]
    if "F" in flags:
        source = re.escape(source)
    elif "E" not in flags:
        source = _basic_to_python(source)
    # The pattern runs inside this process: refuse forms that can take very long.
    if re.search(r"\)[*+?{]", source) or len(re.findall(r"[*+{]", source)) > 3:
        return None
    try:
        pattern = re.compile(source, re.IGNORECASE if "i" in flags else 0)
    except re.error:
        return None

    def apply(lines: List[str]) -> List[str]:
        hits = [
            (number, line) for number, line in enumerate(lines, 1)
            if (pattern.search(line[:_MAX_GREP_LINE]) is not None) != ("v" in flags)
        ]
        if "c" in flags:
            return [str(len(hits))]
        if not before and not after:
            return [f"{number}:{line}" if "n" in flags else line for number, line in hits]
        found = {number for number, _ in hits}
        shown = sorted({n for hit in found for n in range(max(1, hit - before), min(len(lines), hit + after) + 1)})
        out: List[str] = []
        for last, number in zip([0, *shown], shown, strict=False):
            if out and number > last + 1:
                out.append("--")
            mark = ":" if number in found else "-"
            out.append(f"{number}{mark}{lines[number - 1]}" if "n" in flags else lines[number - 1])
        return out

    return apply


def _basic_to_python(pattern: str) -> str:
    """In a basic expression ``| + ? ( ) { }`` are special only after a backslash."""
    out, i = "", 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\" and i + 1 < len(pattern):
            following = pattern[i + 1]
            out += following if following in "|+?(){}" else char + following
            i += 1
        else:
            out += "\\" + char if char in "|+?(){}" else char
        i += 1
    return out


# -- execution --------------------------------------------------------------


def _change_directory(command: str, workdir: Path, root: Path) -> Optional[Path]:
    """Target of ``cd DIR``, or None when it is not a directory below *root*."""
    try:
        argv = shlex.split(command.replace("\\", "/"))
    except ValueError:
        return None
    if len(argv) != 2:
        return None
    target = (workdir / argv[1]).resolve()
    return target if target.is_dir() and target.is_relative_to(root) else None


def run_steps(
    command: str,
    steps: List[Step],
    workdir: Path,
    timeout_secs: float,
    *,
    refuse: Callable[[str, Path], Optional[Dict[str, Any]]],
    run_one: Callable[[str, Path, float], Dict[str, Any]],
) -> Dict[str, Any]:
    """Check every step, then run them in order; one combined result."""
    root = workdir.resolve()
    where: List[Path] = []
    current = root
    for step in steps:
        if step.command.split()[0] == "cd":
            target = _change_directory(step.command, current, root)
            if target is None or step.filters:
                return {"status": "error", "error": (
                    f"'{step.command}': only directories inside the workspace are allowed. "
                    "Nothing was run.")}
            current = target
        else:
            refusal = refuse(step.command, current)
            if refusal is not None:
                return {**refusal, "error": (
                    f"{refusal.get('error')} (in '{step.command}'; nothing was run)")}
        where.append(current)

    deadline = time.monotonic() + timeout_secs
    stdout, stderr = "", ""
    result: Dict[str, Any] = {"status": "ok", "returncode": 0}
    extra: Dict[str, Any] = {}
    enforced = True
    for step, directory in zip(steps, where, strict=True):
        if step.needs_success and result.get("returncode") != 0:
            continue
        if step.command.split()[0] == "cd":
            result = {"status": "ok", "returncode": 0}
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            # The chain is one command with one timeout: once the shared budget is gone
            # the chain stops, instead of handing every remaining step a fresh second.
            return {
                "status": "error", "command": command, "stdout": stdout, "stderr": stderr,
                "returncode": -1, "interrupted": True,
                "return_code_interpretation": "timeout",
                "error": (
                    f"Command stopped after {timeout_secs:g} seconds; the output so far is kept. Run less "
                    "(for tests: only the files near your change), or set timeout_secs up to 600."
                ),
                "no_output_expected": not stdout.strip() and not stderr.strip(),
            }
        result = run_one(step.command, directory, max(1.0, remaining))
        out, err = str(result.get("stdout") or ""), str(result.get("stderr") or "")
        if step.stderr == "merge":
            out, err = out + err, ""
        elif step.stderr == "drop":
            err = ""
        if step.filters:
            lines = out.splitlines()
            for apply in step.filters:
                lines = apply(lines)
            out = "".join(line + "\n" for line in lines)
        stdout += out
        stderr += err
        enforced = enforced and result.get("sandbox_enforced") is True
        extra.update({k: True for k in ("stdout_truncated", "stderr_truncated") if result.get(k)})
        if result.get("status") != "ok":  # refused, not found, timed out
            return {**result, "command": command, "stdout": stdout, "stderr": stderr}
    code = result.get("returncode")
    return {
        "status": "ok", "command": command, "stdout": stdout, "stderr": stderr,
        "returncode": code, "sandbox_enforced": enforced, "interrupted": False,
        "no_output_expected": not stdout.strip() and not stderr.strip(),
        **({"return_code_interpretation": f"exit_code:{code}"} if code else {}),
        **extra,
    }


__all__ = ["Step", "chains_enabled", "enabled_steps", "parse_steps", "run_steps"]
