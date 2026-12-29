"""FA26-55: delete_file on a folder says it is a folder.

Audit runs: `delete_file` on a folder answered "you must read it
first" eight times in three runs — a folder can never be read (read_file
reads files), so the agent kept re-reading and stayed blocked.  The rule
for a folder is its files: a folder whose files the session all read or
made is known, and delete_file removes it; a folder holding files the
session does not know says that it is a folder and names the unknown
ones.  A read file counts as known, not only a made one: the guardrail's
rule is knowledge, and a file the session read is known (recorded in
the day report as an interpretation of the ticket's "made in this run").
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.tools.guardrails import (
    _ACTIVE_ORCHESTRATOR_VAR,
    check_read_before_write,
    mark_file_read,
    remember_file_version,
    reset_guardrail_state,
)


def _orch(wd: Path) -> SimpleNamespace:
    """A minimal orchestrator whose session knows nothing yet."""
    return SimpleNamespace(
        _session_read_files=set(),
        _session_modified_files=set(),
        working_dir=str(wd),
    )


def _made_in_session(orch: SimpleNamespace, path: Path) -> None:
    """What the pipeline records for a successful write_file (post_hooks)."""
    resolved = str(path.resolve())
    orch._session_modified_files.add(resolved)
    remember_file_version(orch, resolved, written=True)


def _no_preview_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """The preview confirmation flag is process-global; pin it off here."""
    monkeypatch.setattr("src.tools.tools_config._REQUIRE_PREVIEW_CONFIRMATION", False)


def test_a_folder_says_it_is_a_folder_and_names_its_unknown_files(
    tmp_path: Path,
) -> None:
    reset_guardrail_state()
    tree = tmp_path / "old_tree"
    tree.mkdir()
    (tree / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tree / "b.py").write_text("y = 2\n", encoding="utf-8")
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        err = check_read_before_write(str(tree))
        assert err.get("requires_read_first") is True
        assert "is a folder, not a file" in err["error"]
        assert "a.py" in err["error"] and "b.py" in err["error"]
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_folder_whose_files_were_all_made_in_this_run_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "scratch"
        made = tree / "note.py"
        made.parent.mkdir(parents=True)
        made.write_text("MADE = 1\n", encoding="utf-8")
        _made_in_session(orch, made)

        res = delete_file("scratch", workdir=tmp_path)
        assert res["status"] == "ok", res
        assert not tree.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_folder_whose_files_were_all_read_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule is knowledge, not only creation: a read file is known."""
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "read_tree"
        known = tree / "known.py"
        known.parent.mkdir(parents=True)
        known.write_text("KNOWN = 1\n", encoding="utf-8")
        mark_file_read(str(known.resolve()))

        res = delete_file("read_tree", workdir=tmp_path)
        assert res["status"] == "ok", res
        assert not tree.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_folder_with_one_unknown_file_stays_and_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "mixed_tree"
        made = tree / "made.py"
        old = tree / "old.py"
        tree.mkdir()
        made.write_text("MADE = 1\n", encoding="utf-8")
        old.write_text("OLD = 1\n", encoding="utf-8")
        _made_in_session(orch, made)

        res = delete_file("mixed_tree", workdir=tmp_path)
        assert res["status"] == "error", res
        assert "is a folder, not a file" in res["error"]
        assert "old.py" in res["error"]
        assert tree.exists() and made.exists() and old.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_directory_listing_does_not_make_the_files_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """read_file on a folder lists it; the files inside are still unknown."""
    from src.tools._file_io import delete_file, read_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "listed_tree"
        inner = tree / "inner.py"
        inner.parent.mkdir(parents=True)
        inner.write_text("X = 1\n", encoding="utf-8")

        listing = read_file("listed_tree", workdir=tmp_path)
        assert listing["status"] == "ok" and listing.get("is_directory")

        res = delete_file("listed_tree", workdir=tmp_path)
        assert res["status"] == "error", res
        assert "is a folder, not a file" in res["error"]
        assert "inner.py" in res["error"]
        assert tree.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_an_empty_folder_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty folder holds nothing to know; it goes."""
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        (tmp_path / "empty_tree").mkdir()
        res = delete_file("empty_tree", workdir=tmp_path)
        assert res["status"] == "ok", res
        assert not (tmp_path / "empty_tree").exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_nested_tree_counts_its_subfolders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scratch tree with a subfolder: every file, anywhere inside, must be known."""
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "scratch_tree"
        deep = tree / "pkg" / "deep"
        deep.mkdir(parents=True)
        top = tree / "top.py"
        top.write_text("T = 1\n", encoding="utf-8")
        inner = deep / "inner.py"
        inner.write_text("I = 1\n", encoding="utf-8")
        _made_in_session(orch, top)
        _made_in_session(orch, inner)

        res = delete_file("scratch_tree", workdir=tmp_path)
        assert res["status"] == "ok", res
        assert not tree.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_file_changed_outside_the_session_makes_its_folder_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read, then touched by something else: the version no longer matches."""
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    orch = _orch(tmp_path)
    token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        tree = tmp_path / "touched_tree"
        known = tree / "known.py"
        known.parent.mkdir(parents=True)
        known.write_text("KNOWN = 1\n", encoding="utf-8")
        mark_file_read(str(known.resolve()))
        known.write_text("KNOWN = 2 AND LONGER\n", encoding="utf-8")

        res = delete_file("touched_tree", workdir=tmp_path)
        assert res["status"] == "error", res
        assert "is a folder, not a file" in res["error"]
        assert "known.py" in res["error"]
        assert tree.exists()
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(token)
        reset_guardrail_state()


def test_a_folder_is_known_by_reads_without_an_orchestrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standalone (no orchestrator): the read sets still make the folder known."""
    from src.tools._file_io import delete_file

    _no_preview_gate(monkeypatch)
    reset_guardrail_state()
    tree = tmp_path / "solo_tree"
    known = tree / "known.py"
    known.parent.mkdir(parents=True)
    known.write_text("KNOWN = 1\n", encoding="utf-8")
    try:
        mark_file_read(str(known.resolve()))  # no orchestrator -> the global set
        res = delete_file("solo_tree", workdir=tmp_path)
        assert res["status"] == "ok", res
        assert not tree.exists()
    finally:
        reset_guardrail_state()
