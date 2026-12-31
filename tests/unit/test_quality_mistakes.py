"""D7: would the tests notice a small mistake?

The honest question about a test is not "does it pass" but "would it notice a
mistake".  The ``mistakes`` step takes the lines the run added, turns one sign
of each into its neighbour (``>=`` into ``>``, ``and`` into ``or``, a return
into ``None``), one mistake at a time, and runs the tests of the run with it.
A mistake every test still passes is a line no test tries: the step ``mistakes``
names at most three of them and asks for a test that notices it, or one sentence
why it makes no difference.  Only with ``"effort": "thorough"``.

These tests get it the way a user does — through real pytest runs over a real
copy — and break it on purpose: a border that no test tries is named, a test
for it leaves nobody asked, a sign in a text stays, an endless loop is killed by
the time limit and counts as noticed, normal effort is not asked, and the real
project is left byte for byte.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core import config_loader
from src.core.orchestration.graph import quality_steps
from src.core.quality import mistakes, proof

#: A change that adds a border the test below does not try.
BEFORE_CHECK = "def check(value, limit):\n    return True\n"
AFTER_CHECK = "def check(value, limit):\n    return value >= limit\n"
TEST_NO_BORDER = "from calc import check\n\n\ndef test_check():\n    assert check(5, 3) is True\n"
TEST_WITH_BORDER = (
    "from calc import check\n\n\n"
    "def test_check():\n"
    "    assert check(5, 3) is True\n"
    "    assert check(3, 3) is True\n"
)


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str], exists: bool = True) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=exists)


def _call(cid: str, name: str, **args: Any) -> Dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def _reply(cid: str, content: Dict[str, Any]) -> Dict[str, Any]:
    return {"role": "tool", "tool_call_id": cid, "content": json.dumps(content)}


def _history(test_content: str, *, test: str = "tests/test_calc.py") -> List[Dict[str, Any]]:
    """A history the mistakes check stands on: the edit, the new test, and a
    test run that passed after it."""
    return [
        {"role": "user", "content": "add the border check"},
        _call("c1", "edit_file", path="calc.py", old_string="return True", new_string="return value >= limit"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path=test, content=test_content),
        _reply("c2", {"ok": True}),
        _call("c3", "run_tests", test_files=[test]),
        _reply("c3", {"status": "ok"}),
    ]


def _project(root: Path, after: str, test_content: str, *, test: str = "tests/test_calc.py") -> None:
    (root / "calc.py").write_text(after, encoding="utf-8")
    (root / "tests").mkdir(exist_ok=True)
    (root / test).write_text(test_content, encoding="utf-8")


def _thorough(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: "thorough")


def _fingerprints(root: Path) -> Dict[str, str]:
    """Every project file and its bytes; the harness's own run log is not the project."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".codingAgent" not in path.relative_to(root).parts
    }


# ---------------------------------------------------------------------------
# The alarms of the ticket
# ---------------------------------------------------------------------------


def test_a_border_no_test_tries_is_named(tmp_path, monkeypatch):
    """The run added ``value >= limit``; the test only tries ``5, 3``, never the
    border ``3, 3``.  With ``>`` instead of ``>=`` every test still passes, so
    the step names it."""
    _project(tmp_path, AFTER_CHECK, TEST_NO_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    request = mistakes.mistakes_step(orch, _history(TEST_NO_BORDER), "add the border check")
    assert request is not None, "a border no test tries is asked"
    assert "calc.py:2" in request
    assert "with > instead of >=" in request
    assert "every test still passes" in request
    # Asked once: the second call with the same facts answers from the cache.
    again = mistakes.mistakes_step(orch, _history(TEST_NO_BORDER), "add the border check")
    assert again == request
    known = getattr(orch, mistakes._CACHE)
    assert known[2].status == "checked"
    assert len(known[2].unnoticed) == 1


def test_a_test_for_the_border_leaves_nobody_asked(tmp_path, monkeypatch):
    """The same change, but the test tries the border ``3, 3``: with ``>`` the
    test fails, so the mistake is noticed and nobody is asked."""
    _project(tmp_path, AFTER_CHECK, TEST_WITH_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    request = mistakes.mistakes_step(orch, _history(TEST_WITH_BORDER), "add the border check")
    assert request is None, "a test for the border notices the mistake"
    known = getattr(orch, mistakes._CACHE)
    assert known[2].status == "checked"
    assert known[2].ran >= 1
    assert known[2].noticed >= 1
    assert not known[2].unnoticed


def test_a_mistake_in_one_file_does_not_leak_into_another(tmp_path, monkeypatch):
    """A change in two files: the first file's mistake is noticed by its test,
    the second file's is not tried by any test.  Every earlier mistake is put
    back before the next attempt, so the second file's lines are judged on
    their own — and named.  (Before the put-back, the first file's last
    mistake was still in the copy and made every later attempt fail.)"""
    before_a = "def is_ok(value, limit):\n    return True\n"
    after_a = "def is_ok(value, limit):\n    return value >= limit\n"
    before_b = "def other(value, limit):\n    return True\n"
    after_b = "def other(value, limit):\n    return value >= limit\n"
    test_text = "from calc import is_ok\n\n\ndef test_is_ok():\n    assert is_ok(3, 3) is True\n"
    (tmp_path / "calc.py").write_text(after_a, encoding="utf-8")
    (tmp_path / "other.py").write_text(after_b, encoding="utf-8")
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_calc.py").write_text(test_text, encoding="utf-8")
    orch = _orch(
        tmp_path,
        _snap("calc.py", before_a),
        _snap("other.py", before_b),
        _snap("tests/test_calc.py", None, False),
    )
    _thorough(monkeypatch)
    history = [
        {"role": "user", "content": "add the two borders"},
        _call("c1", "edit_file", path="calc.py", old_string="return True", new_string="return value >= limit"),
        _reply("c1", {"ok": True}),
        _call("c2", "edit_file", path="other.py", old_string="return True", new_string="return value >= limit"),
        _reply("c2", {"ok": True}),
        _call("c3", "write_file", path="tests/test_calc.py", content=test_text),
        _reply("c3", {"ok": True}),
        _call("c4", "run_tests", test_files=["tests/test_calc.py"]),
        _reply("c4", {"status": "ok"}),
    ]
    result = mistakes.check_mistakes(orch, history, "add the two borders")
    assert result.status == "checked"
    assert result.ran == 4, "two signs in each of the two files"
    assert result.noticed == 2, "the test for calc.py notices both of its mistakes"
    assert {item.path for item in result.unnoticed} == {"other.py"}, (
        "other.py is judged on its own: no test calls it"
    )
    assert len(result.unnoticed) == 2


def test_a_triple_equals_is_not_a_double_equals_with_a_stray():
    """Review of night 4: ``===`` is one sign, not ``==`` with a stray ``=``.
    The pattern must not match the second ``=`` of ``===`` (nor the second
    ``!`` of ``!==``) and offer ``=!=`` — a description that misstates the
    line.  A standalone ``==`` / ``!=`` still offers its neighbour, and the
    description names the sign that is really there."""
    before = "const done = false;\n"
    after = (
        "const done = false;\n"
        "if (x === y) { keep(x); }\n"
        "if (x !== y) { keep(y); }\n"
        "if (x == y) { keep(x); }\n"
        "if (x != y) { keep(y); }\n"
    )
    found = mistakes._candidate_mistakes("app.js", before, after)
    by_line: Dict[int, List[Any]] = {}
    for item in found:
        by_line.setdefault(item.line, []).append(item)
    assert not by_line.get(2), "=== offers no broken ==/!= swap"
    assert not by_line.get(3), "!== offers no broken !=/== swap"
    assert [(m.replacement, m.description) for m in by_line.get(4, [])] == [
        ("!=", "with != instead of ==")
    ], "a standalone == still offers its neighbour"
    assert [(m.replacement, m.description) for m in by_line.get(5, [])] == [
        ("==", "with == instead of !=")
    ]


def test_a_file_that_cannot_be_read_back_is_still_put_back(tmp_path, monkeypatch):
    """Review of night 4: when a touched file can no longer be read from the
    real project, the put-back must not leave its earlier mistake in the copy —
    every other file is the original text, however the read ends.  (Before the
    review fix, the failed read left the first file's last mistake in the copy,
    and the second file's attempts were judged with two mistakes at once.)"""
    before_a = "def is_ok(value, limit):\n    return True\n"
    after_a = "def is_ok(value, limit):\n    return value >= limit\n"
    before_b = "def other(value, limit):\n    return True\n"
    after_b = "def other(value, limit):\n    return value >= limit\n"
    test_text = "from calc import is_ok\n\n\ndef test_is_ok():\n    assert is_ok(3, 3) is True\n"
    (tmp_path / "calc.py").write_text(after_a, encoding="utf-8")
    (tmp_path / "other.py").write_text(after_b, encoding="utf-8")
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_calc.py").write_text(test_text, encoding="utf-8")
    orch = _orch(
        tmp_path,
        _snap("calc.py", before_a),
        _snap("other.py", before_b),
        _snap("tests/test_calc.py", None, False),
    )
    _thorough(monkeypatch)
    history = [
        {"role": "user", "content": "add the two borders"},
        _call("c1", "edit_file", path="calc.py", old_string="return True", new_string="return value >= limit"),
        _reply("c1", {"ok": True}),
        _call("c2", "edit_file", path="other.py", old_string="return True", new_string="return value >= limit"),
        _reply("c2", {"ok": True}),
        _call("c3", "write_file", path="tests/test_calc.py", content=test_text),
        _reply("c3", {"ok": True}),
        _call("c4", "run_tests", test_files=["tests/test_calc.py"]),
        _reply("c4", {"status": "ok"}),
    ]

    # Once a mistake is in the copy, reading calc.py back from the real
    # project fails — the put-back has no text to work with.
    real_read_text = Path.read_text
    copy_dirs: List[Path] = []
    real_project_copy = mistakes.project_copy

    def recording_project_copy(root: Path):
        stack = real_project_copy(root)
        entered: List[Any] = []

        class _Recording:
            def __enter__(self) -> Path:
                entered.append(stack.__enter__())
                copy_dirs.append(entered[-1])
                return entered[-1]

            def __exit__(self, *exc: Any) -> None:
                stack.__exit__(*exc)

        return _Recording()

    def guarded_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name == "calc.py" and copy_dirs:
            copy = copy_dirs[-1]
            copied = copy / "calc.py"
            real = self
            if copied.is_file() and real.is_file():
                if copied.read_bytes() != real.read_bytes():
                    raise OSError(44, "No space left on device")  # simulated read failure
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(mistakes, "project_copy", recording_project_copy)
    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    result = mistakes.check_mistakes(orch, history, "add the two borders")
    assert result.status == "checked"
    assert result.ran == 4, "every mistake is tried, however the read ends"
    assert result.noticed == 2, "the test for calc.py notices both of its mistakes"
    assert {item.path for item in result.unnoticed} == {"other.py"}, (
        "other.py is judged on its own: no test calls it"
    )
    assert len(result.unnoticed) == 2


def test_a_sign_in_a_text_stays():
    """The only ``>=`` of a line sits inside a text: it is no candidate, and
    applying the real candidate of another line leaves the text alone."""
    before = "def f():\n    pass\n"
    after = 'def f():\n    note = "a >= b"\n    if 1 >= 0:\n        return note\n'
    found = mistakes._candidate_mistakes("calc.py", before, after)
    # The ``>=`` inside the text is no candidate; the real one is.
    assert all(not (m.line == 2) for m in found), "the text line offers no mistake"
    real = [m for m in found if m.line == 3 and m.replacement == ">"]
    assert real, "the real >= of line 3 is a candidate"
    applied = mistakes._apply(after, real[0])
    assert 'note = "a >= b"' in applied, "the sign in the text stays"
    assert "if 1 > 0:" in applied, "the real sign is the one that changed"


def test_an_endless_loop_ends_and_counts_as_noticed(tmp_path, monkeypatch):
    """A mistake that makes a loop never end is killed by the time limit and
    counts as noticed — the check stops, it does not hang."""
    before = "def countdown(n):\n    total = 0\n    return total\n"
    after = (
        "def countdown(n):\n"
        "    total = 0\n"
        "    while n < 5:\n"
        "        total = total + n\n"
        "        n = n + 1\n"
        "    return total\n"
    )
    (tmp_path / "loop.py").write_text(after, encoding="utf-8")
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_loop.py").write_text(
        "from loop import countdown\n\n\ndef test_count():\n    assert countdown(0) == 0\n",
        encoding="utf-8",
    )
    orch = _orch(tmp_path, _snap("loop.py", before), _snap("tests/test_loop.py", None, False))
    _thorough(monkeypatch)

    runs: List[int] = []

    def stopped(*args: Any, **kwargs: Any):
        runs.append(1)
        if len(runs) == 1:
            return {"tests/test_loop.py": "passed"}, []
        raise subprocess.TimeoutExpired(cmd="pytest", timeout=1)

    # Without a mistake the test passes; with one the loop is endless and the limit kills it.
    monkeypatch.setattr(proof, "_run_tests", stopped)
    history = [
        {"role": "user", "content": "add the countdown"},
        _call("c1", "edit_file", path="loop.py", old_string="total = 0",
              new_string="total = 0\n    while n < 5:\n        total = total + n\n        n = n + 1"),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path="tests/test_loop.py", content="x"),
        _reply("c2", {"ok": True}),
        _call("c3", "run_tests", test_files=["tests/test_loop.py"]),
        _reply("c3", {"status": "ok"}),
    ]
    result = mistakes.check_mistakes(orch, history, "add the countdown")
    assert result.status in ("checked", "not_checked")
    assert result.ran >= 1, "the mistake was tried"
    assert result.noticed >= 1, "the endless loop counts as noticed"
    assert not result.unnoticed


def test_normal_effort_is_not_asked(tmp_path, monkeypatch):
    """With ``effort`` normal (the default) the step stays silent, however the
    change looks."""
    _project(tmp_path, AFTER_CHECK, TEST_NO_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: "normal")
    result = mistakes.check_mistakes(orch, _history(TEST_NO_BORDER), "add the border check")
    assert result.status == "off"
    assert mistakes.mistakes_step(orch, _history(TEST_NO_BORDER), "add the border check") is None


def test_the_project_is_left_byte_for_byte(tmp_path, monkeypatch):
    """The check runs in a copy; the real project is never touched."""
    _project(tmp_path, AFTER_CHECK, TEST_NO_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    before = _fingerprints(tmp_path)
    mistakes.mistakes_step(orch, _history(TEST_NO_BORDER), "add the border check")
    assert _fingerprints(tmp_path) == before


def test_a_secret_in_the_value_is_not_in_the_ask(tmp_path, monkeypatch):
    """The description names the return value; when that value is a
    key-shaped literal, the ask carries the redacted form, not the key."""
    key = "sk-" + "a1b2c3d4e5f6g7h8i9j0"  # key-shaped: 20 alphanumeric after sk-
    before = "def token():\n    return True\n"
    after = f'def token():\n    return "{key}"\n'
    (tmp_path / "calc.py").write_text(after, encoding="utf-8")
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_calc.py").write_text(
        "from calc import token\n\n\ndef test_imports():\n    assert callable(token)\n",
        encoding="utf-8",
    )
    orch = _orch(tmp_path, _snap("calc.py", before), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    history = [
        {"role": "user", "content": "return the token"},
        _call("c1", "edit_file", path="calc.py", old_string="return True",
              new_string=f'return "{key}"'),
        _reply("c1", {"ok": True}),
        _call("c2", "write_file", path="tests/test_calc.py", content="x"),
        _reply("c2", {"ok": True}),
        _call("c3", "run_tests", test_files=["tests/test_calc.py"]),
        _reply("c3", {"status": "ok"}),
    ]
    request = mistakes.mistakes_step(orch, history, "return the token")
    assert request is not None, "the return is not tried by any test"
    assert "[REDACTED]" in request
    assert key not in request


def test_the_step_is_asked_through_the_graph(tmp_path, monkeypatch):
    """The wiring: ``_missing`` carries the mistakes request once, like every
    other fact step."""
    _project(tmp_path, AFTER_CHECK, TEST_NO_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    assert quality_steps._MOST_REQUESTS["mistakes"] == 1
    assert "mistakes" in quality_steps._FACTS
    from src.core.orchestration.graph import goes_on

    assert "mistakes" in goes_on.WORDS
    missing = quality_steps._missing(orch, _history(TEST_NO_BORDER), "add the border check")
    assert "mistakes" in missing, "the graph asks for the unnoticed border"
    assert "calc.py:2" in missing["mistakes"]
    assert "every test still passes" in missing["mistakes"]


def test_the_notes_say_how_many_mistakes_were_tried(tmp_path, monkeypatch):
    """The test notes carry what the mistake check found: how many were tried
    and how many a test noticed."""
    from src.core.security.change_review import test_notes

    _project(tmp_path, AFTER_CHECK, TEST_NO_BORDER)
    orch = _orch(tmp_path, _snap("calc.py", BEFORE_CHECK), _snap("tests/test_calc.py", None, False))
    _thorough(monkeypatch)
    mistakes.mistakes_step(orch, _history(TEST_NO_BORDER), "add the border check")
    notes = test_notes.build_test_notes(orch, task="add the border check", history=_history(TEST_NO_BORDER))
    assert notes is not None
    assert "small-mistake check tried" in notes.markdown
