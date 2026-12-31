"""tests/unit/test_quality_health.py — Q7: how healthy are the tests?

``codingagent quality`` answers in one page, read only: which tests change
their result, which are slow, which are skipped and since when, which prove
little (Q2), which causes come back, per team — from the report with
history (CI-6) and from the test files — with the three things to do first.

This file pins the test-files side (``test_file_health``): the skips with
the day git says each marker line came, the weak proofs of Q2, and the
quiet answer of a healthy project.  The report side and the one page have
their own sections below.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from src.core.orchestration.graph.nodes.preexisting_failures import _CACHE_DIRS
from src.core.quality.health import test_file_health

_GIT_DATE = "2026-11-30T00:00:00+0000"


def _git(root: Path, *args: str) -> None:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": _GIT_DATE,
            "GIT_COMMITTER_DATE": _GIT_DATE,
            "LC_ALL": "C",
        }
    )
    subprocess.run(["git", *args], cwd=str(root), env=env, check=True, capture_output=True, text=True)


def _repo(tmp_path: Path) -> Path:
    """A git project with one test file, committed on a pinned date."""
    repo = tmp_path / "proj"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_calc.py").write_text(
        "import pytest\n\n\n"
        "def test_add():\n"
        "    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "the tests")
    return repo


# --------------------------------------------------------------------------
# The skips, and the day git says each came.
# --------------------------------------------------------------------------


def test_a_skipped_test_is_named_with_the_day_it_was_skipped(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tests" / "test_slow.py").write_text(
        "import pytest\n\n\n"
        "@pytest.mark.skip(reason='the machine is busy')\n"
        "def test_the_machine():\n"
        "    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "a slow test")

    health = test_file_health(repo)
    assert health["files"] >= 2
    skips = [item for item in health["skipped"] if "test_the_machine" in item["test"]]
    assert len(skips) == 1
    item = skips[0]
    assert item["path"].endswith("test_slow.py")
    assert item["line"] >= 1
    assert item["marker"] == "skip"
    assert item["since_when"] and "2026-11-30" in item["since_when"]


def test_skipif_and_a_runtime_skip_are_found_too(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tests" / "test_guarded.py").write_text(
        "import os\n"
        "import pytest\n\n\n"
        "@pytest.mark.skipif(not os.name == 'nt', reason='windows only')\n"
        "def test_windows_only():\n"
        "    assert True\n\n\n"
        "def test_runtime():\n"
        "    if True:\n"
        "        pytest.skip('not today')\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "guarded tests")

    health = test_file_health(repo)
    found = {(item["test"], item["marker"]) for item in health["skipped"]}
    assert ("test_windows_only", "skipif") in found
    assert ("test_runtime", "skip") in found


def test_without_git_the_day_is_unknown_and_nothing_fails(tmp_path: Path) -> None:
    repo = tmp_path / "plain"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_x.py").write_text(
        "import pytest\n\n\n"
        "@pytest.mark.skip\n"
        "def test_x():\n"
        "    assert True\n",
        encoding="utf-8",
    )
    health = test_file_health(repo)  # no git at all
    assert len(health["skipped"]) == 1
    assert health["skipped"][0]["since_when"] is None


# --------------------------------------------------------------------------
# The weak proofs of Q2, worst first, under their file.
# --------------------------------------------------------------------------


def test_weak_tests_are_listed_under_their_file_worst_first(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tests" / "test_thin.py").write_text(
        "def calc(x):\n"
        "    return x + 1\n\n\n"
        "def test_thin():\n"
        "    value = calc(1)\n",  # no check at all
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "a thin test")

    health = test_file_health(repo)
    weak = [item for item in health["weak"] if "test_thin.py" in item["path"]]
    assert weak, "the test that checks nothing must be found"
    assert weak[0]["kind"] == "no check at all"
    assert weak[0]["line"] >= 1


def test_a_healthy_project_is_quiet(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    health = test_file_health(repo)
    assert health["files"] >= 1
    assert health["weak"] == []
    assert health["skipped"] == []


def test_caches_and_scratch_are_left_out(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    cached = repo / "__pycache__"
    cached.mkdir()
    (cached / "test_cache.py").write_text(
        "import pytest\n\n\n@pytest.mark.skip\n\ndef test_cached():\n    assert True\n",
        encoding="utf-8",
    )
    pytest_cache = repo / ".pytest_cache"
    pytest_cache.mkdir()
    (pytest_cache / "test_pc.py").write_text(
        "@pytest.mark.skip\ndef test_pc():\n    assert True\n", encoding="utf-8"
    )
    health = test_file_health(repo)
    names = " ".join(item["path"] for item in health["skipped"]) + " ".join(
        item["path"] for item in health["weak"]
    )
    assert "test_cache.py" not in names
    assert "test_pc.py" not in names
    assert "__pycache__" in _CACHE_DIRS and ".pytest_cache" in _CACHE_DIRS


# --------------------------------------------------------------------------
# The one page, and the CLI that prints it.
# --------------------------------------------------------------------------


def _thin_and_slow(repo: Path) -> None:
    """A project with two weak tests in one file and one skip in another."""
    (repo / "tests" / "test_thin.py").write_text(
        "def calc(x):\n"
        "    return x + 1\n\n\n"
        "def test_thin():\n"
        "    value = calc(1)\n\n\n"
        "def test_thin_two():\n"
        "    value = calc(2)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_slow.py").write_text(
        "import pytest\n\n\n"
        "@pytest.mark.skip(reason='the machine is busy')\n"
        "def test_machine():\n"
        "    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "thin and slow")


def test_the_page_names_the_three_firsts(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _thin_and_slow(repo)

    from src.core.quality.health import quality_page

    page = quality_page(repo)
    assert "Three things to do first:" in page
    assert "test_thin" in page  # the weak proofs are named
    assert "no check at all" in page
    assert "test_machine" in page  # the skip is named with its day
    assert "2026-11-30" in page
    assert len(page) < 4000  # one page


def test_the_page_of_a_healthy_project_says_so(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    from src.core.quality.health import quality_page

    page = quality_page(repo)
    assert "Nothing to do first" in page


def test_the_cli_prints_one_page_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from types import SimpleNamespace

    from src.cli.quality_cmd import run_quality

    repo = _repo(tmp_path)
    _thin_and_slow(repo)
    before = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*"))
    code = run_quality(SimpleNamespace(target=str(repo)))
    out = capsys.readouterr().out
    assert code == 0
    assert "Three things to do first:" in out
    assert "test_machine" in out
    assert sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*")) == before


def test_the_cli_of_a_missing_folder_says_so(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from types import SimpleNamespace

    from src.cli.quality_cmd import run_quality

    code = run_quality(SimpleNamespace(target=str(tmp_path / "nowhere")))
    assert code == 2
    assert "not a folder" in capsys.readouterr().err


def test_the_parser_accepts_the_quality_command() -> None:
    from src.main import _parse_args

    args = _parse_args(["quality", "some/folder"])
    assert args.subcommand == "quality"
    assert args.target == "some/folder"
    assert _parse_args(["quality"]).target is None
