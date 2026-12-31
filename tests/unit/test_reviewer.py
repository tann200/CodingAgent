"""A finished change is reviewed once, by a call that sees only the task and the change (FA26-50)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core import config_loader
from src.core.inference import llm_manager
from src.core.orchestration.graph.quality_steps import accept_or_ask
from src.core.orchestration.graph.reviewer import parse_review, reviewer_settings

BEFORE = "def total(items):\n    return 0\n"
AFTER = (
    "def total(items):\n    if items is None:\n        return None\n    result = 0\n"
    "    for item in items:\n        result += item\n    return result\n"
)
PROBLEM = "PROBLEM: src/shop.py:2\nWHEN: total(None)\nEXPECTED: 0\nACTUAL: None"
DONE = {"ok": True, "task_type": "mutating"}
CHECKED = [
    {"role": "assistant", "tool_calls": [
        {"id": "a", "function": {"name": "edit_file_atomic", "arguments": '{"path": "src/shop.py"}'}},
        {"id": "b", "function": {"name": "bash", "arguments": '{"command": "python -m pytest -q"}'}},
    ]},
    {"role": "tool", "tool_call_id": "a", "content": '{"ok": true}'},
    {"role": "tool", "tool_call_id": "b", "content": '{"ok": true, "result": {"returncode": 0}}'},
]


class _Model:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: List[Dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append(kwargs)
        if self.answer == "down":
            raise OSError("connection refused")
        return {"choices": [{"message": {"role": "assistant", "content": self.answer}}]}


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: values.get(key, default))
    monkeypatch.setattr(llm_manager, "get_active_runtime_context", lambda: {"provider": "basalt", "model": "main"})
    return values


def _finish(
    monkeypatch: pytest.MonkeyPatch, root: Path, answer: str, *, run: Any = None, after: str = AFTER,
    history: Optional[List[Dict[str, Any]]] = None, turns: int = 10,
) -> tuple[Dict[str, Any], _Model, Any]:
    model = _Model(answer)
    monkeypatch.setattr(llm_manager, "call_model", model)
    if run is None:
        (root / "src").mkdir(exist_ok=True)
        (root / "src/shop.py").write_text(after, encoding="utf-8")
        item = SimpleNamespace(path="src/shop.py", content=BEFORE, exists=True)
        run = SimpleNamespace(rollback_manager=SimpleNamespace(_load_snapshot_data=lambda step: ([item], {})),
                              _step_snapshot_id="step_1", working_dir=str(root), cancel_event=None)
    verdict = asyncio.run(accept_or_ask(dict(DONE), run, task="total must sum the items",
                                        history=CHECKED if history is None else history, turns_taken=turns, turn_limit=120))
    return verdict, model, run


def test_a_problem_goes_back_and_has_to_be_reproduced(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    verdict, model, run = _finish(monkeypatch, tmp_path, f"Let me see.\n{PROBLEM}")
    assert verdict["error_code"] == "quality_steps_missing"
    assert "WHEN: total(None)" in verdict["error"] and "The reviewer can be wrong" in verdict["error"]
    prompt = model.calls[0]["messages"][0]["content"]
    assert len(model.calls[0]["messages"]) == 1, "a clean context"
    assert "total must sum the items" in prompt and "+    if items is None:" in prompt
    assert "tools" not in model.calls[0]
    again, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, run=run)
    assert again["ok"] and not model.calls, "nothing changed, so the model did not agree"


def test_a_fix_is_looked_at_again_but_not_for_ever(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    settings["effort"] = "thorough"
    _verdict, _model, run = _finish(monkeypatch, tmp_path, PROBLEM)
    (tmp_path / "src/shop.py").write_text(AFTER.replace("return None", "return -1"), encoding="utf-8")
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, run=run)
    assert not verdict["ok"] and "These problems were reported then" in model.calls[-1]["messages"][0]["content"]
    (tmp_path / "src/shop.py").write_text(AFTER.replace("return None", "return -2"), encoding="utf-8")
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, run=run)
    seen = [call["messages"][0]["content"] for call in model.calls]
    assert verdict["ok"] and not any("You review a code change" in text for text in seen), "two rounds"


def test_a_change_without_problems_is_accepted(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    verdict, model, _run = _finish(monkeypatch, tmp_path, "NO PROBLEMS")
    assert verdict == DONE and len(model.calls) == 1


def test_the_model_of_the_run_or_another_one(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    _verdict, model, _run = _finish(monkeypatch, tmp_path, "NO PROBLEMS")
    assert (model.calls[0]["provider"], model.calls[0]["model"]) == ("basalt", "main")
    settings["reviewer"] = {"provider": "llama_server", "model": "other-12b"}
    _verdict, model, _run = _finish(monkeypatch, tmp_path, "NO PROBLEMS")
    assert (model.calls[0]["provider"], model.calls[0]["model"]) == ("llama_server", "other-12b")


@pytest.mark.parametrize("off", [False, {"enabled": False}])
def test_it_can_be_switched_off(settings: Any, monkeypatch: Any, tmp_path: Path, off: Any) -> None:
    settings["reviewer"] = off
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM)
    assert verdict["ok"] and not model.calls


@pytest.mark.parametrize("answer", ["down", "Looks good to me!", ""])
def test_without_a_review_the_conditions_are_named_instead(settings: Any, monkeypatch: Any, tmp_path: Path, answer: str) -> None:
    verdict, _model, _run = _finish(monkeypatch, tmp_path, answer)
    assert "if items is None: return None" in verdict["error"] and "reviewer" not in verdict["error"].lower()


def test_an_unchecked_change_is_not_reviewed_yet(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, history=CHECKED[:2])
    assert "No test or script" in verdict["error"] and not model.calls


def test_a_small_plain_change_needs_no_review(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, after=BEFORE.replace("0", "1"))
    assert verdict["ok"] and not model.calls
    settings["effort"] = "thorough"
    _verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, after=BEFORE.replace("0", "1"))
    assert model.calls, "with more effort every change is reviewed"


def test_not_when_the_turns_run_out(settings: Any, monkeypatch: Any, tmp_path: Path) -> None:
    verdict, model, _run = _finish(monkeypatch, tmp_path, PROBLEM, turns=111)
    assert verdict["ok"] and not model.calls


def test_answers_are_read_leniently_but_need_a_situation() -> None:
    review = parse_review("**PROBLEM:** a.py:1\n**WHEN:** x is empty\n**EXPECTED:** 0\n**ACTUAL:** crash\n" * 5)
    assert review and len(review.problems) == 3
    assert parse_review("PROBLEM: a.py:1\nThis is ugly.") is None
    assert parse_review("no problems") is not None


def test_lines_of_the_check_are_no_problems() -> None:
    checks = "CHECK: only without env | merges PATH | breaks it\nCHECK: honor env | copies it | does it\n"
    assert parse_review(checks + "NO PROBLEMS") is not None
    assert not parse_review(checks + "NO PROBLEMS").problems  # type: ignore[union-attr]
    review = parse_review(checks + PROBLEM)
    assert review and len(review.problems) == 1 and "CHECK" not in review.problems[0]


def test_a_project_cannot_choose_the_reviewer() -> None:
    assert {"reviewer", "quality_steps"} <= set(config_loader._UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS)


def test_the_instructions_anchor_each_problem_to_a_case_the_task_names() -> None:
    """FA26-80: in the cs-inventory benchmark the reviewer spent two of its
    remarks on cases the task does not name.  The instructions must say that
    a problem is about a case the task names, directly or as an obvious
    instance -- and that the first position of a list is checked for being
    empty, the position the missed crash sat in."""
    from src.core.orchestration.graph.reviewer import build_review_prompt

    prompt = build_review_prompt("fix the sort", "a diff", [])
    assert "a case the task names" in prompt, "the anchoring clause"
    assert "the first slot is empty" in prompt, "the empty-first-position check"


def test_wrong_settings_fall_back(settings: Any) -> None:
    settings["reviewer"] = {"model": 5, "provider": " "}
    assert reviewer_settings().enabled and reviewer_settings().model is None
    assert reviewer_settings().timeout_s == 900
    settings["reviewer"] = {"timeout_s": 60, "max_tokens": 5000, "rounds": 1}
    chosen = reviewer_settings()
    assert (chosen.timeout_s, chosen.max_tokens, chosen.rounds) == (60, 5000, 1)
