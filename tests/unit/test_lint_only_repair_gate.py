"""D4 (FA26-F3): what only the linter complains about is repaired without a model.

A finished change is sent back to the model, or undone, because of an
import in the wrong order.  ``ruff check --fix`` repairs that in a tenth
of a second.  These are the five real inputs the ticket names, plus the
hand-edited file of item 3 and the note of item 5 — each through the real
verification node over a real temporary project, with the real ruff.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Optional
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.rollback_manager import RollbackManager
from src.tools.guardrails import remember_file_version

_CACHE = ".pytest_cache/v/cache/lastfailed"
_CLEAN = "def add(a, b):\n    return a + b\n"
_UNUSED_IMPORT = "import os\n\n\ndef add(a, b):\n    return a + b\n"
_TEST = "import app\n\n\ndef test_add():\n    assert app.add(1, 2) == 3\n"


@pytest.fixture(autouse=True)
def _allow_host_without_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)


async def _verify(
    ws: Path,
    *,
    before: Optional[str],
    after: str,
    source: str = "app.py",
    task: str = "Fix adding two numbers.",
    test_body: Optional[str] = None,
    prepare: Optional[Callable[[SimpleNamespace, Path], None]] = None,
) -> Dict[str, Any]:
    """A targeted verification of one changed file, as the graph runs it.

    The file is written, its pre-run text is captured into the step
    journal, then the model's edit is applied — the state a verification
    node always finds after a write.  ``before=None`` means the run made
    the file: the journal records it as not existing.
    """
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "w"\nversion = "0.1"\n', encoding="utf-8", newline="\n"
    )
    (ws / "tests").mkdir(exist_ok=True)
    stem = Path(source).stem
    (ws / "tests" / f"test_{stem}.py").write_text(
        test_body if test_body is not None else _TEST.replace("app", stem),
        encoding="utf-8",
        newline="\n",
    )
    src = ws / source
    src.parent.mkdir(parents=True, exist_ok=True)
    if before is not None:
        src.write_bytes(before.encode("utf-8"))
    manager = RollbackManager(str(ws), private=True)
    step = manager.capture_preimages([source], step_id="step_1")
    src.write_bytes(after.encode("utf-8"))  # the model's edit
    (ws / _CACHE).parent.mkdir(parents=True, exist_ok=True)
    (ws / _CACHE).write_text(json.dumps({}), encoding="utf-8", newline="\n")
    modified = [str(src), str(ws / _CACHE)]
    orch = SimpleNamespace(
        working_dir=str(ws),
        rollback_manager=manager,
        _step_snapshot_id=step,
        _current_snapshot_id=None,
        _session_modified_files=set(modified),
    )
    if prepare is not None:
        prepare(orch, ws)
    state = {
        "working_dir": str(ws),
        "modified_files": modified,
        "task": task,
        "current_plan": [{"description": "fix"}],
        "current_step": 0,
        "runtime": {"policy": {"verification_mode": "targeted"}},
        "last_result": {"status": "ok", "path": modified[0]},
        "last_tool_name": "edit_file_atomic",
        "model_tier": "standard",
        "run": {},
    }
    with patch(
        "src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator",
        return_value=orch,
    ):
        result = await verification_node(state, config={})
    result["_orch"] = orch
    return result


@pytest.mark.asyncio
async def test_an_import_too_many_is_repaired_without_another_call_of_the_model(
    tmp_path: Path,
) -> None:
    """One unused import: the run finishes, and the receipt says what happened."""
    result = await _verify(tmp_path, before=_CLEAN, after=_UNUSED_IMPORT)
    vr = result["verification_result"]
    assert result["verification_passed"] is True, vr
    assert vr["linter"]["status"] == "ok", vr
    assert "ruff repaired 1 file" in str(vr.get("lint_repair", {}).get("hint", "")), vr
    assert "import os" not in (tmp_path / "app.py").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_lint_and_security_together_stay_failed(tmp_path: Path) -> None:
    """A secret beside the unused import: a repair must not be a way around it."""
    result = await _verify(
        tmp_path,
        before=_CLEAN,
        after=_UNUSED_IMPORT + '\napi = "sk-' + 'abcdefghij0123456789abcd"\n',  # made up
    )
    vr = result["verification_result"]
    assert result["verification_passed"] is False
    assert vr["linter"]["status"] == "fail"
    assert vr["security"]["status"] == "fail"
    assert "import os" in (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "lint_repair" not in vr


@pytest.mark.asyncio
async def test_a_repair_that_breaks_a_test_is_taken_back(tmp_path: Path) -> None:
    """The import is used through its side effect: the fix is undone byte for byte.

    The same unused import as the first test, but here a test relies on
    ``app.os`` existing — the import's side effect — so repairing it
    breaks a test that was green, and the repair is taken back.
    """
    result = await _verify(
        tmp_path,
        before=_CLEAN,
        after=_UNUSED_IMPORT,
        test_body='import app\n\n\ndef test_add():\n    assert hasattr(app, "os")\n',
    )
    vr = result["verification_result"]
    assert result["verification_passed"] is False, vr
    assert vr["linter"]["status"] == "fail", "the finding is back: the file was restored"
    assert "import os" in (tmp_path / "app.py").read_text(encoding="utf-8")
    assert vr["tests"]["status"] == "ok", "the failure stands as it was, not the broken rerun"
    assert "lint_repair" not in vr


@pytest.mark.asyncio
async def test_crlf_stays(tmp_path: Path) -> None:
    """A CRLF file is repaired and stays CRLF; the encoding stays."""
    result = await _verify(
        tmp_path,
        before="def add(a, b):\r\n    return a + b\r\n",
        after="import os\r\n\r\n\r\ndef add(a, b):\r\n    return a + b\r\n",
    )
    vr = result["verification_result"]
    assert result["verification_passed"] is True, vr
    raw = (tmp_path / "app.py").read_bytes()
    assert b"\r\n" in raw, "the line ends stayed"
    assert b"import os" not in raw


@pytest.mark.asyncio
async def test_an_unused_variable_goes_to_the_model_as_today(tmp_path: Path) -> None:
    """A safe fix does not touch an unused variable: the failure stands."""
    result = await _verify(
        tmp_path,
        before=_CLEAN,
        after="def add(a, b):\n    unused = 1\n    return a + b\n",
    )
    vr = result["verification_result"]
    assert result["verification_passed"] is False
    assert vr["linter"]["status"] == "fail"
    assert "F841" in str(vr["linter"].get("error", "")), vr
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == (
        "def add(a, b):\n    unused = 1\n    return a + b\n"
    )
    assert "lint_repair" not in vr


@pytest.mark.asyncio
async def test_a_file_the_user_changed_by_hand_is_left_alone(tmp_path: Path) -> None:
    """The session saw the file, then the user edited it: no repair touches it."""

    def prepare(orch: SimpleNamespace, ws: Path) -> None:
        remember_file_version(orch, str(ws / "app.py"))  # the session saw it
        (ws / "app.py").write_bytes(  # the user changes it by hand afterwards
            (ws / "app.py").read_bytes() + b"# touched by hand\n"
        )

    result = await _verify(tmp_path, before=_CLEAN, after=_UNUSED_IMPORT, prepare=prepare)
    vr = result["verification_result"]
    assert result["verification_passed"] is False
    assert vr["linter"]["status"] == "fail"
    text = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "import os" in text and "# touched by hand" in text
    assert "lint_repair" not in vr


@pytest.mark.asyncio
async def test_what_is_left_in_a_file_the_run_made_is_a_note(tmp_path: Path) -> None:
    """A new file with a finding a safe fix cannot touch: a note, not a failure."""
    result = await _verify(
        tmp_path,
        before=None,  # the run made this file: the journal knows no earlier text
        after="def add(a, b):\n    unused = 1\n    return a + b\n",
        source="helper.py",
    )
    vr = result["verification_result"]
    assert result["verification_passed"] is True, vr
    assert vr["linter"]["status"] == "ok", vr
    assert "helper.py" in str(vr["linter"].get("hint", "")), vr
    assert "F841" in str(vr["linter"].get("hint", "")), vr
