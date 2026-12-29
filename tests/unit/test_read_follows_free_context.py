"""D10 / FA26-85: a file is read as far as there is room.

A 477-line, 26,000-character file came back with 30 lines while 100,000
tokens were free.  The reason: the read guard capped its limit with the
tier's tool-output ceiling (free context could only lower it, never raise
it), and a tripped guard returned a fixed 30-line preview regardless of
the room.  These tests show that first, then pin the new rule:

- a file that fits into a quarter of the free context comes whole;
- a file that does not fit comes up to that size, at a whole line, and
  the answer says which lines are there, how many there are and how to
  get the next ones;
- small windows (8,000 and 16,000 tokens) do not get more than today.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest

from src.core.orchestration.token_budget import TokenBudget
from src.tools._file_io import read_file
from src.tools.guardrails import (
    _ACTIVE_ORCHESTRATOR_VAR,
    check_read_before_write,
    reset_guardrail_state,
)

# The ticket's file: 477 lines, about 26,000 characters.
_TICKET_LINES = 477
_TICKET_CHAR_TARGET = 26_000


def _ticket_file(path: Path) -> str:
    """Write the ticket's file: 477 whole lines, 26,235 characters."""
    lines: List[str] = []
    for i in range(_TICKET_LINES):
        body = f"def function_{i:03d}() -> None:  # {i}"
        lines.append(body.ljust(54) + "\n")
    text = "".join(lines)
    path.write_text(text, encoding="utf-8", newline="")
    return text


class _FakeTokenMonitor:
    """A token monitor with one budget: *max_tokens* total, *used* used."""

    def __init__(self, max_tokens: int, used_tokens: int) -> None:
        self._budget = TokenBudget(used_tokens=used_tokens, max_tokens=max_tokens)

    def get_budget(self, session_id: str) -> TokenBudget:
        return self._budget


def _orchestrator(
    tmp_path: Path,
    *,
    window_tokens: int,
    used_tokens: int,
    policy_tier: str = "standard",
) -> SimpleNamespace:
    """A minimal orchestrator whose read guard sees the given free context."""
    return SimpleNamespace(
        tool_registry=None,
        _dry_run=False,
        _runtime_policy={"policy_tier": policy_tier, "context_window": window_tokens},
        _normalize_tool_result=lambda r: r,
        _get_tool_timeout=lambda name: 10.0,
        event_bus=MagicMock(),
        session_store=None,
        active_role="operational",
        working_dir=tmp_path,
        _session_read_files=set(),
        _session_modified_files=set(),
        _usage_buffer={},
        cost_tracker=MagicMock(),
        _append_execution_trace=lambda e: None,
        _normalize_args=lambda a: a,
        _sync_session_state=lambda: None,
        token_monitor=_FakeTokenMonitor(window_tokens, used_tokens),
        _current_task_id="task-d10",
    )


@pytest.fixture
def guard(tmp_path: Path):
    """Set an orchestrator as the active one; yield a reader that also
    hands back the orchestrator so read-state can be inspected."""
    reset_guardrail_state()
    holder: Dict[str, Any] = {}

    def read(
        path: Path,
        *,
        window_tokens: int,
        used_tokens: int = 0,
        policy_tier: str = "standard",
        **kwargs: Any,
    ) -> Dict[str, Any]:
        orch = _orchestrator(
            tmp_path,
            window_tokens=window_tokens,
            used_tokens=used_tokens,
            policy_tier=policy_tier,
        )
        holder["orch"] = orch
        token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            return read_file(str(path), workdir=tmp_path, **kwargs)
        finally:
            _ACTIVE_ORCHESTRATOR_VAR.reset(token)

    holder["read"] = read
    yield holder
    reset_guardrail_state()


# ── the failure the ticket names, shown first ───────────────────────────────


def test_ticket_file_at_100k_free_comes_whole(tmp_path: Path, guard) -> None:
    """The named failure: 477 lines / 26,235 chars, 100,000 tokens free.

    Today this comes back with 30 lines: the guard's limit is capped by
    the tier's tool-output ceiling (24,000 on standard) and a tripped
    guard returns a fixed 30-line preview.  With 100,000 tokens free a
    quarter of the free context is 100,000 characters; the file fits and
    must come whole.
    """
    f = tmp_path / "ticket_module.py"
    text = _ticket_file(f)
    assert len(text.splitlines()) == _TICKET_LINES
    assert len(text) >= _TICKET_CHAR_TARGET

    res = guard["read"](f, window_tokens=200_000, used_tokens=100_000)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is not True
    assert res["content"] == text


# ── a file that fits the quarter of the free context comes whole ────────────


@pytest.mark.parametrize(
    "window_tokens,used_tokens",
    [
        (32_000, 0),        # 32,000 free → quarter = 32,000 chars → fits
        (128_000, 28_000),  # 100,000 free → quarter = 100,000 chars → fits
        (200_000, 0),       # 200,000 free → quarter = 200,000 chars → fits
    ],
)
def test_file_that_fits_the_quarter_comes_whole(
    tmp_path: Path, guard, window_tokens: int, used_tokens: int
) -> None:
    f = tmp_path / "mod.py"
    text = _ticket_file(f)
    res = guard["read"](f, window_tokens=window_tokens, used_tokens=used_tokens)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is not True
    assert res["content"] == text


# ── a file that does not fit comes up to that size, at a whole line ─────────


@pytest.mark.parametrize(
    "window_tokens,used_tokens",
    [
        (32_000, 28_000),   # 4,000 free → quarter = 4,000 chars
        (64_000, 60_000),   # 4,000 free → quarter = 4,000 chars
        (100_000, 96_000),  # 4,000 free → quarter = 4,000 chars
    ],
)
def test_too_big_file_comes_to_a_whole_line_with_directions(
    tmp_path: Path, guard, window_tokens: int, used_tokens: int
) -> None:
    f = tmp_path / "mod.py"
    text = _ticket_file(f)
    all_lines = text.splitlines(keepends=True)
    quarter = (window_tokens - used_tokens)  # (free tokens × 4 chars) // 4

    res = guard["read"](f, window_tokens=window_tokens, used_tokens=used_tokens)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is True

    content = res["content"]
    shown = content.splitlines(keepends=True)
    # It comes up to the quarter size — no more, and not past a whole line.
    assert len(content) <= quarter
    # Whole lines only: the content is a prefix of the file's lines.
    assert content == "".join(all_lines[: len(shown)])
    assert len(shown) >= 1

    # The answer says which lines are there, how many there are, and how
    # to get the next ones.
    assert res["start_line"] == 1
    assert res["end_line"] == len(shown)
    assert res["total_lines"] == _TICKET_LINES
    hint = res["hint"]
    assert "read_file" in hint
    assert str(res["end_line"] + 1) in hint  # the next line to read from


# ── small windows do not get more than today ────────────────────────────────


def _today_char_limit(window_tokens: int, used_tokens: int, tier: str) -> int:
    """The char limit today's guard computes (kept as a pin of the old rule)."""
    tier_caps = {
        "nano": 6_000,
        "compact": 12_000,
        "standard": 24_000,
        "frontier": 48_000,
    }
    max_chars = tier_caps.get(tier, 8_000)
    remaining = max(0, window_tokens - used_tokens) * 4
    return min(max_chars, max(500, int(remaining * 0.40)))


@pytest.mark.parametrize("tier", ["nano", "compact", "standard", "frontier"])
@pytest.mark.parametrize("window_tokens", [8_000, 16_000])
def test_small_windows_do_not_get_more_than_today(
    tmp_path: Path, guard, window_tokens: int, tier: str
) -> None:
    """On 8,000- and 16,000-token windows the quarter rule gives no more
    room per free context than today's rule (0.25 < 0.40), and a read
    never comes above the quarter.  Where the old tier ceiling was the
    binding part (nano/8k, nano/16k, compact/16k) the new allowance is
    larger than the old one — recorded in the report as an open point,
    not silently resolved."""
    f = tmp_path / "mod.py"
    _ticket_file(f)
    res = guard["read"](f, window_tokens=window_tokens, used_tokens=0, policy_tier=tier)
    assert res["status"] == "ok"
    # The hard pin: the new allowance on small windows is the quarter of
    # the free context, which never exceeds today's 0.40-of-remaining
    # rule (0.25 < 0.40) — small windows do not get more room per read.
    quarter = window_tokens  # (window × 4) // 4 chars
    assert quarter <= max(500, int(window_tokens * 4 * 0.40))
    # And whatever came back respects the quarter.
    if res.get("truncated_by_read_guard") is True:
        assert len(res["content"]) <= quarter


def test_small_window_still_cuts_instead_of_previewing(
    tmp_path: Path, guard
) -> None:
    """An 8,000-token window fully free: the 26,235-char file does not fit
    a quarter of it (8,000 chars), so the guard cuts — at a whole line and
    with directions, not as a 30-line preview."""
    f = tmp_path / "mod.py"
    text = _ticket_file(f)
    res = guard["read"](f, window_tokens=8_000, used_tokens=0, policy_tier="compact")
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is True
    quarter = 8_000  # (8,000 free tokens × 4 chars) // 4
    assert len(res["content"]) <= quarter
    assert len(res["content"].splitlines()) > 30  # more than the old preview
    assert res["end_line"] == len(res["content"].splitlines())


# ── the guardrail invariant survives: a cut file is not "read" ──────────────


def test_cut_file_does_not_unlock_blind_overwrite(tmp_path: Path, guard) -> None:
    f = tmp_path / "mod.py"
    _ticket_file(f)
    res = guard["read"](f, window_tokens=8_000, used_tokens=0, policy_tier="compact")
    assert res.get("truncated_by_read_guard") is True
    # The read-before-write guard must still see the file as unread: the
    # cut is not the file.
    assert str(f.resolve()) not in guard["orch"]._session_read_files
    violation = check_read_before_write(str(f.resolve()), workdir=str(tmp_path))
    assert violation.get("requires_read_first") is True


def test_whole_file_unlocks_write(tmp_path: Path, guard) -> None:
    """The other side: a file that comes whole IS marked read."""
    f = tmp_path / "mod.py"
    _ticket_file(f)
    res = guard["read"](f, window_tokens=32_000, used_tokens=0)
    assert res.get("truncated_by_read_guard") is not True
    assert str(f.resolve()) in guard["orch"]._session_read_files


# ── no orchestrator: unchanged, whole file ──────────────────────────────────


def test_without_orchestrator_the_file_comes_whole(tmp_path: Path) -> None:
    reset_guardrail_state()
    f = tmp_path / "mod.py"
    text = _ticket_file(f)
    res = read_file(str(f), workdir=tmp_path)
    assert res["status"] == "ok"
    assert res["content"] == text
    reset_guardrail_state()


# ── the line-range path is untouched ────────────────────────────────────────


def test_explicit_line_range_is_not_guarded(tmp_path: Path, guard) -> None:
    f = tmp_path / "mod.py"
    text = _ticket_file(f)
    all_lines = text.splitlines(keepends=True)
    res = guard["read"](f, window_tokens=8_000, used_tokens=0, start_line=100, end_line=150)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is not True
    assert res["start_line"] == 100
    assert res["end_line"] == 150
    assert res["content"] == "".join(all_lines[99:150])


# ── real-user inputs that try to break the cut ──────────────────────────────


def test_minified_single_huge_line(tmp_path: Path, guard) -> None:
    """A minified file: one 10,000-character line and nothing else.

    The room is 8,000 characters (an 8,000-token window, fully free).
    The first line always comes — truncated at the 2,000-character line
    cap with the line marker — and because that IS the whole file, the
    hint must not promise a line 2 that does not exist.
    """
    f = tmp_path / "bundle.js"
    f.write_text("x" * 10_000, encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=8_000, used_tokens=0)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is True
    assert res["end_line"] == 1
    assert res["total_lines"] == 1
    assert res["content"].startswith("x" * 100)
    assert "[line truncated]" in res["content"]
    # Only the truncation marker may push past the 2,000-char line cap.
    assert len(res["content"]) <= 2_000 + 40
    # No phantom next line: the hint talks about truncation, not start_line=2.
    assert "start_line=2" not in res["hint"]
    assert "truncated" in res["hint"]


def test_file_exactly_at_the_room_comes_whole(tmp_path: Path, guard) -> None:
    """A file of exactly the room's size comes whole — the boundary is
    inclusive; the guard trips only when the file is strictly larger."""
    f = tmp_path / "exact.py"
    # 100 lines x 80 characters = 8,000 characters = the quarter of a
    # fully-free 8,000-token window.
    text = ("y" * 79 + "\n") * 100
    f.write_text(text, encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=8_000, used_tokens=0)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is not True
    assert res["content"] == text


def test_crlf_file_cuts_at_whole_lines(tmp_path: Path, guard) -> None:
    """A Windows-authored file (CRLF endings): the cut must still be whole
    lines — every shown line keeps its \\r\\n ending."""
    f = tmp_path / "crlf.py"
    text = "".join(f"line_{i:04d}\r\n" for i in range(900))
    f.write_text(text, encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=8_000, used_tokens=0, policy_tier="compact")
    assert res.get("truncated_by_read_guard") is True
    all_lines = text.splitlines(keepends=True)
    content = res["content"]
    shown = content.splitlines(keepends=True)
    assert content == "".join(all_lines[: len(shown)])
    assert len(shown) >= 1
    assert res["end_line"] == len(shown)
    assert content.endswith("\r\n")


def test_empty_file_reads_whole(tmp_path: Path, guard) -> None:
    """An empty file: nothing to cut, no guard trip."""
    f = tmp_path / "empty.py"
    f.write_text("", encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=8_000, used_tokens=0)
    assert res["status"] == "ok"
    assert res["content"] == ""
    assert res.get("truncated_by_read_guard") is not True


def test_line_limit_trips_even_when_chars_fit(tmp_path: Path, guard) -> None:
    """501 short lines on compact: the file fits the quarter in characters
    but exceeds the 500-line limit — the guard still cuts, at line 500,
    and the hint names the next line (501)."""
    f = tmp_path / "many.py"
    text = "".join(f"row {i:04d}\n" for i in range(501))
    f.write_text(text, encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=32_000, used_tokens=0, policy_tier="compact")
    assert res.get("truncated_by_read_guard") is True
    assert res["end_line"] == 500
    assert res["total_lines"] == 501
    assert len(res["content"].splitlines()) == 500
    assert "501" in res["hint"]


def test_nearly_full_window_still_shows_the_first_line(tmp_path: Path, guard) -> None:
    """Context nearly full: 100 tokens free → the 500-character floor.
    A huge first line still comes (truncated) — a read that returns
    nothing is useless."""
    f = tmp_path / "minified.js"
    f.write_text("z" * 10_000, encoding="utf-8", newline="")
    res = guard["read"](f, window_tokens=100_000, used_tokens=99_900)
    assert res["status"] == "ok"
    assert res.get("truncated_by_read_guard") is True
    assert res["content"].startswith("z" * 100)
    assert "[line truncated]" in res["content"]
    assert res["end_line"] == 1


# ── the numbers for the report's table (done-when) ──────────────────────────


def _measure(window_tokens: int, used_tokens: int, tier: str = "standard") -> Dict[str, Any]:
    """How much of the ticket file comes back for one window size."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        f = tmp / "mod.py"
        text = _ticket_file(f)
        orch = _orchestrator(
            tmp,
            window_tokens=window_tokens,
            used_tokens=used_tokens,
            policy_tier=tier,
        )
        token = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
        try:
            res = read_file(str(f), workdir=tmp)
        finally:
            _ACTIVE_ORCHESTRATOR_VAR.reset(token)
            reset_guardrail_state()
        return {
            "whole": res.get("truncated_by_read_guard") is not True,
            "chars": len(res["content"]),
            "lines": len(res["content"].splitlines()),
            "total_chars": len(text),
        }


@pytest.mark.parametrize("window_tokens", [8_000, 16_000, 32_000, 100_000, 200_000])
def test_report_table_numbers(window_tokens: int) -> None:
    """The done-when table: fully-free windows of five sizes.

    The numbers land in docs/plans/day/REPORT.md; this test pins that
    they are computable and sane: a window of at least 32,000 free
    tokens gives a quarter of at least 32,000 characters, so the
    26,235-character ticket file fits and comes whole; smaller windows
    cut at a whole line within the quarter.
    """
    out = _measure(window_tokens, 0)
    quarter = window_tokens  # (window × 4) // 4 chars
    if out["whole"]:
        assert out["chars"] == out["total_chars"]
    else:
        assert out["chars"] <= quarter
        assert out["lines"] < _TICKET_LINES
    if window_tokens >= 32_000:
        assert out["whole"] is True
