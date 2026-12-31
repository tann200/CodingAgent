"""S8: a project is set up by itself — the way the user gets it.

The ticket's done-when, as tests:
- eight invented projects get the right profile, and two unclear ones get
  none: ``found_profiles`` reads the packs, the packages and the areas in
  the code, and an unclear project gets no profile so only the defaults
  count — the safe setting for a user who never reads the line;
- the harness finds the profile in the background and lets it count at
  once: ``detect_and_store`` stores what it finds additively, the first
  open shows the line once and it does not come back, and a stricter
  profile that appears later adds its points without removing the old;
- without a window nothing is asked: the receipt says what was assumed
  (``profile_assumption_note``) and ``--profile`` / ``choose_profile``
  sets it;
- ``/project`` can show where each point comes from (found, chosen,
  always) and since when (``provenance``).

Plus the break-it inputs: points add up for a project with several parts,
a moved or copied folder is a new project, an explicit list is respected
and grown rather than replaced, an area alone is a signal only when one
profile cares about the point, and the detection walk is bounded so it
never delays the first answer.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.security.change_review import profiles

#: The day the detection in these tests runs, so ``since`` is stable.
DAY = date(2026, 12, 30)


@pytest.fixture
def prefs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user's preferences are the user's own file — never the project's."""
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)
    return tmp_path / "prefs.json"


def _manifest_project(root: Path, manifest: str, body: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / manifest).write_text(body, encoding="utf-8")
    return root


# --- the done-when: eight invented projects, two unclear ones ----------------


def test_eight_invented_projects_get_the_right_profile(prefs: Path, tmp_path: Path) -> None:
    """Eight projects, each with one clear signal, each gets its profile."""
    cases = [
        ("react-page", "package.json", '{"dependencies": {"react": "^18"}}', "web-page"),
        ("vue-page", "package.json", '{"dependencies": {"vue": "^3"}}', "web-page"),
        ("express-api", "package.json", '{"dependencies": {"express": "^4"}}', "web-api"),
        ("fastapi-api", "requirements.txt", "fastapi==0.110\n", "web-api"),
        ("stripe-shop", "package.json", '{"dependencies": {"stripe": "^13"}}', "payment"),
        ("paypal-shop", "package.json", '{"dependencies": {"paypal": "^0.1"}}', "payment"),
        ("pyside-app", "requirements.txt", "PySide6==6.6\n", "desktop"),
        ("click-tool", "pyproject.toml", '[project]\ndependencies = ["click"]\n', "command-line"),
    ]
    for name, manifest, body, expected in cases:
        project = _manifest_project(tmp_path / name, manifest, body)
        found = profiles.found_profiles(project)
        assert expected in found, f"{name}: expected {expected}, got {found}"
        # one clear signal and no code areas: exactly that profile, nothing else
        assert found == [expected], f"{name}: {found} != [{expected}]"


def test_two_unclear_projects_get_no_profile(prefs: Path, tmp_path: Path) -> None:
    """An empty folder and a folder with only a document are unclear: no
    profile, so only the defaults will count."""
    empty = tmp_path / "empty"
    empty.mkdir()
    assert profiles.found_profiles(empty) == []

    readme = tmp_path / "readme"
    readme.mkdir()
    (readme / "README.md").write_text("# My project\n\nNothing here yet.\n", encoding="utf-8")
    assert profiles.found_profiles(readme) == []
    # and the safe setting follows: the defaults apply
    assert profiles.effective_required(readme) == profiles.default_required()


def test_a_pack_alone_finds_the_profile(prefs: Path, tmp_path: Path) -> None:
    """The bundled packs are read too: a godot project is a game, a Cargo
    project a library, even with no manifest hint for them."""
    game = tmp_path / "game"
    game.mkdir()
    (game / "project.godot").write_text("[gd_resource]\n", encoding="utf-8")
    assert profiles.found_profiles(game) == ["game"]

    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "Cargo.toml").write_text('[package]\nname = "x"\n', encoding="utf-8")
    assert profiles.found_profiles(lib) == ["library"]


def test_an_area_alone_finds_a_profile(prefs: Path, tmp_path: Path) -> None:
    """With no manifest and no pack, the areas in the code still speak — but
    only for a profile that alone cares about the point: a server setting
    (A02) is web-api, a payment log line (A09) is payment."""
    server = tmp_path / "server"
    server.mkdir()
    (server / "app.py").write_text('DEBUG = True\nHOST = "0.0.0.0"\n', encoding="utf-8")
    assert profiles.found_profiles(server) == ["web-api"]

    pay = tmp_path / "pay"
    pay.mkdir()
    (pay / "log.py").write_text('logger.info("payment charged")\n', encoding="utf-8")
    assert profiles.found_profiles(pay) == ["payment"]


def test_an_area_several_profiles_share_finds_none(prefs: Path, tmp_path: Path) -> None:
    """An injection area (A05) matches a point four profiles share, so it
    says nothing about which profile the project is: no profile, defaults."""
    project = tmp_path / "mixed"
    project.mkdir()
    (project / "repo.py").write_text(
        'def find(cid):\n    return db.query(f"SELECT * FROM t WHERE id = {cid}")\n',
        encoding="utf-8",
    )
    assert profiles.found_profiles(project) == []
    assert profiles.effective_required(project) == profiles.default_required()


# --- points add up (the several-parts trap) ----------------------------------


def test_points_add_up_for_a_project_with_several_parts(prefs: Path, tmp_path: Path) -> None:
    """A web page and an API: several profiles, and the points add up."""
    project = _manifest_project(
        tmp_path / "shop", "package.json", '{"dependencies": {"react": "^18", "express": "^4"}}'
    )
    result = profiles.detect_and_store(project, now=DAY)
    assert set(result["profiles"]) == {"web-page", "web-api"}
    required = profiles.effective_required(project)
    # web-page's points and web-api's points are both there
    assert "injection" in required  # both profiles
    assert "sign-in" in required and "secrets" in required  # web-api's, not web-page's
    assert len(required) > len(profiles.profile("web-page")["required"])


def test_the_always_categories_add_up_for_several_profiles(prefs: Path, tmp_path: Path) -> None:
    """The areas that always count also add up across several profiles."""
    project = _manifest_project(
        tmp_path / "shop", "package.json", '{"dependencies": {"react": "^18", "express": "^4"}}'
    )
    profiles.detect_and_store(project, now=DAY)
    # web-api always: A02, A10; web-page always: A10; the union has A02
    assert profiles.always_categories(project) >= {"A02", "A10"}


# --- item 3: a stricter profile appears, points are added, never removed -----


def test_a_stricter_profile_appears_and_points_are_added_not_removed(
    prefs: Path, tmp_path: Path
) -> None:
    project = _manifest_project(tmp_path / "api", "package.json", '{"dependencies": {"express": "^4"}}')
    first = profiles.detect_and_store(project, now=DAY)
    assert first["new"] == ["web-api"]
    before = list(first["required"])

    # the project changes: a payment package appears
    (project / "package.json").write_text(
        '{"dependencies": {"express": "^4", "stripe": "^13"}}', encoding="utf-8"
    )
    second = profiles.detect_and_store(project, now=date(2026, 12, 31))
    assert second["new"] == ["payment"]
    assert "web-api" in second["profiles"]  # not removed
    assert "payment" in second["profiles"]  # added
    after = profiles.effective_required(project)
    for point in before:
        assert point in after  # nothing removed
    assert "integrity" in after and "payment" in after  # payment's points added
    assert len(after) > len(before)


def test_an_explicit_list_is_respected_and_grown_not_replaced(prefs: Path, tmp_path: Path) -> None:
    """The user's explicit list stands (S7: explicit wins), and a found
    stricter profile grows it rather than replacing it."""
    project = tmp_path / "shop"
    project.mkdir()
    (project / "package.json").write_text('{"dependencies": {"stripe": "^13"}}', encoding="utf-8")
    profiles.set_project_security(project, {"required": ["access"]})

    result = profiles.detect_and_store(project, now=DAY)
    assert result["new"] == ["payment"]
    required = profiles.effective_required(project)
    assert required[0] == "access"  # the explicit list still leads
    assert "integrity" in required and "payment" in required  # grown with payment's points


# --- item 1: the first open shows the line once ------------------------------


def test_the_first_open_line_does_not_come_back(prefs: Path, tmp_path: Path) -> None:
    project = _manifest_project(tmp_path / "api", "package.json", '{"dependencies": {"express": "^4"}}')
    first = profiles.detect_and_store(project, now=DAY)
    assert first["first_open"] is True
    assert first["new"] == ["web-api"]

    second = profiles.detect_and_store(project, now=DAY)
    assert second["first_open"] is False  # an entry stands now
    assert second["new"] == []  # nothing new: no line


def test_an_unclear_first_open_still_ends_the_first_open(prefs: Path, tmp_path: Path) -> None:
    """An unclear project stores an empty entry, so the line does not come
    back on the next open — and the defaults still apply."""
    project = tmp_path / "empty"
    project.mkdir()
    first = profiles.detect_and_store(project, now=DAY)
    assert first["first_open"] is True
    assert first["profiles"] == []
    second = profiles.detect_and_store(project, now=DAY)
    assert second["first_open"] is False


def test_a_user_who_never_reads_the_line_has_the_safe_setting(prefs: Path, tmp_path: Path) -> None:
    """The done-when: an unclear project, detected and left alone, keeps the
    safe setting — the review on and the defaults required."""
    project = tmp_path / "empty"
    project.mkdir()
    profiles.detect_and_store(project, now=DAY)
    assert profiles.is_off(project) is False
    assert profiles.effective_required(project) == profiles.default_required()
    note = profiles.profile_assumption_note(project)
    assert "defaults apply" in note
    for point in profiles.default_required():
        assert point in note


# --- the moved or copied folder trap -----------------------------------------


def test_moved_or_copied_folder_is_a_new_project(prefs: Path, tmp_path: Path) -> None:
    source = _manifest_project(tmp_path / "a", "package.json", '{"dependencies": {"react": "^18"}}')
    first = profiles.detect_and_store(source, now=DAY)
    assert first["first_open"] is True

    # the same files copied to a new folder: a new project, found again
    copied = tmp_path / "b"
    copied.mkdir()
    (copied / "package.json").write_text('{"dependencies": {"react": "^18"}}', encoding="utf-8")
    second = profiles.detect_and_store(copied, now=DAY)
    assert second["first_open"] is True
    assert second["new"] == ["web-page"]
    # the two folders are two projects: each has its own entry
    assert profiles.project_entry(source) and profiles.project_entry(copied)
    assert profiles.project_key(source) != profiles.project_key(copied)


# --- item 2: --profile sets it, the receipt says what was assumed ------------


def test_the_profile_flag_sets_the_project_profile(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "shop"
    project.mkdir()
    profiles.choose_profile(project, "payment", now=DAY)
    entry = profiles.project_entry(project)
    assert entry.get("profile") == "payment"
    stored = [one for one in entry.get("profiles", []) if isinstance(one, dict)]
    assert {"id": "payment", "source": "chosen", "since": DAY.isoformat()} in stored
    assert "payment" in profiles.effective_required(project)
    note = profiles.profile_assumption_note(project)
    assert "payment (chosen)" in note


def test_choosing_a_profile_grows_an_explicit_list(prefs: Path, tmp_path: Path) -> None:
    project = tmp_path / "shop"
    project.mkdir()
    profiles.set_project_security(project, {"required": ["access"]})
    profiles.choose_profile(project, "payment")
    required = profiles.effective_required(project)
    assert required[0] == "access"
    assert "integrity" in required  # payment's points added, not removed


def test_the_receipt_says_what_was_assumed(prefs: Path, tmp_path: Path) -> None:
    from src.core.orchestration.task_receipt import build_task_receipt

    result = {"ok": True, "status": "completed", "quality_report": {"verification": "passed"}}

    def receipt(project: Path, seq: int = 1) -> dict:
        orch = SimpleNamespace(working_dir=str(project))
        return build_task_receipt(result=result, orchestrator=orch, task_id="t", run_seq=seq)

    # a chosen profile (--profile): the receipt says it was chosen
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    profiles.choose_profile(chosen, "payment")
    assert "payment (chosen)" in receipt(chosen).get("security_setup", "")

    # a found profile: the receipt says it was found
    found = _manifest_project(tmp_path / "found", "package.json", '{"dependencies": {"stripe": "^13"}}')
    profiles.detect_and_store(found, now=DAY)
    assert "payment (found)" in receipt(found).get("security_setup", "")

    # an unclear project: the receipt says the defaults apply
    unclear = tmp_path / "unclear"
    unclear.mkdir()
    assert "defaults apply" in receipt(unclear).get("security_setup", "")

    # off: the security note says so and the setup note is empty
    off = tmp_path / "off"
    off.mkdir()
    profiles.set_project_security(off, {"off": True})
    gone = receipt(off, seq=2)
    assert "Security review is off" in gone.get("security", "")
    assert "security_setup" not in gone


# --- item 2: an empty folder asks before its first task ----------------------


def test_a_greeting_or_a_plain_question_creates_no_project(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2 break-it: "hello" and a plain question in an empty folder
    ask nothing — no project is created for chat.  A task does."""
    from src.core.security.change_review import setup_questions as sq

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    for chat in ("hello", "hey", "what is python?", "how do I sort a list", "ok", "thanks"):
        questions, pre = sq.setup_questions(fresh, chat)
        assert questions == [] and pre == {}, chat
    questions, _pre = sq.setup_questions(fresh, "build me a todo app")
    assert [one["key"] for one in questions] == ["what", "data", "who"]


def test_a_signal_is_whole_word_and_fills_the_answer(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2 break-it: what the task says already is not asked — and
    "payload" is not "pay"."""
    from src.core.security.change_review import setup_questions as sq

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    questions, pre = sq.setup_questions(fresh, "send the payload over")
    assert "data" not in pre  # payload is not payment
    assert any(one["key"] == "data" for one in questions)
    # A task that says everything is asked nothing, and what it says stands.
    questions, pre = sq.setup_questions(fresh, "a website with payments for my team")
    assert questions == []
    assert pre["what"] == [{"profile": "web-page"}]
    assert pre["data"] == [{"points": ["payment"]}]
    assert pre["who"] == [{"audience": "a small team"}]


def test_free_text_answers_parse_like_the_task_scan(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2: a typed answer counts like the task scan — a free-text
    answer is parsed by the same signals."""
    from src.core.security.change_review import setup_questions as sq

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    entry = sq.apply_setup_answers(
        fresh,
        {"what": "library", "data": "sign-in and privacy", "who": "a small team"},
        {},
    )
    assert entry["profile"] == "library"
    assert entry["setup"] == "done"
    assert entry["audience"] == "a small team"
    required = profiles.effective_required(fresh)
    assert "sign-in" in required and "access" in required


def test_answers_grow_points_and_never_remove_them(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2: the answered points are added to what already counts —
    points are never removed."""
    from src.core.security.change_review import setup_questions as sq

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    profiles.set_project_security(fresh, {"required": ["access", "errors"]})
    sq.apply_setup_answers(fresh, {"data": "payments"}, {})
    required = profiles.effective_required(fresh)
    assert "access" in required and "errors" in required  # not removed
    assert "payment" in required  # added


def test_the_markers_stop_the_asking(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2: done and skipped both end the asking — a later task in
    the same empty folder is not questioned again."""
    from src.core.security.change_review import setup_questions as sq

    done = tmp_path / "done"
    done.mkdir()
    sq.apply_setup_answers(done, {"what": "A game"}, {})
    assert profiles.project_entry(done)["setup"] == "done"
    assert sq.setup_questions(done, "build me a website") == ([], {})

    skipped = tmp_path / "skipped"
    skipped.mkdir()
    sq.skip_setup_questions(skipped)
    assert profiles.project_entry(skipped)["setup"] == "skipped"
    assert sq.setup_questions(skipped, "build me a website") == ([], {})


def test_a_filled_folder_or_an_off_review_asks_nothing(prefs: Path, tmp_path: Path) -> None:
    """S8 item 2: only an empty folder with the review on is asked."""
    from src.core.security.change_review import setup_questions as sq

    full = tmp_path / "full"
    full.mkdir()
    (full / "main.py").write_text("print('hi')\n", encoding="utf-8")
    assert sq.setup_questions(full, "build me a website") == ([], {})

    off = tmp_path / "off"
    off.mkdir()
    profiles.set_project_security(off, {"off": True})
    assert sq.setup_questions(off, "build me a website") == ([], {})


# --- item 4: /project shows where each point comes from ----------------------


def test_provenance_shows_where_each_point_comes_from(prefs: Path, tmp_path: Path) -> None:
    # found: a detected profile, each point from that day
    found = _manifest_project(tmp_path / "found", "package.json", '{"dependencies": {"express": "^4"}}')
    profiles.detect_and_store(found, now=DAY)
    prov = profiles.provenance(found)
    assert prov["profiles"] == [{"id": "web-api", "from": "found", "since": DAY.isoformat()}]
    assert all(one["from"] == "found" and one["since"] == DAY.isoformat() for one in prov["points"])

    # chosen: the user picked the profile
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    profiles.choose_profile(chosen, "payment")
    prov = profiles.provenance(chosen)
    assert prov["profiles"][0]["from"] == "chosen"
    assert all(one["from"] == "chosen" for one in prov["points"])

    # always: no profile, the defaults apply everywhere
    unclear = tmp_path / "unclear"
    unclear.mkdir()
    prov = profiles.provenance(unclear)
    assert prov["profiles"] == []
    assert {one["point"] for one in prov["points"]} == set(profiles.default_required())
    assert all(one["from"] == "always" for one in prov["points"])


# --- the bounded walk (never delays the first answer) ------------------------


def test_detection_reads_at_most_its_bound(prefs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The walk is bounded like the review's: with the bound at three files,
    a payment log line past the third file is never read, so no profile."""
    monkeypatch.setattr(profiles, "_DETECT_FILES", 3)
    project = tmp_path / "big"
    project.mkdir()
    for index in range(1, 11):
        # the first three files carry no distinctive area; the rest do
        body = 'logger.info("payment charged")\n' if index >= 4 else "x = 1\n"
        (project / f"a{index:02d}.py").write_text(body, encoding="utf-8")
    assert profiles.found_profiles(project) == []

    # with the bound lifted, the same project is found
    monkeypatch.setattr(profiles, "_DETECT_FILES", 200)
    assert profiles.found_profiles(project) == ["payment"]
