"""SM-2 stage 1: the phase-2 verifier is a permanent tool, tested on an invented project.

The earlier verifier was temp tooling; its four failure classes are recorded in
``docs/analysis/2026-12-25-real-issues-pack.md`` section 2 and each must stay
fixed here:

1. verbosity netting (``-v``/``-q`` cancelled out, so no outcome lines existed)
   — the tool runs verbose only and parses per-test results;
2. ``rc, out = subprocess.run(...)`` unpacking a ``CompletedProcess`` —
   state A was at risk of gold-fix pollution; every call here keeps
   ``p.returncode``/``p.stdout`` apart and state B is a true reset;
3. Windows newline corruption of the diff (``write_text`` turned LF into CRLF
   and ``git apply`` refused the patch) — the diff is handled in bytes from
   cache to ``git apply``, and the filter test pins the bytes;
4. generated-file loss on reset (tarball re-extraction wipes the file the
   build backend generates, crashing imports) — the invented project's
   ``setup.py`` writes ``fakepkg/_generated.py`` on every install and the
   tarball does not carry it, so a state B that forgets to reinstall crashes
   every import and the f2p list comes out empty.

The invented project: a package whose ``total`` is off by one at the base
commit; the merged fix makes it the sum and adds the tests.  State A (base +
merge-SHA tests) fails the new test; state B (A + the gold non-test fix)
passes it; one test fails in both states and is still-failing, never f2p or
p2p.  The verifier vendors from a pre-seeded cache, so no network is needed.
The verifier marks each run with ``BENCH_VERIFY_PASS`` and
``BENCH_VERIFY_STATE`` so a test can be made to flip deterministically; the
flip test below uses that.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest

import scripts.verify_instances as verify

#: The base version of the package: ``total`` subtracts one too many.
_CORE_BASE = '''\
from fakepkg._generated import OFFSET


def total(rows):
    return sum(r["amount"] for r in rows) - OFFSET


def label(x):
    return f"item-{x}"
'''

#: The merged fix: ``total`` is the sum of the amounts.
_CORE_FIXED = '''\
from fakepkg._generated import OFFSET


def total(rows):
    return sum(r["amount"] for r in rows)


def label(x):
    return f"item-{x}"
'''

#: The base test file: only the test that passes at the base is here.
_TESTS_BASE = '''\
from fakepkg.core import label, total


def test_label():
    assert label(3) == "item-3"
'''

#: The merge-SHA test file: the off-by-one test (fails at base, passes with
#: the fix) and a test that fails in both states.
_TESTS_MERGED = '''\
from fakepkg.core import label, total


def test_label():
    assert label(3) == "item-3"


def test_total_off_by_one():
    assert total([{"amount": 2}, {"amount": 3}]) == 5


def test_never_works():
    assert 2 + 2 == 5
'''

#: The setup.py side effect that makes bug 4 observable: every install
#: regenerates the file, and the tarball (tracked files only) does not carry
#: it.  Without a reinstall after the reset, ``fakepkg.core`` cannot import
#: and every state-B test errors.
_SETUP_PY = '''\
from pathlib import Path

from setuptools import setup

Path(__file__).resolve().parent.joinpath("fakepkg", "_generated.py").write_text(
    "OFFSET = 1\\n", encoding="utf-8"
)

setup()
'''

_PYPROJECT = """\
[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"

[project]
name = "fakepkg"
version = "0.1.0"

[tool.setuptools]
packages = ["fakepkg"]
"""

_INIT_PY = """\
from fakepkg.core import label, total
"""


def _git(args: List[str], cwd: Path) -> bytes:
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, timeout=120)
    if p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr[-300:]!r}")
    return p.stdout


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _invented_project(tmp_path: Path) -> Dict[str, Any]:
    """Build the invented git project and its vendored artifacts.

    Returns the instance metadata plus the artifact bytes (base tarball with
    the prefix, the PR diff of base..fix, the merge-SHA test file).  The
    generated file is never committed, so the tarball does not carry it.
    """
    proj = tmp_path / "fakeproj"
    _write(proj / "pyproject.toml", _PYPROJECT)
    _write(proj / "setup.py", _SETUP_PY)
    _write(proj / "fakepkg" / "__init__.py", _INIT_PY)
    _write(proj / "fakepkg" / "core.py", _CORE_BASE)
    _write(proj / "tests" / "test_core.py", _TESTS_BASE)
    _git(["init", "-q", "-b", "main"], proj)
    _git(["add", "pyproject.toml", "setup.py", "fakepkg", "tests"], proj)
    _git(["-c", "user.name=t", "-c", "user.email=t@local", "commit", "-qm", "base"], proj)
    base_sha = _git(["rev-parse", "HEAD"], proj).decode().strip()

    _write(proj / "fakepkg" / "core.py", _CORE_FIXED)
    _write(proj / "tests" / "test_core.py", _TESTS_MERGED)
    _git(["add", "fakepkg", "tests"], proj)
    _git(
        ["-c", "user.name=t", "-c", "user.email=t@local", "commit", "-qm",
         "fix: total is the sum of the amounts"],
        proj,
    )
    merge_sha = _git(["rev-parse", "HEAD"], proj).decode().strip()

    return {
        "inst": {
            "id": "fake-offbyone",
            "repo": "fake/proj",
            "issue": 1,
            "pr": 2,
            "base_sha": base_sha,
            "merge_sha": merge_sha,
            "issue_title": "total is off by one",
            "issue_body": "The total of a list of amounts is wrong. It should not be.",
            "test_paths": ["tests/test_core.py"],
            "venv_extra_pkgs": ["pytest"],
        },
        "tarball": _git(["archive", "--format=tar.gz", "--prefix=fakeproj/", base_sha], proj),
        "diff": _git(["diff", base_sha, merge_sha], proj),
        "merged_tests": _git(["show", f"{merge_sha}:tests/test_core.py"], proj),
    }


def _seeded(tmp_path: Path) -> Dict[str, Any]:
    """The invented project with its artifacts pre-seeded into a cache.

    ``vendor_instance`` short-circuits on a cache hit, so verification runs
    without network — the same contract the bench runner uses.
    """
    made = _invented_project(tmp_path)
    cache = tmp_path / "cache" / made["inst"]["id"]
    cache.mkdir(parents=True)
    (cache / "base.tar.gz").write_bytes(made["tarball"])
    (cache / "pr.diff").write_bytes(made["diff"])
    tests_dir = cache / "test_files" / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_core.py").write_bytes(made["merged_tests"])
    return made | {"cache": cache, "ws": tmp_path / "ws"}


# --- the contract: f2p / p2p / still-failing, on an invented project -------


def test_the_verifier_finds_what_fails_before_and_passes_after(tmp_path: Path) -> None:
    """The done-when of the verifier: the off-by-one test is f2p, the label
    test is p2p, the test that fails in both states is neither, and the
    counts record what they found.  This single run is also the canary for
    bugs 1-4: verbose-only parsing (the lists exist at all), separated rc
    handling (state B is a true reset, so no gold-fix pollution), byte-safe
    diff application (``git apply`` accepts the patch), and the reinstall
    after the reset (the generated file is back, so the imports survive).
    """
    made = _seeded(tmp_path)
    block = verify.verify_instance(
        made["inst"], made["cache"].parent, made["ws"], passes=1, timeout=300
    )
    assert block["status"] == "verified"
    assert block["f2p"] == ["tests/test_core.py::test_total_off_by_one"]
    assert block["p2p"] == ["tests/test_core.py::test_label"]
    assert block["still_failing_after_fix_count"] == 1
    assert block["newly_failing_after_fix_count"] == 0
    assert not block.get("unstable")


def test_two_passes_from_fresh_workspaces_give_the_same_lists(tmp_path: Path) -> None:
    """The ticket verifies each task twice from a fresh workspace and both
    runs must give the same lists; the source records the passes."""
    made = _seeded(tmp_path)
    block = verify.verify_instance(
        made["inst"], made["cache"].parent, made["ws"], passes=2, timeout=300
    )
    assert block["status"] == "verified"
    assert block["f2p"] == ["tests/test_core.py::test_total_off_by_one"]
    assert block["p2p"] == ["tests/test_core.py::test_label"]
    assert "2 passes" in block["source"]


def test_a_test_that_flips_between_passes_is_left_out(tmp_path: Path) -> None:
    """An unstable test is left out of both lists and recorded, never
    silently kept (the ticket: leave out unstable tests).  The flip is
    deterministic: the merged test file fails only in the second pass's
    state B, so across two passes the test's results differ and it is
    unstable — while the off-by-one test stays f2p in every pass."""
    made = _seeded(tmp_path)
    flip = made["cache"] / "test_files" / "tests" / "test_core.py"
    text = flip.read_text(encoding="utf-8")
    flip.write_text(
        text.replace(
            'def test_label():\n    assert label(3) == "item-3"',
            'def test_label():\n'
            '    import os\n'
            '    if os.environ.get("BENCH_VERIFY_PASS") == "2" '
            'and os.environ.get("BENCH_VERIFY_STATE") == "b":\n'
            '        raise AssertionError("unstable on purpose")\n'
            '    assert label(3) == "item-3"',
        ),
        encoding="utf-8",
        newline="\n",
    )
    block = verify.verify_instance(
        made["inst"], made["cache"].parent, made["ws"], passes=2, timeout=300
    )
    assert block["status"] == "verified"
    assert block["f2p"] == ["tests/test_core.py::test_total_off_by_one"]
    assert block["p2p"] == []  # the flipping test is left out of both lists
    assert block["unstable"] == ["tests/test_core.py::test_label"]


# --- hang-class instances: a per-test timeout, not a state timeout ---------


def test_a_hang_class_instance_gets_a_per_test_timeout(tmp_path: Path) -> None:
    """An instance whose bug is a hang (the real one: rich-pr4006, an
    infinite loop in cell chopping) carries ``pytest_timeout_seconds``: the
    hung test becomes a failure in state A — a fail-to-pass — instead of
    consuming the whole state budget.  Without the per-test timeout the same
    pairing burns the state timeout and parses no outcomes at all (the
    2026-12-31 C2 evidence on the real instance); the invented pairing here
    is the same shape: at base ``total`` is off by one, so the guard loop
    never ends; the merged fix makes the loop run zero times."""
    made = _seeded(tmp_path)
    made["inst"]["venv_extra_pkgs"] = ["pytest", "pytest-timeout"]
    made["inst"]["pytest_timeout_seconds"] = 2
    tests = made["cache"] / "test_files" / "tests" / "test_core.py"
    text = tests.read_text(encoding="utf-8")
    tests.write_text(
        text
        + """

def test_hangs_without_the_fix():
    import time
    while total([{"amount": 1}]) == 0:  # base: 1 - OFFSET(1) stays 0
        time.sleep(0.05)
""",
        encoding="utf-8",
        newline="\n",
    )
    block = verify.verify_instance(
        made["inst"], made["cache"].parent, made["ws"], passes=1, timeout=120
    )
    assert block["status"] == "verified"
    assert block["f2p"] == [
        "tests/test_core.py::test_total_off_by_one",
        "tests/test_core.py::test_hangs_without_the_fix",
    ]
    assert block["p2p"] == ["tests/test_core.py::test_label"]


# --- SM-3 rerun 2027-01-01: the version-source wall, verifier side ---------


def test_the_state_b_reextraction_seeds_the_archival_version(
        tmp_path: Path) -> None:
    """State B re-extracts the base tarball and re-installs (the runner's
    shape): for a setuptools-scm repo whose tarball carries no .git and no
    archival member, the reinstall dies exactly like the bench's did (the
    tqdm wall, rerun 2027-01-01).  ``_extract_base`` carries the same seed
    as the runner, so verification of such an instance stays possible.
    """
    import tarfile

    cache = tmp_path / "cache"
    cache.mkdir()
    stage = tmp_path / "stage"
    (stage / "repo-abc").mkdir(parents=True)
    (stage / "repo-abc" / "pyproject.toml").write_text("[project]\n",
                                                       encoding="utf-8")
    with tarfile.open(cache / "base.tar.gz", "w:gz") as tf:
        tf.add(stage / "repo-abc", arcname="repo-abc")
    ws = tmp_path / "ws"
    ws.mkdir()
    verify._extract_base(
        cache, ws,
        {"base_sha": "9" * 40, "archival_version": "4.68.3"},
    )
    seeded = ws / ".git_archival.txt"
    assert seeded.is_file()
    assert "describe-name: v4.68.3" in seeded.read_text(encoding="utf-8")


# --- the diff filter is byte-safe and drops only the test paths (bug 3) ----


def test_the_diff_filter_drops_only_the_test_paths_and_keeps_bytes() -> None:
    diff = (
        b"diff --git a/src/core.py b/src/core.py\n"
        b"index 1111111..2222222 100644\n"
        b"--- a/src/core.py\n"
        b"+++ b/src/core.py\n"
        b"@@ -1,2 +1,2 @@\n"
        b" def total(rows):\n"
        b"-    return sum(rows) - 1\n"
        b"+    return sum(rows)\n"
        b"diff --git a/tests/test_core.py b/tests/test_core.py\n"
        b"index 3333333..4444444 100644\n"
        b"--- a/tests/test_core.py\n"
        b"+++ b/tests/test_core.py\n"
        b"@@ -1 +1 @@\n"
        b"-old\n"
        b"+new\n"
    )
    kept = verify.non_test_diff(diff, ["tests/test_core.py"])
    assert kept == diff[: diff.index(b"diff --git a/tests/")]
    assert b"test_core" not in kept
    # A diff whose lines end CRLF is kept byte for byte: the filter never
    # re-encodes (the old tool's write_text turned these into the corruption
    # that made git apply refuse the patch).
    crlf = (
        b"diff --git a/a.py b/a.py\r\n"
        b"--- a/a.py\r\n"
        b"+++ b/a.py\r\n"
        b"@@ -1 +1 @@\r\n"
        b"-x\r\n"
        b"+y\r\n"
    )
    assert verify.non_test_diff(crlf, ["b.py"]) == crlf
    assert verify.non_test_diff(crlf, ["a.py"]) == b""


def test_a_diff_with_no_file_headers_is_kept_whole() -> None:
    plain = b"--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-x\n+y\n"
    assert verify.non_test_diff(plain, ["x.py"]) == plain


# --- the pack write-back: verified blocks land in the pack, skip works -----


def test_verification_writes_the_pack_back_and_skips_verified(tmp_path: Path) -> None:
    made = _seeded(tmp_path)
    done = {
        "id": "done-one",
        "repo": "fake/done",
        "issue": 3,
        "pr": 4,
        "base_sha": "a" * 40,
        "merge_sha": "b" * 40,
        "issue_title": "t",
        "issue_body": "b",
        "test_paths": ["tests/t.py"],
        "verified": {
            "status": "verified",
            "f2p": ["tests/t.py::t"],
            "p2p": [],
            "source": "old tool",
            "still_failing_after_fix_count": 0,
            "newly_failing_after_fix_count": 0,
        },
    }
    pack_path = tmp_path / "pack.json"
    pack_path.write_text(
        json.dumps({"_note": "a test pack", "instances": [made["inst"], done]}, indent=2),
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    rc = verify.verify_pack(
        pack_path,
        cache_dir=made["cache"].parent,
        workdir_base=made["ws"],
        passes=1,
        timeout=300,
        out=out,
        skip_verified=True,
    )
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["_note"] == "a test pack"
    verified = data["instances"][0]["verified"]
    assert verified["status"] == "verified"
    assert verified["f2p"] == ["tests/test_core.py::test_total_off_by_one"]
    # The already-verified instance is untouched, and the pack on disk is
    # untouched: --out writes a copy.
    assert data["instances"][1]["verified"]["source"] == "old tool"
    original = json.loads(pack_path.read_text(encoding="utf-8"))
    assert "verified" not in original["instances"][0]


def test_an_instance_without_a_fail_to_pass_test_fails_loudly(tmp_path: Path) -> None:
    """A base/fix pairing whose merged tests fail on nothing is a
    verification failure, not a silent empty list: the runner would grade
    nothing with it."""
    made = _seeded(tmp_path)
    # The merged test file is the base version: no test fails at the base,
    # so there is no fail-to-pass test at all.
    (made["cache"] / "test_files" / "tests" / "test_core.py").write_bytes(
        _TESTS_BASE.encode("utf-8")
    )
    with pytest.raises(verify.VerificationError) as excinfo:
        verify.verify_instance(made["inst"], made["cache"].parent, made["ws"], passes=1, timeout=300)
    assert "fail-to-pass" in str(excinfo.value)
