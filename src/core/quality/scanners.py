"""D6: scanners that are installed — use what is there, compare with before.

Many teams have Semgrep, Bandit or Trivy.  The ``scanners`` step runs the
programs that are installed over the files the change touched, runs the same
programs over the texts as they were before (a temporary folder with the
texts from ``files_of_the_run``), and compares by rule and text without
numbers — the ``_key`` of ``new_findings.py``.  Only new findings count; old
findings are one number in the test notes.  New findings that the scanner
calls high or medium are the step ``scanners``: asked once, at most five, the
worst first, with file, line, rule and one sentence.

The table holds one line for each scanner: the program, the files it is for,
whether it needs the network, whether it sends something away, and how to
read the answer.  Programs run through ``run_sandboxed`` with
``trusted_program`` for the path — a program of the project folder is never
started.  120 seconds for all scanners together: not finished, not readable
or not there is a line in the test notes, "not checked: …" — never "no
findings" when it did not run.  An untrusted project brings no Semgrep rules
of its own; a test file with an ``assert`` is no finding: tests are left out.
The answer of a scanner is text from outside: cut to length, without control
characters, secrets removed.  An exit code other than 0 often means "found
something": the JSON is read, not the code.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_source
from src.core.orchestration.run_log import log_event
from src.core.security.redaction import redact_secrets
from src.tools.sandbox import run_sandboxed
from src.tools.windows_programs import trusted_program

#: 120 seconds for all scanners together (D6 item 3).
_TOTAL_S = 120
#: At most five findings are asked (D6 item 2).
_MOST_ASKED = 5
#: At most five "not checked" reasons are said.
_MOST_REASONS = 5
#: The length a scanner's words are cut to.
_MOST_CHARS = 200
_CACHE = "_quality_scanners_result"


@dataclass(frozen=True)
class Finding:
    """One finding of one scanner, read from its answer."""

    scanner: str
    rule: str
    message: str
    severity: str  # high, medium, low or other
    file: str
    line: Optional[int]


@dataclass(frozen=True)
class ScannerSpec:
    """One line of the table: the program, the files it is for, whether it
    needs the network, whether it sends something away, how to read the answer."""

    name: str
    command: Tuple[str, ...]
    files: str  # "python", "rules", "manifests", "npm", "pypi", "go", "any-manifest"
    targets: bool  # the command takes the changed files as arguments
    network: bool  # it needs the network
    sends: bool  # it sends something away (the list of packages)
    parse: str  # how to read the answer
    needs_db: bool = False  # trivy: the database must already be there


@dataclass(frozen=True)
class ScannerReport:
    """What the scanners did.  ``status``: checked, not_checked, off, idle.

    ``ran``: how many scanners ran and could be read.  ``new``: the new
    findings (all severities).  ``old``: the old findings, one number.
    ``unchecked``: why a scanner did not run.  ``reason``: the summary of
    ``unchecked`` when nothing ran.  ``request``: the ask, "" when there is
    nothing to ask.
    """

    status: str
    ran: int = 0
    new: Tuple[Finding, ...] = ()
    old: int = 0
    unchecked: Tuple[str, ...] = ()
    reason: str = ""
    request: str = ""


TABLE: Tuple[ScannerSpec, ...] = (
    ScannerSpec("bandit", ("bandit", "-q", "-f", "json"), "python", True, False, False, "bandit"),
    ScannerSpec("semgrep", ("semgrep", "scan", "--json", "--metrics=off", "--disable-version-check"), "rules", True, False, False, "semgrep"),
    ScannerSpec("trivy", ("trivy", "fs", "--offline-scan", "--skip-db-update", "--format", "json", "."), "manifests", False, False, False, "trivy", needs_db=True),
    ScannerSpec("npm-audit", ("npm", "audit", "--json"), "npm", False, True, True, "npm-audit"),
    ScannerSpec("pip-audit", ("pip-audit", "-f", "json"), "pypi", False, True, True, "pip-audit"),
    ScannerSpec("osv-scanner", ("osv-scanner", "--format", "json"), "any-manifest", False, True, True, "osv"),
    ScannerSpec("govulncheck", ("govulncheck", "-json", "./..."), "go", False, True, True, "govulncheck"),
)


_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "other": 3}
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


def _key(finding: Finding) -> Tuple[str, str]:
    """The rule and its words, without numbers: a line that moved or grew is
    the same finding (the ``_key`` of ``new_findings.py``)."""
    return (finding.rule, re.sub(r"\d+", "#", finding.message))


def _added(now: Sequence[Finding], before: Sequence[Finding]) -> List[Finding]:
    """The findings of *now* that *before* does not already hold."""
    left = Counter(_key(item) for item in before)
    new: List[Finding] = []
    for item in now:
        if left[_key(item)] > 0:
            left[_key(item)] -= 1
        else:
            new.append(item)
    return new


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
                    severity="other",
                    file=str(dep.get("name") or ""),
                    line=None,
                )
            )
    return out


def _parse_osv(text: str, scanner: str) -> List[Finding]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out: List[Finding] = []
    results = data.get("results")
    if not isinstance(results, list):
        return out
    for result in results:
        if not isinstance(result, dict):
            continue
        vulns = result.get("vulnerabilities")
        if not isinstance(vulns, list):
            continue
        for vuln in vulns:
            if not isinstance(vuln, dict):
                continue
            raw_package = vuln.get("package")
            package = raw_package if isinstance(raw_package, dict) else {}
            message = str(vuln.get("summary") or vuln.get("details") or package.get("name") or "")
            out.append(
                Finding(
                    scanner=scanner,
                    rule=str(vuln.get("id") or ""),
                    message=message,
                    severity=_severity(vuln.get("severity")),
                    file=str(package.get("name") or result.get("path") or ""),
                    line=None,
                )
            )
    return out


def _parse_govulncheck(text: str, scanner: str) -> List[Finding]:
    # govulncheck prints JSON lines: one object per line.
    out: List[Finding] = []
    parsed = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        parsed += 1
        finding = data.get("finding")
        if isinstance(finding, dict):
            out.append(
                Finding(
                    scanner=scanner,
                    rule=str(finding.get("vuln_id") or finding.get("id") or ""),
                    message=str(finding.get("message") or ""),
                    severity="other",  # govulncheck does not rate
                    file="",
                    line=None,
                )
            )
    if not parsed:
        raise ValueError("nothing readable")
    return out


_PARSERS = {
    "bandit": _parse_bandit,
    "semgrep": _parse_semgrep,
    "trivy": _parse_trivy,
    "npm-audit": _parse_npm_audit,
    "pip-audit": _parse_pip_audit,
    "osv": _parse_osv,
    "govulncheck": _parse_govulncheck,
}


_NPM_FILES = frozenset(
    {"package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}
)
_PYPI_NAMES = frozenset({"pyproject.toml", "requirements.txt", "requirements.in", "Pipfile", "poetry.lock", "uv.lock", "setup.py", "setup.cfg"})
_GO_FILES = frozenset({"go.mod", "go.sum"})
_CONTAINER_NAMES = frozenset({"Dockerfile", "Containerfile", "docker-compose.yml", "docker-compose.yaml", "Chart.yaml"})
_OTHER_MANIFESTS = frozenset(
    {"Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json", "composer.lock"}
)
_REQ = re.compile(r"(?i)^requirements[^.]*\.(txt|in)$")
_CSPROJ = re.compile(r"(?i)\.csproj$")


def _is_manifest(base: str) -> bool:
    return (
        base in _NPM_FILES
        or base in _PYPI_NAMES
        or base in _GO_FILES
        or base in _OTHER_MANIFESTS
        or bool(_REQ.match(base))
        or bool(_CSPROJ.search(base))
    )


def _matches(trigger: str, name: str) -> bool:
    """Whether *name* is one of the files *trigger* is for."""
    clean = name.replace("\\", "/")
    base = clean.rsplit("/", 1)[-1]
    if trigger == "python":
        return clean.endswith(".py")
    if trigger == "npm":
        return base in _NPM_FILES
    if trigger == "pypi":
        return base in _PYPI_NAMES or bool(_REQ.match(base))
    if trigger == "go":
        return base in _GO_FILES
    if trigger == "any-manifest":
        return _is_manifest(base)
    if trigger == "manifests":
        return _is_manifest(base) or base in _CONTAINER_NAMES
    return False


def _mode_allowed(spec: ScannerSpec, mode: str) -> bool:
    if mode == "off":
        return False
    if mode == "local" and (spec.network or spec.sends):
        return False
    return True


def _configured_mode(root: Path) -> str:
    """The ``scanners`` setting of the user: ``local`` (default), ``online``
    or ``off``.  An untrusted workspace cannot set it (the key is privileged)."""
    try:
        from src.core import config_loader

        value = config_loader.get("scanners", "local", working_dir=root)
    except Exception:
        return "local"
    return value if value in ("local", "online", "off") else "local"


def _is_trusted(orchestrator: Any) -> bool:
    value = getattr(orchestrator, "trusted", None)
    if value is not None:
        return bool(value)
    try:
        from src.core.orchestration.project_settings import _resolve_trusted

        return bool(_resolve_trusted())
    except Exception:
        return False


def _semgrep_rules(root: Path) -> Optional[Path]:
    """The project's own Semgrep rules, or None.  Never ``--config auto``:
    that loads from the internet."""
    for name in (".semgrep.yml", ".semgrep.yaml"):
        path = root / name
        if path.is_file():
            return path
    folder = root / ".semgrep"
    if folder.is_dir():
        return folder
    return None


def _trivy_database_present() -> bool:
    """Whether a Trivy database is already on this computer."""
    candidates: List[Path] = []
    env = os.environ.get("TRIVY_CACHE_DIR")
    if env:
        candidates.append(Path(env))
    home = Path.home()
    candidates.extend([home / ".cache" / "trivy", home / ".trivy"])
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "trivy")
    for base in candidates:
        for probe in (base / "db", base / "db" / "metadata.json", base / "metadata.db"):
            try:
                if probe.is_dir() or probe.is_file():
                    return True
            except OSError:
                continue
    return False


def _targets_for(spec: ScannerSpec, existing: Sequence[Tuple[str, Optional[str]]]) -> List[str]:
    """The changed files *spec* is pointed at: source files, tests left out
    (a test file with an ``assert`` is no finding).  The ``rules`` trigger is
    about the project, not about a file: Semgrep is pointed at every changed
    source file."""
    if not spec.targets:
        return []
    if spec.files == "rules":
        return [name for name, _before in existing if is_source(name)]
    names = [name for name, _before in existing if _matches(spec.files, name) and is_source(name)]
    if spec.files == "python":
        names = [name for name in names if name.endswith(".py")]
    return names


def _program(name: str) -> str:
    """The program of a command: a whole path passes, a bare name is looked
    for on ``PATH`` — never in the folder of the project (SEC-4)."""
    if any(sep in name for sep in "/\\:"):
        return name
    return trusted_program(name)


def _command(spec: ScannerSpec, targets: Sequence[str], config: Optional[Path] = None) -> List[str]:
    args: List[str] = [_program(spec.command[0]), *spec.command[1:]]
    if config is not None:
        args += ["--config", str(config)]
    return [*args, *targets]


def _run_one(
    spec: ScannerSpec,
    root: Path,
    targets: Sequence[str],
    timeout: float,
    config: Optional[Path] = None,
) -> Tuple[str, str, Optional[List[Finding]]]:
    """``(status, reason, findings)`` — status: ran, not-there, not-finished
    or not-readable.  An exit code other than 0 often means "found
    something": the JSON is read, not the code."""
    cmd = _command(spec, targets, config)
    try:
        done = run_sandboxed(
            cmd,
            cwd=root,
            timeout=max(timeout, 1.0),
            network=spec.network,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        return "not-finished", f"{spec.name}: not finished within {max(timeout, 1.0):.0f}s", None
    except FileNotFoundError:
        return "not-there", f"{spec.name}: not installed", None
    except (RuntimeError, OSError) as exc:
        return "not-there", f"{spec.name}: not installed ({type(exc).__name__})", None
    parse = _PARSERS.get(spec.parse)
    if parse is None:
        return "not-readable", f"{spec.name}: no reader for {spec.parse!r}", None
    try:
        found = parse(done.stdout or "", spec.name)
    except Exception:
        return "not-readable", f"{spec.name}: the answer could not be read", None
    return "ran", "", found


def _file_baseline(
    root: Path, targets: Sequence[str], changed: Dict[str, Optional[str]]
) -> Tuple[Optional[Path], List[str]]:
    """Write the before texts of the target files; ``(folder, names)``.  ``None``
    when no target has a text before: then all of its findings are new."""
    pairs = [(name, changed[name]) for name in targets if changed.get(name) is not None]
    if not pairs:
        return None, []
    folder = Path(tempfile.mkdtemp(prefix="scanners-before-"))
    for name, text in pairs:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(text), encoding="utf-8")
    return folder, [name for name, _ in pairs]


def _dir_baseline(
    root: Path, changed: Dict[str, Optional[str]], trigger: str
) -> Optional[Path]:
    """The files of the category as they were before: the before texts of the
    changed ones.  ``None`` when none has a text before."""
    pairs = [
        (name, text)
        for name, text in changed.items()
        if text is not None and _matches(trigger, name) and (root / name).is_file()
    ]
    if not pairs:
        return None
    folder = Path(tempfile.mkdtemp(prefix="scanners-before-"))
    for name, text in pairs:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(text), encoding="utf-8")
    return folder


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _clean(text: str) -> str:
    text = _CONTROL.sub(" ", str(text or ""))
    text = " ".join(text.split())
    text = redact_secrets(text)
    return text if len(text) <= _MOST_CHARS else text[: _MOST_CHARS - 3] + "..."


def _request_text(asked: Sequence[Finding]) -> str:
    lines: List[str] = []
    for finding in asked[:_MOST_ASKED]:
        where = finding.file or finding.scanner
        if finding.line:
            where = f"{where}:{finding.line}"
        lines.append(f"- {where}: {finding.scanner} {finding.rule} — {_clean(finding.message)} ({finding.severity})")
    return (
        "The installed scanners found these new findings:\n"
        + "\n".join(lines)
        + "\nFor each one: repair it, or say in one sentence why it makes no "
        "difference. Then run the related tests again."
    )


def scan_project(
    orchestrator: Any,
    task: str = "",
    *,
    table: Optional[Tuple[ScannerSpec, ...]] = None,
    mode: Optional[str] = None,
    total_s: float = _TOTAL_S,
) -> ScannerReport:
    """Run the installed scanners over the files of the run, compare with the
    texts before, and build the report.  Never raises for a scanner: one that
    did not run is said, never counted as "no findings"."""
    specs = TABLE if table is None else table
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    if mode is None:
        mode = _configured_mode(root)
    if mode == "off":
        return ScannerReport("off", reason="the user turned the scanners off")
    changed = files_of_the_run(orchestrator)
    if not changed:
        return ScannerReport("idle", reason="the run changed nothing")
    changed_map: Dict[str, Optional[str]] = {name: before for name, before in changed}
    existing = [(name, before) for name, before in changed if (root / name).is_file()]
    trusted = _is_trusted(orchestrator)

    applicable: List[Tuple[ScannerSpec, List[str], Optional[Path]]] = []
    for spec in specs:
        if not _mode_allowed(spec, mode):
            continue
        config: Optional[Path] = None
        if spec.files == "rules":
            if not trusted:
                continue  # an untrusted project brings no rules of its own
            config = _semgrep_rules(root)
            if config is None:
                continue
        elif not any(_matches(spec.files, name) for name, _before in existing):
            continue
        if spec.needs_db and not _trivy_database_present():
            continue
        targets = _targets_for(spec, existing)
        if spec.targets and not targets:
            continue  # nothing of its kind changed
        applicable.append((spec, targets, config))
    if not applicable:
        return ScannerReport("idle", reason="no installed scanner applies to this change")

    start = time.monotonic()
    deadline = start + total_s
    all_new: List[Finding] = []
    all_old = 0
    unchecked: List[str] = []
    ran = 0

    for spec, targets, config in applicable:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            unchecked.append(f"{spec.name}: not finished — the {total_s:.0f}-second budget ran out")
            continue
        status, reason, now = _run_one(spec, root, targets, remaining, config)
        if status != "ran":
            unchecked.append(reason)
            continue
        ran += 1
        now = now or []

        # The same scanner over the texts as they were before.
        then: Optional[List[Finding]] = None
        if spec.targets:
            folder, base_targets = _file_baseline(root, targets, changed_map)
            base_config = config
            if folder is not None and config is not None:
                base_config = _copy_rules(root, config, folder)
            if folder is not None:
                left = deadline - time.monotonic()
                if left > 0:
                    b_status, _b_reason, then = _run_one(spec, folder, base_targets, left, base_config)
                    if b_status != "ran":
                        then = None
                        unchecked.append(f"{spec.name}: the texts before could not be scanned — every finding counts as new")
                else:
                    unchecked.append(f"{spec.name}: the budget ran out before the texts before were scanned")
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
        else:
            folder = _dir_baseline(root, changed_map, spec.files)
            if folder is not None:
                left = deadline - time.monotonic()
                if left > 0:
                    b_status, _b_reason, then = _run_one(spec, folder, [], left, None)
                    if b_status != "ran":
                        then = None
                        unchecked.append(f"{spec.name}: the texts before could not be scanned — every finding counts as new")
                shutil.rmtree(folder, ignore_errors=True)

        if then is None:
            new = list(now)  # no comparison: every finding counts as new
        else:
            new = _added(now, then)
        all_new += new
        all_old += len(now) - len(new)

    asked = [finding for finding in all_new if finding.severity in ("high", "medium")]
    asked.sort(key=lambda f: (_SEVERITY_ORDER.get(f.severity, 3), f.file, f.line or 0))
    request = _request_text(asked) if asked else ""
    if ran:
        return ScannerReport(
            "checked",
            ran=ran,
            new=tuple(all_new),
            old=all_old,
            unchecked=tuple(unchecked[:_MOST_REASONS]),
            request=request,
        )
    return ScannerReport(
        "not_checked",
        ran=0,
        old=all_old,
        unchecked=tuple(unchecked[:_MOST_REASONS]),
        reason="; ".join(unchecked[:_MOST_REASONS]) or "no scanner ran",
        request=request,
    )


def _copy_rules(root: Path, config: Path, folder: Path) -> Path:
    """The project's Semgrep rules inside the baseline folder."""
    try:
        if config.is_dir():
            target = folder / config.name
            shutil.copytree(config, target)
            return target
        target = folder / config.name
        shutil.copy2(config, target)
        return target
    except (OSError, shutil.Error):
        return config


def _facts_key(orchestrator: Any) -> str:
    """What the scan read: the changed files and their texts before."""
    digest = hashlib.sha256()
    for name, before in files_of_the_run(orchestrator):
        digest.update(name.encode("utf-8"))
        digest.update((before or "").encode("utf-8", "replace"))
    return digest.hexdigest()


def scanners_step(orchestrator: Any, task: str = "") -> Optional[str]:
    """The ``scanners`` step: computed once per run and per set of facts,
    cached on the orchestrator, and never raised — a finished run is not
    stopped over this."""
    step = getattr(orchestrator, "_step_snapshot_id", None)
    key = _facts_key(orchestrator)
    known = getattr(orchestrator, _CACHE, None)
    if isinstance(known, tuple) and len(known) == 3 and known[0] == step and known[1] == key:
        return known[2].request or None
    try:
        report = scan_project(orchestrator, task)
    except Exception as exc:  # never stop a finished run over this
        log_event(orchestrator, "quality_scanners", status="error", reason=str(exc)[:200])
        report = ScannerReport("not_checked", reason=str(exc)[:200])
    setattr(orchestrator, _CACHE, (step, key, report))
    log_event(
        orchestrator,
        "quality_scanners",
        status=report.status,
        ran=report.ran,
        new=len(report.new),
        old=report.old,
    )
    return report.request or None


__all__ = [
    "Finding",
    "ScannerReport",
    "ScannerSpec",
    "TABLE",
    "scan_project",
    "scanners_step",
]
