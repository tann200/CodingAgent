"""Canonical CLI and Textual TUI dispatch entry point for CodingAgent.

Parses top-level flags and subcommands (``init``, ``setup``, ``session``,
``status``, ``doctor``, ``local-launch``, ``context-report``, ``bench-diff``,
``eval``, ``hooks``, ``security``, ``skill``, ``mcp``, ``diff``, ``system-prompt``,
``acp``, ``upgrade``), applies
runtime trust/permission/sandbox settings, and delegates either to headless
execution or to ``tui.tui_src.ui.app.AgentApp``.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Optional

# Ensure project root is on sys.path when executed as script before src.* imports.
if __package__ is None:
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)

from src.cli.arg_parser import parse_args as _parse_args_impl  # noqa: E402
from src.cli.headless_runner import (  # noqa: E402
    load_last_user_task as _load_last_user_task_impl,
    run_headless as _run_headless_impl,
)
from src.cli.project_loop import first_project, open_projects, project_of, start_env, switch  # noqa: E402
from src.cli.terminal_output import prepare_output  # noqa: E402
from src.tools.windows_programs import never_from_the_current_folder  # noqa: E402
from src.cli.init_cmd import (  # noqa: E402
    run_init as _run_init_impl,
    run_system_prompt as _run_system_prompt,
    run_validate_config as _run_validate_config,
)


# tiny debug helper — only active when CODINGAGENT_DEBUG env var is set
# CODING_AGENT_DEBUG is the legacy name kept for backward compatibility.
def _dbg(msg: str) -> None:
    if os.getenv("CODINGAGENT_DEBUG") or os.getenv("CODING_AGENT_DEBUG"):
        try:
            from src.core.security.redaction import redact_secrets

            safe_msg = redact_secrets(str(msg))
        except Exception:
            safe_msg = "[debug message redacted]"
        try:
            print(safe_msg, file=sys.stderr, flush=True)
        except Exception:
            pass
        try:
            from src.core.paths import get_data_dir

            log_dir = get_data_dir()
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "debug_main.log"
            fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(safe_msg + "\n")
        except Exception:
            pass


def _err(msg: str) -> None:
    """Print *msg* to stderr unconditionally (startup failures must be visible)."""
    try:
        print(f"[codingagent] {msg}", file=sys.stderr, flush=True)
    except Exception:
        pass


def _check_tui_imports() -> Optional[str]:
    """Verify TUI module imports before attempting to start the app.

    Returns an error message string if a known import-time issue is detected,
    or None if everything looks healthy.
    """
    try:
        # Check that textual.app.App metaclass is compatible with mixin protocols.
        # AgentAppProtocol intentionally avoids inheriting from typing.Protocol
        # because _ProtocolMeta conflicts with App's _MessagePumpMeta metaclass.
        # If someone accidentally adds `Protocol` back, catch it early.
        from textual.app import App
        app_meta = type(App)

        from tui.tui_src.ui.components.status_bar import StatusBarMixin
        mixin_meta = type(StatusBarMixin)

        if not issubclass(mixin_meta, app_meta) and not issubclass(app_meta, mixin_meta):
            return (
                f"Metaclass conflict: {mixin_meta.__name__} and {app_meta.__name__} "
                f"are incompatible. AgentAppProtocol must NOT inherit from typing.Protocol."
            )
    except Exception:
        pass  # Import checks are best-effort; don't block startup.
    return None


def _parse_args(argv: list) -> argparse.Namespace:
    return _parse_args_impl(argv)


def _run_init(target_dir: Optional[str], force: bool) -> int:
    return _run_init_impl(target_dir=target_dir, force=force, dbg_fn=_dbg)


def _load_last_user_task(workdir: Optional[str]) -> str:
    return _load_last_user_task_impl(workdir, dbg_fn=_dbg)


def _run_headless(
    task: str,
    output_format: str,
    workdir: Optional[str],
    dry_run: bool = False,
    resume_session: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    trusted: Optional[bool] = None,
    plugin_dir: Optional[str] = None,
    private: bool = False,
) -> int:
    return _run_headless_impl(
        task=task,
        output_format=output_format,
        workdir=workdir,
        dry_run=dry_run,
        resume_session=resume_session,
        provider=provider,
        model=model,
        trusted=trusted,
        plugin_dir=plugin_dir,
        private=private,
        sys_mod=sys,
        dbg_fn=_dbg,
    )


_PARALLEL_SUCCESS_STATUSES = frozenset({"noop", "clean_no_changes", "merged"})


def _finalize_parallel_session(session: Any) -> int:
    """Finalize a --parallel worktree and return a failure code if it did not merge."""
    if session is None or getattr(session, "_codingagent_finalized", False):
        return 0
    session._codingagent_finalized = True
    try:
        result = session.finalize(
            print_fn=lambda m: print(m, file=sys.stderr, flush=True)
        )
    except Exception as exc:
        _err(f"--parallel finalize error: {exc}")
        return 1
    status = str(result.get("status") or "") if isinstance(result, dict) else ""
    if status not in _PARALLEL_SUCCESS_STATUSES:
        _err(f"--parallel finalize did not complete: {status or 'unknown status'}")
        return 1
    return 0


def _choose_project() -> Optional[str]:
    from tui.tui_src.ui.screens.projects import ProjectApp

    return ProjectApp().run()


def main(argv: Optional[list] = None) -> int:
    argv = argv or sys.argv[1:]
    if argv[:1] == ["acp"]:  # APP-1/N1: the protocol owns stdin and stdout from the first line.
        from src.acp_server.stdio import take_stdio

        _acp_streams = take_stdio()
        from src.acp_server.run import run_acp

        return run_acp(_acp_streams[0], _acp_streams[1], argv[1:])
    never_from_the_current_folder()
    prepare_output()
    _dbg(f"[src.main] main() starting; argv={argv}")

    args = _parse_args(argv)
    _env, _next_project_file = start_env()
    if args.last_project and not args.workdir and not args.task:
        return open_projects(first_project(_choose_project), [a for a in argv if a != "--last-project"], _env)

    if not (args.workdir or args.task or args.subcommand or getattr(args, "continue_task", False) or getattr(args, "parallel", False)):
        os.chdir(project_of(os.getcwd()))

    # Phase 4: install a validated, default-off model escalation policy.
    if getattr(args, "escalate_provider", None) or getattr(args, "escalate_model", None):
        try:
            from src.core.inference.model_escalation import (
                configure_policy,
                validate_escalation_request,
            )

            configure_policy(
                validate_escalation_request(
                    enabled=True,
                    provider=args.escalate_provider,
                    model=args.escalate_model,
                    confirmed=getattr(args, "confirm_escalation", False),
                    source="cli",
                )
            )
        except Exception as _esc_err:
            _dbg(f"[src.main] escalation policy rejected: {_esc_err}")

    # Apply --debug flag: set env var so _dbg() activates everywhere
    if getattr(args, "debug", False):
        os.environ["CODINGAGENT_DEBUG"] = "1"

    # SEC23-M6: route stdlib logging through GUILogger at startup so
    # WARNING/ERROR text from libraries and modules (exception messages,
    # tracebacks, URLs with query params) is redacted by GUILogger.log()'s
    # fail-closed redaction instead of escaping unredacted to stderr via
    # logging.lastResort.  Idempotent; never fatal to startup.
    try:
        from src.core.logger import install_stdlib_handler

        install_stdlib_handler()
    except Exception as _log_handler_err:
        _dbg(f"[src.main] stdlib logging handler install failed: {_log_handler_err}")

    # Run pre-startup health checks (metaclass compatibility, etc.)
    _check_result = _check_tui_imports()
    if _check_result is not None:
        _err(f"Pre-flight check failed: {_check_result}")

    if getattr(args, "subcommand", None) == "upgrade":
        from src.cli.upgrade_cmd import run_upgrade

        return run_upgrade()

    # TASK-10: Dispatch `init` subcommand
    if getattr(args, "subcommand", None) == "init":
        return _run_init(
            target_dir=getattr(args, "dir", None),
            force=getattr(args, "force", False),
        )

    # TASK-22: Dispatch `system-prompt` subcommand
    if getattr(args, "subcommand", None) == "system-prompt":
        return _run_system_prompt(
            workdir=getattr(args, "dir", None),
            role=getattr(args, "role", "operational"),
        )

    # Phase 3.7: Dispatch `session` subcommand
    if getattr(args, "subcommand", None) == "session":
        from src.cli.session_cmd import run_session

        return run_session(args)

    # Phase 3.7: Dispatch `status` subcommand
    if getattr(args, "subcommand", None) == "status":
        from src.cli.status_cmd import run_status

        return run_status(args)

    # Deliverable 3: Dispatch `setup` subcommand
    if getattr(args, "subcommand", None) == "setup":
        from src.cli.setup_cmd import run_setup

        return run_setup(args)

    # Phase 3.7: Dispatch `mcp` subcommand
    if getattr(args, "subcommand", None) == "mcp":
        from src.cli.mcp_cmd import run_mcp

        return run_mcp(args)

    # Phase 3.7: Dispatch `diff` subcommand
    if getattr(args, "subcommand", None) == "diff":
        from src.cli.diff_cmd import run_diff

        return run_diff(args)

    # S4: Dispatch `notes` subcommand
    if getattr(args, "subcommand", None) == "notes":
        from src.cli.notes_cmd import run_notes

        return run_notes(args)

    # S7: Dispatch `review` subcommand
    if getattr(args, "subcommand", None) == "review":
        from src.cli.review_cmd import run_review

        return run_review(args)

    # Phase 3.8: Dispatch `doctor` subcommand
    if getattr(args, "subcommand", None) == "doctor":
        from src.cli.doctor_cmd import run_doctor

        return run_doctor(args)

    # Phase 3.8: Dispatch `skill` subcommand
    if getattr(args, "subcommand", None) == "skill":
        from src.cli.skill_cmd import run_skill

        return run_skill(args)

    # TASK-28: Dispatch `context-report` subcommand
    if getattr(args, "subcommand", None) == "context-report":
        from src.cli.context_report_cmd import run_context_report

        return run_context_report(args)

    # TASK-28: Dispatch `bench-diff` subcommand
    if getattr(args, "subcommand", None) == "bench-diff":
        from src.core.evaluation.cli import _cmd_bench_diff

        return _cmd_bench_diff(args)

    # TASK-35: Dispatch `local-launch` subcommand
    if getattr(args, "subcommand", None) == "local-launch":
        from src.cli.local_launch_cmd import run_local_launch

        return run_local_launch(args)

    # A5: Dispatch `hooks` subcommand
    if getattr(args, "subcommand", None) == "hooks":
        from src.cli.hooks_cmd import run_hooks

        return run_hooks(args)

    # C3: Dispatch `eval` subcommand (delegates to src.core.evaluation.cli)
    if getattr(args, "subcommand", None) == "eval":
        from src.core.evaluation.cli import main as eval_main

        return eval_main(list(getattr(args, "eval_args", []) or []))

    # Quality & Security scanner subcommand
    if getattr(args, "subcommand", None) == "security":
        from src.cli.security_cmd import run_security

        return run_security(args)

    # Phase D: Dispatch `ticket-loop` subcommand (unattended outer loop)
    if getattr(args, "subcommand", None) == "ticket-loop":
        from src.cli.ticket_loop import run_ticket_loop

        return run_ticket_loop(args)

    # Day ticket D2 (CI-3): Dispatch `ci` subcommand
    if getattr(args, "subcommand", None) == "ci":
        from src.cli.ci_cmd import run_ci

        return run_ci(args)

    # UX-2: Dispatch --validate-config flag
    if getattr(args, "validate_config", False):
        return _run_validate_config(getattr(args, "workdir", None))

    # Apply sandbox level override from CLI flag
    if args.sandbox_level:
        try:
            from src.tools.sandbox import set_sandbox_level

            set_sandbox_level(args.sandbox_level)
        except Exception:
            pass

    if getattr(args, "sandbox_expose", None):
        existing_expose = os.environ.get("CODINGAGENT_SANDBOX_EXPOSE", "").strip()
        parts = [p for p in existing_expose.split(os.pathsep) if p] if existing_expose else []
        parts.extend(str(p) for p in args.sandbox_expose if p)
        os.environ["CODINGAGENT_SANDBOX_EXPOSE"] = os.pathsep.join(parts)

    # AUTO-01: Apply autonomous mode flag
    if args.autonomous:
        try:
            from src.tools.tools_config import set_autonomous

            set_autonomous(True)
            # HS-1: autonomous approval requires an explicit operator allowlist.
            approve = getattr(args, "autonomous_approve", None)
            if approve:
                from src.tools.tools_config import set_autonomous_approve

                set_autonomous_approve(set(approve))
            # Phase 4: shell execution requires exact command approval; broad
            # tool allowlists deliberately do not suppress bash gates.
            scoped = getattr(args, "autonomous_approve_bash", None)
            if scoped:
                from src.tools.tools_config import set_autonomous_approve_commands

                set_autonomous_approve_commands(
                    command for group in scoped for command in group
                )
        except Exception:
            pass

    # TG-8: permissive unattended policy (explicit operator opt-in). Applied
    # independently of --autonomous: the policy is only consulted inside the
    # autonomous gate branches, so setting it without the mode is a no-op and
    # keeps script/env-level overrides working.
    if getattr(args, "autonomous_permissive", False):
        try:
            from src.tools.tools_config import set_autonomous_permissive

            set_autonomous_permissive(True)
        except Exception:
            pass

    # TASK-20: Apply --permission-mode flag
    if getattr(args, "permission_mode", None):
        try:
            from src.tools.tools_config import (
                PermissionLevel,
                set_active_permission_mode,
            )

            set_active_permission_mode(PermissionLevel(args.permission_mode))
            _dbg(f"[src.main] Permission mode set to: {args.permission_mode}")
        except Exception as _pm_err:
            _dbg(f"[src.main] Could not apply permission mode: {_pm_err}")

    # Phase 2: Apply --thinking flag
    if getattr(args, "thinking", None):
        try:
            from src.core.inference.thinking_utils import set_active_thinking_mode

            set_active_thinking_mode(args.thinking)
            _dbg(f"[src.main] Thinking mode set to: {args.thinking}")
        except Exception as _th_err:
            _dbg(f"[src.main] Could not apply thinking mode: {_th_err}")

    # TASK-29: Apply --reasoning / --effort flag
    if getattr(args, "reasoning", None):
        try:
            from src.core.inference.thinking_utils import set_active_reasoning_effort

            set_active_reasoning_effort(args.reasoning)
            _dbg(f"[src.main] Reasoning effort set to: {args.reasoning}")
        except Exception as _re_err:
            _dbg(f"[src.main] Could not apply reasoning effort: {_re_err}")

    # CP-13 / CP-8: Load per-project settings and apply them (project settings
    # are applied *before* CLI flags so that CLI always wins).
    try:
        from src.core.orchestration.deferred_init import is_trusted as _is_ws_trusted
        from src.core.orchestration.project_settings import load_project_settings

        _workdir_for_ps = getattr(args, "workdir", None)
        _explicit_trust = getattr(args, "trusted", None)
        _ws_trusted = _explicit_trust if _explicit_trust is not None else _is_ws_trusted()
        _ps = load_project_settings(_workdir_for_ps, trusted=_ws_trusted)

        # CP-8: apply permissionMode from project settings ONLY in trusted workspaces
        # (CLI flag overrides below; untrusted repos must never escalate permissions).
        if _ps.permission_mode and not getattr(args, "permission_mode", None):
            if not _ws_trusted:
                _dbg(
                    "[src.main] Ignoring project permissionMode override from untrusted workspace"
                )
            else:
                from src.tools.tools_config import (
                    PermissionLevel,
                    set_active_permission_mode,
                )

                try:
                    set_active_permission_mode(PermissionLevel(_ps.permission_mode))
                    _dbg(
                        f"[src.main] Project permissionMode applied: {_ps.permission_mode}"
                    )
                except ValueError:
                    _dbg(
                        f"[src.main] Unknown project permissionMode: {_ps.permission_mode}"
                    )

        # CP-13: stash active settings for orchestrator / perception_node
        import src.core.orchestration.project_settings as _psmod

        _psmod._ACTIVE_SETTINGS = _ps  # type: ignore[attr-defined]
        if _ps.model:
            _dbg(f"[src.main] Project model override: {_ps.model}")
        if _ps.max_turns is not None:
            _dbg(f"[src.main] Project maxTurns override: {_ps.max_turns}")
        if _ps.budget_ceiling_usd is not None:
            _dbg(f"[src.main] Project budgetCeiling: ${_ps.budget_ceiling_usd:.4f}")
    except Exception as _ps_err:
        _dbg(f"[src.main] Could not load project settings: {_ps_err}")

    # TASK-09: Build tool permission context from allow/deny CLI flags
    try:
        from src.tools.permission_context import ToolPermissionContext

        _permission_ctx = ToolPermissionContext.from_iterables(
            allow_names=getattr(args, "allowed_tools", None),
            deny_names=getattr(args, "deny_tool", None),
            deny_prefixes=getattr(args, "deny_prefix", None),
        )
        if not _permission_ctx.is_empty():
            # Publish as a module-level singleton so the orchestrator can read it
            import src.tools.permission_context as _pc_mod

            _pc_mod._ACTIVE_CONTEXT = _permission_ctx  # type: ignore[attr-defined]
            _dbg(
                f"[src.main] Tool permission context: allow={_permission_ctx.allow_names}, "
                f"deny={_permission_ctx.deny_names}, prefixes={_permission_ctx.deny_prefixes}"
            )
    except Exception as _pctx_err:
        _dbg(f"[src.main] Could not apply permission context: {_pctx_err}")

    # TASK-36: Apply --private ephemeral mode.  The environment assignment
    # lives inside the try below and the finally restores the previous value:
    # the product keeps the variable only while this main() call runs, never
    # after the app closes — the full-run e2e failures were this leak.
    _is_private = bool(getattr(args, "private", False))
    _private_env_prev: Optional[str] = None

    _output_override = getattr(args, "output", None)
    _effective_output_format = args.output_format
    if _output_override == "text":
        _effective_output_format = "raw"
    elif _output_override in ("json", "stream-json"):
        _effective_output_format = _output_override

    if getattr(args, "unfinished", None) is not None:
        from pathlib import Path

        from src.core.orchestration.stopped_runs import take_up_stopped_runs
        from src.core.orchestration.unfinished import answer

        take_up_stopped_runs(Path(args.workdir or ".").resolve())

        args.task, _text = answer(Path(args.workdir or ".").resolve(), args.unfinished)
        if not args.task:
            print(_text)
            return 1 if _text.startswith("There is no unfinished work ") and args.unfinished else 0

    # TASK-36: Optional --parallel timestamped git worktree isolation
    _parallel_session = None
    _effective_workdir = args.workdir
    if getattr(args, "parallel", False):
        from src.cli.headless_stream import ParallelWorktreeSession

        try:
            _parallel_session = ParallelWorktreeSession(_effective_workdir or os.getcwd())
            _effective_workdir = str(_parallel_session.create())
            _dbg(f"[src.main] --parallel worktree created at {_effective_workdir}")
        except Exception as _par_err:
            _err(f"--parallel failed: {_par_err}")
            return 1

    # S8: --profile sets the security profile of the project folder instead
    # of letting the harness find it.  Fail closed on an unknown name; the
    # known ones are listed.  The receipt later says what was assumed.
    _profile_arg = str(getattr(args, "profile", "") or "").strip()
    if _profile_arg:
        from src.core.security.change_review import profiles as _security_profiles

        _known_profiles = [str(one.get("id", "")) for one in _security_profiles.profiles()]
        if _profile_arg not in _known_profiles:
            _err(f"--profile: unknown profile {_profile_arg!r}; known profiles: {', '.join(_known_profiles)}.")
            return _finalize_parallel_session(_parallel_session) or 2
        _security_profiles.choose_profile(_effective_workdir or ".", _profile_arg)

    try:
        if _is_private:
            _private_env_prev = os.environ.get("CODINGAGENT_PRIVATE")
            os.environ["CODINGAGENT_PRIVATE"] = "1"

        # Non-interactive (headless) mode when --task is supplied, --continue
        # requests a re-run of the last task, or output format is not pretty
        if (
            args.task
            or getattr(args, "continue_task", False)
            or _effective_output_format in ("json", "raw", "stream", "stream-json")
        ):
            task = ""
            if getattr(args, "continue_task", False):
                task = _load_last_user_task(_effective_workdir)
                if not task:
                    _err("--continue: no saved session found to re-run (run a --task first).")
                    return _finalize_parallel_session(_parallel_session) or 1
            elif args.task:
                task = args.task
                if getattr(args, "image", None):
                    from src.tools.picture_files import add_pictures

                    try:
                        task = add_pictures(task, args.image, _effective_workdir)
                    except ValueError as _image_err:
                        _err(str(_image_err))
                        return _finalize_parallel_session(_parallel_session) or 2
            if not task:
                _stdin_is_tty = False
                try:
                    _stdin_is_tty = bool(sys.stdin and sys.stdin.isatty())
                except Exception:
                    _stdin_is_tty = False
                if _stdin_is_tty:
                    _msg = "No --task provided and stdin is an interactive TTY; pass --task or pipe input."
                    if _effective_output_format in ("json", "stream-json"):
                        import json as _json

                        print(
                            _json.dumps(
                                {
                                    "type": "result",
                                    "status": "failed",
                                    "result": "",
                                    "usage": {},
                                    "error": _msg,
                                }
                            )
                        )
                    else:
                        _err(_msg)
                    return _finalize_parallel_session(_parallel_session) or 2
                task = sys.stdin.read().strip()
                if not task and not getattr(args, "resume_session", None):
                    _msg = "No --task provided and stdin was empty."
                    if _effective_output_format in ("json", "stream-json"):
                        import json as _json

                        print(
                            _json.dumps(
                                {
                                    "type": "result",
                                    "status": "failed",
                                    "result": "",
                                    "usage": {},
                                    "error": _msg,
                                }
                            )
                        )
                    else:
                        _err(_msg)
                    return _finalize_parallel_session(_parallel_session) or 2
            _headless_rc = _run_headless(
                task,
                _effective_output_format,
                _effective_workdir,
                dry_run=getattr(args, "dry_run", False),
                resume_session=getattr(args, "resume_session", None),
                provider=getattr(args, "provider", None),
                model=getattr(args, "model", None),
                trusted=getattr(args, "trusted", None),
                plugin_dir=getattr(args, "plugin_dir", None),
                private=_is_private,
            )
            return _finalize_parallel_session(_parallel_session) or _headless_rc

        try:
            from pathlib import Path as _Path

            _ignored_headless_flags = [
                flag
                for flag, attr in (
                    ("--provider", "provider"),
                    ("--model", "model"),
                    ("--dry-run", "dry_run"),
                    ("--resume-session", "resume_session"),
                )
                if getattr(args, attr, None)
            ]
            if _ignored_headless_flags:
                _err(
                    f"Warning: {', '.join(_ignored_headless_flags)} only apply to headless mode "
                    f"(--task / non-pretty output) and are ignored when launching the interactive TUI."
                )

            _working_dir = _Path(_effective_workdir) if _effective_workdir else None

            # TUI-01: Launch the Textual TUI (tui/tui_src/ui/app.py::AgentApp).
            # P1-3: tui/src/ was renamed to tui/tui_src/ so it has a unique package
            # name `tui_src` — no sys.path shadowing required.
            from tui.tui_src.ui.app import AgentApp  # type: ignore[import]

            if not (_is_private or args.parallel):
                from src.core.recent_projects import remember_project

                remember_project(_working_dir or _Path.cwd())
            app = AgentApp(
                working_dir=_working_dir,
                trusted=getattr(args, "trusted", None),
                plugin_dir=getattr(args, "plugin_dir", None),
            )
            _dbg("[src.main] Delegating startup to AgentApp (new TUI)")
            _next_project = app.run()
            _dbg("[src.main] AgentApp.run() returned")
            _rc = _finalize_parallel_session(_parallel_session)
            return switch(_next_project, argv, _env, _next_project_file) if _next_project and not _rc else _rc
        except Exception as e:
            _dbg(f"[src.main] Failed to start app: {e}")
            _err(f"Failed to start TUI: {e}")
            return _finalize_parallel_session(_parallel_session) or 2
    finally:
        _finalize_parallel_session(_parallel_session)
        # S8 second review, point 3: restore the environment when main()
        # ends — the variable belonged to this call, not to the process.
        if _is_private:
            if _private_env_prev is None:
                os.environ.pop("CODINGAGENT_PRIVATE", None)
            else:
                os.environ["CODINGAGENT_PRIVATE"] = _private_env_prev


if __name__ == "__main__":
    raise SystemExit(main())
