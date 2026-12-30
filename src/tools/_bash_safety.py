"""Bash command safety, validation, policy, and sandbox helpers.

Extracted from ``src/tools/_bash_exec.py`` (TASK-43). All helpers are re-exported
from ``src.tools._bash_exec`` for backward compatibility.
"""

from __future__ import annotations

import logging
import os
import re as _re
import shlex
import sys
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.orchestration.approval_gate import (
    discard_bash_denied,
    is_bash_denied,
    register_bash_gate,
)
from src.core.orchestration.event_bus import get_event_bus as _get_event_bus
from src.core.security.redaction import is_secret_path
from src.tools import sandbox as _sandbox
from src.tools._approval import (
    TIER3_COMMANDS as _TIER3_COMMANDS,
    is_network_capable as _is_network_capable,
    is_tier3 as _is_tier3,
)
from src.tools._bash_gate1 import (  # noqa: F401  (re-exported for compatibility)
    _check_gate1_dangerous_patterns,
    _gate3_digest_relaxes_inline_code,
    _is_code_exec_flag,
    _mask_quoted_shell_text,
    _plain_inline_code,
)
from src.tools._security import (
    BASH_STRICT_ALLOWLIST,
    GATE5_DENY_HINT,  # noqa: F401
    GIT_SAFE_SUBCOMMANDS,
    RESTRICTED_ALLOWED_SUBCOMMANDS,
    RESTRICTED_COMMANDS,
    SAFE_COMMANDS,
    TAR_CREATE_FLAGS,
    TAR_EXTRACT_FLAGS,
    TEST_COMPILE_COMMANDS,
    needs_approval,
    not_allowed,
    is_workspace_venv_python,
)
from src.tools.command_approval import (  # noqa: F401
    autonomous_command_allowed as _autonomous_command_allowed,
    compute_bash_action_digest as _compute_bash_action_digest,
)
from src.tools.session_approvals import user_said_yes as _user_said_yes
from src.tools.tools_config import is_autonomous as _is_autonomous

_logger = logging.getLogger(__name__)


def _bx_attr(name: str, default: Any) -> Any:
    """Resolve *name* from ``src.tools._bash_exec`` when loaded so test patches apply."""
    mod = sys.modules.get("src.tools._bash_exec")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default


def _normalize_command(cmd: str) -> str:
    """Apply NFKC Unicode normalization and strip control characters.

    Prevents homoglyph bypasses (e.g. Cyrillic 'с' for ASCII 'c') and null-byte
    injection.  Normal whitespace (space, tab, newline) is preserved.
    """
    normalized = unicodedata.normalize("NFKC", cmd)
    return "".join(
        ch
        for ch in normalized
        if unicodedata.category(ch) not in ("Cc", "Cf") or ch in " \t\n\r"
    )


# Output size caps — tests import these directly from file_tools; the re-export
# there reads from here so the values are authoritative in this module.
_BASH_STDOUT_MAX = 16_384
_BASH_STDERR_MAX = 6_000  # raised from 2 KB — Python tracebacks routinely exceed 2 KB
# Token-based caps: when the tokenizer is available, these token budgets take
# precedence so the LLM never receives unexpectedly large context from a single
# bash call.  Byte caps remain as a safety net when tiktoken is unavailable.
_BASH_STDOUT_MAX_TOKENS = 2_000  # ~8 KB of typical code at 1 tok ≈ 4 chars
_BASH_STDERR_MAX_TOKENS = 600  # enough for a full Python traceback

# P2-T3: explicit denylist of commands that are unsafe regardless of flags.
# These supplement _DESTRUCTIVE_CMD_PATTERNS which checks flag-level restrictions.
# Operators can extend this list via agent_config.yaml bash_tool.command_denylist_extras.
_COMMAND_DENYLIST: frozenset = frozenset(
    {
        "nc",
        "ncat",
        "netcat",
        "telnet",
        "ftp",
        "sftp",
        "scp",
        "rsync",  # network exfiltration vectors (no-flag block)
        "mkfs",
        "fdisk",
        "parted",  # disk destruction
        "shutdown",
        "reboot",
        "halt",
        "poweroff",  # system control
        "crontab",  # persistence
    }
)


def _check_command_denylist(cmd: str) -> Optional[str]:
    """Return an error string if the first token of *cmd* is in _COMMAND_DENYLIST.

    Strips leading path components so ``/usr/bin/nc`` is treated as ``nc``.
    """
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return None  # malformed shell — let sandbox handle it
    if not tokens:
        return None
    binary = Path(tokens[0]).name  # /usr/bin/curl → curl
    if binary in _COMMAND_DENYLIST:
        return (
            f"Command '{binary}' is blocked by the CodingAgent tool policy. "
            "If this command is required, add it to the command_denylist_extras "
            "allowlist_override in agent_config.yaml."
        )
    return None


_DANGEROUS_GIT_FLAGS: frozenset[str] = frozenset(
    {
        "-c",
        "--config-env",
        "--exec-path",
        "--git-dir",
        "--work-tree",
        "--upload-pack",
        "--receive-pack",
    }
)

_MUTATING_BRANCH_FLAGS: frozenset[str] = frozenset(
    {"-d", "-D", "-m", "-M", "-c", "-C", "--delete", "--edit-description"}
)
_MUTATING_TAG_FLAGS: frozenset[str] = frozenset(
    {"-d", "-a", "-s", "-u", "-f", "--delete", "--force"}
)


def _check_git_command_safety(cmd_parts: list[str]) -> tuple[bool, str]:
    """Inspect git command parts.

    Returns (is_safe, error_or_subcommand_description).
    If is_safe is False:
      - If the error mentions 'Dangerous git flag', it's a hard block.
      - Otherwise, it requires approval (bash) or is blocked (bash_readonly).
    """
    if not cmd_parts or cmd_parts[0].lower() != "git":
        return True, ""

    # Check for dangerous git flags anywhere in the command
    for part in cmd_parts[1:]:
        p_lower = part.lower()
        if p_lower == "-c" or p_lower.startswith("-c=") or (
            part.startswith("-c") and len(part) > 2
        ):
            return False, "Dangerous git flag '-c' is blocked."
        for d in (
            "--config-env",
            "--exec-path",
            "--git-dir",
            "--work-tree",
            "--upload-pack",
            "--receive-pack",
            "--output",
            "--ext-diff",
            "--no-index",
        ):
            if p_lower == d or p_lower.startswith(d + "="):
                return False, f"Dangerous git flag '{part}' is blocked."

    # Find the subcommand (first non-option argument)
    subcommand = None
    sub_index = -1
    i = 1
    while i < len(cmd_parts):
        token = cmd_parts[i]
        if token.startswith("-"):
            if token == "-C" and i + 1 < len(cmd_parts):  # noqa: S105 -- CLI flag comparison, not a credential
                i += 1
            i += 1
            continue
        subcommand = token.lower()
        sub_index = i
        break

    if not subcommand:
        # e.g., 'git' or 'git --version'
        if any(p.lower() in ("--version", "-v", "--help", "-h") for p in cmd_parts[1:]):
            return True, "version"
        return False, "git with no subcommand requires approval."

    rest_tokens = cmd_parts[sub_index + 1 :]

    # Pure read-only subcommands that accept any read arguments
    if subcommand in {
        "status",
        "log",
        "diff",
        "show",
        "blame",
        "shortlog",
        "describe",
        "ls-files",
        "ls-tree",
        "rev-parse",
        "rev-list",
        "help",
        "version",
    }:
        return True, subcommand

    # branch: safe only when listing branches
    if subcommand == "branch":
        if any(p in _MUTATING_BRANCH_FLAGS for p in rest_tokens):
            return False, "git branch with mutation flag is not allowed without approval."
        non_flag_args = [p for p in rest_tokens if not p.startswith("-")]
        if non_flag_args:
            return False, f"git branch '{non_flag_args[0]}' creates or modifies branches."
        return True, "branch"

    # tag: safe only when listing
    if subcommand == "tag":
        if any(p in _MUTATING_TAG_FLAGS for p in rest_tokens):
            return False, "git tag with mutation flag is not allowed without approval."
        non_flag_args = [p for p in rest_tokens if not p.startswith("-")]
        if non_flag_args:
            return False, f"git tag '{non_flag_args[0]}' creates or modifies tags."
        return True, "tag"

    # stash: safe only if 'stash list'
    if subcommand == "stash":
        if rest_tokens and rest_tokens[0].lower() == "list":
            return True, "stash list"
        return False, "git stash operation is not in the read-only allowlist."

    # config: safe only with --list, -l, or --get
    if subcommand == "config":
        first_rest = rest_tokens[0].lower() if rest_tokens else ""
        if first_rest in ("--list", "-l", "--get"):
            if not any(p.lower() == "--global" for p in rest_tokens):
                return True, f"config {first_rest}"
        return False, "git config operation is not in the read-only allowlist."

    # remote: safe with 'remote' or 'remote -v'
    if subcommand == "remote":
        if not rest_tokens or (len(rest_tokens) == 1 and rest_tokens[0].lower() in ("-v", "--verbose")):
            return True, "remote"
        return False, f"git remote operation '{rest_tokens[0]}' is not in the read-only allowlist."

    return False, f"git subcommand '{subcommand}' is not in the read-only allowlist."


# Destructive-command patterns checked by _check_shell_flags()
# (distinct from DANGEROUS_PATTERNS which checks shell metacharacters)
_DESTRUCTIVE_CMD_PATTERNS = [
    (
        "rm",
        ["-rf", "-r", "-f", "--recursive", "--force"],
        "Use delete_file tool instead of rm -rf",
    ),
    ("dd", ["of=", "conv=notrunc"], "dd with output file is not allowed"),
    ("mkfs", [], "Filesystem creation is not allowed"),
    ("fdisk", [], "Partition editing is not allowed"),
    ("parted", [], "Partition editing is not allowed"),
    ("ssh", ["-i"], "Interactive SSH is not allowed; use ssh with key auth only"),
    ("chmod", ["777"], "World-writable permissions (777) are not allowed"),
    ("chown", [], "Ownership change is not allowed"),
    ("killall", [], "killall is not allowed; use kill with specific PID"),
    ("pkill", ["-f"], "Process killing by name is not allowed"),
    ("reboot", [], "System reboot is not allowed"),
    ("shutdown", [], "System shutdown is not allowed"),
    ("init", [], "Init control is not allowed"),
    ("halt", [], "System halt is not allowed"),
    ("poweroff", [], "Power off is not allowed"),
    ("mount", [], "Mount operations require approval"),
    ("umount", [], "Unmount operations require approval"),
    (":(){ :|:&};:", None, "Fork bomb detected"),
    (
        "curl",
        ["-o", "--output"],
        "File download requires approval; use web_tools instead",
    ),
    (
        "wget",
        ["-O", "--output-document"],
        "File download requires approval; use web_tools instead",
    ),
]


def _check_shell_flags(cmd_parts: list, first_cmd: str) -> Optional[Dict[str, Any]]:
    """Check for disallowed archive/inplace-edit flags.

    Returns an error dict if a blocked flag is found, else None.
    Shared by both ``bash()`` and ``bash_readonly()`` to avoid duplication.
    """
    # Destructive-command patterns checked by this gate (distinct from the
    # module-level DANGEROUS_PATTERNS which checks shell metacharacters).

    for cmd, flags, msg in _DESTRUCTIVE_CMD_PATTERNS:
        if first_cmd == cmd:
            if not flags:
                return {"status": "error", "error": msg}
            for part in cmd_parts[1:]:
                for flag in flags:
                    if part == flag or part.startswith(flag + "="):
                        return {"status": "error", "error": msg}

    if first_cmd == "sed":
        _sed_has_expr = _sed_seen_pos = _sed_expect_expr = _sed_after_dd = False
        for _part in cmd_parts[1:]:
            _expr: Optional[str] = None
            if _sed_expect_expr:
                _sed_expect_expr, _expr = False, _part
            elif _sed_after_dd:
                if not _sed_has_expr and not _sed_seen_pos:
                    _sed_seen_pos, _expr = True, _part
            elif _part == "--":
                _sed_after_dd = True
            else:
                _is_short = _part.startswith("-") and not _part.startswith(("--", "-e", "-f"))
                if _part in ("-i", "--in-place") or _part.startswith("--in-place=") or (_is_short and "i" in _part[1:]):
                    return {"status": "error", "error": "sed -i (in-place edit) is not allowed. Use edit_file or edit_file_atomic instead."}
                if _part in ("-f", "--file") or _part.startswith(("--file=", "-f")) or (_is_short and "f" in _part[1:]):
                    return {"status": "error", "error": "sed -f / --file (loading scripts from files) is not allowed."}
                if _part in ("-e", "--expression"):
                    _sed_has_expr = _sed_expect_expr = True
                elif _part.startswith("--expression="):
                    _sed_has_expr, _expr = True, _part[len("--expression="):]
                elif _part.startswith("-e") and len(_part) > 2:
                    _sed_has_expr, _expr = True, _part[2:]
                elif not _part.startswith("-") and not _sed_has_expr and not _sed_seen_pos:
                    _sed_seen_pos, _expr = True, _part
            if _expr is not None:
                _s = _expr.strip().strip("'\"")
                if (
                    _re.search(r"(?:^|[0-9,;${!]\s*)(?:e|w|W)(?=\s|$|;|}|/)", _s, _re.MULTILINE)
                    or _re.search(r"(?:^|[;\n])\s*(?:\\#[^#]*#|/[^/]*/)\s*!?\s*(?:e|w|W)(?=\s|$|;|}|/)", _s, _re.MULTILINE)
                    or _re.search(r"s(.)(.*?)\1(.*?)\1[a-zA-Z]*[ewW]", _s, _re.MULTILINE)
                ):
                    return {"status": "error", "error": "sed 'e' (execute) and 'w'/'W' (write file) commands are not allowed."}
    elif first_cmd == "tar":
        _tar_has_force_local = "--force-local" in cmd_parts[1:]
        for idx, part in enumerate(cmd_parts[1:]):
            p_low = part.lower()
            p_opt = p_low.split("=", 1)[0]
            if (
                p_opt.startswith(("--checkpoint-act", "--to-com", "--use-compress-prog", "--rsh-com"))
                or p_low == "-I"
                or p_low.startswith("-I")
                or p_opt in ("--delete", "--append", "--update", "--get")
            ):
                return {
                    "status": "error",
                    "error": f"Dangerous tar flag '{part}' is not allowed.",
                }
            stripped = part.lstrip("-")
            is_short_or_oldstyle = (
                (part.startswith("-") and not part.startswith("--"))
                or (idx == 0 and not part.startswith("-") and part.isalpha())
            )
            if part in TAR_EXTRACT_FLAGS or (is_short_or_oldstyle and "x" in stripped):
                return {
                    "status": "error",
                    "error": "tar extract is not allowed. Use tar -t / --list to inspect archives.",
                }
            if part in TAR_CREATE_FLAGS or (
                is_short_or_oldstyle and any(ch in stripped for ch in ("c", "r", "u"))
            ):
                return {
                    "status": "error",
                    "error": "tar archive creation/mutation is not allowed. SAFE_COMMANDS permits tar for inspection only.",
                }
            # Block remote `host:archive` targets (which invoke rsh/ssh) unless --force-local is set.
            if not _tar_has_force_local and not part.startswith("-") and ":" in part:
                _host_part = part.split(":", 1)[0]
                if _host_part and "/" not in _host_part and not (len(_host_part) == 1 and _host_part.isalpha()):
                    return {
                        "status": "error",
                        "error": "tar remote archive targets (host:file) are not allowed without --force-local.",
                    }
    elif first_cmd == "unzip":
        # S-C4: Require -l as a leading option BEFORE any archive filename or -x exclude list.
        _has_leading_list = False
        for _up in cmd_parts[1:]:
            if not _up.startswith("-"):
                break
            if _up == "-x":
                break
            if _up == "-l" or (not _up.startswith("--") and "l" in _up[1:]):
                _has_leading_list = True
        if not _has_leading_list:
            return {
                "status": "error",
                "error": "unzip without leading -l (list) is not allowed. Use unzip -l to inspect archive contents.",
            }
    elif first_cmd == "env":
        if "-i" in cmd_parts[1:] or "--ignore-environment" in cmd_parts[1:]:
            return {
                "status": "error",
                "error": "env -i (clear environment) is not allowed.",
            }
        # Block env VAR=val cmd; skip option-argument pairs (-u VAR, -C DIR, -S STR) properly.
        sub_idx = None
        _env_skip_next = False
        for idx, _part in enumerate(cmd_parts[1:], 1):
            if _env_skip_next:
                _env_skip_next = False
                continue
            if _part in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string"):
                _env_skip_next = True
                continue
            if _part.startswith("-"):
                continue
            if "=" in _part:
                return {
                    "status": "error",
                    "error": (
                        f"env with variable assignment '{_part}' is not allowed. "
                        "Environment variable injection (LD_PRELOAD, PYTHONPATH, PATH, etc.) "
                        "can bypass security controls."
                    ),
                }
            sub_idx = idx
            break  # first non-flag, non-assignment token is the sub-command
        if sub_idx is not None:
            _SHELL_NAMES = {"sh", "bash", "zsh", "ksh", "fish", "dash", "csh", "tcsh"}
            sub_parts = cmd_parts[sub_idx:]
            inner_cmd = Path(sub_parts[0]).name.lower()
            if inner_cmd in _SHELL_NAMES:
                return {
                    "status": "error",
                    "error": f"env with shell '{inner_cmd}' is not allowed.",
                }
            if inner_cmd in _COMMAND_DENYLIST:
                return {
                    "status": "error",
                    "error": f"env with '{inner_cmd}' is not allowed (command denylist).",
                }
            for _tok in sub_parts[1:]:
                if _is_code_exec_flag(inner_cmd, _tok):
                    return {
                        "status": "error",
                        "error": (
                            f"env with '{inner_cmd} {_tok}' is not allowed: "
                            "inline code execution flags are blocked."
                        ),
                    }
            nested_err = _check_shell_flags(sub_parts, inner_cmd)
            if nested_err is not None:
                return nested_err
    elif first_cmd == "xargs":
        # Block xargs invoking shells, denylisted binaries, or code-execution
        # interpreters (including versioned/path-qualified binaries like
        # /usr/bin/python3 or python3.11) with inline code flags (-c/-Bc/-e/-r).
        _SHELL_NAMES = {"sh", "bash", "zsh", "ksh", "fish", "dash", "csh", "tcsh"}
        _XARGS_ARG_FLAGS = {"-I", "-J", "-L", "-n", "-P", "-s", "-d", "-E", "-a", "--max-args", "--max-lines", "--max-procs", "--delimiter", "--arg-file", "--replace"}
        _xargs_skip = False
        for _i, _part in enumerate(cmd_parts[1:], 1):
            if _xargs_skip:
                _xargs_skip = False
                continue
            if _part in _XARGS_ARG_FLAGS:
                _xargs_skip = True
                continue
            if _part.startswith("-"):
                continue
            _bin = Path(_part).name.lower()
            if _bin in _SHELL_NAMES:
                return {
                    "status": "error",
                    "error": f"xargs with shell '{_bin}' is not allowed.",
                }
            if _bin in _COMMAND_DENYLIST:
                return {
                    "status": "error",
                    "error": f"xargs with '{_bin}' is not allowed (command denylist).",
                }
            _remaining = cmd_parts[_i + 1 :]
            for _f in _remaining:
                if _is_code_exec_flag(_part, _f):
                    return {
                        "status": "error",
                        "error": (
                            f"xargs with '{_part}' and inline execution flag '{_f}' is not allowed: "
                            "xargs can be used to invoke code-execution interpreters and "
                            "bypass the inline-code guard."
                        ),
                    }
            nested_err = _check_shell_flags(cmd_parts[_i:], _bin)
            if nested_err is not None:
                return nested_err
            break
    elif first_cmd == "find":
        # Block find -exec / -execdir / -ok / -okdir with shells, denylisted/unsafe binaries,
        # or inline code-exec interpreters, and recursively validate inner flags.
        _FIND_EXEC_FLAGS = {"-exec", "-execdir", "-ok", "-okdir"}
        _SHELL_NAMES = {"sh", "bash", "zsh", "ksh", "fish", "dash", "csh", "tcsh"}
        for _i, _part in enumerate(cmd_parts[1:], 1):
            if _part in ("-delete", "-fls", "-fprint", "-fprint0", "-fprintf"):
                return {
                    "status": "error",
                    "error": f"find {_part} is not allowed. Use safe file tools instead.",
                }
            if _part in _FIND_EXEC_FLAGS:
                _exec_args = []
                for _follow in cmd_parts[_i + 1 :]:
                    if _follow in (";", "+", r"\;", "\\;"):
                        break
                    _exec_args.append(_follow)
                if not _exec_args:
                    continue
                _exec_binary = Path(_exec_args[0]).name.lower()
                if _exec_binary in _SHELL_NAMES:
                    return {
                        "status": "error",
                        "error": (
                            f"find {_part} with shell '{_exec_binary}' is not allowed: "
                            "find -exec sh/bash/etc can execute arbitrary commands."
                        ),
                    }
                if _exec_binary in _COMMAND_DENYLIST:
                    return {
                        "status": "error",
                        "error": (
                            f"find {_part} with '{_exec_binary}' is not allowed: "
                            f"'{_exec_binary}' is in the command denylist."
                        ),
                    }
                for _f in _exec_args[1:]:
                    if _is_code_exec_flag(_exec_args[0], _f):
                        return {
                            "status": "error",
                            "error": (
                                f"find {_part} with '{_exec_binary}' and inline execution flag '{_f}' "
                                "is not allowed: find -exec cannot bypass the inline-code guard."
                            ),
                        }
                if _exec_binary not in SAFE_COMMANDS and _exec_binary not in TEST_COMPILE_COMMANDS:
                    return {
                        "status": "error",
                        "error": (
                            f"find {_part} with '{_exec_binary}' is not allowed: "
                            "only allowlisted safe or test/compile commands may be invoked via find -exec."
                        ),
                    }
                nested_err = _check_shell_flags(_exec_args, _exec_binary)
                if nested_err is not None:
                    return nested_err
    return None


def _check_secret_path_args(
    cmd_parts: list, workdir: Path
) -> Optional[Dict[str, Any]]:
    """Block access to secret/protected files referenced in command arguments."""
    for token in cmd_parts[1:]:
        candidates: list[str] = []
        if not token.startswith("-"):
            candidates.append(token)
        elif "=" in token:
            candidates.append(token.split("=", 1)[1])
        elif len(token) > 2 and not token.startswith("--") and token[1] in ("f", "o", "i"):
            # S-H6: Catch attached short-flag paths like `grep -f.env`
            candidates.append(token[2:])
        for cand in candidates:
            if not cand:
                continue
            try:
                candidate = Path(cand)
                candidate_resolved = (
                    (workdir / candidate).resolve()
                    if not candidate.is_absolute()
                    else candidate.resolve()
                )
                if is_secret_path(candidate) or is_secret_path(candidate_resolved):
                    return {
                        "status": "error",
                        "error": f"Access to secret/protected path is blocked: {cand}",
                    }
            except Exception:
                if is_secret_path(cand):
                    return {
                        "status": "error",
                        "error": f"Access to secret/protected path is blocked: {cand}",
                    }
    return None


def _truncate_bash_output(
    stdout: str | bytes | None,
    stderr: str | bytes | None,
) -> tuple[str, str, bool, bool]:
    stdout_text = (
        stdout.decode(errors="replace") if isinstance(stdout, bytes) else (stdout or "")
    )
    stderr_text = (
        stderr.decode(errors="replace") if isinstance(stderr, bytes) else (stderr or "")
    )

    stdout_cut = len(stdout_text) > _BASH_STDOUT_MAX
    stderr_cut = len(stderr_text) > _BASH_STDERR_MAX

    if stdout_cut:
        stdout_text = stdout_text[:_BASH_STDOUT_MAX] + "\n... [stdout truncated]"
    if stderr_cut:
        stderr_text = stderr_text[:_BASH_STDERR_MAX] + "\n... [stderr truncated]"

    return stdout_text, stderr_text, stdout_cut, stderr_cut


def _matches_restricted_command(cmd_parts: list[str], command: str) -> bool:
    """Return True when the command itself is a restricted command.

    Matching against the full command string causes false positives when a file
    path or argument merely contains a restricted word. Restriction checks should
    key off the executable and its immediate subcommand shape instead.
    """
    if not cmd_parts:
        return False

    first = Path(cmd_parts[0]).name.lower()
    if first == "git":
        # Let _check_git_command_safety handle git flags & subcommands with specific errors
        second = cmd_parts[1].lower() if len(cmd_parts) > 1 else ""
        return f"git {second}" in RESTRICTED_COMMANDS
    # Skip leading global flags (e.g. `npm --silent install`, `cargo -q install`)
    sub = ""
    for _tok in cmd_parts[1:]:
        if not _tok.startswith("-"):
            sub = _tok.lower()
            break
    prefixes = {first}
    if sub:
        prefixes.add(f"{first} {sub}")
    return any(prefix in RESTRICTED_COMMANDS for prefix in prefixes)


def _is_os_sandbox_enforced() -> bool:
    """Return True when real OS FS+network sandboxing (bwrap or enforcing SBPL) wraps execution."""
    try:
        if _sandbox._allow_unenforced() or _sandbox.get_sandbox_level() == "off":
            return False
        return bool(_sandbox.sandbox_enforces_fs_and_network())
    except Exception:
        return False


def _validate_bash_segment(
    cmd_parts: List[str],
    seg_str: str,
    workdir: Path,
    *,
    sandbox_enforced: bool,
) -> Optional[Dict[str, Any]]:
    """Validate one parsed command segment through Gates 2b–6 + network policy."""
    if not cmd_parts:
        return {"status": "error", "error": "Empty command"}

    first_cmd = cmd_parts[0].lower()
    cmd_lower = _re.sub(r"\s+", " ", seg_str).lower()
    said_yes = _user_said_yes(seg_str, workdir)  # the approval that the lists below ask for

    # C-2: hard-block execution-capable inspection forms before the
    # restricted-command gate. An explicit approval may authorize `sed` or
    # `tar` in principle, but it must never authorize their execution flags.
    if first_cmd in ("find", "sed", "tar"):
        _hard_flag_err = _check_shell_flags(cmd_parts, first_cmd)
        if _hard_flag_err is not None:
            return _hard_flag_err

    # Gate 2a: Git subcommand allowlist (run before generic restricted-command check
    # so mutating git subcommands like `git push` return specific git-subcommand errors).
    if first_cmd == "git":
        is_safe, msg = _check_git_command_safety(cmd_parts)
        if not is_safe and "Dangerous git flag" in msg:
            return {"status": "error", "error": msg}
        if not is_safe and not said_yes:
            return {
                "status": "error",
                "error": (
                    f"{msg} "
                    f"Allowed: {sorted(GIT_SAFE_SUBCOMMANDS)}. "
                    "Write operations (commit, push, add, reset, …) are not allowed without user approval."
                ),
                "requires_approval": True,
            }

    # Gate 2b: Restricted-command check
    if _matches_restricted_command(cmd_parts, seg_str) and not said_yes:
        allowed = any(cmd_lower.startswith(ok) for ok in RESTRICTED_ALLOWED_SUBCOMMANDS)
        if not allowed:
            return {
                "status": "error",
                "error": needs_approval(cmd_parts[0]),
                "requires_approval": True,
            }

    # Gate 3: Block inline code-execution flags (python3 -c, node -e, ruby -e, php -r).
    # TASK-23: Inside an actively enforced OS sandbox (network=False, workspace-confined,
    # non-strict mode), allow direct `python`/`python3 -c "<snippet>"` while still
    # blocking combined obfuscated flags (-Bc, -Ic, -), other interpreters (node -e,
    # ruby -e, php -r), and all env/xargs/find -exec wrappers (Gate 4 below).
    _allow_sandboxed_python_c = (
        sandbox_enforced
        and not BASH_STRICT_ALLOWLIST
        and os.path.basename(first_cmd) in ("python", "python3")
    )
    # Interactive approval channel: only an Allow resolved for this EXACT
    # command+workdir digest may relax the `-c` block below (fails closed).
    _gate3_digest_approved = _gate3_digest_relaxes_inline_code(
        first_cmd, cmd_parts, seg_str, workdir, _allow_sandboxed_python_c
    )
    # After ``python -m pytest``, ``-r`` selects the report lines and runs nothing.
    _is_pytest = os.path.basename(first_cmd).startswith("python") and cmd_parts[1:3] == ["-m", "pytest"]
    for part in cmd_parts[1:] if _plain_inline_code(shlex.join(cmd_parts)) is None else ():
        if _is_pytest and _re.fullmatch(r"-r[a-zA-Z]*", part):
            continue
        if _is_code_exec_flag(first_cmd, part):
            if _allow_sandboxed_python_c and part == "-c":
                continue
            if _gate3_digest_approved and part == "-c":
                continue
            return {
                "status": "error",
                "error": f"Command '{first_cmd} {part}' is not allowed: inline code execution flags are blocked. "
                "Run a script file instead (e.g. python3 script.py).",
            }

    # S-C3: Block python -m timeit/pdb/pip inline exec & wrapper runners (uv run sh -c, npx -y)
    if os.path.basename(first_cmd) in ("python", "python3") and not sandbox_enforced:
        for _mi, _mtok in enumerate(cmd_parts[1:-1], 1):
            if _mtok == "-m" and cmd_parts[_mi + 1].lower() in ("timeit", "pdb", "pip", "code", "http.server"):
                return {"status": "error", "error": f"Command '{first_cmd} -m {cmd_parts[_mi + 1]}' is not allowed without sandbox."}
    if first_cmd == "npx" and not said_yes:
        return {"status": "error", "error": "npx requires user approval (downloads/executes packages).", "requires_approval": True}
    if first_cmd == "uv" and not said_yes:
        _uv_pos = [t.lower() for t in cmd_parts[1:] if not t.startswith("-")]
        if _uv_pos and _uv_pos[0] == "pip":
            return {"status": "error", "error": "uv pip requires user approval.", "requires_approval": True}
        if len(_uv_pos) >= 2 and _uv_pos[0] == "run" and _uv_pos[1] not in ("pytest", "ruff", "mypy", "pyright", "python", "python3"):
            return {"status": "error", "error": f"uv run '{_uv_pos[1]}' requires user approval.", "requires_approval": True}

    # Gate 4: Archive / inplace-edit / env / xargs / find -exec check
    _flag_err = _check_shell_flags(cmd_parts, first_cmd)
    if _flag_err is not None:
        return _flag_err

    # Gate 4c: Explicit command denylist (nc, telnet, mkfs, crontab, ...)
    _deny_err = _check_command_denylist(seg_str)
    if _deny_err is not None:
        return {"status": "error", "error": _deny_err}

    # Gate 5: Tier allowlist
    if first_cmd in SAFE_COMMANDS:
        pass
    elif first_cmd == "git":
        pass
    elif BASH_STRICT_ALLOWLIST:
        return {
            "status": "error",
            "error": (
                f"Command '{cmd_parts[0]}' is not allowed in strict allowlist mode "
                f"(BASH_STRICT_ALLOWLIST=1). Only read-only inspection commands are "
                f"permitted: {sorted(SAFE_COMMANDS)}."
            ),
        }
    elif first_cmd in _TIER3_COMMANDS:
        # C-2: commands with execution primitives (find/sed/tar and the existing
        # tier-3 set) may only proceed through the approval gate below. They are
        # not blanket auto-allowed by SAFE_COMMANDS.
        pass
    elif first_cmd in TEST_COMPILE_COMMANDS:
        if first_cmd == "npm" and not said_yes:
            _npm_sub = next((t.lower() for t in cmd_parts[1:] if not t.startswith("-")), "")
            if _npm_sub not in ("test", "run", "start", "build", "lint"):
                return {
                    "status": "error",
                    "error": "npm: Only 'npm test', 'npm run', 'npm start', 'npm build', 'npm lint' are allowed. 'npm install' requires user approval.",
                    "requires_approval": True,
                }
    elif said_yes or is_workspace_venv_python(cmd_parts[0], workdir):
        pass  # a workspace venv interpreter is in the same class as bare `python` (Tier 2)
    else:
        return {
            "status": "error",
            "error": not_allowed(cmd_parts[0], SAFE_COMMANDS | TEST_COMPILE_COMMANDS),
        }

    # Tier-3 approval gate
    _approval_result = _bx_attr("_check_tier3_approval", _check_tier3_approval)(
        seg_str, workdir=workdir
    )
    if _approval_result is not None:
        return _approval_result

    # Gate 6: Block access to secret/protected files in arguments
    _secret_err = _check_secret_path_args(cmd_parts, workdir)
    if _secret_err is not None:
        return _secret_err

    # MC-6: per-tool network policy
    _net_policy_err = _bx_attr("_check_network_policy", _check_network_policy)(
        cmd_parts, first_cmd, seg_str
    )
    if _net_policy_err is not None:
        return _net_policy_err

    return None


def _check_tier3_approval(
    command: str, workdir: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    """Check tier-3 approval gate.

    Returns an approval result dict if the command should be blocked, or None
    if it may proceed.  Autonomous suppression requires an exact command entry;
    a broad ``bash`` tool allowlist is never sufficient.
    """
    _command_auto_approved = False
    try:
        _command_auto_approved = _bx_attr(
            "_autonomous_command_allowed", _autonomous_command_allowed
        )(command, workdir=workdir)
    except Exception:
        _command_auto_approved = False

    if _user_said_yes(command, workdir):
        return None  # the user said yes to this command a moment ago, or for the session

    is_autonomous_fn = _bx_attr("_is_autonomous", _is_autonomous)
    if _is_tier3(command) and not (is_autonomous_fn() and _command_auto_approved):
        _compute_digest = _bx_attr(
            "_compute_bash_action_digest", _compute_bash_action_digest
        )
        _tool_id = str(uuid.uuid4())[:8]
        _action_digest = _compute_digest(command, workdir=workdir)
        _gate_ev = _bx_attr("register_bash_gate", register_bash_gate)(
            _tool_id, action_digest=_action_digest
        )
        try:
            _bx_attr("_get_event_bus", _get_event_bus)().publish(
                "bash.approval_required",
                {
                    "tool_id": _tool_id,
                    "command": command,
                    "action_digest": _action_digest,
                },
            )
        except Exception:
            _bx_attr("discard_bash_denied", discard_bash_denied)(_tool_id)
            _logger.warning("Failed to publish bash.approval_required event", exc_info=True)
            return {
                "status": "error",
                "error": "Bash command was denied (approval gate not available)",
                "tool_id": _tool_id,
            }

        _approved = _gate_ev.wait(timeout=120.0)
        if not _approved or _bx_attr("is_bash_denied", is_bash_denied)(
            _tool_id, action_digest=_action_digest
        ):
            _bx_attr("discard_bash_denied", discard_bash_denied)(_tool_id)
            return {
                "status": "error",
                "error": "Bash command was denied by approval gate",
                "tool_id": _tool_id,
            }
    return None


def _check_network_policy(
    cmd_parts: List[str], first_cmd: str, command: str
) -> Optional[Dict[str, Any]]:
    """MC-6: enforce the per-tool network-deny policy.

    ``bash()`` denies outbound network (``network=False``).  For commands that
    are inherently network-capable (curl, wget, pip, git remote ops, …) that
    deny is only meaningful when the sandbox backend actually enforces it —
    bwrap via ``--unshare-net``, sandbox-exec via the generated profile.  With
    sandbox level ``"off"`` (or no enforcing backend → unsandboxed fallback)
    ``run_sandboxed`` silently ignores ``network=False`` and the command would
    run with full host network.

    When the deny cannot be enforced:
      * enforcement required (autonomous mode or SANDBOX_REQUIRE_ENFORCEMENT)
        → the command is refused (fail-closed);
      * interactive mode → the command proceeds with a ``system.warning``
        event (mirrors the documented unsandboxed-fallback behaviour).

    Returns an error dict when the command must be refused, ``None`` otherwise.
    """
    if not _bx_attr("_is_network_capable", _is_network_capable)(command):
        return None
    try:
        _enforcing = (
            _sandbox.get_sandbox_level() != "off" and _sandbox.sandbox_enforces_fs_and_network()
        )
    except Exception:
        _enforcing = False
    if _enforcing:
        return None
    try:
        _refuse = bool(_sandbox._enforcement_required())
    except Exception:
        _refuse = True
    if _refuse:
        return {
            "status": "error",
            "error": (
                f"Command '{first_cmd}' performs outbound network access, which the "
                "bash tool denies by default. The sandbox cannot enforce the network "
                "deny in the current configuration (sandbox level 'off' or no "
                "enforcing backend), and sandbox/network enforcement is required "
                "(SANDBOX_REQUIRE_ENFORCEMENT or autonomous mode). Refusing."
            ),
        }
    _logger.warning(
        "bash: network-capable command %r running unsandboxed — network-deny "
        "policy cannot be enforced on this host",
        command,
    )
    try:
        _bx_attr("_get_event_bus", _get_event_bus)().publish(
            "system.warning",
            {
                "message": (
                    "bash: network-deny policy not enforced for command: " + command
                )
            },
        )
    except Exception:
        pass
    return None


def _build_background_sandbox(
    cmd_parts: List[str], workdir: Path
) -> Optional[List[str]]:
    """TW-2: build a sandboxed command prefix for a background spawn.

    ``run_in_background`` spawns via ``subprocess.Popen`` and would otherwise
    bypass the sandbox entirely (no filesystem confinement, no network deny,
    no output capping).  When bwrap (or an enforcing sandbox-exec) is present
    the background command is wrapped so the same isolation applies as in the
    foreground path.

    Returns the full sandboxed argv (prefix + ``cmd_parts``) when a backend is
    available, or ``None`` when no enforcing backend exists — the caller may
    only fall back to an unsandboxed background spawn when enforcement is NOT
    required.
    """
    try:
        level = _sandbox.get_sandbox_level()
        if level == "off":
            return None
        if _sandbox._bwrap_available():
            return _sandbox._build_bwrap_args(workdir, level) + ["--"] + cmd_parts
        if _sandbox._sandbox_exec_available() and _sandbox.sandbox_exec_enforced():
            profile = _sandbox._write_sandbox_exc_profile(workdir, level)
            return [str(_sandbox._SANDBOX_EXEC_PATH), "-f", profile] + cmd_parts
    except Exception:
        _logger.warning(
            "sandbox: failed to build background sandbox wrapper", exc_info=True
        )
    return None
