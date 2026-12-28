"""Produce a bounded public projection.

Successful runs never expose diagnostic text, paths, or command arguments. The
only path-bearing field is the bounded, redacted ``residual_files`` manifest on
a failed ``rollback_failed`` settlement, which exists to make an unsafe disk
state visible rather than silently reporting success.
"""

import re
from typing import Any, Mapping

from src.core.security.redaction import redact_secrets
from src.core.security.static_scanner import SCAN_EXCLUSIONS, SCAN_GAPS

_CHECKS = (
    "tests", "syntax", "linter", "security", "js_tests", "ts_check", "eslint", "cargo",
    "cargo_check", "cargo_test", "go", "go_vet", "go_test", "deletion_verification",
    "custom_verify", "command", "mutation", "red_green_debt", "revision", "standalone",
    *(f"custom_cmd_{i}" for i in range(1, 6)),
)
#: A check of a pack, such as ``custom_cmd_go_test``; it is reported as ``go_test``.
_PACK_CHECK = re.compile(r"custom_cmd_([A-Za-z][\w-]{0,79})")
_MOST_PACK_CHECKS = 30
SETTLEMENTS = (
    "deferred",
    "rolled_back",
    "rollback_unconfirmed",
    "rollback_failed",
    "commit_requested",
    "commit_unconfirmed",
    "kept_unfinished",
)


def _coverage_counts(values: Any, reasons: tuple[str, ...]) -> dict[str, int]:
    if not isinstance(values, Mapping):
        return {}
    return {
        reason: min(count, 1_000_000)
        for reason in reasons
        if type(count := values.get(reason)) is int and count > 0
    }


def build_quality_report(state: Mapping[str, Any], settlement: str) -> dict[str, Any]:
    results = state.get("verification_result") or {}
    verification = state.get("verification") or {}
    checks: dict[str, str] = {}
    found = {name: results.get(name) for name in _CHECKS}
    packs = [(match[1], key) for key in results if (match := _PACK_CHECK.fullmatch(str(key)))]
    found.update({name: results[key] for name, key in packs[:_MOST_PACK_CHECKS] if found.get(name) is None})
    for name, result in found.items():
        if result is None:
            continue
        status = result.get("status") if isinstance(result, Mapping) else result
        if status in ("fail", "FAILED", "failed"):
            checks[name] = "failed"
        elif status == "error":
            checks[name] = "error"
        elif status in ("skipped", "incomplete") or (
            isinstance(result, Mapping) and result.get("checked_files") == 0
        ):
            checks[name] = "skipped"
        elif status in ("ok", "PASSED"):
            checks[name] = "passed"
        else:
            checks[name] = "unknown"

    if results.get("cancelled"):
        coverage = "interrupted"
    elif state.get("use_verification") is False:
        coverage = "disabled"
    elif state.get("verification_passed") is False or "error" in results or any(
        s in ("failed", "error") for s in checks.values()
    ):
        coverage = "failed"
    elif results.get("status") == "skipped_non_code":
        coverage = "skipped"
    elif not checks or all(s == "skipped" for s in checks.values()):
        coverage = "skipped" if checks or results.get("status") in ("skipped_non_code", "skipped_readonly") else "not_run"
    elif all(s == "passed" for s in checks.values()) and state.get("verification_passed") is True:
        coverage = "passed"
    else:
        coverage = "partial"
    debt = verification.get("validation_debt")
    report: dict[str, Any] = {
        "verification": coverage,
        "checks": checks,
        "modified_file_count": len(state.get("modified_files") or []),
        "validation_debt": debt if debt in ("clear", "outstanding", "unavailable") else "not_checked",
        "settlement": settlement if settlement in SETTLEMENTS else "no_open_snapshot",
    }
    security = results.get("security")
    if isinstance(security, Mapping) and type(checked := security.get("checked_files")) is int:
        report["security_coverage"] = {
            "checked_files": min(max(checked, 0), 1_000_000),
            "excluded": _coverage_counts(security.get("excluded"), SCAN_EXCLUSIONS),
            "unverified": _coverage_counts(security.get("unverified"), SCAN_GAPS),
        }
    if settlement == "rollback_failed":
        residual = state.get("settlement_residual_files") or []
        paths = [redact_secrets(str(p))[:300] for p in residual if isinstance(p, str)][:20]
        report["residual_files"] = {"count": len(residual), "paths": paths}
        snapshot_id = state.get("settlement_snapshot_id")
        if snapshot_id:
            report["snapshot_id"] = redact_secrets(str(snapshot_id))[:200]
    return report
