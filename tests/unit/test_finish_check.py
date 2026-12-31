"""SM-6 — one "what else does this affect?" check before finishing.

The card's named cases: sent once; not sent for a read-only task, without
source changes, or with few turns left; finishing again is accepted.  The
card's traps: off by default, and silent when nothing else uses the changed
code and no test is open.  The remaining tests are five real-user inputs.

SM-4's known case (click-3362, twice): the fix handled the reported case
and the eight failed tests were sibling paths of the same change.  One of
the real-user inputs replays that shape.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from src.core.orchestration.graph.nodes.frontier_completion import (
    handle_no_tool_completion,
)

FINISH_CHECK = "CODINGAGENT_FINISH_CHECK"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_orch(tmp_path: Any, modified: Optional[tuple] = None) -> Any:
    files = modified if modified is not None else ("src/widget.py",)
    return SimpleNamespace(
        working_dir=str(tmp_path),
        _session_modified_files={str(tmp_path / m) for m in files},
        _incomplete_nudge_retries=0,
    )


def _widget_workspace(tmp_path: Any) -> Any:
    """A realistic workspace: a changed source file, a consumer, a test."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "widget.py").write_text(
        "def wrap_text(text, width):\n"
        "    return text\n"
        "\n"
        "\n"
        "def other_func():\n"
        "    pass\n",
        encoding="utf-8",
    )
    (src / "consumer.py").write_text(
        "from src.widget import wrap_text\n"
        "\n"
        "\n"
        "def use_it():\n"
        "    return wrap_text('x', 10)\n",
        encoding="utf-8",
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_widget.py").write_text(
        "from src.widget import wrap_text\n"
        "\n"
        "\n"
        "def test_wrap_text():\n"
        "    assert wrap_text('a', 2) == 'a'\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# widget\n", encoding="utf-8")
    return tmp_path


def _finish(
    tmp_path: Any,
    *,
    orch: Optional[Any] = None,
    task: str = "Fix the wrap bug in widget.py",
    turns_remaining: Optional[int] = 10,
    history: Optional[list] = None,
    content: str = "Fixed the wrap bug. All tests pass.",
) -> Dict[str, Any]:
    if orch is None:
        orch = _make_orch(tmp_path)
    return handle_no_tool_completion(
        task=task,
        content_text=content,
        turns_taken=9,
        tool_call_count=8,
        state={"modified_files": [str(tmp_path / "src" / "widget.py")]},
        orchestrator=orch,
        last_result={"ok": True},
        last_tool_name="edit_file_atomic",
        mutating_tool_calls_count=1,
        turns_remaining=turns_remaining,
        history=history,
    )


# ---------------------------------------------------------------------------
# The card's named cases
# ---------------------------------------------------------------------------


def test_the_check_is_sent_once_and_finishing_again_is_accepted(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    orch = _make_orch(tmp_path)

    first = _finish(tmp_path, orch=orch)
    assert first["error_code"] == "finish_check_sent"
    assert first["ok"] is False and first["_completion_detected"] is False
    assert "wrap_text" in first["error"]

    # The model may simply finish again: the check was sent, so it is accepted.
    second = _finish(tmp_path, orch=orch)
    assert second["ok"] is True
    assert second["_completion_detected"] is True


def test_not_sent_for_a_read_only_task(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    verdict = _finish(
        tmp_path, task="Explain how wrap_text works in widget.py"
    )
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "finish_check_sent"


def test_not_sent_without_a_source_change(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    orch = _make_orch(tmp_path, modified=("README.md",))
    verdict = handle_no_tool_completion(
        task="Fix the typo in the docs",
        content_text="Fixed the typo. The docs are consistent now.",
        turns_taken=9,
        tool_call_count=8,
        state={"modified_files": [str(tmp_path / "README.md")]},
        orchestrator=orch,
        last_result={"ok": True},
        last_tool_name="edit_file_atomic",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "finish_check_sent"


@pytest.mark.parametrize(("turns_remaining", "sent"), [(3, False), (4, True)])
def test_not_sent_with_few_turns_left(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
    turns_remaining: int,
    sent: bool,
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    verdict = _finish(tmp_path, turns_remaining=turns_remaining)
    assert (verdict.get("error_code") == "finish_check_sent") is sent


# ---------------------------------------------------------------------------
# The card's traps
# ---------------------------------------------------------------------------


def test_off_by_default(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FINISH_CHECK, raising=False)
    _widget_workspace(tmp_path)
    verdict = _finish(tmp_path)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "finish_check_sent"


def test_silent_when_nothing_else_uses_the_code_and_no_test_is_open(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    src = tmp_path / "src"
    src.mkdir()
    (src / "widget.py").write_text("def wrap_text(text, width):\n    return text\n")
    (src / "consumer.py").write_text("def unrelated():\n    return 1\n")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_widget.py").write_text("def test_unrelated():\n    assert 1\n")
    verdict = _finish(tmp_path)
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "finish_check_sent"


# ---------------------------------------------------------------------------
# Five real-user inputs
# ---------------------------------------------------------------------------


def test_real_user_click_3362_shape_names_the_sibling_paths(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The known case: a fix for the reported case must surface the siblings.

    click-3362 scored 0.2 twice because the eight failed tests were the
    "keeps words whole" family — related paths of the same change.  The
    check message must name every sibling entry point and the test file.
    """
    monkeypatch.setenv(FINISH_CHECK, "1")
    src = tmp_path / "src" / "click"
    src.mkdir(parents=True)
    (src / "formatting.py").write_text(
        "def wrap_text(text, width):\n    return text\n"
        "\n"
        "\n"
        "def write_usage(buf):\n    pass\n"
        "\n"
        "\n"
        "def write_text(buf):\n    pass\n"
        "\n"
        "\n"
        "def write_dl(buf):\n    pass\n",
        encoding="utf-8",
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_formatting.py").write_text(
        "from src.click.formatting import wrap_text, write_usage\n"
        "\n"
        "\n"
        "def test_wrap_text_keeps_words_whole():\n    pass\n",
        encoding="utf-8",
    )
    verdict = _finish(
        tmp_path,
        orch=_make_orch(tmp_path, modified=("src/click/formatting.py",)),
        task="Fix the hyphen wrapping bug in formatting.py",
    )
    assert verdict["error_code"] == "finish_check_sent"
    message = verdict["error"]
    for sibling in ("write_usage", "write_text", "write_dl"):
        assert sibling in message
    assert "test_formatting.py" in message


def test_real_user_a_test_already_run_is_not_asked_for_again(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    history = [
        {"role": "assistant", "content": "Now run the tests."},
        {
            "role": "user",
            "content": '{"tool_execution_result": {"tool": "bash", "command": "python -m pytest tests/test_widget.py", "ok": true}}',
        },
    ]
    verdict = _finish(tmp_path, history=history)
    assert verdict["error_code"] == "finish_check_sent"
    # consumer.py still uses the code, so the check fires — but the test
    # file the run already executed is not listed as open.
    assert "consumer.py" in verdict["error"]
    assert "test_widget.py" not in verdict["error"]


def test_real_user_a_mixed_change_still_asks_about_the_source_part(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    _widget_workspace(tmp_path)
    orch = _make_orch(tmp_path, modified=("README.md", "src/widget.py"))
    verdict = handle_no_tool_completion(
        task="Fix the wrap bug and update the docs",
        content_text="Fixed the wrap bug and updated the docs.",
        turns_taken=9,
        tool_call_count=8,
        state={
            "modified_files": [
                str(tmp_path / "README.md"),
                str(tmp_path / "src" / "widget.py"),
            ]
        },
        orchestrator=orch,
        last_result={"ok": True},
        last_tool_name="edit_file_atomic",
        mutating_tool_calls_count=1,
        turns_remaining=10,
        history=[],
    )
    assert verdict["error_code"] == "finish_check_sent"
    assert "widget.py" in verdict["error"]


def test_real_user_the_message_stays_under_120_tokens(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    src = tmp_path / "src"
    src.mkdir()
    (src / "big.py").write_text(
        "\n\n".join(
            f"def func_alpha_{i}(a, b):\n    return a + b" for i in range(8)
        ),
        encoding="utf-8",
    )
    for i in range(6):
        (src / f"user_{i}.py").write_text(
            f"from src.big import func_alpha_{i}\n", encoding="utf-8"
        )
    tests = tmp_path / "tests"
    tests.mkdir()
    for i in range(5):
        (tests / f"test_big_{i}.py").write_text(
            f"from src.big import func_alpha_{i}\n", encoding="utf-8"
        )
    verdict = _finish(
        tmp_path, orch=_make_orch(tmp_path, modified=("src/big.py",))
    )
    message = verdict["error"]
    assert len(message) <= 520
    assert len(message.split()) <= 110
    # The instruction survives every degradation path.
    assert "Then finish." in message


def test_real_user_a_source_file_with_no_definitions_never_crashes(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(FINISH_CHECK, "1")
    (tmp_path / "module_code.py").write_text(
        "SETTING = 1\nVALUE = SETTING * 2\n", encoding="utf-8"
    )
    verdict = _finish(
        tmp_path,
        orch=_make_orch(tmp_path, modified=("module_code.py",)),
        task="Fix the constant in module_code.py",
    )
    # Nothing defines a function to point at: silent, and never an error.
    assert verdict["ok"] is True
    assert verdict.get("error_code") != "finish_check_sent"
