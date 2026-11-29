"""Produce a bounded public projection. No diagnostic text, paths or command arguments."""

from typing import Any, Mapping

_CHECKS = (
    "tests", "syntax", "linter", "js_tests", "ts_check", "eslint", "cargo",
    "cargo_check", "cargo_test", "go", "go_vet", "go_test", "deletion_verification",
    "custom_verify", "command", "mutation", "red_green_debt",
    *(f"custom_cmd_{i}" for i in range(1, 6)),
)
SETTLEMENTS = ("deferred", "rolled_back", "rollback_unconfirmed", "commit_requested", "commit_unconfirmed")


def build_quality_report(state: Mapping[str, Any], settlement: str) -> dict[str, Any]:
    results = state.get("verification_result") or {}
    verification = state.get("verification") or {}
    checks: dict[str, str] = {}
    for name in _CHECKS:
        result = results.get(name)
        if result is None:
            continue
        status = result.get("status") if isinstance(result, Mapping) else result
        if status in ("fail", "FAILED", "failed"):
            checks[name] = "failed"
        elif status == "error":
            checks[name] = "error"
        elif status == "skipped" or (isinstance(result, Mapping) and result.get("checked_files") == 0):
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
    elif not checks or all(s == "skipped" for s in checks.values()):
        coverage = "skipped" if checks or results.get("status") in ("skipped_non_code", "skipped_readonly") else "not_run"
    elif all(s == "passed" for s in checks.values()) and state.get("verification_passed") is True:
        coverage = "passed"
    else:
        coverage = "partial"
    debt = verification.get("validation_debt")
    return {
        "verification": coverage,
        "checks": checks,
        "modified_file_count": len(state.get("modified_files") or []),
        "validation_debt": debt if debt in ("clear", "outstanding", "unavailable") else "not_checked",
        "settlement": settlement if settlement in SETTLEMENTS else "no_open_snapshot",
    }
