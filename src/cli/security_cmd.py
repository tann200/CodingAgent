"""CLI handler for ``codingagent security [all|diff|secrets|sast|deps]``."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List

from src.cli._helpers import print_json, resolve_workdir
from src.core.security.static_scanner import SEVERITY_ORDER, run_security_scan

_FAIL_LEVELS: Dict[str, int] = {
    "critical": SEVERITY_ORDER["critical"],
    "high": SEVERITY_ORDER["high"],
    "medium": SEVERITY_ORDER["medium"],
    "low": SEVERITY_ORDER["low"],
    "none": 999,
}


def _has_blocking_findings(findings: List[Dict[str, Any]], fail_on: str) -> bool:
    threshold = _FAIL_LEVELS.get((fail_on or "high").strip().lower(), SEVERITY_ORDER["high"])
    if threshold >= 999:
        return False
    return any(
        SEVERITY_ORDER.get(str(f.get("severity", "")).lower(), 0) >= threshold
        for f in findings
    )


def format_security_report(report: Dict[str, Any], *, max_rows: int = 40) -> str:
    """Format a redacted, severity-ranked security scan report for terminal output."""
    if report.get("status") != "ok":
        return f"Security scan error: {report.get('error', 'unknown error')}"

    counts = report.get("counts") or {}
    scanners = ", ".join(report.get("scanners_used") or []) or "builtin"
    header = (
        f"Security scan ({report.get('action', 'all')}) — "
        f"{report.get('files_scanned', 0)} file(s) scanned via {scanners}\n"
        f"Summary: {counts.get('critical', 0)} critical, "
        f"{counts.get('high', 0)} high, "
        f"{counts.get('medium', 0)} medium, "
        f"{counts.get('low', 0)} low"
    )
    findings = list(report.get("findings") or [])
    if not findings:
        return header + "\nNo findings detected."

    lines = [header, ""]
    for item in findings[:max_rows]:
        sev = str(item.get("severity", "info")).upper()
        rule = str(item.get("rule_id", ""))
        cwe = str(item.get("cwe", ""))
        loc = f"{item.get('file', '?')}:{item.get('line', 0)}"
        title = str(item.get("title", ""))
        rem = str(item.get("remediation", ""))
        lines.append(f"[{sev:8s}] {rule} ({cwe}) {loc} — {title}")
        if rem:
            lines.append(f"           Fix: {rem}")
    if len(findings) > max_rows:
        lines.append(f"... and {len(findings) - max_rows} more finding(s) (use --json for full list)")
    return "\n".join(lines)


def run_security(args: argparse.Namespace) -> int:
    """Execute ``codingagent security`` and return 1 when findings meet ``--fail-on``."""
    action = getattr(args, "security_action", None) or "all"
    path = getattr(args, "path", None) or "."
    workdir = Path(resolve_workdir(getattr(args, "workdir", None))).resolve()
    include_external = bool(getattr(args, "include_external", False))
    fail_on = str(getattr(args, "fail_on", "high") or "high").lower()
    as_json = bool(getattr(args, "json", False))

    report = run_security_scan(
        workdir=workdir,
        action=action,
        path=path,
        include_external=include_external,
    )
    if report.get("status") != "ok":
        if as_json:
            print_json(report)
        else:
            print(format_security_report(report))
        return 1

    blocking = _has_blocking_findings(list(report.get("findings") or []), fail_on)
    report["fail_on"] = fail_on
    report["passed"] = not blocking

    if as_json:
        print_json(report)
    else:
        print(format_security_report(report))

    return 1 if blocking else 0
