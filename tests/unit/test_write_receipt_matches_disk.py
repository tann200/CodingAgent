"""FA26-F8: the write_file receipt must match the file on disk.

The auto-formatter runs after the write (S2-C).  The receipt's diff used to
be computed before that, so it described the text before formatting while
the disk held the formatted file (audit 2026-12-26, probe P7: the diff
shows pre-format text).  The diff is rebuilt from the formatted file; these
tests pin the receipt to the disk for the cases a real write meets, and the
quiet cases that must stay quiet.
"""

from __future__ import annotations

from pathlib import Path

from src.tools._file_io import _generate_write_diff, read_file, write_file
from src.tools.text_encoding import text_of

#: A project the formatter recognises: formatter_of walks up to the file's
#: project root and finds this before any .git.
_RUFF_PROJECT = "[tool.ruff]\n"
_CLEAN = "value = 1\n"
_UNCLEAN_WRITE = "value = {  'two':2  }\n"
_FORMATTED = 'value = {"two": 2}\n'  # what ruff format makes of _UNCLEAN_WRITE


def _ruff_project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text(_RUFF_PROJECT, encoding="utf-8")
    return tmp_path


def test_the_receipt_diff_matches_the_formatted_file_on_disk(tmp_path: Path) -> None:
    """The formatter rewrites the file after the write; the receipt must show
    the file as it is on disk, not the text before formatting."""
    _ruff_project(tmp_path)
    app = tmp_path / "app.py"
    app.write_bytes(_CLEAN.encode("utf-8"))  # ruff-clean before the write
    read_file("app.py", workdir=tmp_path)

    result = write_file("app.py", _UNCLEAN_WRITE, workdir=tmp_path)

    assert result["status"] == "ok", result
    assert result.get("formatted") is True, "the formatter must have run for this test to prove anything"
    on_disk = text_of(app)
    assert on_disk == _FORMATTED, "the formatter must have changed the written text"
    expected_diff, added, removed = _generate_write_diff(app, _CLEAN, on_disk, existed=True)
    assert result["diff"] == expected_diff
    assert (result["lines_added"], result["lines_removed"]) == (added, removed)


def test_a_new_file_receipt_comes_from_the_formatted_file(tmp_path: Path) -> None:
    """A new file is formatted too (run_formatter -> format_after_edit with
    an empty before); its all-added hunk must show the disk, not the intent."""
    _ruff_project(tmp_path)
    new = tmp_path / "brand.py"

    result = write_file("brand.py", _UNCLEAN_WRITE, workdir=tmp_path)

    assert result["status"] == "ok", result
    assert result.get("formatted") is True
    on_disk = text_of(new)
    assert on_disk == _FORMATTED
    expected_diff, added, removed = _generate_write_diff(new, "", on_disk, existed=False)
    assert result["diff"] == expected_diff
    assert (result["lines_added"], result["lines_removed"]) == (added, removed)


def test_a_project_without_a_formatter_keeps_the_diff_it_has(tmp_path: Path) -> None:
    """Something similar that is right and stays quiet: a .txt file in no
    formatter's book -- the disk holds the written text and the receipt
    already described it."""
    app = tmp_path / "notes.txt"
    app.write_bytes(_CLEAN.encode("utf-8"))
    read_file("notes.txt", workdir=tmp_path)

    result = write_file("notes.txt", _UNCLEAN_WRITE, workdir=tmp_path)

    assert result["status"] == "ok", result
    assert "formatted" not in result
    on_disk = text_of(app)
    assert on_disk == _UNCLEAN_WRITE
    expected_diff, _, _ = _generate_write_diff(app, _CLEAN, on_disk, existed=True)
    assert result["diff"] == expected_diff


def test_a_file_that_was_not_formatted_before_is_left_alone(tmp_path: Path) -> None:
    """FA26-76: a formatter runs only on files already in its form.  This
    file was not, so it is left as written and the receipt matches it."""
    _ruff_project(tmp_path)
    app = tmp_path / "app.py"
    before = "value  =  {  'a':1  }\n"  # not ruff-clean
    app.write_bytes(before.encode("utf-8"))
    read_file("app.py", workdir=tmp_path)

    result = write_file("app.py", "value = 2\n", workdir=tmp_path)

    assert result["status"] == "ok", result
    assert "formatted" not in result
    on_disk = text_of(app)
    assert on_disk == "value = 2\n"
    expected_diff, _, _ = _generate_write_diff(app, before, on_disk, existed=True)
    assert result["diff"] == expected_diff


def test_a_formatter_that_cannot_run_keeps_the_write_and_its_diff(tmp_path: Path) -> None:
    """gofmt is not on this machine: the formatter cannot run, the write
    stands, and the receipt describes the disk it wrote."""
    go = tmp_path / "main.go"

    result = write_file("main.go", "package  main\n", workdir=tmp_path)

    assert result["status"] == "ok", result
    assert "formatted" not in result
    on_disk = text_of(go)
    assert on_disk == "package  main\n"
    expected_diff, _, _ = _generate_write_diff(go, "", on_disk, existed=False)
    assert result["diff"] == expected_diff
