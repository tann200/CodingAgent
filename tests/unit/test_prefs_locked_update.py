"""S8 owner review, point 2: the preferences file has one locked
read-modify-write.

``set_project_security`` loads the whole preferences file, changes one part
and saves the whole file — with no lock, a save made by a window between
that load and that save is written back over (the owner reproduced it on
``f8ff6b9``: the user chose "basalt", and afterwards the file said "old").

The contract, as tests:
- a save by the user between the load and the save of the worker: both
  changes are in the file afterwards, and the user's save waits for the
  worker's lock — one writer at a time;
- two threads saving different keys: nothing is lost;
- two open windows (two processes) saving different keys: nothing is lost.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_prefs(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_reproduction_the_owner_saw_on_f8ff6b9(tmp_path: Path) -> None:
    """The hand-run stale-copy pattern — the bug, kept as a record.

    The worker loads the file, a window saves the model choice, and the
    worker saves its stale copy: the file says the old model and the choice
    is lost.  Every writer that goes through ``update_prefs`` cannot
    interleave like this; this test documents why the lock exists.
    """
    from src.core.user_prefs import UserPrefs

    prefs_path = tmp_path / "prefs.json"
    worker = UserPrefs.load(path=str(prefs_path))  # the worker loads (empty)
    window = UserPrefs.load(path=str(prefs_path))
    window.data["selected_model_name"] = "basalt"
    window.save()  # the window saves its choice
    worker.data.setdefault("security", {}).setdefault("projects", {})["k"] = {
        "profile": "game"
    }
    worker.save()  # the worker writes its stale copy over it
    data = _read_prefs(prefs_path)
    assert data.get("selected_model_name") is None  # the choice is lost — the bug
    assert data.get("security")  # the worker's part stands


def test_a_user_save_between_the_workers_load_and_save_keeps_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's interleaving, deterministically: the worker
    (``set_project_security``) has loaded and is about to save; the window
    saves the model choice in between.  With the lock, the window's save
    waits for the worker, then loads fresh — both changes are in the file
    afterwards."""
    from src.core import user_prefs as up
    from src.core.security.change_review import profiles

    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))

    worker_at_save = threading.Event()
    user_started = threading.Event()
    user_done = threading.Event()
    release = threading.Event()
    real_save = up.UserPrefs.save
    calls = {"n": 0}

    def spy_save(self: up.UserPrefs) -> None:
        calls["n"] += 1
        if calls["n"] == 1:  # the worker's save: paused between load and write
            worker_at_save.set()
            assert release.wait(10)
        real_save(self)

    monkeypatch.setattr(up.UserPrefs, "save", spy_save)

    def worker() -> None:
        profiles.set_project_security(tmp_path / "proj", {"profile": "game"})

    t = threading.Thread(target=worker)
    t.start()
    assert worker_at_save.wait(10)

    def user_save() -> None:
        user_started.set()
        up.update_prefs(lambda data: {**data, "selected_model_name": "basalt"})
        user_done.set()

    u = threading.Thread(target=user_save)
    u.start()
    assert user_started.wait(5)
    # The window's save waits for the worker's lock — one writer at a time.
    assert not user_done.wait(0.3)
    release.set()
    t.join(10)
    u.join(10)

    data = _read_prefs(prefs_path)
    assert data["selected_model_name"] == "basalt"  # the window's choice stands
    projects = data["security"]["projects"]
    assert projects[profiles.project_key(tmp_path / "proj")]["profile"] == "game"


def test_two_threads_saving_different_keys_lose_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two threads, different keys, through the one locked function: with
    the lock, nothing is lost; without it, stale copies overwrite."""
    from src.core.user_prefs import update_prefs

    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    errors: list[Exception] = []

    def writer(index: int) -> None:
        try:
            for i in range(10):
                key = f"thread_{index}_key_{i}"
                update_prefs(lambda data, key=key: {**data, key: True})
        except Exception as exc:  # the test asserts on it below
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)

    assert not errors, errors
    data = _read_prefs(prefs_path)
    for i in range(2):
        for j in range(10):
            assert data.get(f"thread_{i}_key_{j}") is True


def test_two_open_windows_lose_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two processes — two open windows — saving through the same file: the
    file lock serialises them, and nothing is lost."""
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))

    script = (
        "import os, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        f"os.environ['CODINGAGENT_PREFS'] = {str(prefs_path)!r}\n"
        "from src.core.user_prefs import update_prefs\n"
        "for i in range(10):\n"
        "    update_prefs(lambda data, i=i: {**data, f'proc_key_{i}': True})\n"
    )
    env = dict(os.environ)
    env["CODINGAGENT_PREFS"] = str(prefs_path)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # While the other window writes, this one writes its own keys and the
    # security entries of two projects.
    from src.core.security.change_review import profiles
    from src.core.user_prefs import update_prefs

    for i in range(10):
        update_prefs(lambda data, i=i: {**data, f"main_key_{i}": True})
    profiles.set_project_security(tmp_path / "win-a", {"profile": "game"})
    profiles.set_project_security(tmp_path / "win-b", {"profile": "web-api"})

    _out, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, err.decode("utf-8", "replace")

    data = _read_prefs(prefs_path)
    for i in range(10):
        assert data.get(f"proc_key_{i}") is True, "the other window lost a key"
        assert data.get(f"main_key_{i}") is True, "this window lost a key"
    projects = data["security"]["projects"]
    assert projects[profiles.project_key(tmp_path / "win-a")]["profile"] == "game"
    assert projects[profiles.project_key(tmp_path / "win-b")]["profile"] == "web-api"
