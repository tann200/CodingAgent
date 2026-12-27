"""Validation authority: pipefail wrapping, shell-operator demotion, and red->green debt tracking (TASK-34)."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

_PIPEFAIL_SHELLS: frozenset[str] = frozenset({"bash", "zsh", "ksh", "/bin/bash", "/usr/bin/env bash", "/bin/zsh"})

_TRAILING_REDIRECT_RE = re.compile(
    r"(?:\s+(?:2>&1|1>&2|2>\s*/dev/null|>\s*/dev/null))+\s*$"
)

_VALIDATION_CMD_RE = re.compile(
    r"(?:^|\s|/)(?:"
    r"pytest|py\.test|unittest|nose2|"
    r"ruff|mypy|flake8|pylint|pyright|black|isort|"
    r"cargo\s+(?:test|check|clippy|build)|"
    r"go\s+(?:test|vet|build)|"
    r"(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?(?:test|lint|build|check|typecheck)|"
    r"vitest|jest|mocha|tsc|eslint|"
    r"make\s+(?:test|check|lint|build)"
    r")(?:\s|$)",
    re.IGNORECASE,
)


def wrap_with_pipefail(command: str, shell: str = "bash") -> str:
    """Prefix a POSIX validation shell command with ``set -o pipefail; `` when supported."""
    cmd = (command or "").strip()
    if not cmd:
        return cmd
    sh_name = (shell or "").strip().lower()
    base = sh_name.rsplit("/", 1)[-1].split()[-1] if sh_name else ""
    if base not in ("bash", "zsh", "ksh"):
        return cmd
    if re.match(r"^set\s+-[A-Za-z]*o\s+pipefail\b|^set\s+-[A-Za-z]*e[A-Za-z]*o\s+pipefail\b", cmd):
        return cmd
    return f"set -o pipefail; {cmd}"


def normalize_validation_command(command: str) -> str:
    """Normalize a validation command for identity comparison (strips trailing bare 2>&1 / 2>/dev/null)."""
    cmd = (command or "").strip()
    # Strip optional leading set -o pipefail;
    cmd = re.sub(r"^set\s+-o\s+pipefail\s*;\s*", "", cmd)
    # Iteratively strip trailing bare stderr/stdout redirections
    prev = None
    while prev != cmd:
        prev = cmd
        cmd = _TRAILING_REDIRECT_RE.sub("", cmd).strip()
    return " ".join(cmd.split())


def is_validation_command(command: str) -> bool:
    """Return True if *command* looks like a recognized test, lint, typecheck, or build command."""
    norm = normalize_validation_command(command)
    return norm in ("node test.cjs", "node --unhandled-rejections=strict test.cjs") or bool(
        norm and _VALIDATION_CMD_RE.search(norm)
    )


def _scan_unquoted_operators(command: str) -> Tuple[List[str], List[str]]:
    """Quote-aware scan splitting on unquoted control operators (``;``, ``||``, ``&&``, ``&``).

    Returns ``(operators_found, segments)``. Ignores ``>&`` / ``<&`` redirections
    like ``2>&1`` and operators inside single quotes, double quotes, or escaped chars.
    """
    ops: List[str] = []
    segments: List[str] = []
    buf: List[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(command)

    while i < n:
        ch = command[i]
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(command[i + 1])
                i += 2
                continue
            buf.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(command[i + 1])
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue

        if ch in ("\n", "\r"):
            ops.append("\n")
            segments.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        if ch == ";":
            ops.append(";")
            segments.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        if ch == "|":
            prev_ch = command[i - 1] if i > 0 else ""
            if i + 1 < n and command[i + 1] == "|":
                ops.append("||")
                segments.append("".join(buf).strip())
                buf = []
                i += 2
                continue
            if prev_ch == ">":
                buf.append(ch)
                i += 1
                continue
            ops.append("|")
            segments.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        if ch == "&":
            # Skip file-descriptor redirections like 2>&1, >&2, &>, <&0
            prev_ch = command[i - 1] if i > 0 else ""
            next_ch = command[i + 1] if i + 1 < n else ""
            if prev_ch in (">", "<") or next_ch == ">":
                buf.append(ch)
                i += 1
                continue
            if next_ch == "&":
                ops.append("&&")
                segments.append("".join(buf).strip())
                buf = []
                i += 2
                continue
            ops.append("&")
            segments.append("".join(buf).strip())
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return ops, [s for s in segments if s]


def classify_shell_validation(command: str) -> Dict[str, Any]:
    """Classify a shell validation command's authority.

    - Commands containing unquoted ``;``, ``||``, or background ``&`` are demoted
      to ``authority="unconfirmed"`` (can mask earlier failures, so they cannot
      clear required verification or red->green debt).
    - ``&&``-chained commands keep ``authority="confirmed"`` and record each
      normalized stage individually.
    """
    stripped = re.sub(r"^set\s+-o\s+pipefail\s*;\s*", "", (command or "").strip())
    has_pipefail = bool(re.match(r"^set\s+-o\s+pipefail\s*;", (command or "").strip()))
    ops, segments = _scan_unquoted_operators(stripped)
    demoting_ops = [op for op in ops if op in (";", "||", "&", "\n")]
    if "|" in ops and not has_pipefail:
        demoting_ops.append("|")
    # Unquoted leading shell negation (`! pytest ...`) inverts non-zero exit codes to 0.
    if any(seg == "!" or re.match(r"^!\s+", seg) for seg in segments):
        demoting_ops.append("!")
    # V-H1: Demote env-override tampering (e.g. PYTEST_ADDOPTS=--version pytest)
    # and quoted shell wrappers (bash -c 'pytest || true') that mask failures.
    if re.search(r"\b(?:PYTEST_ADDOPTS|PYTHONPATH|PYTHONSTARTUP|NODE_OPTIONS|CARGO_TARGET_DIR)\s*=", stripped):
        demoting_ops.append("env_override")
    if re.search(r"(?:^|&&|\s)(?:sh|bash|zsh|dash)\s+-[a-zA-Z]*c\b", stripped):
        demoting_ops.append("subshell")
    stages = [normalize_validation_command(seg) for seg in segments if seg]
    if demoting_ops:
        return {
            "authority": "unconfirmed",
            "demoting_operators": sorted(set(demoting_ops)),
            "stages": stages,
            "reason": (
                f"Validation command demoted to unconfirmed because it contains "
                f"unquoted failure-masking operator(s): {', '.join(sorted(set(demoting_ops)))}"
            ),
        }
    return {
        "authority": "confirmed",
        "demoting_operators": [],
        "stages": stages,
        "reason": None,
    }


def _validation_key(command: str) -> str:
    """Return a normalized comparison key, even if helper imports are unavailable."""
    # Do not equate an alternate executable or environment with a fixed check.
    if re.search(r"(?:^|[\s/])(?:tsc|go|node)\s", command):
        return command.strip()
    try:
        from src.core.orchestration.graph.nodes.verification_helpers import (
            normalize_validation_command_key,
        )

        key = normalize_validation_command_key(command)
        argv = shlex.split(key)
        if argv[:3] == ["python", "-m", "pytest"]:
            argv = argv[2:]
        if argv[:1] == ["pytest"]:
            # O-C5: Drop presentation flags & --lf; normalize absolute target paths
            # to basename/relative tail so verifier and bash keys match.
            end = argv.index("--") if "--" in argv else len(argv)
            filtered = [a for a in argv[:end] if a not in ("-v", "-q", "--tb=short", "--lf", "--last-failed")] + argv[end:]
            normed = []
            for tok in filtered:
                if tok.startswith("/") and "/" in tok[1:]:
                    # Keep path relative to cwd if possible
                    try:
                        from pathlib import Path as _P
                        tok = str(_P(tok).resolve().relative_to(_P.cwd().resolve()))
                    except Exception:
                        pass
                normed.append(tok)
            return shlex.join(normed)
        return key
    except Exception:
        return normalize_validation_command(command)


@dataclass
class ValidationDebtTracker:
    """Opportunistic red->green validation debt tracker for a single task."""

    red_debt: Set[str] = field(default_factory=set)
    proven_at: dict[str, int] = field(default_factory=dict)
    passed_at_revision: dict[str, int] = field(default_factory=dict)
    revision: int = 0

    @property
    def has_mutated(self) -> bool:
        return self.revision > 0

    def record_mutation(self) -> None:
        """Mark that a workspace file was mutated, invalidating prior green passes."""
        self.revision += 1

    def record_command(
        self,
        command: str,
        *,
        passed: bool,
        after_mutation: Optional[bool] = None,
        exit_code: Optional[int] = None,
        skipped: bool = False,
        sandbox_enforced: bool = False,
        started_at: int | None = None,
    ) -> Dict[str, Any]:
        """Record a shell validation command outcome and update red->green debt.

        Non-test-failure outcomes — ``skipped=True``, pytest exit code ``5``
        (no tests collected), or shell ``126``/``127`` (command not found / not
        executable) — never create red->green baseline debt.
        """
        info = classify_shell_validation(command)
        is_after = self.has_mutated if after_mutation is None else bool(after_mutation)
        stages = info["stages"] or [normalize_validation_command(command)]
        val_stages = [s for s in stages if is_validation_command(s)]

        _is_non_failure_exit = skipped or (exit_code in (5, 126, 127))

        if not passed and not is_after and not _is_non_failure_exit:
            # Red baseline failure observed before first mutation -> create red->green debt
            for st in val_stages:
                self.red_debt.add(st)
        elif (passed and is_after and sandbox_enforced is True and not skipped
              and type(exit_code) is int and exit_code == 0 and info["authority"] == "confirmed"
              and (started_at is None or self.revision == started_at)):
            keys = {_validation_key(st) for st in val_stages}
            for k in keys:
                self.passed_at_revision[k] = self.revision
            for existing in self.red_debt:
                if _validation_key(existing) in keys:
                    self.proven_at[existing] = self.revision
        elif not passed and not _is_non_failure_exit:
            keys = {_validation_key(st) for st in val_stages}
            for key in keys:
                self.passed_at_revision.pop(key, None)
            for existing in self.red_debt:
                if _validation_key(existing) in keys:
                    self.proven_at.pop(existing, None)

        return {
            **info,
            "unpaid_debt": self.unpaid_debt(),
        }

    def has_confirmed_pytest_pass(
        self,
        *,
        target_files: Optional[List[str]] = None,
        workdir: Optional[Any] = None,
    ) -> bool:
        """Return True iff a sandbox-enforced confirmed pytest pass already ran at the current revision."""
        if not self.has_mutated or self.unpaid_debt():
            return False
        current_keys = {k for k, rev in self.passed_at_revision.items() if rev == self.revision}
        if not current_keys:
            return False
        full_keys = {"pytest", "pytest ."}
        if workdir is not None:
            try:
                wd_str = str(workdir)
                full_keys.add(f"pytest {wd_str}")
                from pathlib import Path as _P
                full_keys.add(f"pytest {_P(wd_str).resolve()}")
            except Exception:
                pass
        if current_keys & full_keys:
            return True
        if target_files:
            expected_key = _validation_key("pytest " + shlex.join(target_files))
            if expected_key in current_keys:
                return True
            if all(any(k.startswith("pytest ") and tf in k for k in current_keys) for tf in target_files):
                return True
        return False

    def mark_debt_paid_by_verifier(
        self,
        results: Mapping[str, Any],
        *,
        started_at: int | None = None,
    ) -> List[str]:
        """Use the execution receipt of each observed command, never host capability."""
        if not self.has_mutated:
            return []
        before = set(self.unpaid_debt())
        for name, raw in results.items():
            if not isinstance(raw, Mapping):
                continue
            if (
                name
                not in (
                    "tests",
                    "js_tests",
                    "cargo_test",
                    "go_test",
                    "linter",
                    "lint",
                    "ruff",
                    "eslint",
                    "ts_check",
                    "cargo_check",
                    "cargo_clippy",
                    "go_vet",
                )
                and not name.startswith("custom_cmd_")
            ):
                continue
            if raw.get("status") != "ok" or raw.get("ok") is False or raw.get("error") or raw.get("skipped"):
                continue
            commands: list[tuple[str, Any, bool]] = []
            command = raw.get("command")
            if isinstance(command, str):
                commands.append((command, raw.get("returncode"), raw.get("sandbox_enforced") is True))
            for item in raw.get("commands") or []:
                if (not isinstance(item, Mapping) or item.get("skipped") or item.get("error")
                        or item.get("ok") is False or item.get("status", "ok") != "ok"):
                    continue
                cmd = item.get("command")
                if isinstance(cmd, str):
                    commands.append((cmd, item.get("returncode"), item.get("sandbox_enforced") is True))
            for cmd, rc, sandbox in commands:
                self.record_command(
                    cmd,
                    passed=True,
                    exit_code=rc,
                    sandbox_enforced=sandbox or _counts_without_sandbox(),
                    started_at=started_at,
                )
        return sorted(before - set(self.unpaid_debt()))

    def unpaid_debt(self) -> List[str]:
        return sorted(key for key in self.red_debt if self.proven_at.get(key) != self.revision)


def get_or_create_debt_tracker(orch: Any) -> ValidationDebtTracker:
    """Return the per-orchestrator ``ValidationDebtTracker``, creating it lazily."""
    tracker = getattr(orch, "_validation_debt_tracker", None)
    if not isinstance(tracker, ValidationDebtTracker):
        tracker = ValidationDebtTracker()
        if orch is not None:
            try:
                orch._validation_debt_tracker = tracker
            except Exception:
                pass
    return tracker


def get_unpaid_validation_debt(orch: Any) -> List[str]:
    """Return unpaid debt for *orch*, surfacing lookup failures to callers."""
    return get_or_create_debt_tracker(orch).unpaid_debt()


_VALIDATION_TOOL_NAMES = frozenset(
    ("bash", "run_tests", "run_linter", "run_js_tests", "run_ts_check", "run_eslint")
)


def _host_enforces_sandbox() -> bool:
    """AU-13/SEC23-H1: True only when this host actually enforces FS+network isolation.

    Lazy import + fail-closed: any import or predicate failure is treated as NOT
    enforced so gates can never accidentally pay debt or confirm receipts.
    """
    try:
        from src.tools.sandbox import sandbox_enforces_fs_and_network

        return bool(sandbox_enforces_fs_and_network())
    except Exception:
        return False


def _counts_without_sandbox() -> bool:
    """FA26-57: the user's own ``"sandbox": "optional"``; any failure means no."""
    try:
        from src.tools.sandbox_setting import counts_without_sandbox

        return counts_without_sandbox()
    except Exception:
        return False


def code_changes(command: str, changed: List[str], workdir: str = "") -> List[str]:
    """*changed* without the output of a build and without the note that a pytest run keeps about its own failures (FA26-57).

    A test that turns green rewrites ``lastfailed``.  That is no change of the code, so it must
    not take the proof away again.  Any other command that touches the note still counts.
    """
    if workdir and changed:
        from src.core.orchestration.graph.build_output import without_build_output

        changed = without_build_output(workdir, changed)
    if [Path(path).parts[-4:] for path in changed] != [(".pytest_cache", "v", "cache", "lastfailed")]:
        return changed
    info = classify_shell_validation(command)
    stages = info["stages"] or []
    own = info["authority"] == "confirmed" and stages and all(_validation_key(s).split(" ")[0] == "pytest" for s in stages)
    return [] if own else changed


def record_tool_validation_outcome(
    debt: ValidationDebtTracker,
    tool_name: str,
    tool_args: Mapping[str, Any],
    res: Any,
    *,
    started_at: int | None = None,
    workdir: str | Path | None = None,
) -> None:
    """Record a validation tool result into *debt*, ignoring pre-execution denials.

    Permission, preflight, approval, and sandbox-availability denials never ran
    the command (``exit_code is None`` and ``status != "fail"``); recording them
    would create permanent, unpayable red->green debt.
    """
    if tool_name not in _VALIDATION_TOOL_NAMES or not isinstance(res, dict):
        return
    raw_inner = res.get("result")
    inner: Dict[str, Any] = raw_inner if isinstance(raw_inner, dict) else res
    # This tracker belongs to the task root. A check in another directory
    # cannot prove (or create a baseline for) a same-named root command.
    if workdir is not None:
        try:
            root = Path(workdir).resolve()
            for source in (tool_args, inner):
                for field_name in ("workdir", "working_dir", "cwd"):
                    value = source.get(field_name)
                    if value and (root / value).resolve() != root:
                        return
        except (OSError, RuntimeError, TypeError, ValueError):
            return
    cmd_str = str(
        inner.get("command") or (tool_args.get("command") if tool_name == "bash" else "") or ""
    )
    if not cmd_str:
        return
    raw_rc = inner.get("returncode")
    if raw_rc is None:
        raw_rc = inner.get("exit_code")
    try:
        exit_code = int(raw_rc) if isinstance(raw_rc, (str, int)) and not isinstance(raw_rc, bool) else None
    except (TypeError, ValueError):
        exit_code = None

    status_low = str(inner.get("status") or "").lower()
    if (
        exit_code is None
        and (res.get("ok") is False or inner.get("requires_approval") is True)
        and status_low != "fail"
    ):
        return

    is_skipped = status_low == "skipped" or inner.get("skipped") is True
    passed = (
        bool(exit_code == 0)
        if exit_code is not None
        else bool(res.get("ok") is True and inner.get("status") in (None, "ok"))
    )
    debt.record_command(
        cmd_str,
        passed=passed,
        exit_code=exit_code,
        skipped=is_skipped,
        sandbox_enforced=(
            res.get("ok") is not False
            and status_low not in ("fail", "failed", "error", "cancelled", "timeout")
            and not inner.get("error") and not inner.get("requires_approval")
            and ((inner.get("sandbox_enforced") is True and _host_enforces_sandbox()) or _counts_without_sandbox())
        ),
        started_at=started_at,
    )
