"""FA26-67: causes of long rounds in the benchmark of 2026-12-28 that were the fault of the harness."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph import reviewer
from src.core.orchestration.graph.reviewer import describe_change, read_checks, review_change
from src.tools._file_io import read_file, write_file


@pytest.fixture
def run(monkeypatch, tmp_path):
    def make(**files):
        before = []
        for name, (old, new) in files.items():
            name = name.replace("__", "/").replace("_dot_", ".")
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(new, encoding="utf-8")
            before.append(SimpleNamespace(path=name, content=old, exists=old is not None))
        manager = SimpleNamespace(_load_snapshot_data=lambda _: (before, {}))
        return SimpleNamespace(working_dir=str(tmp_path), rollback_manager=manager, _step_snapshot_id="s")

    return make


def test_the_reviewer_sees_pages_and_styles(run):
    """web-signup: it called index.html unchanged and cost six turns."""
    orch = run(
        index_dot_html=("<html>", '<html lang="en">'), style_dot_css=("a{}", "a{color:red}"), validate_dot_js=("a;", "b;"),
        README_dot_md=("old", "new words"), tests__test_a_dot_js=("a", "b"), scratch_dot_js=(None, "x"),
        **{"package-lock_dot_json": ("{}", '{"lock": 1}')},
    )
    change, size, _deleted = describe_change(orch)
    for text in ('lang="en"', "color:red", "+b;", "new words"):
        assert text in change
    assert "scratch" not in change and '"lock"' not in change and size == 4
    assert change.endswith("[changed too, but not shown: package-lock.json, tests/test_a.js]")


def test_a_deletion_is_reviewed_not_skipped(tmp_path, monkeypatch):
    """The run deleted a file: the reviewer must see the deletion in the diff, and a
    deletion-only change must not pass review vacuously.  Bug-hunt: the deleted file
    was invisible and review_change returned "no problems" without ever asking a model."""
    (tmp_path / "project").mkdir()
    snapshot = [SimpleNamespace(path="deprecated.py", content="def old():\n    return 1\n", exists=True)]
    orch = SimpleNamespace(
        working_dir=str(tmp_path / "project"), _step_snapshot_id="step_1",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (snapshot, {})),
    )
    # The file existed before the run; the run deleted it, so it is not on disk now.
    text, size, deleted = describe_change(orch)
    assert "-def old():" in text and "deprecated.py" in text
    assert deleted is True and "+++ /dev/null (deleted)" in text
    asked = []

    async def ask(*_):
        asked.append(1)
        return "NO PROBLEMS"

    monkeypatch.setattr(reviewer, "ask_reviewer", ask)
    review = asyncio.run(review_change(orch, "Delete the deprecated module."))
    assert asked, "a deletion-only change must be looked at, not passed vacuously"
    assert review is not None and review.problems == ()
    assert "deprecated.py" in review.change


def _answers(monkeypatch, *answers):
    left = list(answers)

    async def ask(*_):
        return left.pop(0)

    monkeypatch.setattr(reviewer, "ask_reviewer", ask)
    return left


CHANGE = {"a_dot_py": ("x = 1\n", "if x:\n    y = 2\n    z = 3\n    w = 4\n")}


def test_an_answer_without_form_is_asked_for_once_more(run, monkeypatch):
    left = _answers(monkeypatch, "Looks fine to me.", "CHECK: a | b | does it\nNO PROBLEMS", "never")
    assert asyncio.run(review_change(run(**CHANGE), "Do it")).problems == () and left == ["never"]
    _answers(monkeypatch, "Hm.", "Hm.")
    assert asyncio.run(review_change(run(**CHANGE), "Do it")) is None


def test_checks_alone_are_an_answer():
    line = "CHECK: a sentence | the code | {}\n"
    assert read_checks(line.format("does it") * 3) is not None
    assert read_checks(line.format("does it") * 2 + "CHECK: the last one is cut o") is not None
    for text in ("", line.format("does it"), line.format("does it") * 2 + line.format("breaks it"), line.format("unclear") * 3):
        assert read_checks(text) is None


@pytest.mark.parametrize("old,sent,kept", [
    (b"a\nb\n", "a\nc", b"a\nc\n"),
    (b"a\r\nb\r\n", "a\nc", b"a\r\nc\r\n"),
    (b"a\r\nb\r\n", "a\r\nc\r\n", b"a\r\nc\r\n"),
    (b"a\nb", "a\nc", b"a\nc"),
    (b"a\r\nb\n", "a\nc\n", b"a\nc\n"),
    (b"a\n", "", b""),
    (b"", "a", b"a"),
    (None, "a\nb", b"a\nb"),
])
def test_a_rewritten_file_keeps_its_endings(tmp_path, old, sent, kept):
    path = tmp_path / "notes.txt"
    if old is not None:
        path.write_bytes(old)
        read_file("notes.txt", workdir=tmp_path)
    assert write_file("notes.txt", sent, workdir=tmp_path)["status"] == "ok"
    assert path.read_bytes() == kept


def test_the_same_text_is_no_change(tmp_path):
    (tmp_path / "notes.txt").write_bytes(b"a\r\nb\r\n")
    read_file("notes.txt", workdir=tmp_path)
    result = write_file("notes.txt", "a\nb", workdir=tmp_path)
    assert result["status"] == "no_change" and Path(tmp_path / "notes.txt").read_bytes() == b"a\r\nb\r\n"
