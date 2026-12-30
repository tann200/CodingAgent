"""Bash Gate 1 quote-aware scan and Gate 3 approval-digest relaxation.

Extracted from ``src/tools/_bash_safety.py`` so both modules stay within the
repo module-size ratchet.  All helpers are re-exported from
``src.tools._bash_safety`` (and ``src.tools._bash_exec``) for backward
compatibility.
"""

from __future__ import annotations

import os
import re as _re
from typing import List, Optional

from src.core.orchestration.approval_gate import is_bash_digest_approved
from src.tools._security import (
    BASH_STRICT_ALLOWLIST,
    CODE_EXEC_FLAGS,
    CODE_EXEC_INTERPRETERS,
    DANGEROUS_PATTERNS as _DANGEROUS_PATTERNS,
)
from src.tools.bash_security import split_shell_segments
from src.tools.command_approval import (
    compute_bash_action_digest as _compute_bash_action_digest,
)
from src.tools.sandbox_setting import counts_without_sandbox


# ---------------------------------------------------------------------------
# Gate 1 (naive operator block) — quote-aware variant
# ---------------------------------------------------------------------------
# Shell metacharacters only carry meaning OUTSIDE quotes.  The legacy scan
# stripped every quote character first, so ``;`` inside an argument string
# (e.g. ``python3 -c "a; b"``) false-positived and user-approved commands
# never executed.  The shared helper below fixes that without weakening the
# block:
#
#   * Operator patterns (``&&``, ``||``, ``;``, `` | ``, redirects, ``$(``,
#     backtick — a hardcoded frozenset) are matched against a length-
#     preserving mask where quoted/escaped content is blanked out.
#   * Every other pattern (destructive words, paths, and anything added at
#     runtime via ``add_dangerous_pattern()``) keeps the legacy
#     whitespace-normalised, quote-stripped substring scan, so quoted
#     decoys like ``rm '-rf' /`` still block.
#   * Command substitution stays visible inside double quotes (the shell
#     still interprets it there); backslash escapes are honoured per POSIX
#     quoting rules; an unclosed quote fails closed by leaving the
#     remainder visible.
_GATE1_OPERATOR_PATTERNS: frozenset = frozenset(
    {
        "&&",
        "||",
        ";",
        " | ",
        ">",
        ">>",
        "<",
        "$(",
        "`",
    }
)

_MASK_CHAR = " "


def _mask_quoted_shell_text(text: str) -> str:
    """Length-preserving mask of shell-inert characters inside *text*.

    *text* must already be whitespace-normalised and lower-cased.  The
    return value has the same length: characters the shell would treat as
    literal (single-quote content, double-quote content except ``$(``,
    backticks and escape pairs, and backslash-escaped characters outside
    quotes) are replaced with spaces.  An unclosed quote fails closed: the
    remainder of the text stays visible so operators in it still match.
    """
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            # Single quotes: everything until the next ' is literal (no
            # escape processing — POSIX).
            out.append(ch)
            i += 1
            start = len(out)
            while i < n and text[i] != "'":
                out.append(_MASK_CHAR)
                i += 1
            if i < n:
                out.append(text[i])  # closing quote
                i += 1
            else:
                out[start:] = list(text[start:])  # unclosed → fail closed
        elif ch == '"':
            out.append(ch)
            i += 1
            start = len(out)
            while i < n and text[i] != '"':
                c2 = text[i]
                if c2 == "\\" and i + 1 < n:
                    # Escape pair inside double quotes stays visible so the
                    # escaped character cannot terminate the quote.
                    out.append(c2)
                    out.append(text[i + 1])
                    i += 2
                elif text.startswith("$(", i):
                    # Command substitution is live inside double quotes.
                    out.append("$(")
                    i += 2
                elif c2 == "`":
                    out.append("`")
                    i += 1
                else:
                    out.append(_MASK_CHAR)
                    i += 1
            if i < n:
                out.append(text[i])  # closing quote
                i += 1
            else:
                out[start:] = list(text[start:])  # unclosed → fail closed
        elif ch == "`":
            # Backtick command substitution: keep the backticks visible,
            # mask the content.
            out.append(ch)
            i += 1
            start = len(out)
            while i < n and text[i] != "`":
                if text[i] == "\\" and i + 1 < n:
                    out.append(text[i])
                    out.append(text[i + 1])
                    i += 2
                else:
                    out.append(_MASK_CHAR)
                    i += 1
            if i < n:
                out.append(text[i])
                i += 1
            else:
                out[start:] = list(text[start:])  # unclosed → fail closed
        elif ch == "\\" and i + 1 < n:
            # Escaped character outside quotes is literal — mask both.
            out.append(_MASK_CHAR)
            out.append(_MASK_CHAR)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


# Refused only for want of a yes; the rest of the list is refused also after one.
_A_YES_IS_ENOUGH = frozenset({"rmdir ", "git push"})


def _check_gate1_dangerous_patterns(command: str, said_yes: bool = False) -> Optional[str]:
    """Quote-aware Gate 1 scan; return the first matched pattern or None.

    Shared by ``bash()`` and ``bash_readonly()``.  Operator patterns are
    matched against the quote-aware mask; all other patterns are matched
    against the whitespace-normalised, quote-stripped text (legacy scan).
    """
    normalized = _re.sub(r"\s+", " ", command).lower()
    stripped = normalized.replace("'", "").replace('"', "")
    masked = _mask_quoted_shell_text(normalized)
    inline = _plain_inline_code(command)
    if inline is not None:  # started without a shell, so the code itself is no shell text
        normalized = stripped = masked = " ".join(inline[:2] + inline[3:]).lower()
    for pattern in _DANGEROUS_PATTERNS:
        if said_yes and pattern in _A_YES_IS_ENOUGH:
            continue
        if pattern in _GATE1_OPERATOR_PATTERNS:
            if pattern in masked:
                return pattern
        else:
            word = _WORDS.get(pattern)
            if word.search(stripped) if word else pattern in stripped:
                return pattern
    return None


# As parts of other words these are harmless: "model x", "--format json", "asphalt".
_WORDS = {
    word: _re.compile(rf"(?<![\w-]){word}(?!\w)" if word[-1] != " " else rf"(?<![\w-]){word}")
    for word in ("del ", "rmdir ", "format ", "shutdown", "reboot", "halt", "poweroff")
}
_INLINE = {"python": ("-c",), "python3": ("-c",), "node": ("-e", "-p", "-pe", "--eval", "--print")}


def _plain_inline_code(command: str) -> Optional[List[str]]:
    """The words of ``python -c CODE`` or ``node -e CODE`` when the user runs without a sandbox.

    ``"sandbox": "optional"`` lets the model write a script and run it; the same code as an
    argument can do nothing more.  No shell is started for it (FA26-66).
    """
    if BASH_STRICT_ALLOWLIST or not counts_without_sandbox():
        return None
    try:
        segments, operators = split_shell_segments(command)
    except ValueError:
        return None
    words = segments[0] if len(segments) == 1 and not operators else []
    if len(words) > 2 and words[1] in _INLINE.get(words[0], ()):
        return words
    return None


def _is_code_exec_flag(interpreter: str, part: str) -> bool:
    """Return True if part is an inline code execution flag for interpreter."""
    base = os.path.basename(interpreter).lower()
    is_interp = (
        base in CODE_EXEC_INTERPRETERS
        or base.startswith(("python", "node", "ruby", "php"))
    )
    if not is_interp:
        return False
    if part == "-" or part.startswith(("--eval=", "--execute=", "--print=")):
        return True
    if part in CODE_EXEC_FLAGS or (base.startswith("node") and part in ("-p", "--print")):
        return True
    if part.startswith("-") and not part.startswith("--"):
        # Match combined short flags: -Bc, -Ic, -p (node), -R/-B/-E/-F (php), etc.
        flags = part[1:]
        if any(ch in ("c", "e", "r") for ch in flags):
            return True
        if base.startswith("node") and "p" in flags:
            return True
        if base.startswith("php") and any(ch in ("R", "B", "E", "F") for ch in flags):
            return True
    return False


def _gate3_digest_relaxes_inline_code(
    first_cmd: str,
    cmd_parts: List[str],
    seg_str: str,
    workdir,
    sandbox_allows_python_c: bool,
) -> bool:
    """True only when the interactive gate approved this exact bash action.

    Approval-context channel: when the interactive gate resolved Allow for
    this EXACT command + workdir pair, the gate recorded its action digest
    (see approval_gate.py / pipeline/permissions.py).  A matching digest
    relaxes ONLY the Gate 3 inline-code-execution block for python/python3
    ``-c``; every other gate stays unchanged.  Never trusted on exceptions —
    an error or an empty channel fails closed (blocked).
    """
    if (
        sandbox_allows_python_c
        or os.path.basename(first_cmd) not in ("python", "python3")
        or not any(_is_code_exec_flag(first_cmd, p) for p in cmd_parts[1:])
    ):
        return False
    try:
        return bool(
            is_bash_digest_approved(
                _compute_bash_action_digest(seg_str, workdir=workdir)
            )
        )
    except Exception:
        return False
