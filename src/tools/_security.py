"""Shell command security constants for the bash() tool.

Extracted from file_tools.bash() so they can be imported, tested, and
extended independently of the full file_tools dependency tree.

External projects can add entries to these collections before calling
``build_registry()`` to customise what the bash tool allows or blocks.

Example::

    from src.tools._security import SAFE_COMMANDS, add_dangerous_pattern
    SAFE_COMMANDS.add("my-read-only-cli")
    add_dangerous_pattern("drop table")   # domain-specific block
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# P2-2: Strict allowlist mode — BASH_STRICT_ALLOWLIST=1
# When enabled, only commands in SAFE_COMMANDS are auto-allowed.
# TEST_COMPILE_COMMANDS (compilers, test runners) are also blocked, giving a
# read-only-inspection-only shell for maximum safety during autonomous runs.
# Set BASH_STRICT_ALLOWLIST=1 (or "true" / "yes") in the environment to enable.
# ---------------------------------------------------------------------------
_STRICT_ALLOWLIST_ENV = os.environ.get("BASH_STRICT_ALLOWLIST", "0").strip().lower()
BASH_STRICT_ALLOWLIST: bool = _STRICT_ALLOWLIST_ENV in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# Tier 0 — Always-blocked shell constructs and destructive patterns
# Checked on whitespace-normalised, lower-cased command text so
# spacing tricks (e.g. "r m  -rf") cannot bypass the check.
# ---------------------------------------------------------------------------

# Immutable base — never modified at runtime; extend via add_dangerous_pattern().
_BASE_DANGEROUS_PATTERNS: tuple[str, ...] = (
    "&&",
    "||",
    ";",
    " | ",  # SEC-3: space-padded to avoid false positives on | inside quoted grep patterns
    ">",
    ">>",
    "<",
    "$(",
    "`",
    "rm -rf",
    "rm -r",
    "rm -f",
    # Absolute-path rm variants (bypass the basename check) - Unix
    "/bin/rm",
    "/usr/bin/rm",
    "\\rm",
    # Flag-interleaved rm variants
    "rm -v -r",
    "rm -v -f",
    "rm --recursive",
    "rm --force",
    # Windows dangerous commands
    "del ",
    "rmdir ",
    "format ",
    " attrib ",
    # Cross-platform shutdown
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "git push",
    # Windows PowerShell dangerous commands
    "remove-item",
    "clear-content",
    "stop-process",
    "stop-computer",
    # Linux-specific paths that could be dangerous if executed
    "etc/passwd",
    "etc/shadow",
    "/dev/sda",
    "/dev/nvme",
)

# Mutable extension list — populated by add_dangerous_pattern() at startup or
# by external callers that need domain-specific blocking.
_EXTRA_PATTERNS: list[str] = []


def add_dangerous_pattern(pattern: str) -> None:
    """Append *pattern* to the runtime extension list.

    Both ``_EXTRA_PATTERNS`` and the public ``DANGEROUS_PATTERNS`` list are
    updated so that additions are visible immediately to all callers.

    Parameters
    ----------
    pattern:
        A lower-case substring to block.  The check is performed on the
        whitespace-normalised, lower-cased command string, so the pattern
        should also be lower-case.
    """
    if pattern not in _EXTRA_PATTERNS:
        _EXTRA_PATTERNS.append(pattern)
        DANGEROUS_PATTERNS.append(pattern)


# ---------------------------------------------------------------------------
# Public name: DANGEROUS_PATTERNS
# Kept as a list for backwards-compatibility with callers that iterate or
# do ``pattern in DANGEROUS_PATTERNS`` checks.  The list is rebuilt from
# the immutable base + mutable extensions each time this module is imported;
# use add_dangerous_pattern() to extend it at runtime.
# ---------------------------------------------------------------------------

DANGEROUS_PATTERNS: list[str] = list(_BASE_DANGEROUS_PATTERNS) + _EXTRA_PATTERNS

# ---------------------------------------------------------------------------
# Tier 1 — Safe read-only / inspection commands (auto-allowed, no approval)
# ---------------------------------------------------------------------------

SAFE_COMMANDS: set[str] = {
    "ls",
    "cat",
    "grep",
    # NOTE: 'find' is intentionally not auto-allowed: -exec/-execdir can run
    # arbitrary programs. It requires explicit approval (TIER3_COMMANDS).
    # NOTE: 'git' is intentionally NOT in SAFE_COMMANDS — use GIT_SAFE_SUBCOMMANDS
    # allowlist instead so only read-only git operations pass automatically.
    "head",
    "tail",
    "wc",
    "pwd",
    "echo",
    "date",
    "which",
    "tree",
    # NOTE: 'sort' intentionally omitted — -o writes files and GNU --compress-program executes arbitrary commands.
    "uniq",
    # NOTE: 'awk' intentionally omitted from SAFE_COMMANDS — supports system() and arbitrary file I/O.
    # NOTE: 'sed' intentionally not auto-allowed: GNU sed 'e' executes commands
    # and 'w' writes files. It requires explicit approval (TIER3_COMMANDS).
    "diff",
    "stat",
    "file",
    "du",
    "df",
    "id",
    "whoami",
    "hostname",
    # process / system info
    "ps",
    "pgrep",
    "lsof",
    "uname",
    "uptime",
    "free",
    "top",
    "htop",
    # binary / object-file inspection
    "nm",
    "objdump",
    "readelf",
    # macOS-specific
    "sw_vers",
    # NOTE: 'defaults', 'codesign', 'plutil' intentionally omitted — support write/sign/convert mutations.
    "system_profiler",
    "otool",
    "xcode-select",
    # NOTE: 'pbpaste' intentionally omitted — leaks host clipboard secrets.
    # NOTE: 'ldd' intentionally omitted — on Linux glibc can execute untrusted ELF PT_INTERP.
    # path / archive inspection
    "realpath",
    "basename",
    "dirname",
    "readlink",
    # NOTE: 'tar' intentionally not auto-allowed: --use-compress-program,
    # --checkpoint-action, and --to-command can execute arbitrary programs.
    # NOTE: 'zip' intentionally omitted from SAFE_COMMANDS — writes archives and supports -T -TT command exec.
    "unzip",
    "type",
    "md5sum",
    "sha256sum",
    "md5",
    "shasum",
    # NOTE: 'less' and 'more' intentionally omitted — macOS 'more' is hardlinked to 'less' (-o/-O writes files).
    "column",
    "cut",
    "tr",
    "test",
    "[",
    "true",
    "false",
    # NOTE: 'touch' intentionally omitted — creates files, bypasses WorkspaceGuard
}

# ---------------------------------------------------------------------------
# Tier 2 — Test runners and compilers (auto-allowed; needed for verification)
# ---------------------------------------------------------------------------

TEST_COMPILE_COMMANDS: set[str] = {
    # Python
    "python",
    "python3",
    "pytest",
    "py.test",
    "tox",
    "nox",
    "ruff",
    "mypy",
    "pyright",
    "uv",
    "poetry",
    "pdm",
    "hatch",
    # Node / npm
    "npm",
    "npx",
    "node",
    "yarn",
    "pnpm",
    # TypeScript
    "tsc",
    # JS/TS test runners
    "jest",
    "vitest",
    "mocha",
    "jasmine",
    # JS linters / formatters
    "eslint",
    "prettier",
    "biome",
    # Rust
    "cargo",
    "rustc",
    # Java
    "javac",
    "java",
    "jar",
    "mvn",
    "gradle",
    # Go
    "go",
    "gofmt",
    "golint",
    "staticcheck",
    # C/C++
    "gcc",
    "g++",
    "clang",
    "clang++",
    "make",
    "cmake",
    "ninja",
    # Ruby
    "bundle",
    "rake",
    "rspec",
    "ruby",
    # PHP
    "composer",
    "php",
    # Swift
    "swift",
    "swiftc",
    # .NET
    "dotnet",
}

# ---------------------------------------------------------------------------
# Gate-5 allowance: workspace venv interpreters (s2 bench evidence, 2026-12-25)
# ---------------------------------------------------------------------------
# Path-form interpreters (``.venv/Scripts/python.exe -m pytest ...``) never
# match the bare-name tier sets above, so the bench's venv-steering prompt
# instructed a command Gate 5 structurally rejected while its own fallback
# advice (bare ``python``) resolved to the wrong environment.  The allowance
# is capability-neutral: bare ``python``/``python3`` are already Tier-2
# auto-allowed, so a workspace-local interpreter adds no new execution power
# -- it only changes which site-packages resolve.  It is confined: the
# resolved path must stay inside the workdir (traversal- and symlink-proof)
# and pass through a venv directory component.

_VENV_PYTHON_BASENAME_RE = re.compile(r"^python\d*(\.\d+)?(\.exe)?$", re.IGNORECASE)
_VENV_DIR_PARTS = frozenset({".venv", "venv", ".virtualenv"})


def is_workspace_venv_python(first_cmd: str, workdir: object) -> bool:
    """Return True when *first_cmd* names a Python interpreter inside the
    workdir's virtualenv (``.venv/Scripts/python.exe``, ``.venv/bin/python3.12``).

    Bare names (no path separator) belong to the tier sets and return False.
    Fail-closed: an unresolvable path or one landing outside *workdir* is
    denied; symlink resolution happens before the confinement check, so a
    linked escape is rejected like a traversal.  Case-insensitive on venv
    directory components and the basename (Windows layouts vary).
    """
    if not first_cmd:
        return False
    if ("/" not in first_cmd) and ("\\" not in first_cmd):
        return False
    base = first_cmd.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if not _VENV_PYTHON_BASENAME_RE.match(base):
        return False
    if workdir is None:
        return False
    try:
        wd = Path(str(workdir)).resolve()
        candidate = Path(first_cmd)
        resolved = (candidate if candidate.is_absolute() else wd / candidate).resolve()
        rel = resolved.relative_to(wd)
    except (OSError, ValueError):
        return False
    return bool({p.lower() for p in rel.parts[:-1]} & _VENV_DIR_PARTS)


# Actionable guidance appended to the Gate-5 tier-allowlist denial (s2 bench:
# a small model retried the identical blocked command turn after turn when
# the error named the block but not the way around it).
GATE5_DENY_HINT = (
    "Use a bare command name (e.g. `python`, `pytest`), a workspace venv "
    "interpreter path (e.g. `.venv/Scripts/python.exe -m pytest <path>`), "
    "or write a script with the write_file tool and run it."
)

# ---------------------------------------------------------------------------
# FA26-1 (audit 2026-12-26): absolutise a relative executable vs workdir
# ---------------------------------------------------------------------------
# Windows ``CreateProcess`` resolves a relative executable path against the
# PARENT process's current directory, not the spawn's ``cwd=`` argument, so a
# Gate-5-approved ``.venv/Scripts/python.exe`` would silently execute
# CodingAgent's own interpreter whenever CA runs from a different cwd (the
# bench starts CA with cwd=REPO_ROOT; observed in all four faceoff CA cells).
# The join is lexical: never resolve symlinks, because a venv ``python.exe``
# trampoline must stay a trampoline (resolving it would drop the venv
# environment).  Called after every validation gate and before both spawn
# paths; the gates still see the model's original argv[0].

def absolute_workdir_executable(cmd_parts: list[str], workdir: object) -> list[str]:
    """Return *cmd_parts* with a relative, separator-bearing argv[0] made
    absolute against *workdir*.

    Bare names (no path separator) and already-absolute paths pass through
    unchanged.  Root-/drive-relative paths also pass through: on Windows
    ``os.path.isabs("/bin/sh")`` is False (no drive letter), and the
    sandbox-enforced branch produces exactly that POSIX-style absolute path
    -- joining it with the workdir would corrupt it into ``C:\\bin\\sh``.
    """
    if not cmd_parts:
        return cmd_parts
    exe = cmd_parts[0]
    if ("/" not in exe) and ("\\" not in exe):
        return cmd_parts
    p = Path(exe)
    if p.is_absolute() or p.root or p.drive:
        return cmd_parts
    return [os.path.abspath(os.path.join(str(workdir), exe))] + list(cmd_parts[1:])

# ---------------------------------------------------------------------------
# FA26-F5 (audit 2026-12-26): Windows backslash-separator normalisation
# ---------------------------------------------------------------------------
# POSIX-mode ``shlex.split`` treats backslashes as escape characters, so a
# model-written ``.venv\Scripts\python.exe`` reached the gates (and the
# spawn) as ``.venvScriptspython.exe``: a workspace-venv interpreter that
# Gate 5 would approve was denied as an unknown command, burning turns on a
# corruption the model could not see (faceoff evidence: click-3362 CA cell
# denial).  The pre-Gate-1 rewrite converts the FIRST token only, and only
# when its forward-slash form names an existing file confined to the
# workdir; arguments are never rewritten and the shlex mode is unchanged.

_IS_WINDOWS = sys.platform == "win32"


def normalize_windows_backslash_token(command: str, workdir: object) -> str:
    """Return *command* with the first token's ``\\`` separators as ``/``.

    Applies only when all of these hold: running on Windows, the first
    token is unquoted, contains a backslash, and the converted token names
    an existing file confined to *workdir* (lexical containment; a symlink
    escape or traversal fails closed and leaves the command untouched).
    Everything else -- escaped separators such as ``\\;``, quoted tokens,
    backslashes inside arguments -- is returned unchanged.
    """
    if not _IS_WINDOWS:
        return command
    stripped = command.lstrip()
    if not stripped or stripped[0] in ("\"", "'"):
        return command
    end = 0
    while end < len(stripped) and not stripped[end].isspace():
        end += 1
    token = stripped[:end]
    if "\\" not in token:
        return command
    converted = token.replace("\\", "/")
    if workdir is None:
        return command
    try:
        wd = Path(str(workdir))
        candidate = Path(converted)
        target = candidate if candidate.is_absolute() else wd / candidate
        if not target.is_file():
            return command
        target.resolve().relative_to(wd.resolve())
    except (OSError, ValueError):
        return command
    return converted + stripped[end:]

# ---------------------------------------------------------------------------
# Tier 3 — Restricted commands (return requires_approval=True)
# ---------------------------------------------------------------------------

RESTRICTED_COMMANDS: set[str] = {
    "pip",
    "pip3",
    "pip install",
    "curl",
    "wget",
    "npm install",
    "npm i",
    "cargo install",
    "go install",
    "go get",
    "apt",
    "apt-get",
    "yum",
    "dnf",
    "brew",
    "sudo",
    "su",
    "chmod",
    "chown",
    "rm",
    "del",
    # C-2: execution-capable "inspection" commands. They must never be
    # auto-allowed; dangerous flag forms are hard-blocked before this gate.
    "find",
    "sed",
    "tar",
    # Network / destructive git operations
    "git clone",
    "git push",
    "git fetch",
}

# Tier-3 sub-commands that are actually safe (allowlist exceptions)
RESTRICTED_ALLOWED_SUBCOMMANDS: list[str] = [
    "npm test",
    "npm run",
    "npm start",
    "npm build",
    "npm lint",
    "cargo test",
    "cargo build",
    "cargo check",
    "go test",
    "go build",
    "go vet",
]

# ---------------------------------------------------------------------------
# Interpreter inline-execution flags — always blocked
# Prevents: python3 -c "import os; os.system(...)"
# ---------------------------------------------------------------------------

CODE_EXEC_INTERPRETERS: set[str] = {"python", "python3", "node", "ruby", "php"}
CODE_EXEC_FLAGS: set[str] = {"-c", "-e", "-r", "--eval", "--execute"}

# ---------------------------------------------------------------------------
# Archive extract flags — only listing is allowed, not extraction
# ---------------------------------------------------------------------------

TAR_EXTRACT_FLAGS: set[str] = {
    "-x",
    "--extract",
    "-xf",
    "-xvf",
    "-xzf",
    "-xjf",
    "-xJf",
}

# TS-2 fix: Archive creation flags — tar -c / tar -r create or append to archives.
# SAFE_COMMANDS documents tar as "read-only / inspection" but these flags write.
# Block them to align implementation with documented semantics.
TAR_CREATE_FLAGS: set[str] = {
    "-c",
    "--create",
    "-r",
    "--append",
    "-u",
    "--update",
    "-cf",
    "-czf",
    "-cjf",
    "-cJf",
    "-cvf",
    "-cvzf",
}

# ---------------------------------------------------------------------------
# sed write flags — sed -i (in-place edit) modifies files; block in read-only
# bash mode.
# ---------------------------------------------------------------------------

SED_WRITE_FLAGS: set[str] = {
    "-i",
    "--in-place",
}

# ---------------------------------------------------------------------------
# Git subcommand allowlist — read-only operations auto-allowed without approval.
# Any other git subcommand (e.g. commit, push, rm, reset) is NOT auto-allowed.
# ---------------------------------------------------------------------------

GIT_SAFE_SUBCOMMANDS: set[str] = {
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
    "branch",
    "tag",
    "stash list",
    "remote -v",
    "remote",
    "config --list",
    "config --get",
    "help",
    "version",
}

# Parts of cmd.exe and PowerShell are no programs; what to use for them.
_USE_INSTEAD: dict[str, str] = {
    "dir": "ls", "copy": "cp", "move": "mv", "ren": "mv", "where": "which", "get-childitem": "ls",
    "type": "the read_file tool", "get-content": "the read_file tool", "select-string": "the grep tool",
    "del": "the delete_file tool", "erase": "the delete_file tool",
}


def needs_approval(name: str) -> str:
    """Name the tool that does the same, where there is one."""
    instead = {
        "rm": "Use the delete_file tool to delete a file.", "del": "Use the delete_file tool to delete a file.",
        "find": "Use the glob tool to find files.",
    }.get(name.lower())
    return f"Command '{name}' requires user approval or sandboxed execution. " + (instead or (
        "Restricted commands include: pip, npm install, curl, wget, apt, sudo. "
        "Use safe alternatives or request user approval."))


def not_allowed(name: str, allowed: set[str]) -> str:
    instead = _USE_INSTEAD.get(name.lower())
    if instead:
        return f"There is no program '{name}' here. Use {instead}."
    return f"Command '{name}' not allowed. Allowed: {sorted(allowed)}. {GATE5_DENY_HINT}"
