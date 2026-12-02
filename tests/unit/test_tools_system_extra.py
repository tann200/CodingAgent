from src.tools.system_tools import grep


def test_grep_tool(tmp_path):
    # Setup files
    (tmp_path / "file1.txt").write_text("hello world\nthis is a test\n")
    (tmp_path / "file2.txt").write_text("no match here\n")

    # Test valid grep
    res = grep("world", path=".", workdir=tmp_path)
    assert "world" in str(res)

    # Test no match
    res = grep("nonexistent", path=".", workdir=tmp_path)
    assert "not found" in str(res).lower()

    # Test error (e.g. invalid path)
    res = grep("world", path="nonexistent_dir", workdir=tmp_path)
    assert "error" in res or "not found" in str(res).lower()
