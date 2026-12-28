"""Preflight validation for tool calls.

Extracted from orchestrator.py (Phase G4) — single responsibility.
The main entry point is ``preflight_check_impl(orch, tool_call)``.
"""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any, Dict

# Actionable guidance for operator-block messages (s2 bench: a small model
# retried the identical heredoc command 6 times when the block named the
# operator but not the way around it).
_ALLOWED_CHAINS = (
    "'a && b', 'a ; b', '2>&1' and '| head/tail/grep/wc -l' (output is captured, "
    "so no '>' is needed)"
)
_OPERATOR_BLOCK_HINT = (
    "To run multi-line content, write it to a file with the write_file tool "
    "and execute that file, or pass it as a quoted single-line argument."
)


def preflight_check_impl(orch: Any, tool_call: Dict[str, Any]) -> Dict[str, Any]:
    """Validate a tool call before execution.

    Checks:
    1. Tool name is a string and is registered.
    2. Bash commands don't contain dangerous patterns (HR-5).
    3. File paths for write operations are inside working_dir.
    """
    name_raw = tool_call.get("name")
    if not isinstance(name_raw, str):
        return {"ok": False, "error": "Tool name must be a string."}
    try:
        from src.tools.tools_config import resolve_tool_alias

        name = resolve_tool_alias(name_raw)
    except Exception:
        name = name_raw
    args = tool_call.get("arguments", {})

    tool = orch.tool_registry.get(name)
    if not tool:
        # Cheap case-insensitive fallback before expensive fuzzy matching.
        # Local models often emit wrong-case tool names (e.g. "Read_File").
        _lower_name = name.lower()
        if _lower_name != name:
            _lower_tool = orch.tool_registry.get(_lower_name)
            if _lower_tool:
                import logging as _log

                _log.getLogger(__name__).warning(
                    "preflight: case-corrected tool '%s' → '%s'",
                    name,
                    _lower_name,
                )
                name = _lower_name
                tool_call["name"] = _lower_name
                tool = _lower_tool

        if not tool:
            # TOOLS-03: structured tool-repair response instead of bare error string.
            # Include a short list of the closest-sounding registered tool names so
            # the LLM can self-correct without a full round-trip.
            _all_tool_names = (
                sorted(orch.tool_registry.tools.keys())
                if hasattr(orch.tool_registry, "tools")
                else []
            )
            # P3-D: Auto-correct high-confidence typos (cutoff=0.85, single unique match)
            # for SMALL and above.
            _auto_corrected = False
            try:
                _model_tier = getattr(orch, "_model_tier", None) or ""
                _tier_lower = str(_model_tier).lower()
                if _tier_lower not in ("small", ""):
                    _high_conf = difflib.get_close_matches(
                        name, _all_tool_names, n=1, cutoff=0.85
                    )
                    if _high_conf:
                        _corrected_name = _high_conf[0]
                        _corrected_tool = orch.tool_registry.get(_corrected_name)
                        if _corrected_tool:
                            import logging as _log

                            _log.getLogger(__name__).warning(
                                "preflight: P3-D auto-corrected tool '%s' → '%s'",
                                name,
                                _corrected_name,
                            )
                            name = _corrected_name
                            tool_call["name"] = _corrected_name
                            tool = _corrected_tool
                            _auto_corrected = True
            except Exception:
                pass

        if not tool:
            from src.core.orchestration.loop_guards import closest_tool_names

            _closest = closest_tool_names(name, _all_tool_names)
            message = f"Tool '{name}' is not registered."
            if _closest:
                message += f" Did you mean: {', '.join(_closest[:3])}?"
            else:
                message += " Check the tool name spelling."
            return {
                "ok": False,
                "error": "tool_not_found",
                "tool_name": name,
                "message": message,
                "suggestions": _closest,
            }

    # TASK-23: Delegate bash preflight validation to the single authoritative
    # AST analyzer in bash_security.py (honoring explicit empty _BASH_DANGEROUS_PATTERNS
    # overrides used in isolated unit tests).
    if name == "bash":
        command = args.get("command") or args.get("cmd") or ""
        patterns_enabled = bool(getattr(orch, "_BASH_DANGEROUS_PATTERNS", True))
        if command and patterns_enabled:
            from src.tools.bash_security import (
                BashRiskLevel,
                SAFE_SANDBOX_OPERATORS,
                analyze_bash_command,
                split_shell_segments,
            )
            from src.tools._bash_exec import _is_os_sandbox_enforced
            from src.tools._script_input import deletion_hint
            from src.tools._bash_steps import chains_enabled, enabled_steps

            cmd_str = str(command)
            risk_level, risk_reasons = analyze_bash_command(
                cmd_str, working_dir=str(getattr(orch, "working_dir", None) or ".")
            )
            if risk_level in (BashRiskLevel.BLOCKED, BashRiskLevel.DANGEROUS):
                return {
                    "ok": False,
                    "error": (
                        f"Preflight: bash command blocked as dangerous: "
                        f"{'; '.join(risk_reasons)}.{deletion_hint(cmd_str)}"
                    ),
                }
            try:
                _segments, operators = split_shell_segments(cmd_str)
            except ValueError as exc:
                return {
                    "ok": False,
                    "error": f"Preflight: malformed bash command: {exc}",
                }
            # FA26-19 (opt-in): chains that bash() runs command by command, without a shell.
            if operators and (_is_os_sandbox_enforced() or enabled_steps(cmd_str) is None):
                if _is_os_sandbox_enforced():
                    bad_ops = [op for op in operators if op not in SAFE_SANDBOX_OPERATORS]
                    if bad_ops:
                        return {
                            "ok": False,
                            "error": (
                                f"Preflight: bash command contains dangerous shell operator "
                                f"'{bad_ops[0]}' not allowed even inside sandbox. "
                                f"{_OPERATOR_BLOCK_HINT}"
                            ),
                        }
                else:
                    return {
                        "ok": False,
                        "error": (
                            f"Preflight: bash command contains dangerous shell operator "
                            f"'{operators[0]}'. No unquoted shell operators allowed without "
                            f"an enforced OS sandbox"
                            f"{f', except {_ALLOWED_CHAINS}' if chains_enabled() else ''}. "
                            f"{_OPERATOR_BLOCK_HINT}"
                        ),
                    }

    from src.core.orchestration.tool_constants import get_effective_workdir

    work_dir = (get_effective_workdir(orch) or Path(orch.working_dir or ".")).resolve()

    # SPEC-01: Confine workdir and working_dir if provided in args
    for wd_key in ("workdir", "working_dir"):
        if wd_key in args and args[wd_key]:
            try:
                candidate_wd = Path(args[wd_key]).resolve()
                if not candidate_wd.is_relative_to(work_dir):
                    return {
                        "ok": False,
                        "error": f"Path '{args[wd_key]}' is outside working directory.",
                    }
            except Exception as e:
                return {"ok": False, "error": f"Invalid path: {e}"}

    if "write" in tool.get("side_effects", []) or "read" in tool.get("side_effects", []):
        for p_key in (
            "path",
            "file_path",
            "src_path",
            "dst_path",
            "new_path",
            "old_path",
            "src",
            "dst",
            "dir_path",
            "directory",
        ):
            p_val = args.get(p_key)
            if not p_val:
                continue
            try:
                target_path = (work_dir / str(p_val)).resolve()
                if not target_path.is_relative_to(work_dir):
                    return {
                        "ok": False,
                        "error": f"Path '{p_val}' is outside working directory.",
                    }
            except Exception as e:
                return {"ok": False, "error": f"Invalid path: {e}"}

    paths_arg = args.get("paths")
    if isinstance(paths_arg, list):
        for p in paths_arg:
            if isinstance(p, str):
                try:
                    target_path = (work_dir / p).resolve()
                    if not target_path.is_relative_to(work_dir):
                        return {
                            "ok": False,
                            "error": f"Path '{p}' is outside working directory.",
                        }
                except Exception as e:
                    return {"ok": False, "error": f"Invalid path: {e}"}

    if name in ("bash", "run_tests"):
        from src.core.orchestration.whole_suite import refuse_whole_suite

        if (refusal := refuse_whole_suite(orch, name, args)) is not None:
            return refusal

    # P1-4: Validate LLM-supplied arguments against the tool's JSON Schema.
    # This catches missing required fields and wrong types before execution,
    # providing an early structured error the LLM can self-correct from.
    _tool_meta = tool.get("__tool_meta__")
    if _tool_meta is not None and hasattr(_tool_meta, "validate_args"):
        _arg_errors = _tool_meta.validate_args(args)
        if _arg_errors:
            return {
                "ok": False,
                "error": "argument_validation_failed",
                "message": f"Argument validation failed for '{name}': "
                + "; ".join(_arg_errors),
                "details": _arg_errors,
            }

    if name != name_raw:
        return {"ok": True, "corrected_name": name}
    return {"ok": True}
