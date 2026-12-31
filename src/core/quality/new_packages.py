"""New packages in a change, looked at without network (N5, first half of S6).

Models invent names of packages, and people publish harmful ones under such
names.  A pure function lists the packages a change added to a manifest;
then each new one is looked at: one letter from a well-known name, a missing
or floating version, an address, an install script, or a second package for a
purpose the project already has one for.  No network, ever.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import tomllib

@dataclass(frozen=True)
class Added:
    """A package the change added to a manifest."""

    name: str  # the package name as written, extras stripped
    ecosystem: str  # npm, pypi, nuget, maven, crates or go
    spec: str  # the version spec as written, "" when there is none
    file: str  # the manifest the package was added to


# --- which file is a manifest, and for which ecosystem ---

_LOCK = re.compile(
    r"(?i)(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock"
    r"|bun\.lockb?|[^/]+\.lock|go\.sum|poetry\.lock|uv\.lock|pipfile\.lock|gemfile\.lock)$"
)


def ecosystem_of(name: str) -> Optional[str]:
    """The ecosystem of a manifest file, or ``None`` when it is not one.

    A lock file alone is no new package, so lock files are not manifests.
    """
    clean = name.replace("\\", "/")
    if _LOCK.search(clean):
        return None
    base = clean.rsplit("/", 1)[-1]
    if base == "package.json":
        return "npm"
    if re.match(r"(?i)^requirements[^/]*\.txt$", base):
        return "pypi"
    if base == "pyproject.toml":
        return "pypi"
    if base == "pom.xml":
        return "maven"
    if base in ("build.gradle", "build.gradle.kts"):
        return "maven"
    if base.endswith(".csproj"):
        return "nuget"
    if base == "go.mod":
        return "go"
    if base == "Cargo.toml":
        return "crates"
    return None


# --- parsing one manifest into (name, spec) pairs; None: cannot be read ---


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _has_dtd(text: str) -> bool:
    """A ``<!DOCTYPE`` or ``<!ENTITY``: the XML attacks are in those, so the
    file is refused before it is parsed, the way report_files does it."""
    lowered = text.lower()
    return "<!doctype" in lowered or "<!entity" in lowered


def _npm_packages(text: str) -> Optional[List[Tuple[str, str]]]:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    found: List[Tuple[str, str]] = []
    for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        deps = data.get(section)
        if isinstance(deps, dict):
            for name, spec in deps.items():
                found.append((str(name), str(spec) if isinstance(spec, (str, int, float)) else ""))
    return found


_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_REQ_OPS = ("===", "==", ">=", "<=", "~=", "!=", ">", "<", "@")
_ADDRESS_START = ("git+", "git://", "http://", "https://", "file:")


def _req_name(text: str) -> str:
    match = _REQ_NAME.match(text)
    return match.group(1) if match else text.strip()


def _name_and_spec(text: str) -> Tuple[str, str]:
    """One PEP 508 requirement as ``(name, spec-as-written)``."""
    if " @ " in text:
        name, _, spec = text.partition(" @ ")
        return _req_name(name), spec.strip()
    for op in _REQ_OPS:
        idx = text.find(op)
        if idx > 0:
            return _req_name(text[:idx]), text[idx:].strip()
    return _req_name(text), ""


def _requirements_packages(text: str) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []
    for raw_line in text.splitlines():
        line = re.split(r"\s+#", raw_line, maxsplit=1)[0].strip()  # an inline comment
        if not line or line.startswith(("#", "-", "[")):
            continue  # a comment, an option (-r, -c, -e), a section header
        line = line.split(";", 1)[0].strip()  # an environment marker
        if not line or line.startswith(_ADDRESS_START):
            continue  # a bare address is not a package name
        found.append(_name_and_spec(line))
    return found


def _pyproject_packages(text: str) -> Optional[List[Tuple[str, str]]]:
    try:
        data = tomllib.loads(text)
    except (ValueError, tomllib.TOMLDecodeError):
        return None
    found: List[Tuple[str, str]] = []

    def _add(items: Any) -> None:
        if isinstance(items, list):
            for item in items:
                if isinstance(item, str):
                    found.append(_name_and_spec(item))

    raw_project = data.get("project")
    project = raw_project if isinstance(raw_project, dict) else {}
    raw_deps = project.get("dependencies")
    if isinstance(raw_deps, dict):
        # the table form ([project.dependencies] name = "spec"), which this
        # repository used once; a changed version is not a new package
        for name, spec in raw_deps.items():
            found.append((str(name), str(spec) if isinstance(spec, str) else ""))
    else:
        _add(raw_deps)
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for items in optional.values():
            _add(items)
    groups = data.get("dependency-groups")
    if isinstance(groups, dict):
        for items in groups.values():
            _add(items)
    raw_build = data.get("build-system")
    build = raw_build if isinstance(raw_build, dict) else {}
    _add(build.get("requires"))
    raw_tool = data.get("tool")
    tool = raw_tool if isinstance(raw_tool, dict) else {}
    raw_poetry = tool.get("poetry")
    poetry = raw_poetry if isinstance(raw_poetry, dict) else {}
    deps = poetry.get("dependencies")
    if isinstance(deps, dict):
        for name, spec in deps.items():
            if str(name).lower() == "python":
                continue  # the interpreter, not a package
            if isinstance(spec, str):
                found.append((str(name), spec))
            elif isinstance(spec, dict):
                found.append((str(name), str(spec.get("version", ""))))
    return found


def _pom_packages(text: str) -> Optional[List[Tuple[str, str]]]:
    if _has_dtd(text):
        return None
    try:
        root = ET.fromstring(text)  # noqa: S314 -- DOCTYPE/ENTITY refused above; defusedxml would be a new package
    except ET.ParseError:
        return None
    parents = {child: parent for parent in root.iter() for child in parent}
    found: List[Tuple[str, str]] = []
    for element in root.iter():
        if _local(element.tag) != "dependency":
            continue
        node: Any = element
        managed = False
        while node is not None:
            if _local(node.tag) == "dependencyManagement":
                managed = True  # a version pin, not a package the build uses
                break
            node = parents.get(node)
        if managed:
            continue
        group = artifact = version = ""
        for child in element:
            name = _local(child.tag)
            if name == "groupId":
                group = (child.text or "").strip()
            elif name == "artifactId":
                artifact = (child.text or "").strip()
            elif name == "version":
                version = (child.text or "").strip()
        if artifact:
            found.append((f"{group}:{artifact}" if group else artifact, version))
    return found


_GRADLE_CONF = re.compile(
    r"\b(?:api|implementation|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly"
    r"|androidTestImplementation|debugImplementation|releaseImplementation|classpath"
    r"|kapt|ksp|annotationProcessor)\s*\(?\s*(['\"])([^'\"]+)\1"
)
_GRADLE_SKIP = ("libs.", "project", "file", ":")


def _gradle_packages(text: str) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []
    for match in _GRADLE_CONF.finditer(text):
        coord = match.group(2)
        if not coord or coord.startswith(_GRADLE_SKIP):
            continue
        parts = coord.split(":")
        if len(parts) >= 3:
            found.append((f"{parts[0]}:{parts[1]}", parts[2]))
        elif len(parts) == 2:
            found.append((f"{parts[0]}:{parts[1]}", ""))
    return found


def _csproj_packages(text: str) -> Optional[List[Tuple[str, str]]]:
    if _has_dtd(text):
        return None
    try:
        root = ET.fromstring(text)  # noqa: S314 -- DOCTYPE/ENTITY refused above; defusedxml would be a new package
    except ET.ParseError:
        return None
    found: List[Tuple[str, str]] = []
    for element in root.iter():
        if _local(element.tag) != "PackageReference":
            continue
        include = (element.get("Include") or "").strip()
        if not include or include.startswith("$("):
            continue  # an MSBuild property, not a name
        version = (element.get("Version") or element.get("VersionOverride") or "").strip()
        found.append((include, version))
    return found


_GO_BLOCK = re.compile(r"\brequire\s*\(([^)]*)\)", re.DOTALL)
_GO_LINE = re.compile(r"^\s*require\s+(\S+)\s+(\S+)", re.MULTILINE)


def _go_packages(text: str) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []
    for block in _GO_BLOCK.finditer(text):
        for line in block.group(1).splitlines():
            line = line.split("//", 1)[0].strip()  # // indirect and the like
            parts = line.split()
            if len(parts) >= 2:
                found.append((parts[0], parts[1]))
    found.extend((match.group(1), match.group(2)) for match in _GO_LINE.finditer(text))
    return found


def _cargo_spec(spec: Any) -> str:
    if isinstance(spec, str):
        return spec
    if isinstance(spec, dict):
        if isinstance(spec.get("git"), str):
            return f"git:{spec['git']}"
        if isinstance(spec.get("path"), str):
            return f"file:{spec['path']}"
        return str(spec.get("version", ""))
    return ""


def _cargo_packages(text: str) -> Optional[List[Tuple[str, str]]]:
    try:
        data = tomllib.loads(text)
    except (ValueError, tomllib.TOMLDecodeError):
        return None
    found: List[Tuple[str, str]] = []
    for section in ("dependencies", "dev-dependencies", "build-dependencies"):
        deps = data.get(section)
        if isinstance(deps, dict):
            for name, spec in deps.items():
                found.append((str(name), _cargo_spec(spec)))
    workspace = data.get("workspace")
    if isinstance(workspace, dict) and isinstance(workspace.get("dependencies"), dict):
        for name, spec in workspace["dependencies"].items():
            found.append((str(name), _cargo_spec(spec)))
    return found


def _parse_manifest(name: str, text: str) -> Optional[List[Tuple[str, str]]]:
    """``(name, spec)`` of every package *text* lists; ``None``: unreadable."""
    ecosystem = ecosystem_of(name)
    if ecosystem is None:
        return None
    if not text.strip():
        return []  # an empty file lists no packages; it is not unreadable
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if ecosystem == "npm":
        return _npm_packages(text)
    if ecosystem == "pypi":
        return _pyproject_packages(text) if base == "pyproject.toml" else _requirements_packages(text)
    if ecosystem == "maven":
        return _pom_packages(text) if base == "pom.xml" else _gradle_packages(text)
    if ecosystem == "nuget":
        return _csproj_packages(text)
    if ecosystem == "go":
        return _go_packages(text)
    return _cargo_packages(text)


# --- the pure function the ticket names ---


def _compare_key(name: str, ecosystem: str) -> str:
    """The name a known-name comparison works on: the artifact for Maven."""
    if ecosystem == "maven" and ":" in name:
        name = name.rsplit(":", 1)[-1]
    return name.lower()


def _diff(ecosystem: str, file: str, previous: List[Tuple[str, str]], current: List[Tuple[str, str]]) -> List[Added]:
    seen = {_compare_key(name, ecosystem) for name, _ in previous}
    found: List[Added] = []
    for name, spec in current:
        key = _compare_key(name, ecosystem)
        if key in seen:
            continue  # a changed version is not a new package
        seen.add(key)
        found.append(Added(name=name, ecosystem=ecosystem, spec=spec, file=file))
    return found


def added_packages(name: str, before: Optional[str], after: str) -> List[Added]:
    """The packages *after* has and *before* did not.

    Pure: no file is read, no network is touched.  *before* is ``None`` for a
    file the change created; an unreadable *after* simply yields no packages —
    the step says so, once.  An unreadable *before* yields no packages either:
    nothing can be said about what is new when the state before cannot be read.
    """
    ecosystem = ecosystem_of(name)
    if ecosystem is None:
        return []
    current = _parse_manifest(name, after)
    if current is None:
        return []
    if before is None:
        return _diff(ecosystem, name, [], current)
    previous = _parse_manifest(name, before)
    if previous is None:
        return []
    return _diff(ecosystem, name, previous, current)


# --- the known names, one letter away ---

_DATA = Path(__file__).resolve().parents[2] / "config" / "quality" / "known_packages.json"
_KNOWN_CACHE: Optional[Dict[str, Dict[str, str]]] = None


def _known_names(ecosystem: str) -> Dict[str, str]:
    """``lowercase name -> the name as published`` for one ecosystem."""
    global _KNOWN_CACHE
    if _KNOWN_CACHE is None:
        try:
            raw = json.loads(_DATA.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        cache: Dict[str, Dict[str, str]] = {}
        if isinstance(raw, dict):
            for eco, names in raw.items():
                if isinstance(names, list):
                    cache[str(eco)] = {str(n).lower(): str(n) for n in names if isinstance(n, str)}
        _KNOWN_CACHE = cache
    return _KNOWN_CACHE.get(ecosystem, {})


def _one_letter_apart(a: str, b: str) -> bool:
    """Damerau-Levenshtein distance at most one: a substitution, an insertion,
    a deletion, or a transposition of two neighbours."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    if la > lb:
        a, b = b, a
        la = lb
    i = 0
    while i < la and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1 :]


# --- the same-purpose table: at most ten rows ---

_SAME_PURPOSE: Tuple[Tuple[str, Dict[str, frozenset]], ...] = (
    ("http", {"pypi": frozenset({"requests", "httpx", "urllib3", "aiohttp"}),
              "npm": frozenset({"axios", "node-fetch", "got", "superagent", "undici"}),
              "nuget": frozenset({"restsharp", "flurl", "refit"}),
              "maven": frozenset({"okhttp", "httpclient", "httpcore", "retrofit", "feign-core"}),
              "crates": frozenset({"reqwest", "hyper"})}),
    ("dates and times", {"pypi": frozenset({"python-dateutil", "pendulum", "arrow", "dateparser", "pytz"}),
                         "npm": frozenset({"date-fns", "moment", "dayjs", "luxon"}),
                         "nuget": frozenset({"nodatime"}),
                         "maven": frozenset({"joda-time"}),
                         "crates": frozenset({"chrono", "time", "humantime"})}),
    ("tests", {"pypi": frozenset({"pytest"}),
               "npm": frozenset({"jest", "mocha", "vitest", "jasmine", "cypress", "playwright"}),
               "nuget": frozenset({"xunit", "nunit", "mstest.testframework"}),
               "maven": frozenset({"junit", "junit-jupiter", "junit-jupiter-api", "testng"}),
               "crates": frozenset({"rstest", "mockall", "proptest"})}),
    ("logging", {"pypi": frozenset({"loguru", "structlog"}),
                 "npm": frozenset({"winston", "pino", "bunyan", "log4js"}),
                 "nuget": frozenset({"serilog", "nlog", "log4net"}),
                 "maven": frozenset({"logback-classic", "log4j-core", "slf4j-api"}),
                 "crates": frozenset({"log", "tracing", "env_logger"})}),
    ("validation", {"pypi": frozenset({"pydantic", "marshmallow", "cerberus", "jsonschema"}),
                    "npm": frozenset({"joi", "yup", "zod", "ajv", "class-validator"}),
                    "nuget": frozenset({"fluentvalidation"}),
                    "maven": frozenset({"hibernate-validator", "jakarta.validation-api"}),
                    "crates": frozenset({"validator", "garde"})}),
    ("web frameworks", {"pypi": frozenset({"flask", "django", "fastapi"}),
                        "npm": frozenset({"express", "fastify", "koa", "next", "nuxt"}),
                        "nuget": frozenset({"suave", "giraffe"}),
                        "maven": frozenset({"spring-boot", "spring-core"}),
                        "crates": frozenset({"actix-web", "rocket", "axum", "warp"})}),
    ("templates", {"pypi": frozenset({"jinja2", "mako"}),
                   "npm": frozenset({"handlebars", "mustache", "ejs", "pug", "nunjucks"}),
                   "nuget": frozenset({"scriban", "handlebars.net"}),
                   "maven": frozenset({"freemarker", "velocity", "thymeleaf", "pebble"}),
                   "crates": frozenset({"tera", "askama", "maud", "minijinja", "handlebars"})}),
    ("tables and spreadsheets", {"pypi": frozenset({"openpyxl", "xlrd", "xlsxwriter", "tabulate"}),
                                 "npm": frozenset({"papaparse", "csv-parse", "xlsx"}),
                                 "nuget": frozenset({"csvhelper", "closedxml", "epplus"}),
                                 "maven": frozenset({"opencsv", "poi", "univocity-parsers"}),
                                 "crates": frozenset({"csv", "calamine"})}),
    ("databases and ORMs", {"pypi": frozenset({"sqlalchemy", "psycopg2", "pymysql", "redis", "pymongo"}),
                            "npm": frozenset({"mongoose", "sequelize", "knex", "typeorm", "prisma"}),
                            "nuget": frozenset({"entityframework", "microsoft.entityframeworkcore", "dapper", "npgsql"}),
                            "maven": frozenset({"hibernate-core", "mybatis", "jdbi", "postgresql", "mysql-connector-j"}),
                            "crates": frozenset({"diesel", "sqlx", "sea-orm", "rusqlite"})}),
)


# --- what to look at, for one new package ---


def _spec_issue(added: Added, root: Path) -> Optional[str]:
    spec = (added.spec or "").strip()
    low = spec.lower()
    if not spec:
        if added.ecosystem in ("npm", "pypi", "crates"):
            return "names no version — any version would be accepted"
        if added.ecosystem == "nuget" and not (root / "Directory.Packages.props").is_file():
            return "names no version — any version would be accepted"
        return None  # Maven versions live in dependencyManagement or a parent; go always names one
    if low in ("*", "latest"):
        return f"accepts any version (`{spec}`)"
    if low.startswith(("workspace:", "link:", "npm:")):
        return None  # a monorepo link or an alias, not an address
    if low.startswith(("git+", "git://", "http://", "https://", "github:")):
        return f"names an address (`{spec}`) — look at where it comes from"
    if low.startswith("file:"):
        target = spec.split(":", 1)[1].strip().split("#", 1)[0].split("?", 1)[0]
        if not target:
            return None
        path = Path(target).expanduser()
        resolved = path if path.is_absolute() else root / path
        try:
            resolved.resolve().relative_to(root.resolve())
            return None  # inside the project
        except ValueError:
            return f"names an address outside the project (`{spec}`)"
    return None


def _npm_install_script(root: Path, name: str) -> Optional[str]:
    """The install script npm would run for *name*, when it is installed."""
    manifest = root / "node_modules" / name / "package.json"
    if not manifest.is_file():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    scripts = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return None
    for script in ("preinstall", "install", "postinstall"):
        if script in scripts:
            return script
    return None


def _findings(added: Added, root: Path, existing: Dict[str, Set[str]]) -> List[str]:
    findings: List[str] = []
    compare = _compare_key(added.name, added.ecosystem)
    known = _known_names(added.ecosystem)
    if compare not in known and len(added.name) >= 4:
        near = min(
            (k for k in known if _one_letter_apart(compare, k)),
            key=lambda k: (abs(len(k) - len(compare)), k),
            default=None,
        )
        if near is not None:
            findings.append(
                f"one letter from `{known[near]}` — is that the package you meant, "
                f"or did you check that `{added.name}` is new?"
            )
    issue = _spec_issue(added, root)
    if issue:
        findings.append(issue)
    if added.ecosystem == "npm":
        script = _npm_install_script(root, added.name)
        if script:
            findings.append(f"runs `{script}` when it is installed — look at what it does")
    for purpose, members in _SAME_PURPOSE:
        per_ecosystem = members.get(added.ecosystem, frozenset())
        if compare in per_ecosystem:
            mates = sorted(existing.get(added.ecosystem, set()) & per_ecosystem - {compare})
            if mates:
                findings.append(f"the project already has something for the same purpose: `{mates[0]}` ({purpose})")
    return findings


#: The manifests looked for at the project root, each with its ecosystem.
_STANDARD_MANIFESTS: Tuple[Tuple[str, str], ...] = (
    ("package.json", "npm"),
    ("requirements.txt", "pypi"),
    ("pyproject.toml", "pypi"),
    ("pom.xml", "maven"),
    ("build.gradle", "maven"),
    ("build.gradle.kts", "maven"),
    ("go.mod", "go"),
    ("Cargo.toml", "crates"),
)


def _existing_packages(root: Path, changed: Sequence[Tuple[str, Optional[str]]]) -> Dict[str, Set[str]]:
    """What the project already had before the change: in a changed manifest,
    the names it kept (before and after); in a standard manifest at the root
    that the change did not touch, every name it has."""
    existing: Dict[str, Set[str]] = {}

    def _add_names(ecosystem: str, parsed: Optional[List[Tuple[str, str]]]) -> None:
        for package, _spec in parsed or []:
            existing.setdefault(ecosystem, set()).add(_compare_key(package, ecosystem))

    touched: Set[str] = set()
    for name, before in changed:
        ecosystem = ecosystem_of(name)
        if ecosystem is None:
            continue
        touched.add(name)
        previous = _parse_manifest(name, before) if before is not None else []
        path = root / name
        current: Optional[List[Tuple[str, str]]] = None
        if path.is_file():
            try:
                current = _parse_manifest(name, path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                current = None
        kept = {_compare_key(n, ecosystem) for n, _ in previous or []} & {
            _compare_key(n, ecosystem) for n, _ in current or []
        }
        existing.setdefault(ecosystem, set()).update(kept)
    for standard, ecosystem in _STANDARD_MANIFESTS:
        if standard in touched:
            continue
        path = root / standard
        if not path.is_file():
            continue
        try:
            _add_names(ecosystem, _parse_manifest(standard, path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return existing


def packages_request(root: Path, changed: Sequence[Tuple[str, Optional[str]]]) -> Optional[str]:
    """The `packages` step: which new package, and what to look at in it.

    ``None`` when there is no finding — no finding, no words.  Never raises:
    a step must not stop a finished run.
    """
    try:
        root = Path(root)
        lines: List[str] = []
        unreadable: List[str] = []
        unreadable_before: List[str] = []
        seen: Set[Tuple[str, str]] = set()
        added: List[Added] = []
        for name, before in changed:
            ecosystem = ecosystem_of(name)
            if ecosystem is None:
                continue
            try:
                after = (root / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                unreadable.append(name)
                continue
            current = _parse_manifest(name, after)
            if current is None:
                unreadable.append(name)  # a file that cannot be read says so, once
                continue
            if before is None:
                previous: List[Tuple[str, str]] = []
            else:
                read_before = _parse_manifest(name, before)
                if read_before is None:
                    unreadable_before.append(name)  # the state before: says so, once
                    continue
                previous = read_before
            for item in _diff(ecosystem, name, previous, current):
                key = (item.ecosystem, _compare_key(item.name, item.ecosystem))
                if key in seen:
                    continue
                seen.add(key)
                added.append(item)
        existing = _existing_packages(root, changed)
        notes: List[str] = []
        for item in added:
            found = _findings(item, root, existing)
            if found:
                lines.append(f"- {item.name} ({item.file}): " + "; ".join(found))
        if unreadable:
            notes.append(
                "I could not read " + ", ".join(unreadable)
                + " — I looked at " + ("it" if len(unreadable) == 1 else "them")
                + " and could not; check " + ("it" if len(unreadable) == 1 else "them") + " by hand."
            )
        if unreadable_before:
            notes.append(
                "I could not read the state of " + ", ".join(unreadable_before)
                + " before your change — I cannot tell what you added to "
                + ("it" if len(unreadable_before) == 1 else "them") + "; check by hand."
            )
        if not lines and not notes:
            return None
        header = (
            "New packages in your change — look at each one before it is installed:\n" if lines else ""
        )
        return header + "\n".join(lines + notes)
    except Exception:
        return None


__all__ = ["Added", "added_packages", "ecosystem_of", "packages_request"]
