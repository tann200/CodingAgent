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
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from src.core.orchestration.graph.untried_conditions import files_of_the_run, is_source
from src.core.orchestration.run_log import log_event
from src.core.quality.project_copy import CopyError, project_copy
from src.core.quality.scanner_answers import PARSERS, Finding
from src.core.quality.scanner_programs import visible
from src.core.security.redaction import redact_secrets
from src.tools.hidden_program import program_not_visible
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
    option: str = ""  # each changed file it can read is named after this option
    codes: Tuple[int, ...] = ()  # the exit codes of a finished look; () when the JSON says it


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
    ScannerSpec("trivy", ("trivy", "fs", "--offline-scan", "--skip-db-update", "--scanners", "vuln", "--format", "json", "."), "manifests", False, False, False, "trivy", needs_db=True),
    ScannerSpec("npm-audit", ("npm", "audit", "--json"), "npm", False, True, True, "npm-audit"),
    ScannerSpec("pip-audit", ("pip-audit", "-f", "json", "--disable-pip", "--no-deps"), "pypi", False, True, True, "pip-audit", option="-r"),
    ScannerSpec("osv-scanner", ("osv-scanner", "--format", "json"), "any-manifest", False, True, True, "osv", option="-L", codes=(0, 1)),
    ScannerSpec("govulncheck", ("govulncheck", "-json", "./..."), "go", False, True, True, "govulncheck"),
)


_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "other": 3}
def _key(finding: Finding) -> Tuple[str, str]:
    """The rule and its words, without numbers: a line that moved or grew is
    the same finding (the ``_key`` of ``new_findings.py``)."""
    return (finding.rule, re.sub(r"\d+", "#", finding.message))


def _place(finding: Finding) -> Tuple[str, str, str]:
    """The same in one file, however the program writes its name."""
    return (os.path.normpath(finding.file).replace("\\", "/"), *_key(finding))


def _added(now: Sequence[Finding], before: Sequence[Finding]) -> List[Finding]:
    """The findings of *now* that *before* does not already hold."""
    # First in the same file, so the one that is shown is the new one; then in
    # any file, so code that moved to another file brings nothing new.
    here = Counter(_place(item) for item in before)
    rest: List[Finding] = []
    for item in now:
        if here[_place(item)] > 0:
            here[_place(item)] -= 1
        else:
            rest.append(item)
    left: Counter = Counter()
    for (_file, *key), count in here.items():
        left[tuple(key)] += count
    new: List[Finding] = []
    for item in rest:
        if left[_key(item)] > 0:
            left[_key(item)] -= 1
        else:
            new.append(item)
    return new


_NPM_FILES = frozenset(
    {"package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}
)
_PYPI_NAMES = frozenset({"pyproject.toml", "requirements.txt", "requirements.in", "Pipfile", "poetry.lock", "uv.lock", "setup.py", "setup.cfg"})
_GO_FILES = frozenset({"go.mod", "go.sum"})
#: The files that osv-scanner reads when they are named; a package.json is none of them.
_LOCK_FILES = frozenset(
    {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "poetry.lock", "uv.lock", "Pipfile.lock", "requirements.txt",
     "go.mod", "Cargo.lock", "Gemfile.lock", "composer.lock", "pom.xml", "gradle.lockfile"}
)
#: Folders that are nobody's manifests: packages, builds and caches.
_NOT_OURS = frozenset({"node_modules", "bin", "obj", "target", "dist", "build", "vendor", "venv", "__pycache__"})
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
        or base in _LOCK_FILES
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
        return _is_manifest(base)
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


def _trivy_folders() -> List[Path]:
    """Where Trivy keeps what it has loaded."""
    folders = [Path.home() / ".cache" / "trivy", Path.home() / ".trivy"]
    for name, more in (("TRIVY_CACHE_DIR", ""), ("LOCALAPPDATA", "trivy")):
        if os.environ.get(name):
            folders.append(Path(os.environ[name]) / more)
    return folders


def _trivy_database_present() -> bool:
    """Whether a Trivy database is already on this computer."""
    for base in _trivy_folders():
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
    if spec.option:
        readable = _REQ.match if spec.option == "-r" else _LOCK_FILES.__contains__
        return [name for name, _before in existing if readable(name.replace("\\", "/").rsplit("/", 1)[-1])]
    if not spec.targets:
        return []
    if spec.files == "rules":
        return [name for name, _before in existing if is_source(name)]
    names = [name for name, _before in existing if _matches(spec.files, name) and is_source(name)]
    if spec.files == "python":
        names = [name for name in names if name.endswith(".py")]
    return names


#: Where the usual programs are told which certificates to trust.
_CERTIFICATES = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_CERT", "NODE_EXTRA_CA_CERTS", "npm_config_cafile")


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
    if spec.option:
        return [*args, *(part for name in targets for part in (spec.option, name))]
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
    cmd[0], shown = visible(cmd[0])
    if spec.needs_db:
        shown += [str(folder) for folder in _trivy_folders() if folder.is_dir()]
    shown += [part for part in spec.command[1:] if os.path.isabs(part)]
    # The certificates of a company: Semgrep does not even start without them.
    shown += [os.environ[name] for name in _CERTIFICATES if os.path.isfile(os.environ.get(name, ""))]
    try:
        done = run_sandboxed(
            cmd,
            cwd=root,
            timeout=max(timeout, 1.0),
            network=spec.network,
            sandbox_expose=shown,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        return "not-finished", f"{spec.name}: not finished within {max(timeout, 1.0):.0f}s", None
    except FileNotFoundError:
        return "not-there", f"{spec.name}: not installed", None
    except (RuntimeError, OSError) as exc:
        return "not-there", f"{spec.name}: not installed ({type(exc).__name__})", None
    if program_not_visible(done):
        return "not-there", f"{spec.name}: not installed, or in a folder that the sandbox does not show", None
    if spec.codes and done.returncode not in spec.codes:
        return "not-readable", f"{spec.name}: it ended with code {done.returncode} before it had looked", None
    parse = PARSERS.get(spec.parse)
    if parse is None:
        return "not-readable", f"{spec.name}: no reader for {spec.parse!r}", None
    try:
        found = parse(done.stdout or "", spec.name)
    except Exception:
        return "not-readable", f"{spec.name}: the answer could not be read", None
    return "ran", "", found


def _write(folder: Path, name: str, text: str) -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _manifests(root: Path, trigger: str) -> Iterator[str]:
    """Every file of the project that *trigger* is for, also those the run did not change."""
    for current, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in _NOT_OURS and not name.startswith(".")]
        for name in names:
            if _matches(trigger, name):
                yield (Path(current) / name).relative_to(root).as_posix()


@contextmanager
def _before(
    spec: ScannerSpec, root: Path, targets: Sequence[str], changed: Dict[str, Optional[str]], config: Optional[Path]
) -> Iterator[Tuple[Optional[Path], List[str], Optional[Path]]]:
    """The files *spec* reads, as they were: ``(folder, targets, rules)``.

    The folder is ``None`` when there was nothing of that kind before: then
    everything is new.  Files that the run did not change are there too, or
    all that is known about them would look new.  Removed when the block ends.
    """
    if spec.files == "go":  # it reads the code, so it needs the whole project
        with project_copy(root) as copy:
            for name, text in changed.items():
                if text is None:
                    (copy / name).unlink(missing_ok=True)
                else:
                    _write(copy, name, text)
            yield (copy if (copy / "go.mod").is_file() else None), [], None
        return
    texts = {name: changed[name] for name in targets if changed.get(name) is not None}
    if not (spec.targets or spec.option):
        texts = {name: text for name, text in changed.items() if text is not None and _matches(spec.files, name)}
        for name in _manifests(root, spec.files):
            if name not in changed:
                texts[name] = (root / name).read_text(encoding="utf-8", errors="replace")
    if not texts:
        yield None, [], None
        return
    folder = Path(tempfile.mkdtemp(prefix="scanners-before-"))
    try:
        for name, text in texts.items():
            _write(folder, name, str(text))
        named = [name for name in targets if name in texts]
        yield folder, named, _copy_rules(config, folder) if config is not None else None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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
    skipped: List[str] = []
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
        if not targets and (spec.targets or spec.option):
            if spec.option:
                skipped.append(f"{spec.name}: the changed files are none that it can read")
            continue  # nothing of its kind changed
        applicable.append((spec, targets, config))
    if not applicable and skipped:
        return ScannerReport("not_checked", unchecked=tuple(skipped), reason="; ".join(skipped))
    if not applicable:
        return ScannerReport("idle", reason="no installed scanner applies to this change")

    start = time.monotonic()
    deadline = start + total_s
    all_new: List[Finding] = []
    all_old = 0
    unchecked: List[str] = list(skipped)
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
        try:
            with _before(spec, root, targets, changed_map, config) as (folder, base_targets, base_config):
                if folder is None:
                    all_new += now  # there was nothing of that kind before
                    continue
                left = deadline - time.monotonic()
                b_status, then = "not-finished", None
                if left > 0:
                    b_status, _why, then = _run_one(spec, folder, base_targets, left, base_config)
        except (CopyError, OSError):
            b_status, then = "not-readable", None
        if b_status != "ran" or then is None:
            # Nobody knows which of them are new, so nobody is asked about them.
            if now:
                unchecked.append(f"{spec.name}: {len(now)} finding(s) could not be compared with the project before the change")
            continue
        new = _added(now, then)
        all_new += new
        all_old += len(now) - len(new)

    asked = [finding for finding in all_new if finding.severity in ("high", "medium")]
    asked = list({(item.scanner, item.rule, item.file, item.line): item for item in asked}.values())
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


def _copy_rules(config: Path, folder: Path) -> Path:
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
    """What the scan read: the changed files, before and now, and the setting."""
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    digest = hashlib.sha256(_configured_mode(root).encode("utf-8"))
    for name, before in files_of_the_run(orchestrator):
        digest.update(name.encode("utf-8"))
        digest.update((before or "").encode("utf-8", "replace"))
        if (root / name).is_file():
            digest.update((root / name).read_bytes())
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
