"""N5: a new package is looked at, without network.

The ticket's done-when, as tests: every kind of manifest file gets a test
through ``quality_steps.missing_steps``; ``reqeusts`` is named and
``requests`` is not; a changed version is not a new package; a lock file
alone is no finding; a file that cannot be read says so, once.  No test
needs the network — the known names are the committed list.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from src.core.orchestration.graph.quality_steps import missing_steps
from src.core.quality.new_packages import Added, added_packages


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=True)


def _ask(root: Path, *snapshots: SimpleNamespace) -> Optional[str]:
    """The `packages` step request for a run that changed these files."""
    return missing_steps(_orch(root, *snapshots), [], 0, 100, "add a package", steps=("packages",))


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# --- the ticket's example: reqeusts is named, requests is not ---


def test_reqeusts_is_named_and_requests_is_not(tmp_path: Path) -> None:
    after = "requests>=2.31.0\nreqeusts==1.0\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", "requests>=2.31.0\n"))
    assert request is not None
    assert "reqeusts" in request
    assert "requests" in request  # the well-known name it is one letter from
    # nothing new since: no words
    assert _ask(tmp_path, _snap("requirements.txt", after)) is None


def test_a_well_known_package_is_not_a_finding(tmp_path: Path) -> None:
    # "requests" spelled right is not a finding; the typo "reqeusts" is
    _write(tmp_path, "requirements.txt", "requests==2.31.0\n")
    assert _ask(tmp_path, _snap("requirements.txt", "")) is None


def test_an_unreadable_before_says_so_once(tmp_path: Path) -> None:
    # A real shape from this repository's history: a multi-line inline table,
    # which TOML 1.0 does not allow, so the state before the change cannot be
    # read.  Nothing can be said about what is new; the step says so, once.
    before = '[project]\nname = "x"\nignores = {\n  "tests/**" = ["E402"]\n}\n'
    after = '[project]\nname = "x"\ndependencies = ["requests>=2.31.0"]\n'
    _write(tmp_path, "pyproject.toml", after)
    assert added_packages("pyproject.toml", before, after) == []
    request = _ask(tmp_path, _snap("pyproject.toml", before))
    assert request is not None
    assert "could not read" in request
    assert "requests" not in request  # no package is named as new


def test_a_changed_version_is_not_a_new_package(tmp_path: Path) -> None:
    after = "requests>=2.32.0\n"
    _write(tmp_path, "requirements.txt", after)
    assert _ask(tmp_path, _snap("requirements.txt", "requests>=2.30.0\n")) is None


def test_the_step_is_asked_once(tmp_path: Path) -> None:
    _write(tmp_path, "requirements.txt", "reqeusts==1.0\n")
    orch = _orch(tmp_path, _snap("requirements.txt", None))
    first = missing_steps(orch, [], 0, 100, "add a package", steps=("packages",))
    second = missing_steps(orch, [], 0, 100, "add a package", steps=("packages",))
    assert first is not None and "reqeusts" in first
    assert second is None


# --- one test per kind of file (the done-when) ---


def test_package_json(tmp_path: Path) -> None:
    after = '{"dependencies": {"expresss": "^4.18.0", "react": "^18.0.0"}}'
    _write(tmp_path, "package.json", after)
    request = _ask(tmp_path, _snap("package.json", '{"dependencies": {"react": "^18.0.0"}}'))
    assert request is not None and "expresss" in request and "express" in request


def test_requirements_txt(tmp_path: Path) -> None:
    after = "reqeusts==1.0\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", ""))
    assert request is not None and "reqeusts" in request


def test_requirements_variant_name(tmp_path: Path) -> None:
    after = "reqeusts==1.0\n"
    _write(tmp_path, "requirements-dev.txt", after)
    request = _ask(tmp_path, _snap("requirements-dev.txt", ""))
    assert request is not None and "reqeusts" in request


def test_pyproject_toml(tmp_path: Path) -> None:
    before = '[project]\nname = "x"\ndependencies = ["requests>=2.0"]\n'
    after = '[project]\nname = "x"\ndependencies = ["requests>=2.0", "python-dateuitl>=2.8"]\n'
    _write(tmp_path, "pyproject.toml", after)
    request = _ask(tmp_path, _snap("pyproject.toml", before))
    assert request is not None and "python-dateuitl" in request and "python-dateutil" in request


def test_pyproject_optional_dependencies(tmp_path: Path) -> None:
    before = '[project]\nname = "x"\n\n[project.optional-dependencies]\ndev = ["pytest>=8.0"]\n'
    after = '[project]\nname = "x"\n\n[project.optional-dependencies]\ndev = ["pytest>=8.0", "reqeusts==1.0"]\n'
    _write(tmp_path, "pyproject.toml", after)
    request = _ask(tmp_path, _snap("pyproject.toml", before))
    assert request is not None and "reqeusts" in request


def test_pom_xml(tmp_path: Path) -> None:
    before = (
        "<project><dependencies>"
        '<dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId></dependency>'
        "</dependencies></project>"
    )
    after = (
        "<project><dependencies>"
        '<dependency><groupId>com.google.code.gson</groupId><artifactId>gsonn</artifactId></dependency>'
        '<dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId></dependency>'
        "</dependencies></project>"
    )
    _write(tmp_path, "pom.xml", after)
    request = _ask(tmp_path, _snap("pom.xml", before))
    assert request is not None and "gsonn" in request and "gson" in request


def test_pom_dependency_management_alone_is_not_a_new_package(tmp_path: Path) -> None:
    after = (
        "<project><dependencyManagement><dependencies>"
        '<dependency><groupId>com.google.code.gson</groupId><artifactId>gson</artifactId><version>2.10</version></dependency>'
        "</dependencies></dependencyManagement></project>"
    )
    _write(tmp_path, "pom.xml", after)
    assert _ask(tmp_path, _snap("pom.xml", "<project/>")) is None


def test_build_gradle(tmp_path: Path) -> None:
    after = "dependencies {\n    implementation 'com.google.guava:guavaa:33.0.0'\n}\n"
    _write(tmp_path, "build.gradle", after)
    request = _ask(tmp_path, _snap("build.gradle", ""))
    assert request is not None and "guavaa" in request and "guava" in request


def test_build_gradle_kts(tmp_path: Path) -> None:
    after = 'dependencies {\n    implementation("com.google.guava:guavaa:33.0.0")\n}\n'
    _write(tmp_path, "build.gradle.kts", after)
    request = _ask(tmp_path, _snap("build.gradle.kts", ""))
    assert request is not None and "guavaa" in request


def test_csproj(tmp_path: Path) -> None:
    after = (
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<PackageReference Include="Newtonsoft.Jsonn" Version="13.0.3" />'
        "</ItemGroup></Project>"
    )
    _write(tmp_path, "app.csproj", after)
    request = _ask(tmp_path, _snap("app.csproj", ""))
    assert request is not None and "newtonsoft.jsonn" in request.lower()


def test_csproj_central_package_management_needs_no_version(tmp_path: Path) -> None:
    after = (
        '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
        '<PackageReference Include="Newtonsoft.Json" />'
        "</ItemGroup></Project>"
    )
    _write(tmp_path, "app.csproj", after)
    # without central management, a reference without a version is a finding
    assert _ask(tmp_path, _snap("app.csproj", "")) is not None
    # a central Directory.Packages.props is where the version lives
    _write(tmp_path, "Directory.Packages.props", "<Project/>")
    assert _ask(tmp_path, _snap("app.csproj", "")) is None


def test_go_mod(tmp_path: Path) -> None:
    after = "module example.com/x\n\ngo 1.21\n\nrequire (\n\tgithub.com/example/widget v1.2.3 // indirect\n)\n"
    _write(tmp_path, "go.mod", after)
    # go has no known-name list: a clean new require is no finding, and never a crash
    assert _ask(tmp_path, _snap("go.mod", "module example.com/x\n\ngo 1.21\n")) is None


def test_cargo_toml(tmp_path: Path) -> None:
    after = '[dependencies]\nserde = "1.0"\nserde_jsonn = "1.0"\n'
    _write(tmp_path, "Cargo.toml", after)
    request = _ask(tmp_path, _snap("Cargo.toml", '[dependencies]\nserde = "1.0"\n'))
    assert request is not None and "serde_jsonn" in request and "serde_json" in request


# --- the traps ---


def test_a_lock_file_alone_is_no_new_package(tmp_path: Path) -> None:
    after = '{"lockfileVersion": 3, "packages": {"reqeusts": {"version": "1.0"}}}'
    _write(tmp_path, "package-lock.json", after)
    assert _ask(tmp_path, _snap("package-lock.json", "")) is None


def test_an_unreadable_file_says_so_once(tmp_path: Path) -> None:
    after = '{"dependencies": {"reqeusts": "^1.0",,}'  # broken JSON
    _write(tmp_path, "package.json", after)
    request = _ask(tmp_path, _snap("package.json", ""))
    assert request is not None
    assert "package.json" in request
    assert request.count("package.json") == 1  # says so, once


def test_comments_and_options_are_not_packages(tmp_path: Path) -> None:
    after = "# a comment\n-r other.txt\n--index-url https://x\nreqeusts==1.0  # inline\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", ""))
    assert request is not None and "reqeusts" in request
    assert "-r" not in request and "other.txt" not in request


def test_a_scoped_npm_name(tmp_path: Path) -> None:
    after = '{"dependencies": {"@types/nodet": "^20.0.0"}}'
    _write(tmp_path, "package.json", after)
    request = _ask(tmp_path, _snap("package.json", ""))
    assert request is not None and "@types/nodet" in request and "@types/node" in request


def test_extras_are_not_part_of_the_name(tmp_path: Path) -> None:
    after = "requests[security]>=2.31.0\n"
    _write(tmp_path, "requirements.txt", after)
    assert _ask(tmp_path, _snap("requirements.txt", "")) is None


def test_same_purpose_is_a_finding(tmp_path: Path) -> None:
    after = "httpx>=0.27.0\nrequests>=2.31.0\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", "requests>=2.31.0\n"))
    assert request is not None and "httpx" in request and "requests" in request


def test_react_dom_is_not_a_mistake_for_react(tmp_path: Path) -> None:
    after = '{"dependencies": {"react": "^18.0.0", "react-dom": "^18.0.0"}}'
    _write(tmp_path, "package.json", after)
    assert _ask(tmp_path, _snap("package.json", '{"dependencies": {"react": "^18.0.0"}}')) is None


def test_a_floating_version_is_a_finding(tmp_path: Path) -> None:
    after = '{"dependencies": {"lodash": "*"}}'
    _write(tmp_path, "package.json", after)
    request = _ask(tmp_path, _snap("package.json", ""))
    assert request is not None and "lodash" in request


def test_an_address_is_a_finding(tmp_path: Path) -> None:
    after = "requests @ git+https://github.com/example/requests.git\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", ""))
    assert request is not None and "requests" in request


def test_a_file_inside_the_project_is_not_an_address_finding(tmp_path: Path) -> None:
    after = "widget @ file:./vendor/widget-1.0.whl\n"
    _write(tmp_path, "requirements.txt", after)
    assert _ask(tmp_path, _snap("requirements.txt", "")) is None


def test_a_file_outside_the_project_is_a_finding(tmp_path: Path) -> None:
    after = "widget @ file:../somewhere/widget-1.0.whl\n"
    _write(tmp_path, "requirements.txt", after)
    request = _ask(tmp_path, _snap("requirements.txt", ""))
    assert request is not None and "widget" in request


def test_npm_install_scripts_are_looked_at_when_there_are_node_modules(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "node_modules/suspect/package.json", '{"scripts": {"postinstall": "node setup.js"}}')
    after = '{"dependencies": {"suspect": "^1.0.0"}}'
    _write(tmp_path, "package.json", after)
    request = _ask(tmp_path, _snap("package.json", ""))
    assert request is not None and "suspect" in request and "postinstall" in request


def test_npm_install_scripts_are_quiet_without_node_modules(tmp_path: Path) -> None:
    after = '{"dependencies": {"suspect": "^1.0.0"}}'
    _write(tmp_path, "package.json", after)
    # no node_modules: nothing to look at, and "suspect" is not one letter from
    # a known name either — no words
    assert _ask(tmp_path, _snap("package.json", "")) is None


# --- the pure function directly ---


def test_added_packages_diffs_names_not_versions() -> None:
    before = '{"dependencies": {"react": "^17.0.0"}}'
    after = '{"dependencies": {"react": "^18.0.0"}}'
    assert added_packages("package.json", before, after) == []


def test_added_packages_on_a_new_file_lists_everything() -> None:
    after = "requests==2.31.0\nflask==3.0.0\n"
    found = added_packages("requirements.txt", None, after)
    assert {item.name for item in found} == {"requests", "flask"}
    assert all(item.ecosystem == "pypi" for item in found)
    assert isinstance(found[0], Added)


def test_added_packages_keeps_the_spec_as_written() -> None:
    found = added_packages("requirements.txt", None, "requests >= 2.31.0, < 3.0 # comment\n")
    assert len(found) == 1
    assert found[0].name == "requests"
    assert "2.31.0" in found[0].spec
