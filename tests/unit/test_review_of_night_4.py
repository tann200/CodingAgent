"""Found by the review of night 4: what the tests of the tickets did not try."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.quality import mistakes, scanners
from tests.unit.test_lint_only_repair_gate import _verify
from tests.unit.test_quality_mistakes import _history, _orch, _project, _snap, _thorough
from tests.unit.test_scanners import FAKE_BANDIT


@pytest.fixture(autouse=True)
def _allow_host_without_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)


# --- small mistakes on purpose ------------------------------------------------


@pytest.mark.parametrize(
    "name, line",
    [
        ("a.ts", "const names: Array<string> = list.map(x => x.name);"),
        ("a.cs", "    var found = new List<int>();"),
        ("a.rs", "fn total(items: &Vec<u32>) -> u32 {"),
        ("a.tsx", "  return <Panel>{total}</Panel>;"),
        ("a.php", "$total = $order->total;"),
        ("a.go", "    value := <-results"),
    ],
)
def test_a_sign_that_compares_nothing_is_not_changed(name, line):
    """``Array<=string>`` does not compile: every test fails, and the notes said "noticed by a test"."""
    assert mistakes._candidate_mistakes(name, "", line + "\n") == []


@pytest.mark.parametrize("line", [" * Returns a + b, or b when a < b.", "/* a >= b */", "-- a = 1 and b = 2", "<!-- a && b -->"])
def test_a_comment_over_several_lines_is_not_changed(line):
    """Every test passes with another word in a comment, so somebody was asked for a test of it."""
    assert mistakes._candidate_mistakes("a.ts", "", line + "\n") == []


def test_a_comparison_in_another_language_is_still_tried():
    found = mistakes._candidate_mistakes("a.ts", "", "if (age >= limit && age < most) {\n")
    assert [item.replacement for item in found] == [">", "<="]


def test_a_return_after_letters_of_another_language(tmp_path):
    text = 'def f(täht): return täht  # ööö\n'
    found = [m for m in mistakes._candidate_mistakes("a.py", "", text) if m.replacement == "None"]
    assert mistakes._apply(text, found[0]) == "def f(täht): return None  # ööö\n"


def test_tests_that_fail_in_the_copy_anyway_notice_nothing(tmp_path, monkeypatch):
    """A test that needs what the copy leaves out fails with every mistake. That is no "noticed"."""
    body = (
        "from pathlib import Path\nfrom calc import check\n\n\ndef test_check():\n"
        "    assert (Path(__file__).parents[1] / 'dist' / 'data.txt').is_file()\n    assert check(5, 3) is True\n"
    )
    _project(tmp_path, "def check(value, limit):\n    return value >= limit\n", body)
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "data.txt").write_text("x", encoding="utf-8")
    orch = _orch(tmp_path, _snap("calc.py", "def check(value, limit):\n    return True\n"), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    result = mistakes.check_mistakes(orch, _history(body))
    assert result.status == "not_checked" and result.noticed == 0, result
    assert "without a mistake" in result.reason


def test_the_check_of_mistakes_is_made_again_when_the_tests_are_green(tmp_path, monkeypatch):
    """First asked before the tests ran: the answer "not checked" must not stay when they are green later."""
    body = "from calc import check\n\n\ndef test_check():\n    assert check(5, 3) is True\n"
    _project(tmp_path, "def check(value, limit):\n    return value >= limit\n", body)
    orch = _orch(tmp_path, _snap("calc.py", "def check(value, limit):\n    return True\n"), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    assert mistakes.mistakes_step(orch, _history(body)[:5]) is None
    assert "calc.py:2" in str(mistakes.mistakes_step(orch, _history(body)))


# --- scanners -------------------------------------------------------------------


def _scan_orch(root: Path, *snaps: SimpleNamespace, step: str = "s") -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root), _step_snapshot_id=step, trusted=True,
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snaps), {})),
    )


def _script(tmp_path: Path, source: str) -> tuple:
    path = tmp_path / "program.py"
    path.write_text(source, encoding="utf-8")
    return (sys.executable, str(path))


def _spec(tmp_path: Path, name: str, source: str) -> scanners.ScannerSpec:
    from dataclasses import replace

    real = next(spec for spec in scanners.TABLE if spec.name == name)
    return replace(real, command=(*_script(tmp_path, source), *real.command[1:]))


def test_a_finding_that_was_repaired_is_gone_from_the_notes(tmp_path, monkeypatch):
    root = tmp_path / "p"
    root.mkdir()
    (root / "calc.py").write_text("x = 1  # ASSERT_HERE\n", encoding="utf-8")
    monkeypatch.setattr(scanners, "TABLE", (_spec(tmp_path, "bandit", FAKE_BANDIT),))
    orch = _scan_orch(root, _snap("calc.py", "x = 0\n"))
    assert "calc.py:1" in str(scanners.scanners_step(orch))
    (root / "calc.py").write_text("x = 1\n", encoding="utf-8")
    assert scanners.scanners_step(orch) is None
    assert getattr(orch, scanners._CACHE)[2].new == ()


def test_the_finding_that_is_shown_is_the_new_one(tmp_path):
    """The same rule in two files: the old one was shown and the new one counted as old."""
    root = tmp_path / "p"
    root.mkdir()
    (root / "a_old.py").write_text("x = 1\nassert x  # ASSERT_HERE\n", encoding="utf-8")
    (root / "b_new.py").write_text("assert x  # ASSERT_HERE\n", encoding="utf-8")
    source = FAKE_BANDIT.replace('"issue_text": "assert found: " + line.strip()', '"issue_text": "assert"').replace(
        "for name in sys.argv[1:]", "for name in reversed([n for n in sys.argv[1:] if n.endswith('.py')])")
    orch = _scan_orch(root, _snap("b_new.py", "x = 1\n"), _snap("a_old.py", "assert x  # ASSERT_HERE\n"))
    report = scanners.scan_project(orch, table=(_spec(tmp_path, "bandit", source),))
    assert [(item.file, report.old) for item in report.new] == [("b_new.py", 1)]


NPM = """
import json, pathlib
lock = pathlib.Path("package-lock.json")
if not lock.is_file():
    print(json.dumps({"error": {"code": "ENOLOCK"}})); raise SystemExit(1)
print(json.dumps({"vulnerabilities": {"old": {"severity": "high", "range": "<1", "via": [{"title": "old one"}]}}})); raise SystemExit(1)
"""


def test_old_findings_of_packages_stay_old_when_only_one_file_changed(tmp_path):
    """Only package.json changed: the lock file was missing in the text before, so everything was "new"."""
    root = tmp_path / "p"
    root.mkdir()
    (root / "package.json").write_text('{"name": "b"}', encoding="utf-8")
    (root / "package-lock.json").write_text("{}", encoding="utf-8")
    report = scanners.scan_project(
        _scan_orch(root, _snap("package.json", '{"name": "a"}')), table=(_spec(tmp_path, "npm-audit", NPM),), mode="online"
    )
    assert (report.new, report.old, report.request) == ((), 1, "")


def test_without_a_comparison_nobody_is_asked_about_old_findings(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "calc.py").write_text("x = 1  # ASSERT_HERE\n", encoding="utf-8")
    source = "import os\nif 'scanners-before' in os.getcwd():\n    print('no'); raise SystemExit(2)\n" + FAKE_BANDIT
    report = scanners.scan_project(
        _scan_orch(root, _snap("calc.py", "y = 1  # ASSERT_HERE\n")), table=(_spec(tmp_path, "bandit", source),)
    )
    assert report.request == ""
    assert any("could not be compared" in item for item in report.unchecked), report


OSV = """
import json, sys
files = [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "-L"]
assert files, sys.argv
print(json.dumps({"results": [{"source": {"path": "/x/" + files[0], "type": "lockfile"}, "packages": [
  {"package": {"name": "lodash", "version": "4.17.11", "ecosystem": "npm"},
   "vulnerabilities": [{"id": "GHSA-1", "summary": "Command Injection", "database_specific": {"severity": "HIGH"}}]}]}]}))
raise SystemExit(1)
"""


def test_what_osv_scanner_really_prints_is_read(tmp_path):
    """Its findings are below ``packages``; the reader looked one level higher and said "no findings"."""
    root = tmp_path / "p"
    root.mkdir()
    (root / "package-lock.json").write_text("{}", encoding="utf-8")
    report = scanners.scan_project(
        _scan_orch(root, _snap("package-lock.json", None, False)), table=(_spec(tmp_path, "osv-scanner", OSV),), mode="online"
    )
    assert [(item.rule, item.severity) for item in report.new] == [("GHSA-1", "high")]
    assert "lodash" in report.request and "Command Injection" in report.request


def test_osv_scanner_without_the_network_is_not_no_findings(tmp_path):
    """Tried with the real program: exit code 127 and an empty list of results."""
    root = tmp_path / "p"
    root.mkdir()
    (root / "package-lock.json").write_text("{}", encoding="utf-8")
    source = 'print(\'{"results": []}\'); raise SystemExit(127)\n'
    report = scanners.scan_project(
        _scan_orch(root, _snap("package-lock.json", "{ }")), table=(_spec(tmp_path, "osv-scanner", source),), mode="online"
    )
    assert report.ran == 0 and report.unchecked


GOVULN = """
import json
print(json.dumps({"config": {"protocol_version": "v1.0.0"}}, indent=2))
print(json.dumps({"osv": {"id": "GO-2024-1", "summary": "Endless loop in net/html"}}, indent=2))
for trace in ([{"module": "golang.org/x/net"}], [{"module": "golang.org/x/net", "package": "html", "function": "Parse"}]):
    print(json.dumps({"finding": {"osv": "GO-2024-1", "fixed_version": "v0.23.0", "trace": trace}}, indent=2))
"""


def test_what_govulncheck_really_prints_is_read(tmp_path):
    """Objects over several lines, the number in ``osv``, and the words in an object of their own."""
    root = tmp_path / "p"
    root.mkdir()
    (root / "go.mod").write_text("module x\n", encoding="utf-8")
    report = scanners.scan_project(
        _scan_orch(root, _snap("go.mod", None, False)), table=(_spec(tmp_path, "govulncheck", GOVULN),), mode="online"
    )
    assert [(item.rule, item.message) for item in report.new] == [("GO-2024-1", "Endless loop in net/html")]
    assert "GO-2024-1" in report.request


PIP = """
import json, sys
if "-r" not in sys.argv:
    print(json.dumps({"dependencies": [{"name": "of-codingagent-itself", "version": "1", "vulns": [{"id": "X", "description": "x"}]}]}))
else:
    print(json.dumps({"dependencies": [{"name": "requests", "version": "2.19.0", "vulns": [{"id": "PYSEC-2018-28", "description": "old"}]}]}))
raise SystemExit(1)
"""


def test_pip_audit_looks_at_the_project_and_not_at_our_own_packages(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "requirements.txt").write_text("requests==2.19.0\n", encoding="utf-8")
    report = scanners.scan_project(
        _scan_orch(root, _snap("requirements.txt", None, False)), table=(_spec(tmp_path, "pip-audit", PIP),), mode="online"
    )
    assert [item.rule for item in report.new] == ["PYSEC-2018-28"]
    assert "PYSEC-2018-28" in report.request, "a new package with a known hole is asked, also without a rating"


# --- repair of what only the linter complains about ------------------------------


@pytest.mark.asyncio
async def test_the_repair_does_not_touch_lines_the_run_did_not_write(tmp_path):
    """The file had an unused import before. Repairing the new one must not rewrite the old code of the user."""
    before = "import json\n\n\ndef add(a, b):\n    return a + b\n"
    after = "import json\nimport os\n\n\ndef add(a, b):\n    return a + b\n"
    result = await _verify(tmp_path, before=before, after=after)
    text = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "import json" in text, (text, result["verification_result"].get("lint_repair"))


# --- an app: sessions and settings -------------------------------------------------


def _server(folder: Path, **kwargs):
    pytest.importorskip("acp")
    from src.acp_server.agent import CodingAgentServer

    server = CodingAgentServer(**kwargs)
    return server


def _save(session_id: str, folder: Path) -> None:
    import time

    from src.core.session_snapshot import StoredSession, save_session

    save_session(StoredSession(
        version=1, session_id=session_id, task_name="t", working_dir=str(folder),
        messages=[{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi"}],
        message_count=2, turn_count=1, input_tokens=0, output_tokens=0,
        created_at="2026-12-31T00:00:00Z", timestamp=time.time(),
    ))


@pytest.fixture
def two_projects(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODINGAGENT_OFFLINE_TEST_ISOLATION", "1")
    monkeypatch.setenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES", "1")
    from src.tools import tools_config

    monkeypatch.setattr(tools_config, "_ACTIVE_PERMISSION_MODE", None)
    first, second = tmp_path / "one", tmp_path / "two"
    for folder in (first, second):
        (folder / ".codingAgent").mkdir(parents=True)
        (folder / ".codingAgent" / "settings.json").write_text(json.dumps({"permissionMode": "read_only"}), encoding="utf-8")
    return first, second


def test_a_yes_for_one_folder_is_no_yes_for_the_folder_of_a_saved_session(two_projects, monkeypatch):
    """``new_session`` keeps one window to one project; ``load_session`` took the trust along to another folder."""
    first, second = two_projects
    from acp import RequestError

    from src.tools.tools_config import get_active_permission_mode

    (first / ".codingAgent" / "settings.json").write_text('{"permissionMode": "workspace_write"}', encoding="utf-8")
    monkeypatch.setattr("src.core.orchestration.project_settings.settings_allowed", lambda *_a: True)
    _save("20261231-000000-abcd12", second)
    server = _server(first, workdir=str(first), trusted=True)

    async def journey():
        await server.new_session(cwd=str(first))
        with pytest.raises(RequestError, match="one project"):
            await server.load_session(cwd=str(second), session_id="20261231-000000-abcd12")
        with pytest.raises(RequestError, match="one project"):
            await server.new_session(cwd=str(second))
        mode = get_active_permission_mode()
        assert mode is not None and mode.value == "workspace_write", "the settings of the other folder counted"
        assert Path(server._session_dir) == first.resolve()

    asyncio.run(journey())


def test_a_saved_session_starts_with_the_settings_of_the_project(two_projects):
    """An app that starts with a saved session never read them: a project for reading only could be written."""
    first, _second = two_projects
    from src.tools.tools_config import get_active_permission_mode

    _save("20261231-000000-abcd12", first)
    server = _server(first, workdir=str(first), trusted=None)

    async def journey():
        await server.load_session(cwd=str(first), session_id="20261231-000000-abcd12")

    asyncio.run(journey())
    mode = get_active_permission_mode()
    assert mode is not None and mode.value == "read_only"


def test_the_name_of_a_saved_session_holds_no_secret(two_projects):
    first, _second = two_projects
    from src.acp_server import sessions

    secret = "sk-proj-" + "A1b2C3d4" * 5
    server = SimpleNamespace(
        _session_id="20261231-000000-abcd12", _session_dir=str(first),
        _orchestrator=SimpleNamespace(msg_mgr=SimpleNamespace(messages=[{"role": "user", "content": f"use {secret}"}])),
    )
    sessions.save_after_run(server)
    page, _next = sessions.list_project_sessions(str(first), None)
    assert page and secret[:20] not in str(page[0].title)


@pytest.mark.skipif(sys.platform == "win32", reason="the sandbox of Windows hides no folder")
def test_a_scanner_below_the_home_folder_is_shown_to_the_sandbox_and_nothing_else_is(tmp_path, monkeypatch):
    """``pipx`` puts a link into ``~/.local/bin``: the scanner was "not installed" on Linux although it is."""
    from src.core.quality.scanner_programs import visible

    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    tool = home / ".local" / "share" / "pipx" / "venvs" / "bandit"
    (tool / "bin").mkdir(parents=True)
    (tool / "bin" / "bandit").write_text(f"#!{tool}/bin/python\n", encoding="utf-8")
    (tool / "bin" / "python").symlink_to("/usr/bin/env")
    (home / ".local" / "bin").mkdir()
    link = home / ".local" / "bin" / "bandit"
    link.symlink_to(tool / "bin" / "bandit")
    program, shown = visible(str(link))
    assert program == str(tool / "bin" / "bandit") and shown == [str(tool)]
    own = home / "bin" / "trivy"
    own.parent.mkdir()
    own.write_text("x", encoding="utf-8")
    assert visible(str(own)) == (str(own), [str(own)]), "not the whole home folder"


@pytest.mark.parametrize(
    "name, small",
    [
        ("qwen4-35b-a3b", False), ("gemma-4-31b-it", False), ("nemotron-3.5-lightning-30b-a3b", False), ("qwen-2.3b", False),
        ("ministral-3b-latest", True), ("llama3.2:1b", True), ("gpt-6-nano", True), ("tinyllama", True),
    ],
)
def test_fast_takes_a_small_model_and_not_a_large_one_with_3b_in_its_name(name, small):
    from tui.tui_src.ui._slash_model_commands_mixin import _SMALL

    assert bool(_SMALL.search(name)) is small
