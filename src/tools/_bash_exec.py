"""Bash execution tools — bash(), bash_readonly(), check_background_task().

Safety validation and policy gates live in ``src/tools/_bash_safety.py`` and are
re-exported here for backward compatibility with callers and tests.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Set

from src.core.orchestration.approval_gate import (
    discard_bash_denied,  # noqa: F401
    is_bash_denied,  # noqa: F401
    register_bash_gate,  # noqa: F401
)
from src.core.orchestration.event_bus import get_event_bus as _get_event_bus
from src.core.security.redaction import redact_secrets
from src.tools import sandbox as _sandbox
from src.tools._approval import (
    is_network_capable as _is_network_capable,  # noqa: F401
    is_tier3 as _is_tier3,  # noqa: F401
)
from src.tools.session_approvals import user_said_yes
from src.tools.tools_config import is_autonomous as _is_autonomous  # noqa: F401
from src.tools._bash_safety import (
    _BASH_STDERR_MAX,  # noqa: F401
    _BASH_STDERR_MAX_TOKENS,  # noqa: F401
    _BASH_STDOUT_MAX,  # noqa: F401
    _BASH_STDOUT_MAX_TOKENS,  # noqa: F401
    _COMMAND_DENYLIST,  # noqa: F401
    _DANGEROUS_GIT_FLAGS,  # noqa: F401
    _DESTRUCTIVE_CMD_PATTERNS,  # noqa: F401
    _MUTATING_BRANCH_FLAGS,  # noqa: F401
    _MUTATING_TAG_FLAGS,  # noqa: F401
    _build_background_sandbox,
    _check_command_denylist,  # noqa: F401
    _check_gate1_dangerous_patterns,
    _check_git_command_safety,  # noqa: F401
    _check_network_policy,  # noqa: F401
    _check_secret_path_args,  # noqa: F401
    _check_shell_flags,  # noqa: F401
    _check_tier3_approval,  # noqa: F401
    _is_code_exec_flag,  # noqa: F401
    _is_os_sandbox_enforced,
    _matches_restricted_command,  # noqa: F401
    _normalize_command,
    _truncate_bash_output,
    _validate_bash_segment,
)
from src.tools.command_approval import (  # noqa: F401
    autonomous_command_allowed as _autonomous_command_allowed,
    compute_bash_action_digest as _compute_bash_action_digest,
)
from src.tools._security import (
    absolute_workdir_executable,
    BASH_STRICT_ALLOWLIST,  # noqa: F401
    DANGEROUS_PATTERNS,  # noqa: F401 (re-exported for backward compatibility)
    GIT_SAFE_SUBCOMMANDS,
    normalize_windows_backslash_token,
    SAFE_COMMANDS,  # noqa: F401
    SED_WRITE_FLAGS,
)
from src.tools._script_input import deletion_hint
from src.tools._bash_steps import enabled_steps, run_steps
from src.tools._tool import PermissionKind, tool
from src.tools.bash_security import (
    BashRiskLevel,
    SAFE_SANDBOX_OPERATORS,
    analyze_bash_command,
    split_shell_segments,
)

_logger = logging.getLogger(__name__)

# Sentinel for workdir default — resolved lazily to Path.cwd() at call time
# so the module can be imported without a fixed working directory.
_WORKDIR_DEFAULT = object()

_SPAWNED_BG_PIDS: Set[int] = set()
_SPAWNED_BG_PROCS: Dict[int, tuple[Any, Optional[str]]] = {}


def _rewrite_bare_python(cmd_parts: list[str], workdir: object = None) -> list[str]:
    """Resolve a bare ``python``/``python3`` argv[0] to the right interpreter.

    Three failure modes are handled:

    0. FA26-2 (audit 2026-12-26): *workdir* is given and its virtualenv is
       usable (trusted workspace, both layouts) -- the workspace interpreter
       wins, because bare ``python`` typed in the project cwd should mean
       the project's environment, not CodingAgent's (the faceoff's bare
       ``python`` advice resolved to CA's interpreter on every cell).

    1. CA itself runs inside a virtualenv (``sys.prefix != sys.base_prefix``):
       always spawn ``sys.executable`` (the venv's own python).  On Windows a
       uv-style venv ``Scripts\\python.exe`` is a trampoline that re-execs the
       BASE interpreter, so the loaded image directory is the BASE directory;
       CreateProcess searches the parent's application directory *before*
       PATH, so a bare ``python`` spawn silently lands on the venv-less base
       interpreter.  Observed 2026-12-25 (bench creation cell): every
       ``python -m pytest`` died with "No module named pytest" although
       pytest was installed in the venv, while ``shutil.which("python")``
       reported an unrelated system python (the sandbox PATH prepend loses
       to app-dir precedence).
    2. ``python`` is missing from PATH entirely: fall back to ``sys.executable``
       (pre-existing behaviour, kept for the non-venv case).
    """
    if not cmd_parts or cmd_parts[0] not in ("python", "python3"):
        return cmd_parts
    if workdir is not None:
        from src.core.context.workspace_interpreter import workspace_venv_python_abs

        ws_py = workspace_venv_python_abs(workdir)
        if ws_py is not None:
            return [ws_py] + list(cmd_parts[1:])
    in_venv = getattr(sys, "prefix", None) != getattr(sys, "base_prefix", None)
    if (in_venv and sys.executable) or shutil.which(cmd_parts[0]) is None:
        return [sys.executable] + list(cmd_parts[1:])
    return cmd_parts


def _refuse_unsandboxed(command: str, workdir: Path) -> Optional[Dict[str, Any]]:
    """The checks ``bash()`` applies to one command without a sandbox (FA26-19)."""
    hit = _check_gate1_dangerous_patterns(command)
    if hit is not None:
        return {"status": "error", "error": f"Command contains dangerous pattern '{hit}'.{deletion_hint(command)}"}
    level, reasons = analyze_bash_command(command, working_dir=str(workdir))
    if level in (BashRiskLevel.BLOCKED, BashRiskLevel.DANGEROUS):
        return {"status": "error", "error": f"Command blocked: {'; '.join(reasons)}"}
    try:
        parts = shlex.split(normalize_windows_backslash_token(command, workdir))
    except ValueError as exc:
        return {"status": "error", "error": f"Invalid command: {exc}"}
    return _validate_bash_segment(parts, command, workdir, sandbox_enforced=False)


@tool(side_effects=["execute"], tags=["coding"], permission_kind=PermissionKind.EXECUTE_BASH)
def bash(
    command: str,
    workdir: object = _WORKDIR_DEFAULT,
    description: str = "",
    timeout_secs: float = 120.0,
    run_in_background: bool = False,
) -> Dict[str, Any]:
    """Execute a shell command and return its output.

    Args:
        command: The shell command to run.
        workdir: Working directory for the command.
        description: Brief description of the command's intent (advisory; logged for auditability).
        timeout_secs: Maximum seconds to wait for the command (default 120, at most 600). Set it for a long test run; do not sleep or poll instead. Ignored when run_in_background=True.
        run_in_background: If True, spawn the process without waiting and return a background_task_id (PID).
    """
    if workdir is _WORKDIR_DEFAULT:
        workdir = Path.cwd()
    workdir = Path(workdir)  # type: ignore[arg-type]

    if description:
        _logger.info("bash: %s | cmd=%r", description, command)

    # Pre-Gate: Unicode normalization — NFKC normalises homoglyphs and strips
    # control/format characters (null bytes, zero-width spaces, etc.).
    command = _normalize_command(command)

    # FA26-F5 (audit 2026-12-26): Windows-only first-token separator
    # normalisation BEFORE Gate 1 — POSIX-mode shlex.split otherwise eats
    # backslashes as escapes, and the gates then deny the corrupted form of a
    # workspace-venv interpreter they would have approved.  Every downstream
    # command-string check (Gate 1 operator blocking, segment parsing) sees
    # the same normalised string.
    command = normalize_windows_backslash_token(command, workdir)

    sandbox_enforced = _is_os_sandbox_enforced()

    # FA26-19 (opt-in): simple chains run command by command, without a shell.  Each
    # command goes through every gate below, before the first one starts.
    if not sandbox_enforced and not run_in_background:
        _steps = enabled_steps(command)
        if _steps is not None:
            _level, _why = analyze_bash_command(command, working_dir=str(workdir))
            if _level == BashRiskLevel.BLOCKED or (_level == BashRiskLevel.DANGEROUS and not user_said_yes(command, workdir, _why)):
                return {"status": "error", "error": f"Command blocked by security analysis: {'; '.join(_why)}"}
            return run_steps(
                command, _steps, workdir, timeout_secs, refuse=_refuse_unsandboxed,
                run_one=lambda cmd, cwd, limit: bash(cmd, workdir=cwd, timeout_secs=limit),
            )

    # Gate 1: Strict operator blocking when OS sandbox is NOT enforced
    # (unconfined host fallback). When an OS sandbox IS actively enforced,
    # quote-aware AST segmentation + per-segment validation below takes over.
    # Quote-aware: operators inside quoted/escaped arguments are shell-inert
    # and must not false-positive (e.g. ``python3 -c "a; b"`` after approval).
    if not sandbox_enforced:
        _gate1_hit = _check_gate1_dangerous_patterns(command, user_said_yes(command, workdir))
        if _gate1_hit is not None:
            return {
                "status": "error",
                "error": f"Command contains dangerous pattern '{_gate1_hit}'. No shell operators or destructive commands allowed.",
            }

    # Gate 2: AST-level bash security analysis (always active).
    try:
        _risk_level, _risk_reasons = analyze_bash_command(
            command, working_dir=str(workdir)
        )
        if _risk_level == BashRiskLevel.BLOCKED:
            return {
                "status": "error",
                "error": f"Command blocked by security analysis: {'; '.join(_risk_reasons)}",
            }
        if _risk_level == BashRiskLevel.DANGEROUS and not user_said_yes(command, workdir, _risk_reasons):
            return {
                "status": "error",
                "error": (
                    f"Command blocked as dangerous (risk: {'; '.join(_risk_reasons)}). "
                    "Not allowed — requires operator approval."
                ),
                "requires_approval": True,
            }
    except ImportError:
        pass

    if sandbox_enforced:
        try:
            segments, operators = split_shell_segments(command)
        except ValueError as e:
            return {"status": "error", "error": f"Invalid command: {e}"}

        bad_ops = [op for op in operators if op not in SAFE_SANDBOX_OPERATORS]
        if bad_ops:
            return {
                "status": "error",
                "error": f"Command contains dangerous pattern '{bad_ops[0]}'. Redirections and background operators are not allowed.",
            }
        if not segments:
            return {"status": "error", "error": "Empty command"}
        if operators and len(segments) < len(operators) + 1:
            return {"status": "error", "error": "Invalid command: empty pipeline segment"}
        if operators and run_in_background:
            return {
                "status": "error",
                "error": "Shell pipelines/chains are not supported with run_in_background=True.",
            }

        for seg_parts in segments:
            seg_str = " ".join(shlex.quote(tok) for tok in seg_parts)
            seg_err = _validate_bash_segment(
                seg_parts, seg_str, Path(workdir), sandbox_enforced=True
            )
            if seg_err is not None:
                return seg_err

        if not operators:
            cmd_parts = segments[0]
        else:
            from src.tools.bash_security import reconstruct_shell_command

            reconstructed_cmd = reconstruct_shell_command(segments, operators)
            if Path("/bin/bash").is_file():
                from src.core.orchestration.graph.validation_authority import wrap_with_pipefail

                cmd_parts = ["/bin/bash", "-c", wrap_with_pipefail(reconstructed_cmd, "bash")]
            else:
                cmd_parts = ["/bin/sh", "-c", reconstructed_cmd]
    else:
        try:
            cmd_parts = shlex.split(command)
        except ValueError as e:
            return {"status": "error", "error": f"Invalid command: {e}"}

        if not cmd_parts:
            return {"status": "error", "error": "Empty command"}

        seg_err = _validate_bash_segment(
            cmd_parts, command, Path(workdir), sandbox_enforced=False
        )
        if seg_err is not None:
            return seg_err

    # FA26-1 (audit 2026-12-26): absolutise a relative separator-bearing
    # argv[0] against the workdir — Windows CreateProcess resolves relative
    # executables against the PARENT cwd, not the spawn cwd.  Runs after
    # every validation gate (the gates see the model's original argv[0])
    # and before both spawn paths.
    cmd_parts = absolute_workdir_executable(cmd_parts, workdir)

    # Interpreter resolution for bare python/python3 (Windows venv app-dir
    # trap + PATH-missing fallback).  Runs after every validation/approval
    # gate so those still see the model's original argv[0], and before both
    # spawn paths (background below, foreground further down).
    cmd_parts = _rewrite_bare_python(cmd_parts, workdir)

    # Background execution: spawn without waiting, return PID as task ID.
    # TW-2: the background path must not silently escape sandbox enforcement —
    # wrap the spawn when a backend is available, refuse when the sandbox is
    # required but cannot be applied, and warn (interactive) when unsandboxed.
    if run_in_background:
        _bg_wrapped = _build_background_sandbox(cmd_parts, Path(workdir))
        if _bg_wrapped:
            if len(_bg_wrapped) >= len(cmd_parts) and _bg_wrapped[-len(cmd_parts) :] == cmd_parts:
                _bg_cmd = _bg_wrapped
            else:
                _bg_cmd = _bg_wrapped + cmd_parts
        else:
            _bg_cmd = cmd_parts
        _sb_profile_path: Optional[str] = None
        if _bg_wrapped and len(_bg_wrapped) >= 3 and _bg_wrapped[1] == "-f":
            _sb_profile_path = str(_bg_wrapped[2])
        # SEC23-M1: on Windows ``_build_background_sandbox`` never applies
        # (bwrap/SBPL only), so confine the background spawn with the Win32
        # Job Object backend instead — KILL_ON_JOB_CLOSE tree cleanup, UI
        # isolation and private TEMP, mirroring the foreground dispatch in
        # ``try_run_windows_sandbox``.  AU-13 honesty: job objects do NOT
        # enforce FS/network isolation.  WSL2 bwrap delegation for background
        # tasks is out of scope; refusal stays reserved for no-backend cases.
        if _bg_wrapped is None and sys.platform == "win32":
            try:
                from src.tools._sandbox_windows import (
                    spawn_windows_background,
                    windows_sandbox_available,
                )

                _bg_level = _sandbox.get_sandbox_level()
                if _bg_level != "off" and windows_sandbox_available():
                    _win_proc = spawn_windows_background(
                        cmd_parts,
                        Path(workdir),
                        _bg_level,
                        scrub_env_fn=_sandbox._scrub_sandbox_env,
                    )
                    _SPAWNED_BG_PIDS.add(_win_proc.pid)
                    _SPAWNED_BG_PROCS[_win_proc.pid] = (_win_proc, None)
                    return {
                        "status": "ok",
                        "command": command,
                        "background_task_id": str(_win_proc.pid),
                        "no_output_expected": True,
                        "interrupted": False,
                        "sandbox_enforced": False,
                        "sandbox_backend": "windows_job_object",
                    }
            except Exception as exc:
                _logger.warning(
                    "bash: Windows job-object background spawn failed (%s) — "
                    "falling back to enforcement checks",
                    exc,
                )
        if _bg_wrapped is None:
            try:
                _enforce = bool(_sandbox._enforcement_required())
            except Exception:
                _enforce = True
            if _enforce:
                return {
                    "status": "error",
                    "error": (
                        "Background execution refused: sandbox enforcement is "
                        "required (autonomous mode or SANDBOX_REQUIRE_ENFORCEMENT) "
                        "but no enforcing sandbox backend is available to run the "
                        "background process inside. Run the command in the "
                        "foreground instead (run_in_background=False)."
                    ),
                }
            try:
                _get_event_bus().publish(
                    "system.warning",
                    {
                        "message": (
                            "bash: background process running unsandboxed — no "
                            "enforcing sandbox backend available"
                        ),
                    },
                )
            except Exception:
                pass
        try:
            _bg_env = _sandbox._scrub_sandbox_env(os.environ)
            proc = subprocess.Popen(
                _bg_cmd,
                cwd=str(Path(workdir)),
                env=_bg_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            _SPAWNED_BG_PIDS.add(proc.pid)
            _SPAWNED_BG_PROCS[proc.pid] = (proc, _sb_profile_path)
            return {
                "status": "ok",
                "command": command,
                "background_task_id": str(proc.pid),
                "no_output_expected": True,
                "interrupted": False,
            }
        except FileNotFoundError:
            return {"status": "error", "error": f"Command not found: {cmd_parts[0]}"}
        except OSError as e:
            return {"status": "error", "error": f"OS error: {e}"}

    try:
        result = _sandbox.run_sandboxed(
            cmd_parts,
            cwd=Path(workdir),
            timeout=timeout_secs,
            network=False,
            capture_output=True,
            text=True,
        )
        stdout, stderr, _out_cut, _err_cut = _truncate_bash_output(
            result.stdout, result.stderr
        )
        stdout = redact_secrets(stdout)
        stderr = redact_secrets(stderr)
        _rci = f"exit_code:{result.returncode}" if result.returncode != 0 else None
        out: Dict[str, Any] = {
            "status": "ok",
            "command": command,
            "stdout": stdout,
            "stderr": stderr,
            "returncode": result.returncode,
            "sandbox_enforced": getattr(result, "sandbox_enforced", False) is True,
            "interrupted": False,
            "no_output_expected": not stdout.strip() and not stderr.strip(),
        }
        if _rci is not None:
            out["return_code_interpretation"] = _rci
        if _out_cut:
            out["stdout_truncated"] = True
        if _err_cut:
            out["stderr_truncated"] = True
        try:
            from src.core.orchestration.graph.validation_authority import (
                classify_shell_validation,
                is_validation_command,
            )

            if is_validation_command(command):
                out["validation_authority"] = classify_shell_validation(command)["authority"]
        except Exception:
            pass
        return out
    except subprocess.TimeoutExpired as _te:
        _raw_stdout = _te.stdout or ""
        _raw_stderr = _te.stderr or ""
        if isinstance(_raw_stdout, bytes):
            _raw_stdout = _raw_stdout.decode(errors="replace")
        if isinstance(_raw_stderr, bytes):
            _raw_stderr = _raw_stderr.decode(errors="replace")
        _raw_stdout, _raw_stderr, _, _ = _truncate_bash_output(_raw_stdout, _raw_stderr)
        _raw_stdout = redact_secrets(_raw_stdout)
        _raw_stderr = redact_secrets(_raw_stderr)
        return {
            "status": "error",
            "command": command,
            "stdout": _raw_stdout,
            "stderr": _raw_stderr,
            "returncode": -1,
            "interrupted": True,
            "return_code_interpretation": "timeout",
            "error": (
                f"Command stopped after {timeout_secs:g} seconds; the output so far is kept. Run less "
                "(for tests: only the files near your change), or set timeout_secs up to 600."
            ),
            "no_output_expected": not _raw_stdout.strip() and not _raw_stderr.strip(),
        }
    except FileNotFoundError:
        return {"status": "error", "error": f"Command not found: {cmd_parts[0]}"}
    except PermissionError:
        return {"status": "error", "error": f"Permission denied: {cmd_parts[0]}"}
    except RuntimeError as _rte:
        return {"status": "error", "error": f"Sandbox execution denied: {_rte}"}
    except OSError as e:
        return {"status": "error", "error": f"OS error: {e}"}


def bash_readonly(
    command: str,
    workdir: object = _WORKDIR_DEFAULT,
    timeout_secs: float = 60.0,
) -> Dict[str, Any]:
    """Execute a read-only shell command (ls, grep, git status, cat, etc.).

    Only SAFE_COMMANDS (tier 1) are allowed. No test runners, no compilers,
    no file-writing operations. Prefer this over bash() for inspection tasks.

    Args:
        command: The shell command to run.
        workdir: Working directory for the command.
        timeout_secs: Maximum seconds to wait (default 60).
    """
    if workdir is _WORKDIR_DEFAULT:
        workdir = Path.cwd()
    workdir = Path(workdir)  # type: ignore[arg-type]

    # Pre-Gate: Unicode normalization — same as bash().
    command = _normalize_command(command)

    # Gate 1: Shell-operator / metacharacter block (quote-aware, shared with
    # bash() — operators inside quoted/escaped arguments are shell-inert).
    _gate1_hit = _check_gate1_dangerous_patterns(command)
    if _gate1_hit is not None:
        return {
            "status": "error",
            "error": f"Command contains dangerous pattern '{_gate1_hit}'. No shell operators or destructive commands allowed.",
        }

    # Gate 2: AST-level bash security analysis.
    try:
        _risk_level, _risk_reasons = analyze_bash_command(
            command, working_dir=str(workdir)
        )
        if _risk_level in (BashRiskLevel.BLOCKED, BashRiskLevel.DANGEROUS):
            return {
                "status": "error",
                "error": f"Command blocked by security analysis: {'; '.join(_risk_reasons)}",
            }
    except ImportError:
        pass

    try:
        cmd_parts = shlex.split(command)
    except ValueError as e:
        return {"status": "error", "error": f"Invalid command: {e}"}

    if not cmd_parts:
        return {"status": "error", "error": "Empty command"}

    first_cmd = cmd_parts[0].lower()

    # Gate 2b: P2-T3 explicit command denylist
    _deny_err = _check_command_denylist(command)
    if _deny_err is not None:
        return {"status": "error", "error": _deny_err}

    # Gate 2: Restricted commands are never allowed in read-only mode.
    if _matches_restricted_command(cmd_parts, command):
        return {
            "status": "error",
            "error": f"Command '{cmd_parts[0]}' is not allowed in read-only mode.",
            "requires_approval": True,
        }

    # Gate 3: Only SAFE_COMMANDS (tier 1) — no test runners or compilers.
    # Git is handled separately via the subcommand allowlist (Gate 3b).
    if first_cmd != "git" and first_cmd not in SAFE_COMMANDS:
        return {
            "status": "error",
            "error": f"Command '{cmd_parts[0]}' not allowed in read-only mode. Allowed: {sorted(SAFE_COMMANDS)}",
        }

    # Gate 3b: Git subcommand allowlist (read-only mode is more restrictive).
    if first_cmd == "git":
        is_safe, msg = _check_git_command_safety(cmd_parts)
        if not is_safe:
            return {
                "status": "error",
                "error": (
                    f"{msg} "
                    f"Allowed: {sorted(GIT_SAFE_SUBCOMMANDS)}."
                ),
            }

    # Gate 3c: Block sed in-place edit flags and find -exec/-delete in read-only mode.
    if first_cmd == "sed":
        for token in cmd_parts[1:]:
            if token in SED_WRITE_FLAGS or token.startswith("-i"):
                return {
                    "status": "error",
                    "error": (
                        f"sed flag '{token}' performs in-place file modification "
                        "and is not allowed in read-only mode."
                    ),
                }
    elif first_cmd == "find":
        for token in cmd_parts[1:]:
            if token in ("-exec", "-execdir", "-ok", "-okdir", "-delete"):
                return {
                    "status": "error",
                    "error": (
                        f"find flag '{token}' is not allowed in read-only mode."
                    ),
                }

    # Gate 4: Block inline code-execution flags.
    for part in cmd_parts[1:]:
        if _is_code_exec_flag(first_cmd, part):
            return {
                "status": "error",
                "error": f"Command '{first_cmd} {part}' is not allowed: inline code execution flags are blocked.",
            }

    # Gate 5: Archive / inplace-edit flag check (shared helper).
    _flag_err = _check_shell_flags(cmd_parts, first_cmd)
    if _flag_err is not None:
        return _flag_err

    # Gate 6: Block access to secret/protected files in arguments
    _secret_err = _check_secret_path_args(cmd_parts, workdir)
    if _secret_err is not None:
        return _secret_err

    # Execute inside sandbox (network disabled) — prevents exfiltration even for
    # read-only commands. Falls back to plain subprocess when bwrap unavailable.

    if cmd_parts and cmd_parts[0] == "python" and shutil.which("python") is None:
        cmd_parts = [sys.executable] + list(cmd_parts[1:])

    try:
        result = _sandbox.run_sandboxed(
            cmd_parts,
            cwd=Path(workdir),
            timeout=timeout_secs,
            network=False,
            capture_output=True,
            text=True,
        )
        stdout, stderr, _out_cut, _err_cut = _truncate_bash_output(
            result.stdout, result.stderr
        )
        stdout = redact_secrets(stdout)
        stderr = redact_secrets(stderr)
        _rci = f"exit_code:{result.returncode}" if result.returncode != 0 else None
        out: Dict[str, Any] = {
            "status": "ok",
            "command": command,
            "stdout": stdout,
            "stderr": stderr,
            "returncode": result.returncode,
            "sandbox_enforced": getattr(result, "sandbox_enforced", False) is True,
            "interrupted": False,
            "no_output_expected": not stdout.strip() and not stderr.strip(),
        }
        if _rci is not None:
            out["return_code_interpretation"] = _rci
        if _out_cut:
            out["stdout_truncated"] = True
        if _err_cut:
            out["stderr_truncated"] = True
        try:
            from src.core.orchestration.graph.validation_authority import (
                classify_shell_validation,
                is_validation_command,
            )

            if is_validation_command(command):
                out["validation_authority"] = classify_shell_validation(command)["authority"]
        except Exception:
            pass
        return out
    except subprocess.TimeoutExpired as _te:
        _raw_stdout = _te.stdout or ""
        _raw_stderr = _te.stderr or ""
        if isinstance(_raw_stdout, bytes):
            _raw_stdout = _raw_stdout.decode(errors="replace")
        if isinstance(_raw_stderr, bytes):
            _raw_stderr = _raw_stderr.decode(errors="replace")
        _raw_stdout, _raw_stderr, _, _ = _truncate_bash_output(_raw_stdout, _raw_stderr)
        _raw_stdout = redact_secrets(_raw_stdout)
        _raw_stderr = redact_secrets(_raw_stderr)
        return {
            "status": "error",
            "command": command,
            "stdout": _raw_stdout,
            "stderr": _raw_stderr,
            "returncode": -1,
            "interrupted": True,
            "return_code_interpretation": "timeout",
            "error": "Command timed out",
            "no_output_expected": not _raw_stdout.strip() and not _raw_stderr.strip(),
        }
    except FileNotFoundError:
        return {"status": "error", "error": f"Command not found: {cmd_parts[0]}"}
    except PermissionError:
        return {"status": "error", "error": f"Permission denied: {cmd_parts[0]}"}
    except RuntimeError as _rte:
        return {"status": "error", "error": f"Sandbox execution denied: {_rte}"}
    except OSError as e:
        return {"status": "error", "error": f"OS error: {e}"}


@tool(tags=["coding"], permission_kind=PermissionKind.NONE)
def check_background_task(
    task_id: str, workdir: object = _WORKDIR_DEFAULT
) -> Dict[str, Any]:  # type: ignore[assignment]
    """Poll the status of a background process started with bash(run_in_background=True).

    Args:
        task_id: The background_task_id (PID) returned by bash(run_in_background=True).
        workdir: Unused; kept for API consistency.

    Returns a dict with:
        running (bool): True if the process is still alive.
        pid (int): The process ID.
        exit_code (int | None): Exit code if the process has finished, else None.
    """
    import os

    try:
        pid = int(task_id)
    except (ValueError, TypeError):
        return {
            "status": "error",
            "error": f"Invalid task_id: {task_id!r} — expected a PID string.",
        }

    if pid not in _SPAWNED_BG_PIDS and pid not in _SPAWNED_BG_PROCS:
        return {
            "status": "error",
            "error": f"Unknown or untracked background task ID: {task_id}. Only processes started with bash(run_in_background=True) in this session can be checked.",
        }

    tracked = _SPAWNED_BG_PROCS.get(pid)
    if tracked is not None:
        proc, sb_path = tracked
        rc = proc.poll()
        if rc is None:
            return {"status": "ok", "pid": pid, "running": True, "exit_code": None}
        # Reap completed process & clean up temporary .sb Seatbelt profile if any
        _SPAWNED_BG_PROCS.pop(pid, None)
        _SPAWNED_BG_PIDS.discard(pid)
        if sb_path:
            try:
                Path(sb_path).unlink(missing_ok=True)
            except Exception:
                pass
        # SEC23-M1: release the Windows job object (KILL_ON_JOB_CLOSE kills any
        # leftover process tree) and private TEMP dir.  No-op for tasks not
        # spawned via the job-object backend.
        try:
            from src.tools._sandbox_windows import release_windows_background

            release_windows_background(pid)
        except Exception:
            pass
        return {"status": "ok", "pid": pid, "running": False, "exit_code": rc}

    try:
        # os.kill(pid, 0) succeeds if the process exists; raises OSError if not.
        os.kill(pid, 0)
        return {"status": "ok", "pid": pid, "running": True, "exit_code": None}
    except ProcessLookupError:
        return {"status": "ok", "pid": pid, "running": False, "exit_code": None}
    except PermissionError:
        # Process exists but we don't own it — it's running.
        return {"status": "ok", "pid": pid, "running": True, "exit_code": None}
    except OSError:
        return {"status": "ok", "pid": pid, "running": False, "exit_code": None}
