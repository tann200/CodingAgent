"""What the user allowed for as long as this window is open (TUI-26).

Two things, both chosen by the user in the window and never by a project, a model or a file:

* *allowed kinds*: ``git diff`` allowed once for the session covers every ``git diff``;
* *turbo*: nothing is asked any more.

Only the question is left out.  What CodingAgent refuses (secret files, paths outside of the
project, the denylist, the sandbox) stays refused, and the audit log is written as before.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Sequence

_lock = threading.Lock()
_kinds: set[str] = set()
_turbo = False

# The word after these programs says what they do.
_WITH_SUBCOMMAND = {
    "git", "npm", "npx", "pnpm", "yarn", "bun", "pip", "uv", "cargo", "go", "dotnet", "docker", "make", "gradle", "mvn",
    "node", "deno", "ruby", "php", "gh", "kubectl", "terraform", "poetry",
}
_PYTHON = {"python", "python3", "py"}


def _program(word: str) -> str:
    return Path(word.replace("\\", "/")).name.lower().removesuffix(".exe")


def _kind(words: list[str]) -> str:
    program = _program(words[0])
    rest = words[1:]
    if program == "git" and rest[:1] == ["-C"]:
        rest = rest[2:]
    if program in _PYTHON or program.startswith("python3."):
        if rest[:1] == ["-m"] and len(rest) > 1:
            return f"python -m {rest[1]}"
        return "python -c" if rest[:1] == ["-c"] else f"python {next((w for w in rest if not w.startswith('-')), '')}".strip()
    if program in _WITH_SUBCOMMAND:
        return f"{program} {next((w for w in rest if not w.startswith('-')), '')}".strip()
    return program


def kinds_of(tool: str, command: str = "") -> list[str]:
    """What a yes for the session covers; the user reads it before saying yes."""
    if tool != "bash":
        return [f"tool {tool}"]
    from src.tools.bash_security import split_shell_segments

    try:
        segments = [words for words in split_shell_segments(command)[0] if words]
    except ValueError:
        segments = []
    return list(dict.fromkeys(_kind(words) for words in segments)) or [command.strip()]


_READERS = {"ls", "cat", "grep", "head", "tail", "wc", "pwd", "echo", "stat", "file", "git", "dir", "type"}
_OTHER_RIGHTS = {"sudo", "su", "doas", "runas"}
_JOINS = {"&&", ";", "|"}


def only_reads(command: str, workdir: object) -> bool:
    """True for a look into the project, such as ``git diff | head -20``: nobody needs to be asked for it.

    Anything that is not plainly so - a variable, a file outside of the project, a program that
    is not in the short list - is asked for as before.
    """
    from src.tools._bash_safety import _check_git_command_safety
    from src.tools.bash_security import split_shell_segments

    if not workdir or any(sign in command for sign in ("$", "`", "~", "%", "\n")):
        return False
    try:
        segments, joins = split_shell_segments(command)
        root = Path(str(workdir)).resolve()
        if not root.is_dir() or not segments or not all(segments) or not set(joins) <= _JOINS:
            return False
        for words in segments:
            if words[0].lower() not in _READERS:
                return False
            if words[0].lower() == "git" and (words[1:2] in ([], ["-C"], ["-c"]) or not _check_git_command_safety(words)[0]):
                return False
            for word in words[1:]:
                for part in {word, word.partition("=")[2]} - {""}:
                    place = (root / part).resolve()
                    if place != root and root not in place.parents:
                        return False
    except (OSError, ValueError, RuntimeError):
        return False
    return True


def user_said_yes(command: str, workdir: object, reasons: Sequence[str] = ()) -> bool:
    """True when the user allowed exactly this command, now or for the session: then it is not refused for want of a yes.

    A yes does not reach further than the project and the rights of the user: no ``sudo``, no move to
    another folder. Blocked patterns, the denylist, secret files and the sandbox are checked elsewhere, always.
    """
    from src.core.orchestration.approval_gate import is_bash_digest_approved
    from src.tools.command_approval import compute_bash_action_digest

    if _program((command.split() or [""])[0]) in _OTHER_RIGHTS:
        return False
    if any(reason.startswith(("sudo", "su ", "doas")) or "escapes workspace" in reason or "resolved" in reason for reason in reasons):
        return False
    return is_bash_digest_approved(compute_bash_action_digest(command, workdir=workdir))


def allow_for_session(tool: str, command: str = "") -> None:
    with _lock:
        _kinds.update(kinds_of(tool, command))


def set_turbo(on: bool) -> None:
    global _turbo
    with _lock:
        _turbo = bool(on)


def turbo() -> bool:
    return _turbo


def allowed(tool: str, command: str = "") -> bool:
    """True when the user has said yes to this for the session."""
    if _turbo:
        return True
    kinds = kinds_of(tool, command)
    with _lock:
        return bool(kinds) and all(kind in _kinds for kind in kinds)


def allowed_kinds() -> list[str]:
    with _lock:
        return sorted(_kinds)


def forget() -> None:
    global _turbo
    with _lock:
        _kinds.clear()
        _turbo = False


__all__ = ["allow_for_session", "allowed", "allowed_kinds", "forget", "kinds_of", "only_reads", "set_turbo", "turbo", "user_said_yes"]
