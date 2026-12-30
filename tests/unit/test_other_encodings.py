"""FE30-9: a file in another encoding than UTF-8 can be read and changed, and keeps it."""
import codecs

import pytest

from src.tools._edit_tools import edit_file_atomic, multiedit
from src.tools._file_io import read_file, write_file
from src.tools.text_encoding import encoding_of

_TEXT = "straße\r\nzwei\r\n"
_FILES = {
    "cp1252": _TEXT.encode("cp1252"),
    "latin-1 with a byte that Windows does not know": b"a\x81\r\nzwei\r\n",
    "utf-16-le": codecs.BOM_UTF16_LE + _TEXT.encode("utf-16-le"),
    "utf-16-be": codecs.BOM_UTF16_BE + _TEXT.encode("utf-16-be"),
    "utf-8 with a mark": codecs.BOM_UTF8 + _TEXT.encode(),
}


@pytest.mark.parametrize("raw", _FILES.values(), ids=_FILES)
def test_only_the_changed_letters_change(tmp_path, raw):
    path = tmp_path / "w.txt"
    path.write_bytes(raw)
    shown = read_file("w.txt", workdir=tmp_path)
    assert shown["status"] == "ok" and "zwei" in shown["content"]
    wide = b"\0" in raw
    two, three = ("zwei", "drei")
    encode = (lambda t: t.encode("utf-16-le" if raw.startswith(codecs.BOM_UTF16_LE) else "utf-16-be")) if wide else str.encode
    assert edit_file_atomic("w.txt", two, three, workdir=tmp_path)["status"] == "ok"
    assert path.read_bytes() == raw.replace(encode(two), encode(three))
    assert multiedit("w.txt", [{"old_string": three, "new_string": two}], workdir=tmp_path)["status"] == "ok"
    assert path.read_bytes() == raw


def test_a_letter_that_does_not_fit_is_refused_and_the_file_stays(tmp_path):
    path = tmp_path / "w.txt"
    path.write_bytes(_FILES["cp1252"])
    read_file("w.txt", workdir=tmp_path)
    result = write_file("w.txt", "straße 日本\r\n", workdir=tmp_path)
    assert result["status"] == "error" and "cp1252" in result["error"]
    with pytest.raises(ValueError, match="cp1252"):
        edit_file_atomic("w.txt", "zwei", "日", workdir=tmp_path)
    assert path.read_bytes() == _FILES["cp1252"]
    assert [one.name for one in tmp_path.iterdir()] == ["w.txt"]


def test_a_whole_new_text_keeps_the_encoding(tmp_path):
    (tmp_path / "w.txt").write_bytes(_FILES["cp1252"])
    read_file("w.txt", workdir=tmp_path)
    assert write_file("w.txt", "größe\n", workdir=tmp_path)["status"] == "ok"
    assert (tmp_path / "w.txt").read_bytes() == "größe\r\n".encode("cp1252")
    assert write_file("new.txt", "größe\n", workdir=tmp_path)["status"] == "ok"
    assert (tmp_path / "new.txt").read_bytes() == "größe\n".encode()


@pytest.mark.parametrize("raw", [b"\x89PNG\r\n\x1a\n\0\0", b"\x7fELF\x02\x01\x01\0", b"\xff\xfe\0\0a\0\0\0", b"\xe9\x01\x02", b"abc\0def"])
def test_other_files_are_no_text(raw):
    assert encoding_of(raw) is None


def test_a_letter_that_is_cut_in_half():
    assert encoding_of("aß".encode()[:-1], cut=True) == "utf-8"
    assert encoding_of("ab".encode("utf-16")[:-1], cut=True) == "utf-16-le"
