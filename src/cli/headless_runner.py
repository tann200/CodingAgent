"""Headless execution and session-resume helpers for ``codingagent``."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any, Callable, Optional


def load_last_user_task(workdir: Optional[str], *, dbg_fn: Optional[Callable[[str], None]] = None) -> str:
    """Return the most recent user task for --continue.

    Checks the persisted ``last_plan.json`` ``task`` field first, then the newest
    saved conversation of this project; a task of another project is never run here.
    """
    import json as _json

    _wd = workdir or os.getcwd()
    # 1. Persisted last-plan task record (planning_node writes this per run).
    try:
        from src.core.orchestration.graph.nodes.planning_helpers import (
            get_last_plan_path,
        )

        _plan_path = get_last_plan_path(workdir=_wd)
        if _plan_path.exists():
            _data = _json.loads(_plan_path.read_text(encoding="utf-8"))
            _task = str((_data or {}).get("task") or "").strip()
            if _task:
                return _task
    except Exception as _p_err:
        (dbg_fn or (lambda _m: None))(f"[src.main] --continue: last_plan read failed: {_p_err}")

    # 2. Fallback: newest sessions with a real user message.
    try:
        from src.core.session_snapshot import list_sessions, load_session

        here = str(Path(_wd).resolve())
        for s in list_sessions(limit=200):
            if s.working_dir and str(Path(s.working_dir).resolve()) != here:
                continue
            loaded = load_session(s.session_id)
            if loaded is None:
                continue
            for msg in reversed(loaded.messages):
                if not isinstance(msg, dict):
                    continue
                if str(msg.get("role", "")).lower() in ("user", "human"):
                    return flatten_content(msg.get("content", ""))
    except Exception as _le:
        (dbg_fn or (lambda _m: None))(f"[src.main] --continue: failed to load last task: {_le}")
    return ""


def flatten_content(content: Any) -> str:
    """Flatten a message content field (str or list of parts) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for p in content:
            if isinstance(p, dict):
                parts.append(p.get("text") or p.get("content") or "")
            elif isinstance(p, str):
                parts.append(p)
        return "\n".join(parts)
    return str(content)


def maybe_skip_provider_probes_for_explicit_routing(
    provider: Optional[str],
    model: Optional[str],
    *,
    dbg_fn: Optional[Callable[[str], None]] = None,
) -> bool:
    """Skip background provider probes for explicit ``--provider``/``--model`` runs.

    TG-9 startup cost: every headless run probed ALL configured local
    providers over HTTP (``GET /models`` each, ~6s of synchronous startup
    waste) even when the caller explicitly selected provider and model — the
    explicit routing override is applied only AFTER Orchestrator
    construction, so the probe had already fired.  This helper honors the
    existing ``CODINGAGENT_DISABLE_BACKGROUND_PROBES`` mechanism (read at
    probe time by ``ProviderManager.probe_providers`` and
    ``background_model_check``) for explicit one-shot runs.

    Returns True when the env var was set by this call.  An operator-set
    value is never overwritten (they may have set it to ``0`` deliberately).
    """
    _probe_env = os.environ.get("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "").strip()
    if (provider or model) and not _probe_env:
        os.environ["CODINGAGENT_DISABLE_BACKGROUND_PROBES"] = "1"
        (dbg_fn or (lambda _m: None))(
            "[src.main] explicit --provider/--model: background provider probes skipped"
        )
        return True
    return False


def _install_headless_stop_handlers(
    cancel_event: Any,
    orch: Any,
    stop_state: Optional[dict] = None,
) -> Optional[list]:
    """HL-1: wire console stop signals to a cooperative headless stop.

    SIGINT/SIGTERM (plus SIGBREAK on Windows) become a two-stage stop: the
    first signal sets *cancel_event* and trips the engine stop bridge —
    pending approval gates for this run are denied and in-flight sandboxed
    tool processes owned by this run are killed (the same bridge
    ``Orchestrator.close`` uses) — so the run unwinds, its unverified edits
    are settled, and the final envelope still prints.  A second signal
    means the cooperative path is stuck: flush and hard-exit with the
    conventional 130 status.

    *stop_state* is an optional ``{"fired": bool}`` dict owned by the
    caller: the handler marks it when a stop signal is received.  The
    event itself is NOT a stop indicator — ``Orchestrator.close`` sets it
    during every normal shutdown — so callers that must tell "the user
    asked to stop" from "the run ended" read this flag.

    Returns the ``(signum, previous_handler)`` pairs to pass to
    :func:`_restore_headless_stop_handlers`, or ``None`` when no handler
    could be installed (non-main thread, or platform without the signal).
    """
    import signal as _signal
    import threading as _threading

    try:
        if _threading.current_thread() is not _threading.main_thread():
            return None
    except Exception:
        return None

    signums: list = [_signal.SIGINT, _signal.SIGTERM]
    _sigbreak = getattr(_signal, "SIGBREAK", None)
    if _sigbreak is not None:
        signums.append(_sigbreak)

    state = stop_state if stop_state is not None else {"fired": False}

    def _handler(signum: int, frame: Any) -> None:
        if state["fired"]:
            # Second stop signal: cooperative cleanup is stuck — hard exit.
            for _stream in (sys.stdout, sys.stderr):
                try:
                    _stream.flush()
                except Exception:
                    pass
            os._exit(130)
        state["fired"] = True
        cancel_event.set()
        try:
            print(
                "\n[headless] stop signal received — winding down; "
                "send it again to force-exit",
                file=sys.stderr,
                flush=True,
            )
        except Exception:
            pass
        try:
            from src.core.orchestration.approval_gate import cancel_owner_gates
            from src.core.orchestration.pipeline.dispatch import (
                cancel_owner_processes,
            )

            owner = getattr(orch, "_gate_closed", None)
            if owner is not None:
                cancel_owner_gates(owner)
                cancel_owner_processes(owner)
        except Exception:
            pass

    installed: list = []
    for _sig in signums:
        try:
            installed.append((_sig, _signal.signal(_sig, _handler)))
        except (ValueError, OSError, RuntimeError):
            continue
    return installed or None


def _restore_headless_stop_handlers(installed: Optional[list]) -> None:
    """Put the previous signal handlers back (best effort)."""
    if not installed:
        return
    import signal as _signal

    for signum, previous in installed:
        try:
            _signal.signal(signum, previous)
        except (ValueError, OSError, RuntimeError):
            pass


def run_headless(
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
    sys_mod: Any = None,
    dbg_fn: Optional[Callable[[str], None]] = None,
) -> int:
    """Run a single task without the TUI and print the result.

    Parameters
    ----------
    task:
        The user task string to pass to the agent.
    output_format:
        One of ``pretty``, ``json``, or ``raw``.
    workdir:
        Optional working directory override.
    dry_run:
        When ``True`` the orchestrator is started in dry-run mode: write and
        destructive tool calls are intercepted and logged as previews instead
        of being executed.
    resume_session:
        Optional session_id or path to session file to resume from.
    provider:
        Optional provider override applied via a live ``model.routing`` switch
        (mirrors the TUI ``/provider`` command).
    model:
        Optional model override applied via a live ``model.routing`` switch
        (mirrors the TUI ``/model`` command).
    """
    import json as _json

    _sys = sys_mod if sys_mod is not None else sys
    _messages = None
    _stored_session_id: Optional[str] = None
    if resume_session:
        try:
            from pathlib import Path as _Path
            from src.core.session_snapshot import load_session, StoredSession

            # Check if it's a file path
            _session_path = _Path(resume_session)
            if _session_path.exists() and _session_path.suffix == ".json":
                _data = _json.loads(_session_path.read_text(encoding="utf-8"))
                _stored_session_id = str(_data.get("session_id") or "")
                _stored: Optional[StoredSession] = StoredSession(
                    version=int(_data.get("version", 1)),
                    session_id=str(_data.get("session_id") or ""),
                    task_name=str(_data.get("task_name", "")),
                    working_dir=str(_data.get("working_dir", "")),
                    messages=list(_data.get("messages", [])),
                    message_count=int(_data.get("message_count", 0)),
                    turn_count=int(_data.get("turn_count", 0)),
                    input_tokens=int(_data.get("input_tokens", 0)),
                    output_tokens=int(_data.get("output_tokens", 0)),
                    created_at=str(_data.get("created_at", "")),
                )
                _messages = _stored.messages  # type: ignore[union-attr]
                print(
                    f"[SESSION] Resumed session {_stored.session_id}", file=_sys.stderr  # type: ignore[union-attr]
                )
            else:
                # Try loading by session_id
                _stored = load_session(resume_session)
                if _stored:
                    _messages = _stored.messages
                    _stored_session_id = _stored.session_id
                    print(
                        f"[SESSION] Resumed session {_stored.session_id}",
                        file=_sys.stderr,
                    )
                else:
                    print(
                        f"[SESSION] Session '{resume_session}' not found",
                        file=_sys.stderr,
                    )
        except Exception as _sess_err:
            print(f"[SESSION] Failed to load session: {_sess_err}", file=_sys.stderr)

    if resume_session and _messages is None:
        from src.core.security.redaction import redact_secrets

        _msg = redact_secrets(f"Session '{resume_session}' not found or could not be loaded")
        if output_format == "stream-json":
            from src.cli.headless_stream import StreamJsonEmitter

            StreamJsonEmitter(_sys.stdout).emit_final_result(
                status="failed",
                result_text="",
                usage={},
                error=_msg,
            )
        elif output_format == "json":
            import json as _json

            print(_json.dumps({"type": "result", "status": "failed", "result": "", "usage": {}, "error": _msg}))
        else:
            print(f"Error: {_msg}", file=_sys.stderr)
        return 1

    # HL-1: stop-signal state.  ``fired`` is set by the stop handler when a
    # console stop signal is received — that flag, NOT the cancel event, is
    # the stop indicator: ``Orchestrator.close`` sets the event during every
    # normal shutdown, so ``is_set()`` cannot tell a stop from a finish.
    _stop_state = {"fired": False}

    from src.core.orchestration.stopped_runs import take_up_stopped_runs

    _left = take_up_stopped_runs(Path(workdir or os.getcwd()))
    if _left:
        print(_left, file=_sys.stderr)

    def _finish(rc: int) -> int:
        """Return *rc*, or hard-exit with it when a stop signal was received.

        HL-1: once the stop handler has fired, the cooperative unwind is
        done (settlement, envelope).  Returning control to interpreter
        shutdown would then be a trap: a model call cancelled mid-flight
        leaves its executor worker blocked in ``requests.post`` (the adapter
        retries with a long timeout), and ``concurrent.futures`` joins
        worker threads at exit — the process would live on for minutes,
        past the card's 10-second window.  Flush the output streams and exit
        with the computed status code instead.  A normal run (no stop signal)
        returns as before.
        """
        if _stop_state["fired"]:
            for _stream in (_sys.stdout, _sys.stderr):
                try:
                    _stream.flush()
                except Exception:
                    pass
            os._exit(rc)
        return rc

    try:
        from src.core.orchestration.orchestrator import Orchestrator
        from src.cli.headless_stream import (
            StreamJsonEmitter,
            classify_headless_status,
            exit_code_for_status,
        )

        # TG-9: explicit --provider/--model routing makes the all-provider
        # startup probe pure waste; set the disable env BEFORE Orchestrator
        # construction (the routing override below is applied too late for it).
        maybe_skip_provider_probes_for_explicit_routing(provider, model, dbg_fn=dbg_fn)

        _orch_kwargs: dict[str, Any] = {
            "working_dir": workdir,
            "dry_run": dry_run,
            "trusted": trusted,
            "plugin_dir": plugin_dir,
            # HL-2: a --task headless run has no listener; declare it so the
            # approval gate and ask_user refuse at once with the true reason
            # instead of waiting for an answer that cannot come.
            "answers_possible": False,
        }
        if private:
            _orch_kwargs["private"] = True
        orch = Orchestrator(**_orch_kwargs)

        # CP-3.4: give this invocation a stable checkpoint thread id.  Resume
        # paths reuse the *original* session id so crash-recovery resumes the
        # same thread; fresh tasks mint one so unrelated runs never collide.
        try:
            _existing_tid = (
                orch.get_current_task_id() if hasattr(orch, "get_current_task_id") else None
            )
            if not _existing_tid:
                if _stored_session_id:
                    orch._current_task_id = _stored_session_id
                else:
                    import uuid as _uuid

                    orch._current_task_id = str(_uuid.uuid4())[:8]
        except Exception:
            pass

        # Phase 4: apply a confirmed, one-shot escalation as a run-scoped
        # override. It is not persisted as the new provider/model default.
        try:
            from src.core.inference.model_escalation import consume_escalation_budget

            _esc_task_id = (
                orch.get_current_task_id()
                if hasattr(orch, "get_current_task_id")
                else getattr(orch, "_current_task_id", "")
            )
            _esc_run_id = str(_esc_task_id or "")
            _esc_override = consume_escalation_budget(
                orch, _esc_run_id, str(getattr(orch, "session_id", "") or "")
            )
            if _esc_override is not None:
                orch._model_escalation_run_override = _esc_override
                if _messages:
                    from src.core.inference.history_normalizer import (
                        normalize_history_for_model_switch,
                    )

                    _messages = normalize_history_for_model_switch(_messages)
                (dbg_fn or (lambda _m: None))(
                    "[src.main] confirmed model escalation applied for this run only"
                )
        except Exception as _esc_err:
            (dbg_fn or (lambda _m: None))(
                f"[src.main] model escalation failed closed: {_esc_err}"
            )

        # Phase 3.7: apply --provider/--model overrides for THIS RUN ONLY
        # (persist=False so the user's saved default is untouched for the next run).
        _run_override_restore: Optional[tuple[Any, Any, Any, Optional[str]]] = None
        from src.core.inference.served_model import model_for_run

        model, _model_note = model_for_run(provider, model)
        if _model_note:
            print(_model_note, file=_sys.stderr)
        if provider or model:
            try:
                from src.core.inference.llm_manager import get_provider_manager
                from src.core.messaging.event_types import ModelRouting

                _pm = get_provider_manager()
                _prev_override = getattr(_pm, "_session_provider_override", None)
                _target_before = None
                if provider and hasattr(_pm, "get_provider"):
                    from src.core.inference.provider_config import canonical_provider_name

                    _target_before = _pm.get_provider(canonical_provider_name(provider))
                elif hasattr(_pm, "get_active_adapter"):
                    _target_before = _pm.get_active_adapter()
                _prev_model = (
                    getattr(_target_before, "default_model", None)
                    if _target_before is not None
                    else None
                )
                orch.event_bus.publish_typed(
                    ModelRouting(
                        provider=provider or "",
                        selected=model or "",
                        available_models=[],
                        persist=False,
                    )
                )
                _active_after = _pm.get_active_adapter() if hasattr(_pm, "get_active_adapter") else None
                if _active_after is not None:
                    orch.adapter = _active_after
                if provider:
                    orch._provider_name = provider
                if model:
                    orch.model = model
                _restore_adapter = _target_before if _target_before is _active_after else None
                _run_override_restore = (_pm, _prev_override, _restore_adapter, _prev_model)
                (dbg_fn or (lambda _m: None))(
                    f"[src.main] model.routing applied (this run only): "
                    f"provider={provider or ''} model={model or ''}"
                )
            except Exception as _mr_err:
                (dbg_fn or (lambda _m: None))(f"[src.main] model.routing apply failed: {_mr_err}")

        # TASK-36: Normalize resumed conversation history when switching provider/model
        if _messages and (provider or model):
            try:
                from src.core.inference.history_normalizer import (
                    normalize_history_for_model_switch,
                )

                _messages = normalize_history_for_model_switch(_messages)
            except Exception as _hn_err:
                (dbg_fn or (lambda _m: None))(f"[src.main] history normalization failed: {_hn_err}")

        # P3-1: Headless streaming — subscribe to response.stream_chunk events
        # before run_agent_once() so tokens are printed incrementally.
        _streaming_active = output_format == "stream"
        _stream_json_active = output_format == "stream-json"
        _stream_had_output = False
        _ndjson_emitter: Optional[StreamJsonEmitter] = None

        if _stream_json_active:
            _ndjson_emitter = StreamJsonEmitter(_sys.stdout)
            _ndjson_emitter.attach(orch.event_bus)

        import re as _re_stream

        _stream_buf = ""
        _STREAM_OVERLAP = 96
        _SECRET_HOLD_RE = _re_stream.compile(
            r"(?:sk-|gh[pousr]_|github_pat_|AKIA|ASIA|AIza|xox[a-zA-Z]-|nvapi-|gsk_|hf_|glpat-|npm_|pypi-|pplx-|eyJ|Bearer\s|Basic\s|-----BEGIN|\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=])\S*$",
            _re_stream.IGNORECASE,
        )
        _redact_stream_fn: Optional[Callable[[str], str]] = None

        def _flush_stream_buffer(*, final: bool = False) -> None:
            nonlocal _stream_buf, _stream_had_output
            if not _stream_buf or _redact_stream_fn is None:
                return
            redacted = _redact_stream_fn(_stream_buf)
            if final:
                _sys.stdout.write(redacted)
                _sys.stdout.flush()
                _stream_had_output = True
                _stream_buf = ""
                return
            m = _SECRET_HOLD_RE.search(redacted)
            if m is not None and len(redacted) - m.start() < _STREAM_OVERLAP:
                emit, _stream_buf = redacted[: m.start()], redacted[m.start() :]
                if emit:
                    _sys.stdout.write(emit)
                    _sys.stdout.flush()
                    _stream_had_output = True
                return
            _sys.stdout.write(redacted)
            _sys.stdout.flush()
            _stream_had_output = True
            _stream_buf = ""

        if _streaming_active:
            from src.core.security.redaction import redact_secrets as _redact_stream

            _redact_stream_fn = _redact_stream

            def _on_stream_chunk(payload: dict) -> None:
                nonlocal _stream_buf
                chunk = payload.get("chunk", "") if isinstance(payload, dict) else str(payload)
                is_reasoning = payload.get("is_reasoning", False) if isinstance(payload, dict) else False
                if chunk and not is_reasoning:
                    _stream_buf += str(chunk)
                    _flush_stream_buffer(final=False)

            orch.event_bus.subscribe("response.stream_chunk", _on_stream_chunk)

        _run_messages: list[dict[str, Any]]
        if _messages:
            _run_messages = list(_messages)
            if task and task.strip():
                _run_messages.append({"role": "user", "content": task})
        else:
            _run_messages = [{"role": "user", "content": task}]

        # HL-1: a stopped headless run cleans up — console stop signals wind
        # the run down cooperatively (settle unverified edits, print the
        # envelope) instead of orphaning engine state or sandboxed commands.
        import threading as _threading

        _cancel_event = _threading.Event()
        _stop_handlers = _install_headless_stop_handlers(_cancel_event, orch, _stop_state)
        try:
            result = orch.run_agent_once(
                system_prompt_name="operational",
                messages=_run_messages,
                tools={},
                cancel_event=_cancel_event,
            )
        finally:
            _restore_headless_stop_handlers(_stop_handlers)
            _flush_stream_buffer(final=True)
            try:
                if hasattr(orch, "_model_escalation_run_override"):
                    delattr(orch, "_model_escalation_run_override")
            except Exception:
                try:
                    orch._model_escalation_run_override = None
                except Exception:
                    pass
            try:
                from src.core.inference.model_escalation import reset_to_defaults as _reset_esc

                _reset_esc()
            except Exception:
                pass
            if _run_override_restore is not None:
                _pm_r, _prev_ov, _mut_adapter, _prev_m = _run_override_restore
                try:
                    _pm_r._session_provider_override = _prev_ov
                    if _mut_adapter is not None and _prev_m is not None and hasattr(_mut_adapter, "default_model"):
                        _mut_adapter.default_model = _prev_m
                except Exception:
                    pass
            if _ndjson_emitter is not None:
                _ndjson_emitter.detach()
            from src.core.orchestration.task_receipt import (
                TaskLifecycleClock,
                build_task_receipt,
            )

            _raw_clock_sd = getattr(orch, "_lifecycle_clock", None)
            _clock_sd = _raw_clock_sd if isinstance(_raw_clock_sd, TaskLifecycleClock) else None
            if _clock_sd is not None:
                _clock_sd.mark_shutdown_start()
            try:
                if hasattr(orch, "close"):
                    orch.close()
            except Exception:
                pass
            if _clock_sd is not None:
                _clock_sd.mark_shutdown_end()

        _raw_clock_end = getattr(orch, "_lifecycle_clock", None)
        _clock_end = _raw_clock_end if isinstance(_raw_clock_end, TaskLifecycleClock) else None
        if isinstance(result, dict):
            if _clock_end is not None:
                result["timings"] = _clock_end.to_timings_dict()
            if not isinstance(result.get("receipt"), dict):
                raw_tid = getattr(orch, "_current_task_id", "")
                tid_str = raw_tid if isinstance(raw_tid, str) else ""
                result["receipt"] = build_task_receipt(
                    result=result,
                    clock=_clock_end,
                    task_id=tid_str,
                    orchestrator=orch,
                )
            elif _clock_end is not None:
                result["receipt"]["timings"] = _clock_end.to_timings_dict()
        _receipt = result.get("receipt") if isinstance(result, dict) else None
        _terminal_outcome = (
            str(_receipt.get("outcome") or "") if isinstance(_receipt, dict) else ""
        )
        _headless_status = classify_headless_status(result)
        _result_usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        _input_tokens = int(_result_usage.get("input_tokens", 0) or 0)
        _output_tokens = int(_result_usage.get("output_tokens", 0) or 0)
        _tracker = getattr(orch, "cost_tracker", None)
        _token_totals_fn = getattr(_tracker, "token_totals", None)
        _tracker_totals = _token_totals_fn() if callable(_token_totals_fn) else {}
        if _input_tokens <= 0 and _output_tokens <= 0:
            _input_tokens = int(_tracker_totals.get("input_tokens", 0) or 0)
            _output_tokens = int(_tracker_totals.get("output_tokens", 0) or 0)
        if _input_tokens <= 0 and _output_tokens <= 0:
            _legacy_usage = getattr(orch, "_usage_buffer", {}) or {}
            _input_tokens = int(_legacy_usage.get("input_tokens", 0) or 0)
            _output_tokens = int(_legacy_usage.get("output_tokens", 0) or 0)
        # TG-16 economy telemetry: cache counters + real run counters ride
        # along in the usage payload (envelope values win, tracker totals
        # are the fallback for runs predating the envelope fields).
        _usage_summary = {
            "input_tokens": _input_tokens,
            "output_tokens": _output_tokens,
            "cached_tokens": int(
                _result_usage.get("cached_tokens", 0)
                or _tracker_totals.get("cache_read_tokens", 0)
                or 0
            ),
            "cache_creation_tokens": int(
                _result_usage.get("cache_creation_tokens", 0)
                or _tracker_totals.get("cache_creation_tokens", 0)
                or 0
            ),
            "cache_hit_rate": float(
                _result_usage.get("cache_hit_rate", 0.0)
                or _tracker_totals.get("cache_hit_rate", 0.0)
                or 0.0
            ),
            "llm_calls": int(
                _result_usage.get("llm_calls", 0)
                or _tracker_totals.get("llm_calls", 0)
                or 0
            ),
            "turns": int(_result_usage.get("turns", 0) or 0),
            "tool_calls": int(_result_usage.get("tool_calls", 0) or 0),
            # TG-32: per-call cache series rides through from the payload
            # builder (envelope wins; no tracker fallback — the envelope is
            # built FROM the tracker series).
            "per_call_cache": list(_result_usage.get("per_call_cache") or []),
        }

        from src.cli.headless_session import save_run
        from src.core.security.redaction import redact_data, redact_secrets

        if not dry_run:
            save_run(workdir, _run_messages, result, _usage_summary, _stored_session_id or "")

        if _headless_status != "complete" and not _usage_summary["llm_calls"] and not _output_tokens:
            # No answer at all: say so when the server is simply not running,
            # instead of "Model returned empty response".
            from src.cli.terminal_output import unreachable_server

            _provider = getattr(getattr(orch, "adapter", None), "provider", None)
            _provider = _provider if isinstance(_provider, dict) else {}
            _hint = unreachable_server(_provider.get("base_url"), _provider.get("name"))
            if _hint:
                result["error"] = _hint
                print(f"Error: {_hint}", file=_sys.stderr)

        if dry_run and output_format not in ("json", "stream-json"):
            dry_calls = result.get("dry_run_intercepted", [])
            if dry_calls:
                print("[DRY RUN] The following write/destructive tool calls were")
                print("[DRY RUN] intercepted and NOT executed:\n")
                for entry in dry_calls:
                    print(
                        f"  {entry.get('would_call', entry.get('tool', '?'))}"
                        f"({_json.dumps(redact_data(entry.get('args', {})), ensure_ascii=False, default=str)})"
                    )
                print()

        if _stream_json_active and _ndjson_emitter is not None:
            _ndjson_emitter.emit_final_result(
                status=_headless_status,
                result_text=str(result.get("assistant_message", "") or ""),
                usage=_usage_summary,
                error=str(result.get("error") or "") or None,
                outcome=_terminal_outcome or None,
                receipt=_receipt if isinstance(_receipt, dict) else None,
            )
            return _finish(exit_code_for_status(_headless_status))
        if output_format == "json":
            out_payload = dict(result)
            out_payload.setdefault("type", "result")
            # HL-1: the CLI envelope speaks the documented headless vocabulary
            # (``complete|failed|aborted``, shared with --output stream-json);
            # the engine's own status words (``completed``/``cancelled``) stay
            # visible in ``outcome``/``receipt``.  A stopped run must say
            # ``aborted`` on its last output line.
            out_payload["status"] = _headless_status
            if _terminal_outcome:
                out_payload.setdefault("outcome", _terminal_outcome)
            if isinstance(_receipt, dict):
                out_payload["receipt"] = _receipt
            out_payload.setdefault("result", result.get("assistant_message", ""))
            out_payload.setdefault("usage", _usage_summary)
            print(_json.dumps(redact_data(out_payload), ensure_ascii=False, default=str))
            from src.cli.run_report import write_run_report

            write_run_report(out_payload)
            return _finish(exit_code_for_status(_headless_status))
        elif output_format == "raw":
            print(redact_secrets(str(result.get("assistant_message", "") or "")))
        elif output_format == "stream":
            # Chunks already printed incrementally; ensure trailing newline if
            # any output was written and the last chunk didn't end with one.
            if _stream_had_output:
                _sys.stdout.write("\n")
                _sys.stdout.flush()
            else:
                # Fallback: no chunks arrived (non-streaming provider), print full message
                print(redact_secrets(str(result.get("assistant_message", "") or "")))
        else:
            # pretty / text
            msg = redact_secrets(str(result.get("assistant_message", "") or ""))
            summary = redact_secrets(str(result.get("work_summary", "") or ""))
            print(msg)
            if summary:
                print("\n---")
                print(summary)
            if isinstance(_receipt, dict) and _receipt.get("summary_line"):
                print(f"\n[{redact_secrets(str(_receipt['summary_line']))}]")
        return _finish(exit_code_for_status(_headless_status))
    except Exception as exc:
        try:
            from src.core.security.redaction import redact_secrets as _redact_exc

            safe_exc = _redact_exc(str(exc))
        except Exception:
            safe_exc = f"{type(exc).__name__} (details redacted)"
        (dbg_fn or (lambda _m: None))(f"[src.main] headless run failed: {safe_exc}")
        if output_format == "stream-json":
            from src.cli.headless_stream import StreamJsonEmitter

            StreamJsonEmitter(_sys.stdout).emit_final_result(
                status="failed",
                result_text="",
                usage={},
                error=safe_exc,
            )
        elif output_format == "json":
            import json as _json

            print(_json.dumps({"type": "result", "status": "failed", "result": "", "usage": {}, "error": safe_exc}))
        else:
            print(f"Error: {safe_exc}", file=_sys.stderr)
        # HL-1: a stop signal may already be in flight; never hand a stopped
        # run back to interpreter shutdown (see ``_finish``).
        return _finish(1)
