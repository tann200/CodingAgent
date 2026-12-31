"""D6: scanners that are installed — use what is there, compare with before, install nothing.

Many teams have Bandit, Semgrep or Trivy.  The ``scanners`` step runs the
programs that are installed over the files the change touched, compares the
answers with the same programs over the texts as they were before, and asks
about the new findings the scanner calls high or medium.  It installs nothing
and never claims "no findings" for a program that did not run.

The invented programs are small Python scripts that print recorded answers;
the tests replace ``scanners.TABLE`` with entries that start them
(``sys.executable`` + the script), so the mechanism runs for real — through
``run_sandboxed``, through ``trusted_program`` — over recorded answers.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import pytest

from src.core.orchestration.graph import quality_steps
from src.core.quality import scanners
from src.core.security.change_review import test_notes

OLD_CALC = "def total(a, b):\n    return a - b  # ASSERT_HERE\n"
NEW_CALC = "def total(a, b):\n    return a - b  # ASSERT_HERE\n\n\ndef half(a):\n    return a / 2  # ASSERT_HERE\n"

#: A bandit-like invented program: it flags every line with the marker and
#: exits 1 when it found something (bandit does), in the bandit JSON shape.
FAKE_BANDIT = """
import json
import sys
from pathlib import Path

found = []
for name in sys.argv[1:]:
    if not Path(name).is_file():
        continue
    for number, line in enumerate(Path(name).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if "ASSERT_HERE" in line:
            found.append({
                "test_id": "B101",
                "issue_severity": "HIGH",
                "issue_confidence": "HIGH",
                "filename": name,
                "line_number": number,
                "issue_text": "assert found: " + line.strip(),
            })
print(json.dumps({"results": found, "metrics": {"_totals": {}}}))
sys.exit(1 if found else 0)
"""

#: The same, but it always prints broken JSON.
FAKE_BROKEN = """
import sys
for name in sys.argv[1:]:
    pass
print("{oops not json")
"""

#: An npm-audit-like invented program: it records that it was started and
#: answers with one high finding.
FAKE_NPM_AUDIT = """
import json
import os
from pathlib import Path

log = os.environ.get("FAKE_SCANNER_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write("npm-audit\\n")
print(json.dumps({
    "metadata": {"vulnerabilities": {"high": 1}},
    "vulnerabilities": {
        "left-pad": {
            "severity": "high",
            "range": "<1.0.0",
            "via": [{"source": 111, "title": "left-pad vulnerable", "url": "https://example.test"}],
        }
    },
}))
sys_exit = 1
raise SystemExit(sys_exit)
"""


# ---------------------------------------------------------------------------
# The harness: an orchestrator over a project, like test_quality_stable.
# ---------------------------------------------------------------------------
def _orch(root: Path, *snapshots: SimpleNamespace, trusted: Optional[bool] = None) -> SimpleNamespace:
    orch = SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )
    if trusted is not None:
        orch.trusted = trusted
    return orch


def _snap(path: str, before: Optional[str], exists: bool = True) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=exists)


def _write_script(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def _fake_bandit_spec(tmp_path: Path, name: str = "bandit") -> scanners.ScannerSpec:
    script = _write_script(tmp_path, f"fake_{name}.py", FAKE_BANDIT)
    return scanners.ScannerSpec(
        name=name,
        command=(sys.executable, str(script)),
        files="python",
        targets=True,
        network=False,
        sends=False,
        parse="bandit",
    )


def _fingerprints(root: Path) -> Dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".codingAgent" not in path.relative_to(root).parts
    }


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    """The settings of this machine must not decide a test."""
    monkeypatch.setenv("CODINGAGENT_SCANNER_MODE", "")
    monkeypatch.delenv("FAKE_SCANNER_LOG", raising=False)


# ---------------------------------------------------------------------------
# Item 1: only new findings count; old findings are one number.
# ---------------------------------------------------------------------------


def test_one_new_and_one_old_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The before text has the marker once, the after text twice: the same
    rule and words is old, the new line is new — asked once, counted once."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", OLD_CALC))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    before_fp = _fingerprints(repo)
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.status == "checked"
    assert report.ran == 1
    assert len(report.new) == 1, "only the new finding counts"
    assert report.new[0].file.replace("\\", "/").endswith("calc.py")
    assert report.old == 1, "the old finding is one number"
    assert report.request and "assert found" in report.request
    # The project is left byte for byte.
    assert _fingerprints(repo) == before_fp


def test_a_new_file_has_no_text_before_all_findings_are_new(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "new file", mode="local")
    assert report.status == "checked"
    assert len(report.new) == 2, "a new file has no text before: all of its findings are new"
    assert report.old == 0


# ---------------------------------------------------------------------------
# The traps of the ticket.
# ---------------------------------------------------------------------------


def test_exit_code_one_with_findings_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bandit exits 1 when it found something: the JSON is read, not the code."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.status == "checked", "exit code 1 with findings is not a failure"
    assert len(report.new) == 2


def test_broken_json_is_never_no_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", OLD_CALC))
    script = _write_script(tmp_path, "fake_broken.py", FAKE_BROKEN)
    spec = scanners.ScannerSpec(
        name="bandit", command=(sys.executable, str(script)), files="python",
        targets=True, network=False, sends=False, parse="bandit",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    scanners.scanners_step(orch, "fix total")
    known = getattr(orch, scanners._CACHE)
    report = known[2]
    assert report.status == "not_checked"
    assert report.ran == 0
    assert "could not be read" in report.reason
    notes = test_notes.build_test_notes(orch, task="fix total", history=[])
    assert notes is not None
    lines = [line for line in notes.markdown.splitlines() if "installed scanners" in line]
    assert lines, "the notes say something about the scanners"
    assert all("not checked" in line.lower() for line in lines), "and it says not checked"


def test_a_test_file_with_an_assert_is_no_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bandit B101 on a test file is no finding: tests are left out."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text("def total(a, b):\n    return a - b  # ASSERT_HERE\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "from calc import total\n\n\ndef test_total():\n    assert total(1, 2) == 3  # ASSERT_HERE\n",
        encoding="utf-8",
    )
    orch = _orch(
        repo,
        _snap("calc.py", None, False),
        _snap("tests/test_calc.py", None, False),
    )
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.status == "checked"
    files = {finding.file.replace("\\", "/") for finding in report.new}
    assert files == {"calc.py"}, "the test file is left out"


def test_online_not_set_sends_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The default mode is ``local``: the programs that send the list of
    packages away are never started, even when their manifest changed."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "package.json").write_text('{"name": "x"}', encoding="utf-8")
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("package.json", None, False), _snap("calc.py", None, False))
    npm_script = _write_script(tmp_path, "fake_npm_audit.py", FAKE_NPM_AUDIT)
    npm_spec = scanners.ScannerSpec(
        name="npm-audit", command=(sys.executable, str(npm_script)), files="npm",
        targets=False, network=True, sends=True, parse="npm-audit",
    )
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path), npm_spec))
    log = repo / "launches.log"  # the sandbox of Linux lets nobody write beside the project
    monkeypatch.setenv("FAKE_SCANNER_LOG", str(log))

    report = scanners.scan_project(orch, "fix total")  # the default mode
    assert report.status == "checked"
    launched = log.read_text(encoding="utf-8").split() if log.exists() else []
    assert "npm-audit" not in launched, "nothing that sends something is started"

    # With "online" the same program runs.
    if log.exists():
        log.unlink()
    report = scanners.scan_project(orch, "fix total", mode="online")
    launched = log.read_text(encoding="utf-8").split() if log.exists() else []
    assert "npm-audit" in launched, "online mode starts the online scanners"
    assert any(f.scanner == "npm-audit" for f in report.new)


def test_npm_without_a_lockfile_says_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``npm audit`` without a lockfile answers ``{"error": ...}``: npm did
    not audit anything — that is no "no findings"."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "package.json").write_text('{"name": "x"}', encoding="utf-8")
    orch = _orch(repo, _snap("package.json", None, False))
    nolenock = """
import json
print(json.dumps({"error": {"code": "ENOLOCK", "summary": "This command requires an existing lockfile."}}))
raise SystemExit(1)
"""
    script = _write_script(tmp_path, "fake_npm_nolock.py", nolenock)
    spec = scanners.ScannerSpec(
        name="npm-audit", command=(sys.executable, str(script)), files="npm",
        targets=False, network=True, sends=True, parse="npm-audit",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    report = scanners.scan_project(orch, "fix total", mode="online")
    assert report.status == "not_checked"
    assert report.ran == 0
    assert "could not be read" in report.reason


def test_a_program_in_the_project_folder_is_never_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project folder has its own ``bandit``; the one on PATH answers.
    A program of the project is never started (SEC-4)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    json_path = json.dumps(
        {"results": [{"test_id": "B101", "issue_severity": "HIGH", "issue_confidence": "HIGH",
                      "filename": "calc.py", "line_number": 2, "issue_text": "from the PATH folder"}],
         "metrics": {"_totals": {}}}
    )
    json_project = json_path.replace("from the PATH folder", "from the project folder")
    if os.name == "nt":
        (bin_dir / "bandit.cmd").write_text(f"@echo off\necho {json_path}\n", encoding="utf-8")
        (repo / "bandit.cmd").write_text(f"@echo off\necho {json_project}\n", encoding="utf-8")
    else:
        shebang = "#!/bin/sh\n"
        (bin_dir / "bandit").write_text(f"{shebang}cat <<'EOF'\n{json_path}\nEOF\n", encoding="utf-8")
        (repo / "bandit").write_text(f"{shebang}cat <<'EOF'\n{json_project}\nEOF\n", encoding="utf-8")
        os.chmod(bin_dir / "bandit", 0o755)
        os.chmod(repo / "bandit", 0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    spec = scanners.ScannerSpec(
        name="bandit", command=("bandit",), files="python", targets=True,
        network=False, sends=False, parse="bandit",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    old_cwd = os.getcwd()
    os.chdir(repo)
    try:
        report = scanners.scan_project(_orch(repo, _snap("calc.py", None, False)), "fix", mode="local")
    finally:
        os.chdir(old_cwd)
    assert report.status == "checked"
    texts = " ".join(f.message for f in report.new)
    assert "from the PATH folder" in texts, "the PATH program answers"
    assert "from the project folder" not in texts


def test_too_slow_the_budget_runs_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """120 seconds for all scanners together: an invented clock makes the
    first run eat them all, and the second is not started — not finished."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    first = _fake_bandit_spec(tmp_path, "first")
    second = _fake_bandit_spec(tmp_path, "second")
    monkeypatch.setattr(scanners, "TABLE", (first, second))
    log = tmp_path / "launches.log"

    class _FakeTime:
        def __init__(self) -> None:
            self.calls = 0

        def monotonic(self) -> float:
            self.calls += 1
            # The deadline is made at 0; the first run takes it all (to 500);
            # the second would start at 500 — over the 120-second budget.
            return 0.0 if self.calls <= 2 else 500.0

    monkeypatch.setattr(scanners, "time", _FakeTime())
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.ran <= 1
    assert any("not finished" in item or "budget" in item for item in list(report.unchecked) + [report.reason])


def test_a_run_that_does_not_finish_is_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real timeout: the program sleeps past the budget; the notes say not
    finished — never "no findings"."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    slow = """
import sys
import time
from pathlib import Path
time.sleep(3)
print(json.dumps({"results": [], "metrics": {}}))
"""
    script = _write_script(tmp_path, "fake_slow.py", "import json\n" + slow)
    spec = scanners.ScannerSpec(
        name="bandit", command=(sys.executable, str(script)), files="python",
        targets=True, network=False, sends=False, parse="bandit",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    report = scanners.scan_project(orch, "fix total", mode="local", total_s=1)
    assert report.status == "not_checked"
    assert report.ran == 0
    assert "not finished" in report.reason


def test_off_runs_nothing_and_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "fix total", mode="off")
    assert report.status == "off"
    assert report.request == ""
    assert report.ran == 0


def test_an_untrusted_project_uses_no_own_semgrep_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project's own Semgrep rules are used only when the project is
    trusted."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".semgrep.yml").write_text("rules: []\n", encoding="utf-8")
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    script = _write_script(tmp_path, "fake_semgrep.py", FAKE_BANDIT)
    spec = scanners.ScannerSpec(
        name="semgrep", command=(sys.executable, str(script)), files="rules",
        targets=True, network=False, sends=False, parse="semgrep",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    untrusted = _orch(repo, _snap("calc.py", None, False), trusted=False)
    report = scanners.scan_project(untrusted, "fix total", mode="local")
    assert report.status == "idle", "an untrusted project brings no rules"

    trusted = _orch(repo, _snap("calc.py", None, False), trusted=True)
    report = scanners.scan_project(trusted, "fix total", mode="local")
    assert report.status == "checked", "a trusted project's own rules are used"


# ---------------------------------------------------------------------------
# Item 2: the ask — once, at most five, worst first.
# ---------------------------------------------------------------------------


def test_at_most_five_worst_first_with_file_line_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    many = "\n".join(f"line {n}  # ASSERT_HERE" for n in range(8))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(f"{many}\n", encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert len(report.new) == 8
    lines = [line for line in report.request.splitlines() if line.startswith("- ")]
    assert len(lines) == 5, "at most five are asked"
    for line in lines:
        assert "calc.py:" in line and "B101" in line, "file, line and rule"


def test_secrets_control_characters_and_length_are_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answer of a scanner is text from outside: cut to length, without
    control characters, secrets removed."""
    secret = "sk-" + "z" * 24
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(
        f"x = 1  # ASSERT_HERE {secret}\x07\x1b" + " long " * 60 + "\n", encoding="utf-8"
    )
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.request
    assert secret not in report.request, "the secret is removed"
    assert "\x07" not in report.request and "\x1b" not in report.request
    for line in report.request.splitlines():
        assert len(line) < 400


# ---------------------------------------------------------------------------
# The wiring: the step is asked once, the key is the user's, the notes say.
# ---------------------------------------------------------------------------


def test_the_step_is_asked_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    first = scanners.scanners_step(orch, "fix total")
    assert first is not None
    assert "calc.py" in first, "the request names the file"
    # The same facts: the cached verdict stands, no second run.
    second = scanners.scanners_step(orch, "fix total")
    assert second == first
    # The step is asked once per run, like every other fact step.
    assert quality_steps._MOST_REQUESTS["scanners"] == 1
    assert "scanners" in quality_steps._FACTS
    from src.core.orchestration.graph import goes_on

    assert set(quality_steps._MOST_REQUESTS) <= set(goes_on.WORDS)


def test_the_notes_say_what_ran_and_what_did_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    monkeypatch.setattr(scanners, "TABLE", (_fake_bandit_spec(tmp_path),))
    scanners.scanners_step(orch, "fix total")
    notes = test_notes.build_test_notes(orch, task="fix total", history=[])
    assert notes is not None
    assert "installed scanners" in notes.markdown


def test_the_scanners_key_is_the_users() -> None:
    from src.core import config_loader

    assert "scanners" in config_loader.UNTRUSTED_WORKSPACE_KEYS


def test_a_program_that_is_not_there_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not there: a line in the test notes, "not checked: …" — never "no
    findings"."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(NEW_CALC, encoding="utf-8")
    orch = _orch(repo, _snap("calc.py", None, False))
    spec = scanners.ScannerSpec(
        name="bandit", command=("definitely-not-a-program-" + "x",), files="python",
        targets=True, network=False, sends=False, parse="bandit",
    )
    monkeypatch.setattr(scanners, "TABLE", (spec,))
    report = scanners.scan_project(orch, "fix total", mode="local")
    assert report.status == "not_checked"
    assert report.ran == 0
    assert "not installed" in report.reason or "not installed" in " ".join(report.unchecked)
