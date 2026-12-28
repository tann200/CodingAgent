"""FA26-6: the review phase must not tell a fixing agent to stop editing.

After a successful edit the loop moves to the ``review`` phase.  The review card
used to open with "For review-only work, report findings without editing."; in
pytest-440 a fixing model read that as an instruction for itself, reported
instead of editing, and triggered verification before any fix existed.  The card
must keep review-only guidance yet never discourage the agent that just edited,
and a scratch reproduction file is not a fix worth reviewing.
"""

from src.core.context.quality_cards import quality_card
from src.core.orchestration.graph.quality_phase import phase_after_tools


def test_review_card_does_not_order_a_fixer_to_stop_editing() -> None:
    card = quality_card("review", brief=False)
    # The unconditional instruction that misled the fixing model is gone.
    assert "report findings without editing" not in card
    # The card still tells the agent that just edited to keep fixing.
    assert "keep fixing" in card


def test_review_card_still_guides_review_only_work() -> None:
    card = quality_card("review", brief=False)
    assert "Compare the diff" in card


def test_editing_a_scratch_file_does_not_ask_for_a_review(tmp_path) -> None:
    # A reproduction/scratch script is not a fix to review.
    scratch = {"ok": True, "path": str(tmp_path / "repro_cart.py")}
    assert phase_after_tools("implement", "write_file", scratch, failed_check=False, working_dir=str(tmp_path)) == "implement"


def test_a_normal_edit_still_asks_for_a_review() -> None:
    # Regression guard: a real source edit still moves to review.
    assert phase_after_tools("implement", "write_file", {"ok": True, "path": "src/app.py"}, failed_check=False) == "review"


def test_an_edit_under_a_system_temp_dir_still_asks_for_a_review(tmp_path) -> None:
    # Tool results carry absolute paths that cross system directories named
    # like scratch keywords (...\\Temp\\..., /tmp/...).  The workspace-relative
    # location decides; those segments are not the agent's scratch file.
    edit = {"ok": True, "path": str(tmp_path / "app.py")}
    assert phase_after_tools("implement", "edit_file_atomic", edit, failed_check=False, working_dir=str(tmp_path)) == "review"
