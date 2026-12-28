"""FA26-64: the secrets filter hides secrets, not code, and its placeholder never gets into a file."""

import json
from types import SimpleNamespace

import pytest

from src.core.orchestration.pipeline.read_before_write import _check_read_before_write
from src.core.security import placeholders
from src.core.security.placeholders import placeholder_error, redact_for_model
from src.core.security.redaction import detect_secrets, redact_secrets

SECRET = "hunter2hunter2"


@pytest.mark.parametrize("code", [
    "const password = values.password;", "token = get_token()", "t({name:'A',email:'ann@garden.co'})", "password: form.password\n}",
    "{ token: newToken, a: 1 }", "def f(password: Optional[str] = None)", "password=settings.password)", "email:annabelle@example.com",
    "mailto:annabelle@example.com", "token = tokens[index]", "secret_key = generate_key()", "self.password = password_hash",
    "apiKey: process.env.API_KEY", "const token = await login(user);",
])
def test_code_is_not_hidden(code):
    assert redact_secrets(code) == code
    assert detect_secrets(code) == []


@pytest.mark.parametrize("text", [
    f"password={SECRET}", f"PASSWORD={SECRET}", f"password: {SECRET}", f"password = {SECRET}", f"token = '{SECRET}'", f'"password": "{SECRET}"',
    f"me:{SECRET}@host", f"postgres://a:{SECRET}@host/x", f"api_key: {SECRET},", f"password={SECRET})",
])
def test_secrets_are_hidden(text):
    assert SECRET not in redact_secrets(text)
    assert detect_secrets(text)


@pytest.mark.parametrize("text", ["PASSWORD=correct.horse.battery", "password: correcthorsebattery", "secret: my.dotted.phrase", "PASSWORD=correcthorsebattery"])
def test_plain_words_as_passwords_are_hidden(text):
    assert "[REDACTED]" in redact_secrets(text)


MESSAGES = [
    {"role": "user", "content": f"my password={SECRET}"},
    {"role": "assistant", "content": None, "tool_calls": [{"function": {"arguments": json.dumps({"content": f"password: '{SECRET}'"})}}]},
    {"role": "tool", "content": f"password={SECRET}"},
]


@pytest.mark.parametrize("local", [True, False])
def test_only_a_local_model_keeps_its_own_words(monkeypatch, local):
    monkeypatch.setattr(placeholders, "talks_to_local_server", lambda: local)
    user, own, tool = redact_for_model(MESSAGES)
    assert SECRET not in json.dumps([user, tool])
    assert (SECRET in json.dumps(own)) is local


def test_without_a_known_server_everything_is_filtered():
    assert not placeholders.talks_to_local_server()


def test_the_placeholder_is_refused(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text(f"password={SECRET}\nport=1\n")
    for key in ("content", "new_string", "patch"):
        found = placeholder_error({key: "password=[REDACTED]\nport=2\n"}, path)
        assert found and "small edit" in found["error"]
    assert placeholder_error({"content": "x = '[REDACTED]'"}, tmp_path / "new.py")
    assert placeholder_error({"new_string": "port=2"}, path) is None


def test_the_placeholder_is_allowed_where_it_belongs(tmp_path):
    path = tmp_path / "filter.py"
    path.write_text("MARK = '[REDACTED]'\n")
    assert placeholder_error({"content": "MARK = '[REDACTED]'\nX = 1\n"}, path) is None
    asked = [{"role": "user", "content": "Print [REDACTED] instead of the name"}]
    assert placeholder_error({"content": "print('[REDACTED]')"}, tmp_path / "new.py", asked) is None


def test_the_tools_refuse_it_and_caches_need_no_reading(tmp_path):
    orch = SimpleNamespace(working_dir=str(tmp_path), _session_read_files=set(), _session_modified_files=set())
    assert "Not written" in _check_read_before_write(orch, "write_file", {"path": "a.py", "content": "p = '[REDACTED]'"}, {"write_file"})["error"]
    (tmp_path / "pkg" / "__pycache__").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    assert _check_read_before_write(orch, "delete_file", {"path": "pkg/__pycache__"}, {"delete_file"}) is None
    assert "must read" in _check_read_before_write(orch, "delete_file", {"path": "data"}, {"delete_file"})["error"]
