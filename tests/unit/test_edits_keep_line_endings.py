"""FE30-3: a changed line gets the line ending of its file, on every system.

A model sends ``\\n``.  In a file with ``\\r\\n`` an edit over several lines left both kinds; on Windows
an edit of a file with ``\\n`` gave every line of it ``\\r\\n``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.tools import _edit_tools
from src.tools._edit_matcher import with_line_endings_of

CRLF = b"import os\r\n\r\ndef f():\r\n    return 1\r\n"
LF = CRLF.replace(b"\r\n", b"\n")


def _file(folder: Path, content: bytes) -> None:
    from src.tools.guardrails import mark_file_read

    (folder / "w.py").write_bytes(content)
    mark_file_read(str((folder / "w.py").resolve()))


def _edits(folder: Path):
    old, new = "def f():\n    return 1", "def f():\n    x = 2\n    return x"
    patch = "@@ -3,2 +3,3 @@\n def f():\n-    return 1\n+    x = 2\n+    return x\n"
    return {
        "atomic": lambda: _edit_tools.edit_file_atomic("w.py", old, new, workdir=folder, user_approved=True),
        "multi": lambda: _edit_tools.multiedit("w.py", [{"old_string": old, "new_string": new}], workdir=folder, user_approved=True),
        "patch": lambda: _edit_tools.edit_file("w.py", patch, workdir=folder, user_approved=True),
        "lines": lambda: _edit_tools.edit_by_line_range("w.py", 4, 4, "    x = 2\n    return x", workdir=folder, user_approved=True),
    }


@pytest.mark.parametrize("how", ["atomic", "multi", "patch", "lines"])
@pytest.mark.parametrize("before", [CRLF, LF])
@pytest.mark.parametrize("separator", ["\n", "\r\n"])
def test_the_line_ending_of_the_file_stays(tmp_path, monkeypatch, how, before, separator):
    real = os.fdopen  # text mode without ``newline`` writes the separator of the system
    monkeypatch.setattr(_edit_tools.os, "fdopen", lambda fd, *a, **k: real(fd, *a, **{**k, "newline": separator if k.get("newline") is None else k["newline"]}))
    _file(tmp_path, before)
    result = _edits(tmp_path)[how]()
    assert result["status"] == "ok", result
    after = (tmp_path / "w.py").read_bytes()
    assert after.replace(b"\r\n", b"\n") == LF.replace(b"return 1", b"x = 2\n    return x")
    bare = after.count(b"\n") - after.count(b"\r\n")
    assert (bare == 0) if before is CRLF else (b"\r" not in after), after
    assert after.count(b"\r\r") == 0


def test_a_file_with_both_kinds_follows_the_lines_around():
    text = "a\r\nb\r\nc\nd\ne\n"
    assert with_line_endings_of(text, 0, 4, "x\ny") == "x\r\ny"
    assert with_line_endings_of(text, 6, 10, "x\ny") == "x\ny"
    assert with_line_endings_of("one line", 0, 3, "x\ny") == "x\ny"
    assert with_line_endings_of("a\r\nb", 3, 4, "x\r\ny\nz") == "x\r\ny\r\nz"


def test_the_difference_of_a_file_without_a_last_line_break_is_readable(tmp_path):
    _file(tmp_path, b"a = 1\nb")
    result = _edit_tools.edit_file_atomic("w.py", "b", "c", workdir=tmp_path, user_approved=True)
    assert (result["lines_added"], result["lines_removed"]) == (1, 1), result["diff"]
    assert "-b\n" in result["diff"] and "+c\n" in result["diff"]
