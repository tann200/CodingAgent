"""N3 (TUI-8): API keys are encrypted on Windows, plain elsewhere.

``key_store.protect`` and ``key_store.reveal`` store a key as ``dpapi:`` +
base64 of the DPAPI blob on Windows (current user, ``CRYPTPROTECT_UI_FORBIDDEN``)
and return the text unchanged elsewhere, where the file is already readable
only for its owner.  ``UserPrefs.load`` reveals every ``providers.*.api_key``
so memory holds plain text; ``UserPrefs.save`` protects them and must not
change ``self.data``.  A plain key from before is read and encrypted at the
next save.  A ``dpapi:`` value that cannot be revealed — such as after a
copy to another computer — counts as missing: one log line names the
provider and never the value, and the next save keeps the stored value
unless a new key was set.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import sys
from pathlib import Path

import pytest

from src.core.security.key_store import protect, reveal
from src.core.user_prefs import UserPrefs

IS_WINDOWS = sys.platform == "win32"
SECRET = "not a real key"
PREFS_LOGGER = "src.core.user_prefs"


def test_reveal_of_plain_and_missing_values() -> None:
    assert reveal(None) is None
    assert reveal("") == ""
    # A plain key from before is returned as it is.
    assert reveal("plain-old-key") == "plain-old-key"


def test_reveal_of_a_broken_dpapi_value_is_none() -> None:
    assert reveal("dpapi:!!!not-base64!!!") is None
    assert reveal("dpapi:") is None


@pytest.mark.skipif(not IS_WINDOWS, reason="DPAPI is Windows-only")
def test_dpapi_round_trip_on_windows() -> None:
    stored = protect(SECRET)
    assert stored.startswith("dpapi:")
    assert SECRET not in stored
    # The body is real base64 of the DPAPI blob, not the key text.
    blob = base64.b64decode(stored[len("dpapi:") :], validate=True)
    assert len(blob) > 0 and SECRET.encode("utf-8") not in blob
    assert reveal(stored) == SECRET
    # Unicode survives the round trip.
    uni = "sk-テスト-0123"
    assert reveal(protect(uni)) == uni


def test_protect_on_a_faked_other_system_returns_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert protect(SECRET) == SECRET
    assert reveal(protect(SECRET)) == SECRET


def test_the_key_is_in_no_file_after_a_save_and_is_back_after_a_new_load(
    tmp_path: Path,
) -> None:
    if not IS_WINDOWS:
        pytest.skip("the encrypted file is the Windows behaviour; see the faked-system test")
    prefs_path = tmp_path / "prefs.json"
    prefs = UserPrefs(data={"providers": {"night": {"api_key": SECRET}}}, path=prefs_path)
    prefs.save()
    # No file below the data folder holds the key text.
    for file in sorted(tmp_path.rglob("*")):
        if file.is_file():
            assert SECRET not in file.read_text(encoding="utf-8", errors="replace"), file
    stored = json.loads(prefs_path.read_text(encoding="utf-8"))["providers"]["night"]["api_key"]
    assert stored.startswith("dpapi:")
    # After a new load the key is there again, in plain form.
    loaded = UserPrefs.load(path=str(prefs_path))
    assert loaded.get_provider_key("night") == SECRET


def test_with_a_faked_other_system_the_file_looks_as_it_does_today(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    prefs_path = tmp_path / "prefs.json"
    prefs = UserPrefs(data={"providers": {"night": {"api_key": SECRET}}}, path=prefs_path)
    prefs.save()
    # The file is plain, exactly as before encryption existed.
    raw = prefs_path.read_text(encoding="utf-8")
    assert SECRET in raw
    assert "dpapi:" not in raw
    loaded = UserPrefs.load(path=str(prefs_path))
    assert loaded.get_provider_key("night") == SECRET


def test_a_plain_key_from_before_is_encrypted_at_the_next_save(tmp_path: Path) -> None:
    prefs_path = tmp_path / "prefs.json"
    prefs_path.write_text(
        json.dumps({"providers": {"old": {"api_key": SECRET}}}), encoding="utf-8"
    )
    # The plain key from before is read.
    loaded = UserPrefs.load(path=str(prefs_path))
    assert loaded.get_provider_key("old") == SECRET
    # And encrypted at the next save (on Windows; plain elsewhere).
    loaded.save()
    stored = json.loads(prefs_path.read_text(encoding="utf-8"))["providers"]["old"]["api_key"]
    if IS_WINDOWS:
        assert stored.startswith("dpapi:")
        assert SECRET not in stored
    assert UserPrefs.load(path=str(prefs_path)).get_provider_key("old") == SECRET


def test_save_does_not_change_self_data(tmp_path: Path) -> None:
    prefs_path = tmp_path / "prefs.json"
    data = {
        "providers": {"night": {"api_key": SECRET}},
        "selected_model_provider": "night",
    }
    before = copy.deepcopy(data)
    prefs = UserPrefs(data=data, path=prefs_path)
    prefs.save()
    assert data == before
    # In memory the key stays plain.
    assert prefs.data["providers"]["night"]["api_key"] == SECRET


def test_an_unrevealable_dpapi_value_counts_as_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_path = tmp_path / "prefs.json"
    # A value whose base64 was changed, such as after a copy to another
    # computer: the first four characters (the blob header) are replaced.
    if IS_WINDOWS:
        body = protect(SECRET)[len("dpapi:") :]
        head = "ZZZZ" if body[:4] != "ZZZZ" else "YYYY"
        stored = "dpapi:" + head + body[4:]
    else:
        stored = "dpapi:" + base64.b64encode(b"not really a dpapi blob").decode("ascii")
    prefs_path.write_text(
        json.dumps({"providers": {"lost": {"api_key": stored}}}), encoding="utf-8"
    )
    lines: list[str] = []  # not caplog: the checks on GitHub run without the logging plugin
    monkeypatch.setattr(logging.getLogger(PREFS_LOGGER), "warning", lambda text, *args: lines.append(text % args))
    loaded = UserPrefs.load(path=str(prefs_path))
    # The key counts as missing.
    assert loaded.get_provider_key("lost") is None
    assert loaded.has_any_api_keys() is False
    # One log line names the provider and never the value.
    naming = [line for line in lines if "lost" in line]
    assert len(naming) == 1
    assert stored not in "".join(lines)
    assert SECRET not in "".join(lines)
    # The next save keeps the stored value unless a new key was set.
    loaded.save()
    after = json.loads(prefs_path.read_text(encoding="utf-8"))["providers"]["lost"]["api_key"]
    assert after == stored
    # A new key replaces it.
    loaded.set_provider_setting("lost", "api_key", SECRET)
    after_new = json.loads(prefs_path.read_text(encoding="utf-8"))["providers"]["lost"]["api_key"]
    assert after_new != stored
    if IS_WINDOWS:
        assert after_new.startswith("dpapi:")
        assert SECRET not in after_new
    assert loaded.get_provider_key("lost") == SECRET
    assert UserPrefs.load(path=str(prefs_path)).get_provider_key("lost") == SECRET


def test_strict_true_keeps_its_meaning(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(OSError):
        UserPrefs.load(path=str(broken), strict=True)
    # Without strict the unreadable file still gives empty preferences.
    assert UserPrefs.load(path=str(broken)).data == {}


def test_no_key_in_repr_or_in_a_failed_save(tmp_path: Path) -> None:
    prefs = UserPrefs(
        data={"providers": {"night": {"api_key": SECRET}}}, path=tmp_path / "p.json"
    )
    assert SECRET not in repr(prefs)
    # A directory where the file should be makes the save fail; the failure
    # names the write, never the key.
    blocked = tmp_path / "prefs.json"
    blocked.mkdir()
    failing = UserPrefs(data={"providers": {"night": {"api_key": SECRET}}}, path=blocked)
    with pytest.raises(OSError) as exc_info:
        failing.save()
    assert SECRET not in str(exc_info.value)
