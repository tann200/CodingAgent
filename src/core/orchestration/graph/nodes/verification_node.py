from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Mapping

from src.core.orchestration.graph.goes_on import say_failed_checks
from src.core.orchestration.graph.nodes.deletion_verification import verify_deletion
from src.core.orchestration.graph.nodes.standalone_js import standalone_checks
from src.core.orchestration.graph.nodes.preexisting_failures import run_targeted_tests
from src.core.orchestration.graph.nodes.node_utils import _resolve_orchestrator, cancellation_requested
from src.core.orchestration.graph.nodes.new_findings import lint_of_the_project, only_new_findings
from src.core.orchestration.graph.nodes.verification_helpers import (
    build_deferred_rollback_feedback,
    check_targeted_python_syntax,
    discover_targeted_pytest_files,
    filter_unverified_files,
    run_custom_verify_yaml,
    run_targeted_ruff,
)
from src.core.orchestration.graph.quality_steps import verification_scope
from src.core.packs.run_checks import run_pack_checks
from src.core.orchestration.graph.state import RunnerConfig, StateLike, replace_state_list
from src.core.orchestration.unfinished import SETTLEMENT as KEPT, keep_unfinished, required_open, set_aside_unchecked
from src.core.security.finding_baseline import preimage_texts
from src.core.security.redaction import redact_secrets
from src.core.security.static_scanner import scan_files_for_verification
from src.tools import verification_tools
from src.tools.tools_config import is_autonomous

logger = logging.getLogger(__name__)


def _has_js_project(workdir: Path) -> bool:
    """Return True if workdir contains a package.json (JS/TS project)."""
    return (workdir / "package.json").exists()


def _step_requests_verification(state: Mapping[str, Any]) -> bool:
    """Return True if the current plan step explicitly asks for test/verify/lint."""
    current_plan = state.get("current_plan") or []
    current_step = state.get("current_step") or 0
    if current_plan and current_step < len(current_plan):
        desc = current_plan[current_step].get("description", "").lower()
        return any(
            k in desc
            for k in (
                "run_tests",
                "run_linter",
                "verify",
                "test",
                "lint",
                "run_js_tests",
                "run_ts_check",
            )
        )
    return False


_WRITE_TOOLS_ALWAYS_VERIFY = {
    "write_file",
    "edit_file",
    "edit_file_atomic",
    "edit_by_line_range",
    "bash",
    "patch_apply",
    "apply_patch",
    "create_file",
    "delete_file",
    "rename_file",
}


async def verification_node(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """Run post-edit verification checks and record structured evidence."""
    return await _verification_node_impl(state, config)


async def _verification_node_impl(state: StateLike, config: RunnerConfig) -> Dict[str, Any]:
    """Polyglot, SHA-256-deduplicated verification node with Deferred Rollback."""
    logger.info("=== verification_node START ===")

    session_modified: set[str] = set()
    orch = _resolve_orchestrator(state, config)
    _clock = getattr(orch, "_lifecycle_clock", None) if orch is not None else None
    if _clock is not None:
        _clock.mark_verification_start()
    from src.core.orchestration.graph.validation_authority import get_or_create_debt_tracker

    debt = get_or_create_debt_tracker(orch)
    started_at = debt.revision
    cancel_event = state.get("cancel_event") or (
        getattr(orch, "cancel_event", None) if orch is not None else None
    )

    def _is_cancelled() -> bool:
        return cancellation_requested(cancel_event)

    def _cancelled_result(
        extra_results: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        payload = dict(extra_results or {})
        payload["cancelled"] = True
        run_state = dict(state.get("run") or {})
        run_state["status"] = "cancelled"
        run_state["outcome"] = "cancelled"
        return {
            "verification_result": payload,
            "verification_passed": False,
            "run": run_state,
        }

    if _is_cancelled():
        logger.info("verification_node: cancelled before verification start — skipping")
        return _cancelled_result()

    if orch and getattr(orch, "_session_modified_files", None):
        session_modified.update(orch._session_modified_files)
    _state_mod = state.get("modified_files")
    if isinstance(_state_mod, (list, set, tuple)):
        session_modified.update(_state_mod)
    _state_sess_mod = state.get("_session_modified_files")
    if isinstance(_state_sess_mod, (list, set, tuple)):
        session_modified.update(_state_sess_mod)

    last_action = state.get("last_action") or {}
    action_side_effects: list[str] = []
    if isinstance(last_action, Mapping):
        action_side_effects = list(last_action.get("side_effects") or [])
        action_mod_files = list(last_action.get("modified_files") or [])
        session_modified.update(action_mod_files)
        session_modified.update(action_side_effects)

    _tier = (state.get("model_tier") or "").lower()
    _last_tool = state.get("last_tool_name") or ""
    if (
        not session_modified
        and not action_side_effects
        and _tier == "small"
        and not _step_requests_verification(state)
        and not debt.unpaid_debt()
        and _last_tool not in _WRITE_TOOLS_ALWAYS_VERIFY
    ):
        logger.info(
            "verification_node: read-only tool with no modifications or side effects — skipping verification"
        )
        return {
            "verification_passed": True,
            "verification_result": {"status": "skipped_readonly"},
            "verification": {
                "required": False,
                "passed": True,
                "commands": [],
                "evidence": [],
            },
        }

    last_result = state.get("last_result") or {}
    need_verify = bool(debt.unpaid_debt())
    results: Dict[str, Any] = {}

    deletion = verify_deletion(state, last_result, session_modified, results)
    if deletion is not None and (not need_verify or not deletion.get("verification_passed")):
        return deletion

    last_tool_name: str = state.get("last_tool_name") or ""
    try:
        if isinstance(last_result, dict):
            r = last_result.get("result") or last_result
            if isinstance(r, dict):
                if r.get("status") == "ok":
                    if last_tool_name in _WRITE_TOOLS_ALWAYS_VERIFY or r.get("path") or (
                        "returncode" in r and r["returncode"] == 0
                    ):
                        need_verify = True
                elif (
                    ("returncode" in r and r["returncode"] != 0)
                    or r.get("status") in ("error", "failed")
                    or last_result.get("ok") is False
                ):
                    need_verify = True
    except Exception:
        pass

    if session_modified:
        need_verify = True

    if not need_verify and _step_requests_verification(state):
        need_verify = True

    current_plan = state.get("current_plan") or []
    current_step = int(state.get("current_step") or 0)
    if current_plan:
        at_final_step = current_step >= len(current_plan) - 1
    else:
        evaluation_done = state.get("evaluation_result") in ("complete", "pass")
        next_action = state.get("next_action")
        at_final_step = evaluation_done or (next_action is None)
    run_full_suite = at_final_step or _step_requests_verification(state)

    rt = state.get("runtime")
    is_canonical_run = isinstance(rt, Mapping)
    _raw_pol = rt.get("policy") if isinstance(rt, Mapping) else None
    rt_policy: Mapping[str, Any] = _raw_pol if isinstance(_raw_pol, Mapping) else {}
    verification_mode = str(rt_policy.get("verification_mode") or "")

    verified_hashes: Dict[str, str] = dict(state.get("_verified_file_hashes") or {})
    current_hashes: Dict[str, str] = {}

    if need_verify:
        if _is_cancelled():
            logger.info("verification_node: cancelled before running tools — skipping")
            return _cancelled_result()
        try:
            wd = Path(state.get("working_dir") or ".")
            unverified_paths, current_hashes, skipped_cached = filter_unverified_files(
                session_modified, verified_hashes, wd
            )

            # SPEC-P3.2 / V-C1: Evaluate non-code check against ALL session_modified
            # files (never just syntax-filtered unverified_paths) and never skip
            # executable build/test/linter manifest files.
            non_code_exts = {
                ".md", ".markdown", ".txt", ".rst", ".json",
                ".css", ".scss", ".sass", ".less",
                ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico",
                ".csv", ".tsv",
            }
            exec_manifests = {
                "pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini",
                "mypy.ini", "ruff.toml", "package.json", "tsconfig.json",
                "jsconfig.json", "cargo.toml", "verify.yaml",
            }
            all_mod_paths = [str(p) for p in session_modified if p]
            task_words = str(state.get("task") or "")
            verification_mode, _narrow_to = verification_scope(verification_mode, orch, all_mod_paths)
            is_purely_non_code = bool(
                all_mod_paths
                and all(
                    Path(p).suffix.lower() in non_code_exts
                    and Path(p).name.lower() not in exec_manifests
                    and not any(part.lower() == ".codingagent" for part in Path(p).parts)
                    for p in all_mod_paths
                )
            )

            try:
                from src.core.orchestration.deferred_init import is_trusted as _is_ws_trusted

                _ws_trusted = _is_ws_trusted(orch)
            except Exception:
                _ws_trusted = False

            if not is_purely_non_code:
                results.update(run_pack_checks(orch, wd, all_mod_paths, bool(_narrow_to), _is_cancelled, final=run_full_suite))
            if any(k.startswith("custom_cmd_") for k in results) and not (
                unverified_paths or skipped_cached or (session_modified and (
                    not all(p.endswith(".py") for p in all_mod_paths) or any(
                        Path(p).name == "pyproject.toml" for p in all_mod_paths)))
            ):
                pass  # A pack checked every path; Python and JS need no fallback.
            elif (custom_results := run_custom_verify_yaml(
                wd, session_modified, _is_cancelled, trusted=_ws_trusted
            )) is not None:
                results.update(custom_results)
            elif is_purely_non_code:
                logger.info(
                    "verification_node: all %d modified paths are non-executable assets — skipping full test suite",
                    len(unverified_paths),
                )
                results["status"] = "skipped_non_code"
                results["non_code_assets"] = True
            elif (checks := standalone_checks(
                wd, all_mod_paths, _ws_trusted, _is_cancelled, debt.unpaid_debt(), task_words
            )) is not None:
                results.update(checks)
            elif _has_js_project(wd):
                js_code_exts = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
                js_check_paths = all_mod_paths or unverified_paths
                has_js_code_modified = any(
                    Path(p).suffix.lower() in js_code_exts for p in js_check_paths
                )
                if run_full_suite and verification_mode != "targeted":
                    results["js_tests"] = verification_tools.run_js_tests(str(wd))
                    if _is_cancelled():
                        return _cancelled_result(results)
                    results["ts_check"] = verification_tools.run_ts_check(str(wd))
                    if _is_cancelled():
                        return _cancelled_result(results)
                    results["eslint"] = verification_tools.run_eslint(str(wd))
                elif verification_mode == "targeted":
                    js_paths = [
                        p for p in js_check_paths
                        if Path(p).suffix.lower() in js_code_exts
                    ]
                    if js_paths:
                        results["eslint"] = only_new_findings(
                            verification_tools.run_eslint(str(wd), paths=js_paths), js_paths, wd, preimage_texts(orch, js_paths), task_words)
                    if run_full_suite and not _is_cancelled() and has_js_code_modified:
                        results["ts_check"] = verification_tools.run_ts_check(str(wd))
                else:
                    modified_path: str | None = None
                    try:
                        lr = state.get("last_result") or {}
                        r = lr.get("result") or lr
                        modified_path = r.get("path")
                    except Exception:
                        pass
                    if modified_path and Path(modified_path).suffix.lower() in js_code_exts:
                        results["eslint"] = verification_tools.run_eslint(
                            str(wd), paths=[modified_path]
                        )
            elif any(k.startswith("custom_cmd_") for k in results) and not any(p.endswith(".py") for p in all_mod_paths):
                pass  # Pack-only changes do not need the Python fallback.
            elif verification_mode == "targeted":
                # Targeted Python verification: NEVER os.walk the full repository
                results["syntax"] = check_targeted_python_syntax(
                    unverified_paths, skipped_cached=skipped_cached
                )
                lint_targets = all_mod_paths or unverified_paths
                if lint_targets and not _is_cancelled():
                    results["linter"] = only_new_findings(run_targeted_ruff(lint_targets, wd), lint_targets, wd, preimage_texts(orch, lint_targets), task_words)
                if run_full_suite and not _is_cancelled():
                    targeted_tests = discover_targeted_pytest_files(session_modified, wd)
                    last_failed_exists = (wd / ".pytest_cache" / "v" / "cache" / "lastfailed").exists()
                    _debt = getattr(orch, "_validation_debt_tracker", None) if orch is not None else None
                    if targeted_tests and _debt is not None and hasattr(_debt, "has_confirmed_pytest_pass") and _debt.has_confirmed_pytest_pass(target_files=targeted_tests, workdir=wd):
                        results["tests"] = {"status": "ok", "reused_in_loop_receipt": True, "revision": _debt.revision}
                    elif targeted_tests or last_failed_exists:
                        results["tests"] = run_targeted_tests(
                            orch, wd, targeted_tests, session_modified=session_modified, task=task_words,
                            recoveries=int((state.get("run") or {}).get("recoveries") or 0), cancelled=_is_cancelled,
                        )
                    else:
                        results["tests"] = {
                            "status": "skipped",
                            "reason": "targeted mode: no matching test file for modified module",
                        }
            else:
                if run_full_suite:
                    _debt = getattr(orch, "_validation_debt_tracker", None) if orch is not None else None
                    if _debt is not None and hasattr(_debt, "has_confirmed_pytest_pass") and _debt.has_confirmed_pytest_pass(workdir=wd):
                        results["tests"] = {"status": "ok", "reused_in_loop_receipt": True, "revision": _debt.revision}
                    else:
                        results["tests"] = verification_tools.run_tests(
                            str(wd), use_last_failed=False
                        )
                    if _is_cancelled():
                        return _cancelled_result(results)
                    results["linter"] = lint_of_the_project(verification_tools.run_linter(str(wd)), all_mod_paths, wd, preimage_texts(orch, all_mod_paths), task_words)
                    if _is_cancelled():
                        return _cancelled_result(results)
                    if session_modified and not unverified_paths and skipped_cached > 0:
                        results["syntax"] = {
                            "status": "ok",
                            "checked_files": 0,
                            "skipped_cached": skipped_cached,
                            "syntax_errors": [],
                        }
                    else:
                        results["syntax"] = verification_tools.syntax_check(str(wd))
                else:
                    # SCAN-2: py_compile of every changed file, without walking the folder;
                    # each one is checked before its hash counts as verified.
                    targets = list(unverified_paths)
                    if not session_modified and isinstance(last_result, dict):
                        action = last_result.get("result") or last_result
                        if isinstance(action, dict):
                            path = action.get("path") or action.get("file_path")
                            if path:
                                targets.append(str(wd / str(path)))
                    results["syntax"] = check_targeted_python_syntax(
                        targets, skipped_cached=skipped_cached
                    )
            if current_hashes and filter_unverified_files(session_modified, {}, wd)[1] != current_hashes:
                results["revision"] = {"status": "fail", "error": "workspace_changed"}
            sec_targets = all_mod_paths or unverified_paths
            if sec_targets and not _is_cancelled():
                _dv_path = (results.get("deletion_verification") or {}).get("path")
                results["security"] = scan_files_for_verification(
                    sec_targets, wd, require_complete=is_autonomous(), preimages=preimage_texts(orch, sec_targets),
                    confirmed_deletions=set(getattr(orch, "_session_deleted_files", None) or ()) | ({_dv_path} if _dv_path else set()),
                )
        except Exception as e:
            results["error"] = str(e)

    if _is_cancelled():
        return _cancelled_result(results)
    set_aside_unchecked(results)
    if debt.revision != started_at:
        results["revision"] = {"status": "fail", "error": "workspace_changed"}
    verification_passed = "error" not in results
    for key, val in results.items():
        if key == "step_rollback":
            continue
        if isinstance(val, Mapping) and val.get("status") in ("error", "fail", "failed"):
            verification_passed = False
            break

    # Failed command or failed mutation forces verification failure
    if isinstance(last_result, dict):
        r = last_result.get("result") or last_result
        if isinstance(r, dict):
            if "returncode" in r and r["returncode"] != 0:
                verification_passed = False
                results["command"] = {
                    "status": "fail",
                    "error": f"Command failed with exit code {r['returncode']}",
                    "details": r.get("stderr") or r.get("stdout") or "",
                }
            elif (r.get("status") in ("error", "failed") or last_result.get("ok") is False) and (
                last_tool_name in _WRITE_TOOLS_ALWAYS_VERIFY or session_modified
            ):
                verification_passed = False
                results["mutation"] = {
                    "status": "fail",
                    "error": str(
                        r.get("error") or last_result.get("error") or "Mutation action failed"
                    ),
                }

    debt_status = "not_checked"
    if orch is not None:
        try:
            if verification_passed:
                debt.mark_debt_paid_by_verifier(results, started_at=started_at)
            outstanding = debt.unpaid_debt()
            debt_status = "outstanding" if outstanding else "clear"
            if verification_passed and outstanding:
                verification_passed = False
                results["red_green_debt"] = {
                    "status": "fail",
                    "error": "Unpaid red->green validation debt: " + ", ".join(outstanding),
                }
        except Exception:
            debt_status = "unavailable"
            if need_verify:
                verification_passed = False
                results["red_green_debt"] = {"status": "error", "error": "Validation debt unavailable"}

    run_state = dict(state.get("run") or {})
    prev_recoveries = int(run_state.get("recoveries") or 0)
    raw_limit = rt_policy.get("recovery_limit") if isinstance(rt_policy, Mapping) else None
    recovery_limit = int(raw_limit) if raw_limit is not None else 2
    can_defer_rollback = bool(
        is_canonical_run
        and state.get("use_replan") is not False
        and prev_recoveries < recovery_limit
    )

    updated_history: list | None = None
    settlement = "no_open_snapshot"
    settlement_error: str | None = None
    settlement_manifest: list[str] = []
    settlement_snapshot_id: str | None = None

    if _is_cancelled():
        return _cancelled_result(results)
    if not verification_passed and need_verify:
        if can_defer_rollback:
            # Deferred Rollback: keep open transaction & edits on disk for surgical fix
            attempt = prev_recoveries + 1
            run_state["recoveries"] = attempt
            if orch is not None:
                orch._last_verification_retries = attempt
            run_state["status"] = "recovering"
            run_state["outcome"] = "continue"
            results["step_rollback"] = dict(triggered=False, deferred=True, attempt=attempt, recovery_limit=recovery_limit)
            feedback = build_deferred_rollback_feedback(
                results=results,
                attempt=attempt,
                recovery_limit=recovery_limit,
                modified_files=session_modified,
            )
            updated_history = replace_state_list(
                list(state.get("history") or []) + [{"role": "user", "content": feedback}]
            )
            settlement = "deferred"
            say_failed_checks(orch, results)
            logger.info(
                "verification_node: deferring rollback for recovery attempt %d/%d",
                attempt,
                recovery_limit,
            )
        else:
            # Recovery exhausted or legacy non-canonical graph: keep the work, or undo it
            try:
                kept = is_canonical_run and keep_unfinished(orch, state, results, scanned=True, cancelled=_is_cancelled)
                settlement = KEPT if kept else settlement
                orchestrator = _resolve_orchestrator(state, config)
                if not kept and orchestrator and hasattr(orchestrator, "rollback_step_transaction"):
                    snap_id = getattr(orchestrator, "_step_snapshot_id", None)
                    if isinstance(snap_id, str) and snap_id:
                        from src.core.orchestration.graph.nodes.finalize_node import (
                            _record_settlement_failure,
                            _redacted_residual_manifest,
                            list_step_transaction_paths,
                        )

                        settlement_snapshot_id = snap_id
                        rb = orchestrator.rollback_step_transaction()
                        if isinstance(rb, dict) and rb.get("ok") is True:
                            settlement = "rolled_back"
                            logger.info(
                                "verification_node: step rollback restored %d file(s)",
                                int(rb.get("restored_count", 0) or 0),
                            )
                            results["step_rollback"] = {
                                "triggered": True,
                                "restored_files": rb.get("restored_files", []),
                            }
                        else:
                            settlement = "rollback_failed"
                            settlement_manifest = _redacted_residual_manifest(
                                snapshot_paths=list_step_transaction_paths(orchestrator),
                                rollback_result=rb if isinstance(rb, dict) else None,
                            )
                            _record_settlement_failure(orchestrator, state, snap_id, settlement_manifest)
                            settlement_error = "settlement_rollback_failed"
                            logger.warning("verification_node: step rollback failed (redacted)")
            except Exception:
                settlement = "rollback_failed"
                settlement_error = "settlement_rollback_failed"
                logger.warning("verification_node: step rollback error (redacted)")
            run_state["status"] = "failed"
            run_state["outcome"] = "failed"
    elif verification_passed and need_verify:
        try:
            orchestrator = _resolve_orchestrator(state, config)
            from src.core.orchestration.durable_step_state import persist_verification_evidence
            persist_verification_evidence(orchestrator, state, results=results, verification_passed=True, settlement="verified")
            if orchestrator and hasattr(orchestrator, "commit_step_transaction"):
                if getattr(orchestrator, "_step_snapshot_id", None):
                    if _is_cancelled() or getattr(orchestrator, "_closed", False) is True:
                        return _cancelled_result(results)
                    # S7: a required point still open keeps the snapshot open;
                    # the settlement then keeps the work as unfinished.
                    if not required_open(orchestrator):
                        committed = orchestrator.commit_step_transaction()
                        if committed is False and _is_cancelled():
                            return _cancelled_result(results)
                        settlement = "commit_requested" if committed is not False else "commit_unconfirmed"
        except Exception:
            settlement = "commit_unconfirmed"
            logger.debug("verification_node: step commit (non-fatal, redacted)")

    if not (verification_passed and need_verify):
        from src.core.orchestration.durable_step_state import persist_verification_evidence
        persist_verification_evidence(_resolve_orchestrator(state, config), state, results=results, verification_passed=verification_passed, settlement=settlement)

    commands_executed: list[str] = [str(v.get("command") or k) for k, v in results.items() if isinstance(v, dict)]
    evidence_items: list[dict[str, Any]] = [
        {"check": k, "status": v.get("status"), "details": v.get("stdout") or v.get("output") or v.get("hint") or v.get("error")}
        for k, v in results.items() if isinstance(v, dict)
    ]

    verification_state = {
        "required": bool(need_verify),
        "passed": bool(verification_passed),
        "commands": commands_executed,
        "evidence": evidence_items,
        "validation_debt": debt_status,
        "settlement": settlement,
    }

    if settlement == "rollback_failed":
        run_state["status"] = "failed"
        run_state["outcome"] = "failed"
    elif verification_passed:
        run_state["status"] = "completed"
        run_state["outcome"] = "complete"
    elif not need_verify:
        if prev_recoveries < recovery_limit:
            run_state["recoveries"] = prev_recoveries + 1
            run_state["status"] = "recovering"
            run_state["outcome"] = "continue"
        else:
            run_state["status"] = "failed"
            run_state["outcome"] = "failed"

    out: Dict[str, Any] = {
        "verification_result": results,
        "verification_passed": verification_passed,
        "verification": verification_state,
        "run": run_state,
    }
    if settlement == "rollback_failed":
        out["settlement_residual_files"] = settlement_manifest
        if settlement_snapshot_id:
            out["settlement_snapshot_id"] = redact_secrets(str(settlement_snapshot_id))[:200]
        out["errors"] = list(state.get("errors") or []) + ([settlement_error] if settlement_error else [])
    if is_canonical_run:
        if updated_history is not None:
            out["history"] = updated_history
        if verification_passed and current_hashes:
            out["_verified_file_hashes"] = {**verified_hashes, **current_hashes}
    if _clock is not None:
        _clock.mark_verification_end(passed=verification_passed)
    return out
