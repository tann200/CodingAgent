"""How to read the answers of the scanners (D6): one reader for each program.

A reader raises when the answer is not what the program prints when it has
looked: the caller says "not checked" then, never "no findings".
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

#: A known vulnerability without a rating is asked about: nobody said that it is harmless.
_UNRATED = "medium"


@dataclass(frozen=True)
class Finding:
    """One finding of one scanner, read from its answer."""

    scanner: str
    rule: str
    message: str
    severity: str  # high, medium, low or other
    file: str
    line: Optional[int]


_SEVERITY_MAP = {
    "high": "high",
    "critical": "high",
    "error": "high",
    "fatal": "high",
    "medium": "medium",
    "moderate": "medium",
    "warning": "medium",
    "warn": "medium",
    "low": "low",
    "minor": "low",
}


def _severity(value: Any) -> str:
    return _SEVERITY_MAP.get(str(value or "").strip().lower(), "other")


def _parse_bandit(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: List[Finding] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        line = item.get("line_number")
        out.append(
            Finding(
                scanner=scanner,
                rule=str(item.get("test_id") or ""),
                message=str(item.get("issue_text") or ""),
                severity=_severity(item.get("issue_severity")),
                file=str(item.get("filename") or ""),
                line=line if isinstance(line, int) else None,
            )
        )
    return out


def _parse_semgrep(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: List[Finding] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        raw_extra = item.get("extra")
        extra = raw_extra if isinstance(raw_extra, dict) else {}
        raw_start = item.get("start")
        start = raw_start if isinstance(raw_start, dict) else {}
        line = start.get("line")
        out.append(
            Finding(
                scanner=scanner,
                rule=str(item.get("check_id") or ""),
                message=str(extra.get("message") or ""),
                severity=_severity(extra.get("severity")),
                file=str(item.get("path") or ""),
                line=line if isinstance(line, int) else None,
            )
        )
    return out


def _parse_trivy(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: List[Finding] = []
    for result in data.get("Results") or []:
        if not isinstance(result, dict):
            continue
        target = str(result.get("Target") or "")
        for vuln in result.get("Vulnerabilities") or []:
            if not isinstance(vuln, dict):
                continue
            title = str(vuln.get("Title") or "").strip()
            if not title:
                title = f"{vuln.get('PkgName', '')} {vuln.get('InstalledVersion', '')}".strip()
            out.append(
                Finding(
                    scanner=scanner,
                    rule=str(vuln.get("VulnerabilityID") or ""),
                    message=title,
                    severity=_severity(vuln.get("Severity")),
                    file=target,
                    line=None,
                )
            )
    return out


def _parse_npm_audit(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    if isinstance(data.get("error"), dict):
        # ENOLOCK and friends: npm did not audit anything.  That is no "no
        # findings" — it is an answer that could not be read.
        raise ValueError(str(data["error"].get("code") or "the answer says an error"))
    out: List[Finding] = []
    vulns = data.get("vulnerabilities")
    if not isinstance(vulns, dict):
        return out
    for name, entry in vulns.items():
        if not isinstance(entry, dict):
            continue
        title = ""
        for via in entry.get("via") or []:
            if isinstance(via, dict) and via.get("title"):
                title = str(via["title"])
                break
        message = title or f"{name} {entry.get('range', '')}".strip()
        out.append(
            Finding(
                scanner=scanner,
                rule=str(name),
                message=message,
                severity=_severity(entry.get("severity")),
                file="package-lock.json",
                line=None,
            )
        )
    return out


def _parse_pip_audit(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: List[Finding] = []
    for dep in data.get("dependencies") or []:
        if not isinstance(dep, dict):
            continue
        for vuln in dep.get("vulns") or []:
            if not isinstance(vuln, dict):
                continue
            message = str(vuln.get("description") or "").strip()
            if not message:
                message = f"{dep.get('name', '')} {dep.get('version', '')} has a known vulnerability".strip()
            out.append(
                Finding(
                    scanner=scanner,
                    rule=str(vuln.get("id") or ""),
                    message=message,
                    severity=_UNRATED,
                    file=str(dep.get("name") or ""),
                    line=None,
                )
            )
    return out


def _parse_osv(text: str, scanner: str) -> List[Finding]:
    """``results[].packages[].vulnerabilities[]``: a file, its packages, and what is known about each."""
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("no results")
    out: List[Finding] = []
    for result in data["results"]:
        for entry in _dicts(result, "packages"):
            package = entry.get("package")
            package = package if isinstance(package, dict) else {}
            what = f"{package.get('name', '')} {package.get('version', '')}".strip()
            for vuln in _dicts(entry, "vulnerabilities"):
                more = vuln.get("database_specific")
                rated = _severity(more.get("severity")) if isinstance(more, dict) else "other"
                words = str(vuln.get("summary") or vuln.get("details") or "has a known vulnerability")
                out.append(Finding(
                    scanner=scanner, rule=str(vuln.get("id") or ""), message=f"{what}: {words}",
                    severity=_UNRATED if rated == "other" else rated, file=str(package.get("name") or ""), line=None,
                ))
    return out


def _dicts(value: Any, key: str) -> List[Dict[str, Any]]:
    """The objects in the list *key* of *value*; ``[]`` when it is something else."""
    items = value.get(key) if isinstance(value, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _parse_govulncheck(text: str, scanner: str) -> List[Finding]:
    """One object after another, each over several lines.  ``osv`` objects hold
    the words, ``finding`` objects the number, once for each way to the code."""
    decoder = json.JSONDecoder()
    position, objects = 0, []
    while True:
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text):
            break
        value, position = decoder.raw_decode(text, position)
        if isinstance(value, dict):
            objects.append(value)
    if not objects:
        raise ValueError("nothing readable")
    words = {
        str(item["osv"].get("id")): str(item["osv"].get("summary") or item["osv"].get("details") or "")
        for item in objects if isinstance(item.get("osv"), dict)
    }
    out: Dict[Tuple[str, str], Finding] = {}
    for item in objects:
        finding = item.get("finding")
        if not isinstance(finding, dict):
            continue
        rule = str(finding.get("osv") or "")
        trace = _dicts(finding, "trace")
        module = str(trace[0].get("module") or "") if trace else ""
        out[(rule, module)] = Finding(
            scanner=scanner, rule=rule, message=words.get(rule) or f"{module} has a known vulnerability",
            severity=_UNRATED, file=module, line=None,  # govulncheck does not rate
        )
    return list(out.values())


PARSERS = {
    "bandit": _parse_bandit,
    "semgrep": _parse_semgrep,
    "trivy": _parse_trivy,
    "npm-audit": _parse_npm_audit,
    "pip-audit": _parse_pip_audit,
    "osv": _parse_osv,
    "govulncheck": _parse_govulncheck,
}


__all__ = ["Finding", "PARSERS"]
