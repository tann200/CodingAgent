"""Source code reaches the model undamaged; secrets still do not (FA26-37).

Seen in pytest-4497: ``token = 0`` arrived as ``token = [REDACTED]`` together with
the lines after it, and search hits before ``@`` lost their path and line number.
"""

from __future__ import annotations

import json

import pytest

from src.core.security.redaction import detect_secrets, redact_data, redact_secrets

CODE = 'class _Hidden(enum.Enum):\n    token = 0\n\n\n#: Can be used as an id\nelse:\n@final\n@hookimpl(tryfirst=True)\n'


def test_code_inside_a_tool_result_is_unchanged() -> None:
    text = json.dumps({"ok": True, "result": {"content": CODE}}, ensure_ascii=False)
    assert redact_secrets(text) == text
    assert redact_data([{"role": "tool", "content": text}])[0]["content"] == text


@pytest.mark.parametrize("line", [
    r"C:\repo\src\_pytest\mark\structures.py:781:@final",
    r"C:\repo\src\_pytest\mark\structures.py-782-@dataclass(frozen=True)",
    "src/_pytest/skipping.py:240:@hookimpl(wrapper=True)",
])
def test_search_hits_keep_path_and_line(line: str) -> None:
    assert redact_secrets(line) == line
    assert detect_secrets(line) == []


SECRET = "hunter2hunter2"


@pytest.mark.parametrize("text", [
    json.dumps({"content": f"API_KEY={SECRET}\nnext"}),
    json.dumps({"content": f"token = 0\nx\npassword: {SECRET}\n"}),
    json.dumps({"my_api_key": SECRET}),
    json.dumps({"a": [{"client-secret": SECRET}]}),
    json.dumps({"db": f"postgres://me:{SECRET}@host/x"}),
    json.dumps({"arguments": json.dumps({"content": f"token={SECRET}\n"})}),
    json.dumps({"content": f"token={SECRET}"})[:-1],  # cut off: not valid JSON
    f"me:{SECRET}@host",
    f"x.py:12: password={SECRET}",
    f"config.py:{SECRET}:12:@host",
])
def test_secrets_are_still_removed(text: str) -> None:
    assert SECRET not in redact_secrets(text)
    assert SECRET not in json.dumps(redact_data([{"content": text}]))


def test_numeric_secret_in_json() -> None:
    assert "1234567890" not in redact_secrets(json.dumps({"password": 1234567890}))


def test_a_formatted_json_file_keeps_its_layout() -> None:
    text = json.dumps({"password": SECRET, "a": 1}, indent=2)
    clean = redact_secrets(text)
    assert SECRET not in clean and clean.count("\n") == text.count("\n")
