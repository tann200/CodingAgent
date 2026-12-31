"""Deterministic workspace security scanner (secrets, Python AST & polyglot SAST, deps).

Single authoritative static-security engine shared by:
- ``security_scan`` agent tool (``src/tools/security_tools.py``)
- Post-edit verification gate (``verification_node.py``)
- ``codingagent security`` CLI subcommand (``src/cli/security_cmd.py``)
- Textual TUI ``/security`` slash command (through ``BridgeUiServicesMixin``)

Security invariants:
- Strictly workspace-confined via ``safe_resolve``; never follows escaping symlinks.
- Never echoes raw secret values — every finding snippet passes through
  ``redact_secrets()`` and secret hits only report rule ID, line, CWE, and category.
- Zero external dependencies required; optional ``ruff --select S`` enrichment runs
  through ``verification_tools._run_subprocess`` (never raw ``subprocess``).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from src.core.security.asset_types import ASSET_SIGNATURES, is_asset
from src.core.security.finding_baseline import (
    baseline_counts_for_text,
    line_text,
    normalize_rel_key,
)
from src.core.security.redaction import (
    _PRIVATE_KEY_PATTERNS,
    _PROVIDER_SECRET_PATTERNS,
    is_secret_path,
    redact_secrets,
)
from src.tools._path_utils import safe_resolve

SEVERITY_ORDER: Dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}

_SKIP_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    ".codingAgent",
    ".codingagent",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
})

_MAX_FILE_BYTES = 1_048_576  # 1 MiB per file
_MAX_FILES_SCANNED = 500
_MAX_FINDINGS = 200
SCAN_EXCLUSIONS = ("asset", "directory", "confirmed_deletion")
SCAN_GAPS = ("file_limit", "invalid_path", "out_of_scope", "protected", "missing", "oversized",
             "unsupported", "non_text", "unreadable", "invalid_python")

_PLACEHOLDER_RE = re.compile(
    r"(?i)^(?:test|example|sample|dummy|fake|placeholder|changeme|your[_-]|xxx+|redacted|none|null|<.*>|\$\{.*\}|\$[A-Z0-9_]+)$"
)
_HARDCODED_ASSIGN_RE = re.compile(
    r"""(?i)\b([a-z_][a-z0-9_]*(?:password|passwd|secret|api_key|apikey|auth_token|access_token|private_key))\b\s*[:=]\s*(['"])([^\2\r\n]{10,120})\2"""
)

# Polyglot line-level SAST rules (extensions, rule_id, severity, cwe, pattern, title, remediation)
_POLYGLOT_RULES: Tuple[Tuple[frozenset[str], str, str, str, re.Pattern[str], str, str], ...] = (
    (
        frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}),
        "SEC-JS-001",
        "high",
        "CWE-79",
        re.compile(r"\bdangerouslySetInnerHTML\b|\.innerHTML\s*="),
        "Unsanitized HTML injection sink (DOM XSS)",
        "Render text content safely or sanitize HTML with a vetted library (e.g. DOMPurify).",
    ),
    (
        frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}),
        "SEC-JS-002",
        "critical",
        "CWE-78",
        re.compile(r"\b(?:exec|execSync)\s*\(\s*(?:`[^`]*\$\{|['\"][^'\"]*['\"]\s*\+)"),
        "Dynamic shell command interpolation in child_process.exec",
        "Use execFile/spawn with an explicit argument array and shell: false.",
    ),
    (
        frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}),
        "SEC-JS-003",
        "high",
        "CWE-95",
        re.compile(r"\b(?:eval\s*\(|new\s+Function\s*\()"),
        "Dynamic code execution via eval() or new Function()",
        "Replace dynamic code evaluation with static dispatch or JSON parsing.",
    ),
    (
        frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}),
        "SEC-JS-004",
        "high",
        "CWE-295",
        re.compile(r"\brejectUnauthorized\s*:\s*false\b"),
        "TLS certificate verification disabled (rejectUnauthorized: false)",
        "Enable certificate validation and configure trusted CA certificates instead.",
    ),
    (
        frozenset({".go"}),
        "SEC-GO-001",
        "high",
        "CWE-295",
        re.compile(r"\bInsecureSkipVerify\s*:\s*true\b"),
        "TLS certificate verification disabled (InsecureSkipVerify: true)",
        "Remove InsecureSkipVerify or restrict to explicit local test harnesses.",
    ),
    (
        frozenset({".rs"}),
        "SEC-RS-001",
        "low",
        "CWE-119",
        re.compile(r"\bunsafe\s*\{"),
        "Rust unsafe block requires manual memory-safety review",
        "Document SAFETY invariants above the unsafe block or replace with safe abstractions.",
    ),
)

_INSECURE_HTTP_DEP_RE = re.compile(r"http://(?!127\.0\.0\.1|localhost\b|\[::1\])[^\s'\"<>]+", re.I)


@dataclass(frozen=True)
class SecurityFinding:
    rule_id: str
    category: str  # "secrets" | "sast" | "deps"
    severity: str  # "critical" | "high" | "medium" | "low"
    cwe: str
    file: str
    line: int
    title: str
    remediation: str
    snippet: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["snippet"] = redact_secrets(str(d.get("snippet") or ""))[:180]
        return d


def _is_test_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    parts = [p for p in norm.split("/") if p]
    if any(p in ("tests", "test", "__tests__", "fixtures") for p in parts):
        return True
    name = parts[-1] if parts else ""
    return name.startswith("test_") or name.endswith(("_test.py", ".test.ts", ".test.js", ".spec.ts", ".spec.js"))


def _read_text_safe(path: Path) -> Optional[str]:
    try:
        st = path.stat()
        if not path.is_file() or st.st_size > _MAX_FILE_BYTES:
            return None
        raw = path.read_bytes()
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return None


def _iter_workspace_files(target: Path, root: Path, *, max_files: int = _MAX_FILES_SCANNED) -> List[Path]:
    if target.is_file():
        return [target]
    files: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            try:
                if fpath.is_symlink():
                    resolved = fpath.resolve()
                    if not resolved.is_relative_to(root):
                        continue
            except OSError:
                continue
            files.append(fpath)
            if len(files) >= max_files:
                return files
    return files


def _scan_secrets_in_text(text: str, rel_path: str) -> List[SecurityFinding]:
    findings: List[SecurityFinding] = []
    # Private key blocks (critical)
    for pat, label in _PRIVATE_KEY_PATTERNS:
        m = pat.search(text)
        if m:
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append(
                SecurityFinding(
                    rule_id="SEC-SECRET-001",
                    category="secrets",
                    severity="critical",
                    cwe="CWE-798",
                    file=rel_path,
                    line=line_no,
                    title=f"Committed private key detected ({label})",
                    remediation="Remove the private key immediately, rotate the keypair, and load credentials from an external secret store.",
                    snippet="[REDACTED PRIVATE KEY]",
                )
            )
            break

    # Provider token prefixes line-by-line (never echo matched secret value)
    is_test = _is_test_path(rel_path)
    for idx, line in enumerate(text.splitlines(), start=1):
        for pat, label in _PROVIDER_SECRET_PATTERNS:
            if pat.search(line):
                findings.append(
                    SecurityFinding(
                        rule_id="SEC-SECRET-002",
                        category="secrets",
                        severity="critical",
                        cwe="CWE-798",
                        file=rel_path,
                        line=idx,
                        title=f"Hardcoded provider credential detected ({label})",
                        remediation="Revoke/rotate the credential and inject it via environment variable or secrets manager.",
                        snippet=redact_secrets(line.strip())[:140],
                    )
                )
                break
        else:
            if not is_test:
                m = _HARDCODED_ASSIGN_RE.search(line)
                if m:
                    val = m.group(3).strip()
                    if not _PLACEHOLDER_RE.match(val) and "os.getenv" not in line and "environ" not in line:
                        findings.append(
                            SecurityFinding(
                                rule_id="SEC-SECRET-003",
                                category="secrets",
                                severity="high",
                                cwe="CWE-798",
                                file=rel_path,
                                line=idx,
                                title=f"Potential hardcoded secret assignment ({m.group(1)})",
                                remediation="Load secrets from environment variables or a secure vault rather than string literals.",
                                snippet=f"{m.group(1)} = [REDACTED]",
                            )
                        )
    return findings


def _call_dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _kw_value(call: ast.Call, name: str) -> Optional[ast.AST]:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _is_dynamic_sql_arg(arg: ast.AST) -> bool:
    if isinstance(arg, ast.JoinedStr):
        return True
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Mod, ast.Add)):
        return True
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format":
        return True
    return False


def _scan_python_ast(text: str, rel_path: str, *, require_parse: bool = False) -> List[SecurityFinding]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        if require_parse:
            raise
        return []

    lines = text.splitlines()
    findings: List[SecurityFinding] = []

    def _snip(lineno: int) -> str:
        return lines[lineno - 1].strip()[:140] if 1 <= lineno <= len(lines) else ""

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = _call_dotted_name(node.func)
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else dotted
        ln = getattr(node, "lineno", 1)

        if dotted in ("os.system", "os.popen"):
            findings.append(SecurityFinding(
                "SEC-PY-001", "sast", "critical", "CWE-78", rel_path, ln,
                f"OS shell execution via {dotted}()",
                "Use subprocess.run([...], shell=False) with an explicit argument list.",
                _snip(ln),
            ))
        elif dotted in ("subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_output", "subprocess.check_call"):
            shell_kw = _kw_value(node, "shell")
            if isinstance(shell_kw, ast.Constant) and shell_kw.value is True:
                findings.append(SecurityFinding(
                    "SEC-PY-001", "sast", "critical", "CWE-78", rel_path, ln,
                    f"{dotted}(..., shell=True) enables command injection",
                    "Pass an argv list with shell=False.",
                    _snip(ln),
                ))
        elif dotted in ("eval", "exec"):
            findings.append(SecurityFinding(
                "SEC-PY-002", "sast", "high", "CWE-94", rel_path, ln,
                f"Dynamic code execution via {dotted}()",
                "Use ast.literal_eval() for data parsing or explicit dispatch tables.",
                _snip(ln),
            ))
        elif dotted in ("pickle.loads", "pickle.load", "marshal.loads", "shelve.open"):
            findings.append(SecurityFinding(
                "SEC-PY-003", "sast", "high", "CWE-502", rel_path, ln,
                f"Unsafe deserialization via {dotted}()",
                "Use JSON or a schema-validated format instead of pickle/marshal for untrusted data.",
                _snip(ln),
            ))
        elif dotted == "yaml.load":
            loader = _kw_value(node, "Loader")
            loader_name = _call_dotted_name(loader) if loader is not None else ""
            if not any(safe in loader_name for safe in ("SafeLoader", "CSafeLoader", "BaseLoader")):
                findings.append(SecurityFinding(
                    "SEC-PY-004", "sast", "high", "CWE-502", rel_path, ln,
                    "Unsafe yaml.load() without SafeLoader",
                    "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.",
                    _snip(ln),
                ))
        elif attr in ("execute", "executemany") and node.args and _is_dynamic_sql_arg(node.args[0]):
            findings.append(SecurityFinding(
                "SEC-PY-005", "sast", "high", "CWE-89", rel_path, ln,
                f"Dynamic SQL construction in .{attr}()",
                "Use parameterized queries with placeholders (?, %s, :name) instead of string formatting.",
                _snip(ln),
            ))
        elif dotted in (
            "requests.get", "requests.post", "requests.put", "requests.delete", "requests.request",
            "httpx.get", "httpx.post", "httpx.request", "httpx.Client", "httpx.AsyncClient",
        ):
            verify_kw = _kw_value(node, "verify")
            if isinstance(verify_kw, ast.Constant) and verify_kw.value is False:
                findings.append(SecurityFinding(
                    "SEC-PY-006", "sast", "high", "CWE-295", rel_path, ln,
                    f"TLS verification disabled ({dotted}(..., verify=False))",
                    "Remove verify=False and supply a valid CA bundle if needed.",
                    _snip(ln),
                ))
        elif dotted == "ssl._create_unverified_context":
            findings.append(SecurityFinding(
                "SEC-PY-006", "sast", "high", "CWE-295", rel_path, ln,
                "Unverified SSL context creation",
                "Use ssl.create_default_context() with certificate verification enabled.",
                _snip(ln),
            ))
        elif dotted == "tempfile.mktemp":
            findings.append(SecurityFinding(
                "SEC-PY-007", "sast", "medium", "CWE-377", rel_path, ln,
                "Insecure temporary file creation via tempfile.mktemp()",
                "Use tempfile.NamedTemporaryFile or tempfile.mkstemp() instead.",
                _snip(ln),
            ))
        elif attr == "extractall" and _kw_value(node, "filter") is None:
            findings.append(SecurityFinding(
                "SEC-PY-008", "sast", "medium", "CWE-22", rel_path, ln,
                "Archive extractall() without path-traversal filter",
                "Pass filter='data' (tarfile) or validate every member path stays inside target dir.",
                _snip(ln),
            ))
        elif dotted in ("hashlib.md5", "hashlib.sha1"):
            ufs = _kw_value(node, "usedforsecurity")
            if not (isinstance(ufs, ast.Constant) and ufs.value is False):
                findings.append(SecurityFinding(
                    "SEC-PY-009", "sast", "medium", "CWE-327", rel_path, ln,
                    f"Weak hash algorithm ({dotted})",
                    "Use hashlib.sha256/blake2b for security, or pass usedforsecurity=False for non-crypto checksums.",
                    _snip(ln),
                ))
        elif dotted in ("xml.etree.ElementTree.parse", "xml.etree.ElementTree.fromstring", "xml.dom.minidom.parseString"):
            findings.append(SecurityFinding(
                "SEC-PY-010", "sast", "medium", "CWE-611", rel_path, ln,
                f"XML parser {dotted} may be vulnerable to XML/XXE bombs",
                "Use defusedxml when parsing untrusted XML inputs.",
                _snip(ln),
            ))
    return findings


def _scan_polyglot_sast(text: str, rel_path: str, suffix: str) -> List[SecurityFinding]:
    findings: List[SecurityFinding] = []
    applicable = [r for r in _POLYGLOT_RULES if suffix in r[0]]
    if not applicable:
        return findings
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith(("//", "/*", "*", "#")):
            continue
        for _exts, rule_id, sev, cwe, pat, title, rem in applicable:
            if pat.search(line):
                findings.append(SecurityFinding(rule_id, "sast", sev, cwe, rel_path, idx, title, rem, stripped[:140]))
    return findings


def _scan_dependencies(root: Path) -> List[SecurityFinding]:
    findings: List[SecurityFinding] = []
    for req_file in sorted(root.glob("requirements*.txt")):
        text = _read_text_safe(req_file)
        if not text:
            continue
        rel = str(req_file.relative_to(root))
        for idx, line in enumerate(text.splitlines(), start=1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if _INSECURE_HTTP_DEP_RE.search(s):
                findings.append(SecurityFinding(
                    "SEC-DEP-001", "deps", "high", "CWE-494", rel, idx,
                    "Insecure HTTP dependency or index URL",
                    "Use HTTPS with hash/version pinning for package indices and dependencies.",
                    s[:140],
                ))
    pkg_json = root / "package.json"
    if pkg_json.is_file():
        text = _read_text_safe(pkg_json)
        if text:
            try:
                doc = json.loads(text)
                for sec in ("dependencies", "devDependencies"):
                    deps = doc.get(sec) or {}
                    if isinstance(deps, dict):
                        for name, ver in deps.items():
                            v = str(ver or "").strip()
                            if v in ("*", "latest") or _INSECURE_HTTP_DEP_RE.search(v):
                                sev = "high" if v.startswith("http://") else "medium"
                                findings.append(SecurityFinding(
                                    "SEC-DEP-002", "deps", sev, "CWE-1104", "package.json", 1,
                                    f"Unpinned or insecure npm dependency {name!r}: {v!r}",
                                    "Pin dependency versions using semver bounds and lockfile integrity hashes.",
                                    f"{name}: {v}",
                                ))
            except json.JSONDecodeError:
                pass
    return findings


def _run_optional_ruff_bandit(py_files: Sequence[str], root: Path) -> Tuple[List[SecurityFinding], bool]:
    if not py_files or not shutil.which("ruff"):
        return [], False
    try:
        from src.tools import verification_tools

        cmd = ["ruff", "check", "--select", "S", "--output-format", "json", *list(py_files[:50])]
        proc = verification_tools._run_subprocess(
            cmd, cwd=str(root), capture_output=True, text=True, check=False, timeout=30
        )
        raw = (proc.stdout or "").strip()
        if not raw.startswith("["):
            return [], True
        items = json.loads(raw)
        out: List[SecurityFinding] = []
        for item in items[:50]:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "S")
            if code == "S101":  # assert is expected in pytest / defensive checks
                continue
            fpath = str(item.get("filename") or "")
            try:
                rel = str(Path(fpath).resolve().relative_to(root))
            except Exception:
                rel = fpath
            loc = item.get("location") or {}
            ln = int(loc.get("row", 1) or 1)
            msg = str(item.get("message") or "Security lint violation")
            sev = "high" if code in ("S102", "S301", "S307", "S501", "S506", "S602", "S608") else "medium"
            out.append(SecurityFinding(
                f"RUFF-{code}", "sast", sev, "CWE-707", rel, ln, msg,
                f"Resolve Ruff security rule {code}.",
                "",
            ))
        return out, True
    except Exception:
        return [], False


def _git_changed_files(root: Path) -> List[Path]:
    try:
        from src.tools import verification_tools

        changed: set[Path] = set()
        for cmd in (
            ["git", "diff", "--name-only", "HEAD"],
            ["git", "diff", "--cached", "--name-only"],
            ["git", "ls-files", "--others", "--exclude-standard"],
        ):
            proc = verification_tools._run_subprocess(
                cmd, cwd=str(root), capture_output=True, text=True, check=False, timeout=10
            )
            if proc.returncode == 0:
                for line in (proc.stdout or "").splitlines():
                    rel = line.strip()
                    if not rel:
                        continue
                    try:
                        resolved = safe_resolve(rel, root)
                        if resolved.is_file():
                            changed.add(resolved)
                    except Exception:
                        continue
        return sorted(changed)
    except Exception:
        return []


def run_security_scan(
    *,
    workdir: str | Path,
    action: str = "all",
    path: str = ".",
    include_external: bool = False,
) -> Dict[str, Any]:
    """Execute deterministic security scanning inside *workdir*."""
    root = Path(workdir).resolve()
    act = (action or "all").strip().lower()
    if act not in ("all", "secrets", "sast", "deps", "diff"):
        return {"status": "error", "error": f"Unknown action {action!r}. Expected one of: all, secrets, sast, deps, diff."}

    try:
        target = safe_resolve(path or ".", root)
    except Exception as exc:
        return {"status": "error", "error": f"Path outside workspace or invalid: {exc}"}

    if act == "diff":
        changed = _git_changed_files(root)
        files = [f for f in changed if f == target or f.is_relative_to(target)] if target != root else changed
    elif act == "deps":
        files = []
    else:
        files = _iter_workspace_files(target, root)

    scanners: List[str] = []
    findings: List[SecurityFinding] = []
    run_secrets = act in ("all", "secrets", "diff")
    run_sast = act in ("all", "sast", "diff")
    run_deps = act in ("all", "deps")

    if run_secrets:
        scanners.append("builtin_secrets")
    if run_sast:
        scanners.append("builtin_sast")
    if run_deps:
        scanners.append("builtin_deps")

    py_for_ruff: List[str] = []
    scanned_count = 0
    for fpath in files:
        if is_secret_path(fpath):
            continue
        text = _read_text_safe(fpath)
        if text is None:
            continue
        scanned_count += 1
        try:
            rel = str(fpath.resolve().relative_to(root))
        except Exception:
            rel = fpath.name
        if run_secrets:
            findings.extend(_scan_secrets_in_text(text, rel))
        if run_sast:
            suf = fpath.suffix.lower()
            if suf == ".py":
                findings.extend(_scan_python_ast(text, rel))
                py_for_ruff.append(str(fpath))
            else:
                findings.extend(_scan_polyglot_sast(text, rel, suf))
        if len(findings) >= _MAX_FINDINGS:
            break

    if run_deps:
        findings.extend(_scan_dependencies(root))

    if include_external and run_sast and py_for_ruff:
        ruff_findings, ran = _run_optional_ruff_bandit(py_for_ruff, root)
        if ran:
            scanners.append("ruff_bandit")
            findings.extend(ruff_findings)

    # Deduplicate and rank by severity descending
    seen: set[Tuple[str, str, int, str]] = set()
    unique: List[SecurityFinding] = []
    for f in findings:
        key = (f.rule_id, f.file, f.line, f.title)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    unique.sort(key=lambda f: (-SEVERITY_ORDER.get(f.severity, 0), f.file, f.line, f.rule_id))
    truncated = len(unique) > _MAX_FINDINGS
    unique = unique[:_MAX_FINDINGS]

    counts = {sev: sum(1 for f in unique if f.severity == sev) for sev in ("critical", "high", "medium", "low")}
    return {
        "status": "ok",
        "action": act,
        "files_scanned": scanned_count,
        "scanners_used": scanners,
        "counts": counts,
        "total_findings": len(unique),
        "truncated": truncated,
        "findings": [f.to_dict() for f in unique],
    }


def _read_verification_text(path: Path) -> tuple[str | None, str]:
    try:
        metadata = path.stat()
        if stat.S_ISDIR(metadata.st_mode):
            return None, "directory"
        if not stat.S_ISREG(metadata.st_mode):
            return None, "unsupported"
        signatures = ASSET_SIGNATURES.get(path.suffix.lower())
        if metadata.st_size > _MAX_FILE_BYTES and signatures is None:
            return None, "oversized"
        with path.open("rb") as stream:
            prefix = stream.read(8)
            if signatures and prefix.startswith(signatures) and is_asset(prefix + stream.read(65_536), path.suffix.lower()):
                return None, "asset"
            stream.seek(len(prefix))
            if metadata.st_size > _MAX_FILE_BYTES:
                return None, "oversized"
            raw = prefix + stream.read(_MAX_FILE_BYTES + 1 - len(prefix))
        if len(raw) > _MAX_FILE_BYTES:
            return None, "oversized"
        if b"\x00" in raw:
            return None, "non_text"
        return raw.decode("utf-8"), ""
    except UnicodeError:
        return None, "non_text"
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "unreadable"


def scan_files_for_verification(
    file_paths: Iterable[str],
    workdir: Path,
    *,
    confirmed_deletions: Iterable[str] = (),
    require_complete: bool = False,
    preimages: Optional[Dict[str, Optional[str]]] = None,
) -> Dict[str, Any]:
    """Scan eligible changed files and account for exclusions and coverage gaps.

    FA26-13: ``preimages`` maps normalized rel paths to the pre-edit
    content from the step journal.  A SAST finding whose (rule, line
    content) already occurred in that content counts as old -- reported
    but not blocking (a second identical copy is new).  Secrets always
    block; a file without usable baseline content blocks everything.
    """
    root = workdir.resolve()
    # FA26-5: audited delete_file paths (resolved, as post_hooks records
    # them).  A vanished file NOT in this set (or under one of them) still
    # lands in gaps["missing"].  Q10(1)/D11: delete_file on a folder audits
    # the folder only; its files count as confirmed deletions while it is gone.
    deleted_paths: set[Path] = set()
    for raw_del in confirmed_deletions:
        if not raw_del:
            continue
        try:
            deleted_paths.add((root / str(raw_del)).resolve())
        except (OSError, RuntimeError, ValueError):
            continue
    findings: List[SecurityFinding] = []
    blocking: List[SecurityFinding] = []
    old_findings: List[SecurityFinding] = []  # FA26-13: reported, never block
    excluded: Counter[str] = Counter()
    gaps: Counter[str] = Counter()
    seen: set[Path] = set()
    checked = 0

    targets = sorted(set(file_paths))
    if len(targets) > _MAX_FILES_SCANNED:
        gaps["file_limit"] = len(targets) - _MAX_FILES_SCANNED
    for raw in targets[:_MAX_FILES_SCANNED]:
        try:
            resolved = (root / raw).resolve()
        except (OSError, RuntimeError, ValueError):
            gaps["invalid_path"] += 1
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if not resolved.is_relative_to(root):
            gaps["out_of_scope"] += 1
            continue
        if is_secret_path(resolved):
            gaps["protected"] += 1
            continue
        text, reason = _read_verification_text(resolved)
        if text is None:
            if reason == "missing" and any(
                not d.exists() and resolved.is_relative_to(d) for d in deleted_paths
            ):
                excluded["confirmed_deletion"] += 1
            else:
                (excluded if reason in SCAN_EXCLUSIONS else gaps)[reason] += 1
            continue
        rel = str(resolved.relative_to(root))
        is_test = _is_test_path(rel)
        # FA26-13: baseline counts from the pre-edit content (secrets always block).
        baseline_counts = None
        if preimages is not None:
            base_text = preimages.get(normalize_rel_key(rel))
            if base_text is not None:
                baseline_counts = baseline_counts_for_text(base_text, rel, resolved.suffix.lower())

        sec_hits = _scan_secrets_in_text(text, rel)
        try:
            sast_hits = (
                _scan_python_ast(text, rel, require_parse=True)
                if resolved.suffix.lower() == ".py"
                else _scan_polyglot_sast(text, rel, resolved.suffix.lower())
            )
            checked += 1
        except SyntaxError:
            gaps["invalid_python"] += 1
            sast_hits = []
        for hit in sec_hits:
            findings.append(hit)
            if hit.severity == "critical":
                blocking.append(hit)
        for hit in sast_hits:
            findings.append(hit)
            if is_test or hit.severity not in ("critical", "high"):
                continue
            if baseline_counts is not None:
                key = (hit.rule_id, line_text(text, hit.line))
                if baseline_counts[key] > 0:
                    # Consume the count: a second identical copy is new.
                    baseline_counts[key] -= 1
                    old_findings.append(hit)
                    continue
            blocking.append(hit)

    out: Dict[str, Any] = {
        "status": "fail" if blocking else "ok" if checked else "skipped",
        "checked_files": checked,
        "blocking_count": len(blocking),
        "total_findings": len(findings),
        "findings": [f.to_dict() for f in (blocking or findings)[:20]],
        "baseline_old_count": len(old_findings),
        "baseline_old_findings": [f.to_dict() for f in old_findings[:20]],
        "excluded": dict(excluded),
        "unverified": dict(gaps),
    }
    if blocking:
        summary_lines = [
            f"[{f.severity.upper()}] {f.rule_id} {f.file}:{f.line} — {f.title} ({f.remediation})"
            for f in blocking[:8]
        ]
        out["error"] = (
            f"{len(blocking)} blocking security finding(s):\n"
            + "\n".join(summary_lines)
        )
    elif gaps:
        out["status"] = "error" if require_complete else "incomplete"
        out["error"] = "Security scan incomplete: " + ", ".join(
            f"{reason}={count}" for reason, count in sorted(gaps.items())
        )
    return out


__all__ = [
    "SEVERITY_ORDER",
    "SecurityFinding",
    "run_security_scan",
    "scan_files_for_verification",
]
