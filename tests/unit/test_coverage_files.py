"""N6: changed lines without a test — read from coverage reports that are there.

The ticket's done-when, as tests: each of the five formats has a small real
example in ``tests/fixtures/coverage/`` and is tested through
``quality_steps.missing_steps``; an old report causes no step; a file the
report does not name is "no answer", never "not covered"; paths that are
absolute, written with ``\\``, relative to another folder, or a package name
(JaCoCo) still find their file; a plain DOCTYPE is cut and an ENTITY one is
refused; files over 20 MB are left; no percentage is ever named and no run
is ever started.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from src.core.orchestration.graph.quality_steps import missing_steps
from src.core.quality.coverage_files import uncovered_request

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "coverage"

#: One hour apart, so "newer than the changed files" is never a coin flip.
T = 1_700_000_000.0

BEFORE = "x = 1\n"
AFTER = "x = 1\nif not items:\n    return None\n"  # lines 2 and 3, one condition at line 2


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _ask(root: Path, *snapshots: SimpleNamespace) -> Optional[str]:
    return missing_steps(_orch(root, *snapshots), [], 0, 100, "add a package", steps=("uncovered",))


def _changed(root: Path, name: str, before: str, after: str) -> SimpleNamespace:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    os.utime(path, (T, T))
    return SimpleNamespace(path=name, content=before, exists=True)


def _report(root: Path, name: str, text: str, folder: str = "", when: float = T + 1000) -> Path:
    path = root / folder / name if folder else root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (when, when))
    return path


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- the five formats, each through missing_steps ---


def test_lcov_info(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "lcov.info", _fixture("lcov.info"))
    request = _ask(tmp_path, snap)
    assert request is not None
    assert "src/app.py:2" in request and "src/app.py:3" in request
    assert request.index("src/app.py:2") < request.index("src/app.py:3")  # the condition first
    assert "src/other.py" not in request  # a file the run did not change is not named


def test_cobertura_xml(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "coverage.xml", _fixture("coverage.xml"))
    request = _ask(tmp_path, snap)
    assert request is not None
    assert "src/app.py:2" in request and "src/app.py:3" in request


def test_jacoco_names_a_package_not_a_path(tmp_path: Path) -> None:
    before = "package com.example;\n\npublic class App {\n    public int load() {\n        return 1;\n    }\n}\n"
    after = (
        "package com.example;\n\npublic class App {\n    public int load() {\n        return 1;\n    }\n"
        "\n    public int save(java.util.List<Integer> items) {\n        if (items.isEmpty()) {\n"
        "            return 0;\n        }\n        return items.size();\n    }\n}\n"
    )
    snap = _changed(tmp_path, "src/main/java/com/example/App.java", before, after)
    _report(tmp_path, "jacoco.xml", _fixture("jacoco.xml"))
    request = _ask(tmp_path, snap)
    assert request is not None
    assert "src/main/java/com/example/App.java:11" in request
    assert "src/main/java/com/example/App.java:12" in request
    assert "App.java:10" not in request  # line 10 was reached


def test_go_coverage_out(tmp_path: Path) -> None:
    before = "package main\n\nfunc load() int {\n\treturn 1\n}\n"
    after = (
        "package main\n\nfunc load() int {\n\treturn 1\n}\n\nfunc save(items []int) int {\n"
        "\tif len(items) == 0 {\n\t\treturn 0\n\t}\n\treturn len(items)\n}\n"
    )
    snap = _changed(tmp_path, "app.go", before, after)
    _report(tmp_path, "coverage.out", _fixture("coverage.out"))
    request = _ask(tmp_path, snap)
    assert request is not None
    assert "app.go:8" in request and "app.go:9" in request and "app.go:11" in request
    assert "app.go:6" not in request and "app.go:7" not in request  # added, but the report does not say
    assert request.index("app.go:8") < request.index("app.go:11")  # the condition first


def test_coverage_json_and_no_percentage(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "coverage.json", _fixture("coverage.json"), folder="coverage")
    request = _ask(tmp_path, snap)
    assert request is not None
    assert "src/app.py:2" in request and "src/app.py:3" in request
    assert "%" not in request and "50.0" not in request  # never a percentage


# --- the traps ---


def test_an_old_report_causes_no_step(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "lcov.info", _fixture("lcov.info"), when=T - 1000)
    assert _ask(tmp_path, snap) is None


def test_a_file_the_report_does_not_name_is_no_answer(tmp_path: Path) -> None:
    _report(tmp_path, "lcov.info", _fixture("lcov.info"))
    missing = _changed(tmp_path, "src/missing.py", "", "z = 1\n")
    assert _ask(tmp_path, missing) is None  # no answer, never "not covered"
    other = _changed(tmp_path, "src/other.py", "", "y = 2\n")
    request = _ask(tmp_path, _changed(tmp_path, "src/app.py", BEFORE, AFTER), other)
    assert request is not None and "src/app.py:2" in request
    assert "src/other.py" not in request and "src/missing.py" not in request


def test_absolute_backslash_and_other_folder_paths(tmp_path: Path) -> None:
    report = (
        "TN:\nSF:C:\\proj\\src\\app.py\nDA:2,0\nDA:3,0\nend_of_record\n"
        "TN:\nSF:app.py\nDA:4,0\nend_of_record\n"
    )
    after = "x = 1\nif not items:\n    return None\nreturn 1\n"
    snap = _changed(tmp_path, "src/app.py", BEFORE, after)
    _report(tmp_path, "lcov.info", report)
    request = _ask(tmp_path, snap)
    assert request is not None
    for line in (2, 3, 4):
        assert f"src/app.py:{line}" in request


def test_a_doctype_with_an_entity_is_refused(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(
        tmp_path,
        "coverage.xml",
        '<?xml version="1.0"?>\n<!DOCTYPE coverage [\n  <!ENTITY x "y">\n]>\n'
        '<coverage><packages><classes><class filename="src/app.py">'
        "<lines><line number=\"2\" hits=\"0\"/></lines></class></classes></packages></coverage>",
    )
    assert _ask(tmp_path, snap) is None


def test_files_over_twenty_mb_are_left(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    big = "TN:\nSF:src/app.py\nDA:2,0\nend_of_record\n" + "#" * (20 * 1024 * 1024)
    _report(tmp_path, "lcov.info", big)
    assert _ask(tmp_path, snap) is None


def test_a_broken_report_says_nothing_and_never_crashes(tmp_path: Path) -> None:
    snap = _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "coverage.json", "{not json")
    _report(tmp_path, "coverage.xml", "<coverage><unclosed>")
    _report(tmp_path, "lcov.info", "TN:\nno records here\n")
    _report(tmp_path, "jacoco.xml", "<report><package></packge>")
    assert _ask(tmp_path, snap) is None


def test_at_most_five_places(tmp_path: Path) -> None:
    after = "x = 1\n" + "".join(f"v{i} = {i}\n" for i in range(1, 9))  # eight added lines
    snap = _changed(tmp_path, "src/app.py", BEFORE, after)
    report = "TN:\nSF:src/app.py\n" + "".join(f"DA:{n},0\n" for n in range(2, 10)) + "end_of_record\n"
    _report(tmp_path, "lcov.info", report)
    request = _ask(tmp_path, snap)
    assert request is not None
    assert sum(1 for line in request.splitlines() if line.startswith("- ")) == 5


def test_a_run_is_never_started(tmp_path: Path, monkeypatch) -> None:
    _changed(tmp_path, "src/app.py", BEFORE, AFTER)
    _report(tmp_path, "lcov.info", _fixture("lcov.info"))

    def _boom(*args, **kwargs):
        raise AssertionError("the step reads reports; it starts nothing")

    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(subprocess, "Popen", _boom)
    assert uncovered_request(tmp_path, [("src/app.py", BEFORE)]) is not None
