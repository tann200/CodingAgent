"""S1: what does the change touch.

The ticket's done-when, as tests: each row has an example in two languages
and one line that looks alike and does not count; a change of style or text
has no area; tests, documentation, examples and generated files have none.
The wrong shapes the smoke tests found (a mock decorator read as a route, a
map read as a route, a fixed address read as a request from outside, a
comment read as crypto, a fixed command list read as text) are tests here.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

import pytest

from src.core.security.change_review.areas import Area, Change, areas_of, areas_of_the_run

#: Each row: two examples in two languages, both of which must produce an
#: area of the row's category.
ROW_EXAMPLES: Dict[str, List[Tuple[str, str]]] = {
    "A01": [
        ("app.py", '@app.route("/users/<int:id>")'),
        ("server.js", 'app.get("/orders/:id", handler)'),
    ],
    "A02": [
        ("config.yaml", "debug: true"),
        ("Dockerfile", "EXPOSE 8080"),
    ],
    "A03": [
        ("package.json", '  "axios": "^1.6.0",'),
        ("pom.xml", "  <dependency>org.example:lib:1.0</dependency>"),
    ],
    "A04": [
        ("auth.py", "password = generate_key()"),
        ("Hash.java", 'MessageDigest.getInstance("SHA-256")'),
    ],
    "A05": [
        ("repo.py", 'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")'),
        ("view.js", "element.innerHTML = userInput"),
    ],
    "A07": [
        ("auth.py", "def login(user, pwd):"),
        ("Ctl.cs", "[Authorize] public IActionResult Get()"),
    ],
    "A08": [
        ("api.py", "data = json.loads(response.text)"),
        ("main.go", "json.Unmarshal(body, &obj)"),
    ],
    "A09": [
        ("auth.py", 'logger.info("user login failed")'),
        ("Log.java", 'logger.info("user signed in")'),
    ],
    "A10": [
        ("api.py", "except Exception:"),
        ("view.js", "} catch (e) { }"),
    ],
}

#: A line that looks alike and does not count: no area at all.
LOOK_ALIKE = {
    "A01": ("cache.py", 'result = cache.get("user")'),
    "A02": ("config.yaml", "# debug: true"),
    "A03": ("server.js", "const x = 1"),
    "A04": ("auth.py", '# password = "hunter2"'),
    "A05": ("repo.py", 'query = "SELECT * FROM users"'),
    "A07": ("store.js", 'sessionStorage.setItem("x", 1)'),
    "A08": ("api.py", "text = json.dumps(data)"),
    "A09": ("cache.py", 'logger.debug("cache warm")'),
    "A10": ("api.py", "# handle errors here"),
}


def _areas(path: str, line: str) -> List[Area]:
    return areas_of([Change(path, None, line + "\n")])


@pytest.mark.parametrize("category", sorted(ROW_EXAMPLES))
def test_each_row_has_an_example_in_two_languages(category: str) -> None:
    for path, line in ROW_EXAMPLES[category]:
        found = _areas(path, line)
        assert any(a.category.startswith(category) for a in found), f"{path}: {line!r} -> {found}"


@pytest.mark.parametrize("category", sorted(LOOK_ALIKE))
def test_a_line_that_looks_alike_does_not_count(category: str) -> None:
    path, line = LOOK_ALIKE[category]
    assert _areas(path, line) == [], f"{path}: {line!r}"


def test_a_change_of_style_or_text_has_no_area() -> None:
    # A rename of a function with no keyword, and a docstring reworded: the
    # added lines touch no row.
    change = Change("calc.py", "def total(a):\n    return a + 1\n", "def add(a):\n    return a + 1\n")
    assert areas_of([change]) == []
    doc = Change("README.md", "old text\n", "new text about passwords\n")
    assert areas_of([doc]) == []
    comment = Change("api.py", "# old note\n", "# new note about the password\n")
    assert areas_of([comment]) == []


def test_tests_documents_examples_and_generated_files_have_no_area() -> None:
    for path in (
        "tests/test_app.py",
        "docs/guide.md",
        "examples/demo.py",
        "package-lock.json",
        "dist/bundle.min.js",
    ):
        assert _areas(path, 'app.get("/users/:id")') == [], path
        assert _areas(path, "password = generate_key()") == [], path


def test_a_deleted_file_has_no_area() -> None:
    change = Change("old.py", "password = x\n", "")
    assert areas_of([change]) == []


def test_only_added_lines_are_read() -> None:
    before = 'def serve():\n    return "ok"\n'
    after = 'def serve():\n    return "ok"\n\n\ndef login(user):\n    return check(user)\n'
    found = areas_of([Change("auth.py", before, after)])
    assert found and all(a.line >= 4 for a in found)
    assert any("login" in a.reason or "sign-in" in a.reason for a in found)


def test_an_area_carries_its_file_line_reason_and_category() -> None:
    found = _areas("app.py", '@app.route("/users/<int:id>")')
    route = [a for a in found if a.category.startswith("A01")]
    assert route
    area = route[0]
    assert area.path == "app.py" and area.line == 1
    assert area.reason and area.category == "A01 Broken Access Control"
    assert area.describe().startswith("- app.py:1 ")


# --- the break-it inputs: the wrong shapes found while building S1 ---


def test_a_mock_decorator_is_not_a_route() -> None:
    # patch is a route verb, so the decorator shape matches; the quoted path
    # is no route address, so no area.
    found = _areas("service.py", '@mock.patch("app.store.get")\ndef handler():\n    pass')
    assert not any(a.category.startswith("A01") for a in found)


def test_a_map_get_is_not_a_route() -> None:
    found = _areas("service.py", 'result = cache.get("user")')
    assert not any(a.category.startswith("A01") for a in found)


def test_a_fixed_address_is_not_a_request_from_outside() -> None:
    found = _areas("client.py", 'data = requests.get("https://api.example.com/health")')
    assert not any("comes from outside" in a.reason for a in found)
    # a variable address is
    found = _areas("client.py", "data = requests.get(url)")
    assert any("comes from outside" in a.reason for a in found)


def test_a_comment_mentioning_a_password_is_not_crypto() -> None:
    found = _areas("auth.py", "# the password policy lives in docs")
    assert not any(a.category.startswith("A04") for a in found)


def test_a_fixed_command_list_is_not_text_becoming_a_command() -> None:
    found = _areas("api.py", 'subprocess.run(["ls", "-l"])')
    assert not any("built from text" in a.reason for a in found)
    found = _areas("api.py", "subprocess.run([\"ls\", user_dir])")
    assert any("built from text" in a.reason for a in found)


def test_serializing_is_not_deserializing() -> None:
    found = _areas("api.py", "text = json.dumps(data)")
    assert not any(a.category.startswith("A08") for a in found)
    found = _areas("api.py", "data = json.loads(text)")
    assert any(a.category.startswith("A08") for a in found)


# --- the wrong shapes the 200-commit hand audit found are tests here ---


def test_a_docstring_mentioning_a_secret_is_not_a_secret() -> None:
    # The docstring is prose; only the code line counts (it carries two areas:
    # the token name and the secret name).
    found = areas_of([Change("doc3.py", None, 'token = resolve(secret)\n"""A docstring about tokens."""\n')])
    assert found and all(a.line == 1 for a in found)
    found = areas_of([Change("doc.py", None, '"""The end of the console log, with secrets redacted."""\n')])
    assert found == []


def test_a_logging_module_name_is_not_a_topic() -> None:
    assert _areas("logger.py", "logger = logging.getLogger(__name__)") == []
    found = _areas("log2.py", 'logger.info("user logging in")')
    assert any("sign-in" in a.reason for a in found)


def test_an_archive_open_is_not_a_path_from_text() -> None:
    found = _areas("vault.py", 'with tarfile.open(store / name, "w:gz") as tar:')
    assert not any("path built from outside text" in a.reason for a in found)
    found = _areas("app2.py", 'open(f"/data/{name}")')
    assert any("path built from outside text" in a.reason for a in found)
    found = _areas("app3.py", 'open(request.args["file"])')
    assert any("path built from outside text" in a.reason for a in found)


def test_a_password_kwarg_in_a_call_is_not_a_default_password() -> None:
    found = _areas("grade.py", 'problems(password="abcdefgh1") == []')
    assert not any("default password" in a.reason for a in found)
    found = _areas("settings.py", 'password = "admin"')
    assert any("default password" in a.reason for a in found)


def test_a_bare_regex_open_without_evidence_is_not_regex_from_text() -> None:
    found = _areas("script.py", "_SCRIPT = re.compile(")
    assert not any("regular expression" in a.reason for a in found)
    found = _areas("script.py", "re.compile(user_input)")
    assert any("regular expression" in a.reason for a in found)


def test_a_multi_line_regex_call_with_evidence_later_is_a_known_miss() -> None:
    # The evidence sits on a line without the compile call, so per-line
    # reading misses it.  A miss, not a wrong finding; recorded in the report.
    found = areas_of([Change("script2.py", None, "_SCRIPT = re.compile(\n    PATTERN + SUFFIX\n")])
    assert found == []


def test_a_token_of_a_model_is_not_a_token_of_a_sign_in() -> None:
    # This repository counts model tokens everywhere; none is an area.
    for line in (
        "tokens = int(configured)",
        "max_tokens=_MAX_NOTES_TOKENS,",
        'body: Any = {"model": name, "messages": messages, "max_tokens": 4_000}',
        "grp_tokens = _group_token_count(grp, token_estimator)",
        "_MAX_NOTES_TOKENS = 2_500",
        "tokens = 0",
        '"median_tokens": median([r["output_tokens"] for r in counted]),',
        "if sum(estimate_text_tokens(str(m)) for m in known) <= limit:",
        "from src.core.context.token_truncation import estimate_text_tokens",
        "tokens += loaded[1]",
        "if tokens is not None and tokens > 0:",
        "review_tokens: int",
    ):
        found = _areas("tokens.py", line)
        assert not any("sign-in" in a.reason for a in found), line
    # the tokens of a sign-in still count
    for line in (
        'token = resolve_secret(auth.get("token"))',
        'for field in ("user", "token"):',
        "if isinstance(token, str) and token.strip():",
        'headers["Authorization"] = f"Bearer {token}"',
        'token: str = ""',
    ):
        found = _areas("sign_in.py", line)
        assert any("sign-in" in a.reason for a in found), line


def test_a_token_of_a_path_is_not_a_token_of_a_sign_in() -> None:
    found = _areas("exec.py", "normalize_windows_backslash_token,")
    assert not any("sign-in" in a.reason for a in found)
    found = _areas("exec.py", 'command = normalize_windows_backslash_token(command, workdir)')
    assert not any("sign-in" in a.reason for a in found)
    found = _areas("paths.py", 'converted = token.replace("\\\\", "/")')
    assert not any("sign-in" in a.reason for a in found)


def test_an_error_message_is_not_a_default_password() -> None:
    found = _areas("validate.js", "errors.password = 'Please choose a longer password'")
    assert not any("default password" in a.reason for a in found)
    found = _areas("settings.py", 'password = "admin"')
    assert any("default password" in a.reason for a in found)


def test_a_line_of_prose_is_not_code() -> None:
    # A message fragment: no area.  A dict entry is code: it keeps its area.
    assert _areas("manager.py", '"server\'s sign-in settings (auth block, token "') == []
    found = _areas("config.py", '"auth": auth_view,')
    assert any("sign-in" in a.reason for a in found)
    # A fixture string on a line of its own is data, not code.
    assert _areas("grade.py", 'b"2026-03-01T10:19:00 ERROR auth: no\\n2026-03-01T10:20:00 ERR"') == []


def test_a_validation_authority_is_not_authentication() -> None:
    found = _areas("authority.py", 'own = info["authority"] == "confirmed" and stages')
    assert not any(a.category.startswith("A07") for a in found)
    found = _areas("sign_in.py", "if auth_error:")
    assert any("sign-in" in a.reason for a in found)


def test_a_sql_table_named_session_is_not_a_sign_in_session() -> None:
    found = _areas("bench.py", 'f"FROM session WHERE id IN ({marks})", wanted,')
    assert not any("sign-in" in a.reason for a in found)
    found = _areas("auth.py", "self.session = open_session(user)")
    assert any("sign-in" in a.reason for a in found)


# --- the user path: areas_of_the_run reads the run's own journal ---


def _orch(root: Path, *snapshots: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(
        working_dir=str(root),
        _step_snapshot_id="s",
        rollback_manager=SimpleNamespace(_load_snapshot_data=lambda _: (list(snapshots), {})),
    )


def _snap(path: str, before: Optional[str]) -> SimpleNamespace:
    return SimpleNamespace(path=path, content=before, exists=True)


def test_areas_of_the_run_reads_what_the_run_changed(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text('from flask import Flask\n\n\n@app.route("/users/<int:id>")\ndef get_user(id):\n', encoding="utf-8")
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\ndef login(user):\n    return True\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("password = generate_key()\n", encoding="utf-8")
    orch = _orch(
        tmp_path,
        _snap("app.py", None),  # a new file
        _snap("calc.py", "def add(a, b):\n    return a + b\n"),  # a changed file
        _snap("docs/guide.md", None),  # a document: no area
    )
    found = areas_of_the_run(orch)
    paths = {a.path for a in found}
    assert paths == {"app.py", "calc.py"}
    assert any(a.category.startswith("A01") for a in found if a.path == "app.py")
    assert any("login" in a.reason for a in found if a.path == "calc.py")


def test_areas_of_the_run_skips_files_that_are_gone(tmp_path: Path) -> None:
    orch = _orch(tmp_path, _snap("gone.py", None))
    assert areas_of_the_run(orch) == []


def test_areas_of_the_run_without_a_journal_is_empty(tmp_path: Path) -> None:
    orch = SimpleNamespace(working_dir=str(tmp_path), rollback_manager=None)
    assert areas_of_the_run(orch) == []
