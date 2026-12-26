"""FA26-13: only NEW security findings block (baseline = pre-edit snapshot).

Card: scan the content from before the edit (transaction snapshot) with
the same rules.  A finding counts as old only if the same rule and the
same code line were already there; compare counts, so a second copy is
new.  Old findings are reported but do not block.  Traps: code findings
only -- secrets always block; with no earlier content (new file, missing
snapshot) everything blocks; never compare by line number.

The synthetic secret token is assembled at runtime so no contiguous
secret shape lives in this source (AGENTS.md: synthetic secrets in tests
are a scoped-config + pin two-file edit; runtime assembly avoids it).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.orchestration._rollback_helpers import FileSnapshot
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.security.finding_baseline import normalize_rel_key, preimage_texts
from src.core.security.static_scanner import scan_files_for_verification

# Runtime-assembled synthetic token (gitleaks-safe source).
_SECRET_TOKEN = "sk-" + "proj-bench0fake0token0value0xyz0123456789abcdef"

_EVAL_LINE = "    return eval(data)"
_BASELINE_WITH_EVAL = "def load(data):\n" + _EVAL_LINE + "\n"


def _ws_file(ws: Path, rel: str, text: str) -> None:
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n": the journal round-trip in the end-to-end test compares
    # the captured bytes, so fixtures must not pick up Windows CRLF.
    p.write_text(text, encoding="utf-8", newline="\n")


class _OrchStub:
    """Minimal orchestrator stand-in: the journal reader is duck-typed."""

    def __init__(self, snapshots: Dict[str, List[FileSnapshot]],
                 step_id: Optional[str] = "step_x",
                 current_id: Optional[str] = None) -> None:
        self._step_snapshot_id = step_id
        self._current_snapshot_id = current_id
        self.rollback_manager = type("RB", (), {"snapshots": snapshots})()


class TestOldFindingsPassWithReport:
    def test_old_eval_passes_with_report(self, tmp_path: Path) -> None:
        # The eval line was already in the file before the edit; the agent
        # touched the file (added a comment), shifting the line number.
        # Same rule + same line CONTENT => old => no block, but reported.
        current = "# touched by the agent\n" + _BASELINE_WITH_EVAL
        _ws_file(tmp_path, "pkg/mod.py", current)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path,
            preimages={"pkg/mod.py": _BASELINE_WITH_EVAL},
        )
        assert out["status"] == "ok"
        assert out["blocking_count"] == 0
        assert out["baseline_old_count"] == 1
        assert out["baseline_old_findings"][0]["rule_id"] == "SEC-PY-002"

    def test_mixed_old_and_new_blocks_and_reports(self, tmp_path: Path) -> None:
        baseline = _BASELINE_WITH_EVAL
        current = baseline + "\n\ndef other(data):\n" + _EVAL_LINE + "\n"
        # Second identical copy: first occurrence consumes the baseline
        # count (old, reported), the second is new (blocks).
        _ws_file(tmp_path, "pkg/mod.py", current)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages={"pkg/mod.py": baseline})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1
        assert out["baseline_old_count"] == 1


class TestNewFindingsBlock:
    def test_new_eval_blocks(self, tmp_path: Path) -> None:
        baseline = "def load(data):\n    return 1\n"
        current = _BASELINE_WITH_EVAL
        _ws_file(tmp_path, "pkg/mod.py", current)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages={"pkg/mod.py": baseline})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1
        assert out["baseline_old_count"] == 0
        assert "SEC-PY-002" in out["error"]

    def test_second_identical_copy_blocks(self, tmp_path: Path) -> None:
        # Compare counts, not presence: baseline has ONE copy of the line,
        # the file now has TWO identical copies -> the second is new.
        current = (_BASELINE_WITH_EVAL
                   + "\n\ndef load2(data):\n" + _EVAL_LINE + "\n")
        _ws_file(tmp_path, "pkg/mod.py", current)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path,
            preimages={"pkg/mod.py": _BASELINE_WITH_EVAL})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1
        assert out["baseline_old_count"] == 1


class TestNoSnapshotBlocksEverything:
    def test_missing_preimages_kwarg_blocks(self, tmp_path: Path) -> None:
        _ws_file(tmp_path, "pkg/mod.py", _BASELINE_WITH_EVAL)
        out = scan_files_for_verification(["pkg/mod.py"], tmp_path)
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1

    def test_new_file_entry_blocks(self, tmp_path: Path) -> None:
        # The journal recorded the file as nonexistent before the edit:
        # there is no earlier content, so everything blocks.
        _ws_file(tmp_path, "pkg/mod.py", _BASELINE_WITH_EVAL)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages={"pkg/mod.py": None})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1

    def test_file_absent_from_journal_blocks(self, tmp_path: Path) -> None:
        _ws_file(tmp_path, "pkg/mod.py", _BASELINE_WITH_EVAL)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages={"other.py": "x = 1\n"})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1


class TestSecretsAlwaysBlock:
    def test_secret_blocks_even_when_in_baseline(self, tmp_path: Path) -> None:
        # The baseline carries the SAME secret: secrets never take part in
        # the baseline -- they always block.
        baseline = 'TOKEN = "' + _SECRET_TOKEN + '"\n'
        _ws_file(tmp_path, "pkg/mod.py", baseline)
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages={"pkg/mod.py": baseline})
        assert out["status"] == "fail"
        assert out["blocking_count"] == 1
        assert "SEC-SECRET-002" in out["error"]


class TestPreimageTexts:
    def test_reads_step_journal(self) -> None:
        orch = _OrchStub({
            "step_x": [
                FileSnapshot(path="pkg/mod.py", content="a = 1\n"),
                FileSnapshot(path="new.py", exists=False),
                FileSnapshot(path="d", content="__DIRECTORY__"),
            ],
        })
        got = preimage_texts(orch, ["pkg/mod.py", "new.py", "d", "absent.py"])
        assert got == {
            "pkg/mod.py": "a = 1\n",
            "new.py": None,
            "d": None,
            "absent.py": None,  # requested but not in the journal
        }

    def test_windows_separators_normalize(self) -> None:
        assert normalize_rel_key("pkg\\mod.py") == "pkg/mod.py"
        assert normalize_rel_key("./pkg/mod.py") == "pkg/mod.py"

    def test_falls_back_to_current_snapshot(self) -> None:
        orch = _OrchStub(
            {"cur_1": [FileSnapshot(path="pkg/mod.py", content="b = 2\n")]},
            step_id=None, current_id="cur_1")
        got = preimage_texts(orch, ["pkg/mod.py"])
        assert got == {"pkg/mod.py": "b = 2\n"}

    def test_no_transaction_is_empty(self) -> None:
        orch = _OrchStub({}, step_id=None, current_id=None)
        assert preimage_texts(orch, ["pkg/mod.py"]) == {}

    def test_end_to_end_with_real_rollback_manager(self, tmp_path: Path) -> None:
        # The whole chain: preflight-style capture BEFORE the edit, then
        # the edit, then the baseline scan reads the real journal.
        _ws_file(tmp_path, "pkg/mod.py", _BASELINE_WITH_EVAL)
        rb = RollbackManager(str(tmp_path), private=True)
        sid = rb.capture_preimages(["pkg/mod.py"], step_id="step_e2e")
        _ws_file(tmp_path, "pkg/mod.py",
                 "# touched\n" + _BASELINE_WITH_EVAL)
        orch = _OrchStub({}, step_id=sid)
        orch.rollback_manager = rb  # type: ignore[assignment]
        preimages = preimage_texts(orch, ["pkg/mod.py"])
        assert preimages == {"pkg/mod.py": _BASELINE_WITH_EVAL}
        out = scan_files_for_verification(
            ["pkg/mod.py"], tmp_path, preimages=preimages)
        assert out["status"] == "ok"
        assert out["baseline_old_count"] == 1
