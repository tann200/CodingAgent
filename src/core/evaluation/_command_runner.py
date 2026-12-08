"""Shared sandboxed command runner for evaluation and SWE-bench harnesses.

Evaluation commands are untrusted harness configuration, so they must not use
raw ``subprocess.run``. This module mirrors the gates used by the registered
bash tool, then executes through the shared OS sandbox with a minimal,
secret-free environment. It never calls the registered bash tool directly.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.core.security.redaction import redact_secrets
from src.tools import sandbox
from src.tools._bash_safety import (
    _normalize_command,
    _truncate_bash_output,
    _validate_bash_segment,
)
from src.tools.bash_security import (
    SAFE_SANDBOX_OPERATORS,
    BashRiskLevel,
    analyze_bash_command,
    reconstruct_shell_command,
    split_shell_segments,
)


@dataclass(frozen=True)
class EvalCommandResult:
    """Result of one sandboxed evaluation command."""

    returncode: int
    stdout: str
    stderr: str
    error: Optional[str] = None


def _minimal_env(cwd: Path, seed: Optional[int], deterministic: bool) -> dict[str, str]:
    # Preserve the venv bin directory: sys.executable may be a symlink whose
    # resolved target lives outside the active virtual environment.
    python_bin = str(Path(sys.executable).parent)
    base_path = os.environ.get("PATH", os.defpath)
    env = {
        "PATH": python_bin + os.pathsep + base_path if base_path else python_bin,
        "HOME": str(cwd),
        "TMPDIR": str(cwd),
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    # A fixed hash seed makes evaluation runs reproducible. Provider-side
    # sampling is outside this process and is not made deterministic here.
    env["PYTHONHASHSEED"] = str(seed if seed is not None else 0)
    return sandbox._scrub_sandbox_env(env)


def run_eval_command(
    command: str,
    *,
    cwd: Path,
    timeout: float,
    seed: Optional[int] = None,
    deterministic: bool = False,
) -> EvalCommandResult:
    """Validate and execute one evaluation command inside the shared sandbox.

    Security refusals and sandbox failures are returned as ``error`` results;
    callers must treat them as verification failures rather than silently
    skipping verification.
    """
    cwd = Path(cwd).resolve()
    try:
        _enforces_fn = getattr(sandbox, "sandbox_enforces_fs_and_network", None)
        _sandbox_ok = (
            bool(_enforces_fn())
            if callable(_enforces_fn)
            else bool(sandbox.sandbox_available())
        )
        if not _sandbox_ok or sandbox.get_sandbox_level() == "off":
            return EvalCommandResult(
                returncode=-1,
                stdout="",
                stderr="",
                error="sandbox: no enforcing sandbox is available for evaluation commands",
            )

        normalized = _normalize_command(str(command))
        risk, reasons = analyze_bash_command(normalized, working_dir=str(cwd))
        if risk in (BashRiskLevel.BLOCKED, BashRiskLevel.DANGEROUS):
            return EvalCommandResult(
                returncode=-1,
                stdout="",
                stderr="",
                error="evaluation command rejected by security analysis: " + "; ".join(reasons),
            )

        try:
            segments, operators = split_shell_segments(normalized)
        except ValueError as exc:
            return EvalCommandResult(
                returncode=-1, stdout="", stderr="", error=f"invalid command: {exc}"
            )
        if not segments:
            return EvalCommandResult(returncode=-1, stdout="", stderr="", error="empty command")
        bad_ops = [op for op in operators if op not in SAFE_SANDBOX_OPERATORS]
        if bad_ops:
            return EvalCommandResult(
                returncode=-1,
                stdout="",
                stderr="",
                error=f"unsupported shell operator in evaluation command: {bad_ops[0]}",
            )
        if operators and len(segments) < len(operators) + 1:
            return EvalCommandResult(
                returncode=-1,
                stdout="",
                stderr="",
                error="invalid command: empty pipeline segment",
            )

        for segment in segments:
            segment_str = " ".join(shlex.quote(tok) for tok in segment)
            refusal = _validate_bash_segment(
                segment, segment_str, cwd, sandbox_enforced=True
            )
            if refusal is not None:
                return EvalCommandResult(
                    returncode=-1,
                    stdout="",
                    stderr="",
                    error=str(refusal.get("error") or "evaluation command refused"),
                )

        # Rewrite `python` only after validation; validating an absolute path
        # would fail the allowlist's basename checks.
        for segment in segments:
            if segment and segment[0] in ("python", "python3"):
                segment[0] = sys.executable

        if not operators:
            cmd_parts = segments[0]
        else:
            reconstructed = reconstruct_shell_command(segments, operators)
            if Path("/bin/bash").is_file():
                from src.core.orchestration.graph.validation_authority import (
                    wrap_with_pipefail,
                )

                cmd_parts = ["/bin/bash", "-c", wrap_with_pipefail(reconstructed, "bash")]
            else:
                cmd_parts = ["/bin/sh", "-c", reconstructed]

        result = sandbox.run_sandboxed(
            cmd_parts,
            cwd=cwd,
            timeout=timeout,
            network=False,
            capture_output=True,
            text=True,
            env=_minimal_env(cwd, seed, deterministic),
        )
        stdout, stderr, _, _ = _truncate_bash_output(result.stdout, result.stderr)
        return EvalCommandResult(
            returncode=result.returncode,
            stdout=redact_secrets(stdout),
            stderr=redact_secrets(stderr),
        )
    except subprocess.TimeoutExpired:
        return EvalCommandResult(
            returncode=-1, stdout="", stderr="", error="test command timed out"
        )
    except Exception as exc:
        return EvalCommandResult(
            returncode=-1,
            stdout="",
            stderr="",
            error="test command error: " + redact_secrets(str(exc)),
        )
