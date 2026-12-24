from __future__ import annotations



def test_write_file_returns_diff_on_change(tmp_path):
    from src.tools.file_tools import write_file

    target = tmp_path / "foo.py"
    # Ensure file does not exist yet
    if target.exists():
        target.unlink()
    result = write_file("foo.py", "x = 1\n", workdir=tmp_path)
    assert result.get("status") == "ok"
    assert "diff" in result
    assert "@@" in result["diff"]


def test_write_file_no_change_has_no_diff(tmp_path):
    from src.tools.file_tools import write_file, read_file

    target = tmp_path / "bar.py"
    target.write_text("y = 2\n", encoding="utf-8")
    read_file("bar.py", workdir=tmp_path)
    result = write_file("bar.py", "y = 2\n", workdir=tmp_path)
    assert result.get("status") == "no_change"
    # no diff key expected for no_change
    assert "diff" in result and result.get("diff") == ""


def test_write_file_rejects_new_syntax_error_and_preserves_original(tmp_path):
    from src.tools.file_tools import write_file, read_file

    target = tmp_path / "bad.py"
    target.write_text("def ok():\n    return 1\n", encoding="utf-8")
    read_file("bad.py", workdir=tmp_path)

    result = write_file("bad.py", "def broken(:\n    return 1\n", workdir=tmp_path)

    assert result.get("status") == "error"
    assert "Pre-write verification failed" in result.get("error", "")
    assert target.read_text(encoding="utf-8") == "def ok():\n    return 1\n"


def test_write_file_preserves_crlf_content_verbatim(tmp_path, monkeypatch):
    """DE26-6 regression: write_file must write content verbatim, byte for byte.

    On Windows (core.autocrlf=true) workspace files routinely carry CRLF
    endings and read_file serves them verbatim; a verbatim-or-minor-edit
    rewrite must not corrupt them.  The old code wrote with newline=None
    whenever the preview gate was off (the default), so Python translated
    every "\n" to os.linesep and CRLF content became "\r\r\n" -- invisible
    in the pre-write diff receipt.  os.linesep is patched so the regression
    is caught on any host platform.
    """
    import os

    from src.tools.file_tools import read_file, write_file

    target = tmp_path / "crlf.txt"
    target.write_bytes(b"line1\r\nline2\r\nline3\r\n")
    # Read-before-write guard; read_file serves the CRLF content verbatim.
    read_file("crlf.txt", workdir=tmp_path)

    monkeypatch.setattr(os, "linesep", "\r\n")  # simulate Windows on any host
    edited = "line1\r\nline2 edited\r\nline3\r\n"
    result = write_file("crlf.txt", edited, workdir=tmp_path)

    assert result.get("status") == "ok"
    raw = target.read_bytes()
    assert raw == edited.encode("utf-8"), (
        f"write_file translated newlines (DE26-6 corruption): {raw!r}"
    )
    assert b"\r\r\n" not in raw
