"""Unit tests for BridgeContextMixin._on_token_budget payload normalisation.

Two live emitters route here (tui/tui_src/ui/_bridge_subscriptions.py):
- TokenBudget       -> {used, limit, percent (0..100), warning}
- TokenBudgetUpdate -> {used_tokens, max_tokens, usage_ratio (0..1)}

Bug-hunt probe: an integer percent of 1 was misread as a 0..1 ratio and
multiplied to 100, and the emitter's warning flag was discarded.
"""

from __future__ import annotations

from types import SimpleNamespace

from tui.tui_src.ui._bridge_context import BridgeContextMixin


class _FakeBridge(BridgeContextMixin):
    """Stub self: capture posted events, fixed context length."""

    def __init__(self) -> None:
        self.posted: list = []

    def _post(self, msg) -> None:
        self.posted.append(msg)

    def _get_active_context_length(self) -> int:
        return 32_768


def test_token_budget_percent_is_not_misread_as_a_ratio() -> None:
    """TokenBudget.percent is an integer 0..100.  percent=1 means 1% usage and
    must stay 1, not be multiplied to 100 by the usage_ratio heuristic."""
    bridge = _FakeBridge()
    bridge._on_token_budget(
        {"used": 500, "limit": 32_768, "percent": 1, "warning": False}
    )
    evt = bridge.posted[-1]
    assert evt.percent == 1.0, f"percent=1 must stay 1.0, got {evt.percent}"


def test_token_budget_preserves_the_emitter_warning_flag() -> None:
    """The emitter sets warning=pct>=80; the handler must not discard it, or the
    'consider /compact' notification never fires."""
    bridge = _FakeBridge()
    bridge._on_token_budget(
        {"used": 27_852, "limit": 32_768, "percent": 85, "warning": True}
    )
    evt = bridge.posted[-1]
    assert evt.warning is True, f"emitter warning=True must be preserved, got {evt.warning}"
    assert evt.percent == 85.0, f"percent=85 must stay 85.0, got {evt.percent}"


def test_token_budget_warning_false_is_not_invented() -> None:
    """A below-threshold budget (warning=False) must not be flipped to True."""
    bridge = _FakeBridge()
    bridge._on_token_budget(
        {"used": 100, "limit": 32_768, "percent": 0, "warning": False}
    )
    evt = bridge.posted[-1]
    assert evt.warning is False
    assert evt.percent == 0.0


def test_token_budget_update_usage_ratio_is_scaled_to_percent() -> None:
    """TokenBudgetUpdate carries a 0..1 usage_ratio and no warning flag; the
    ratio must still be normalised to 0..100 and warning must default to False."""
    bridge = _FakeBridge()
    bridge._on_token_budget(
        {"used_tokens": 16_384, "max_tokens": 32_768, "usage_ratio": 0.5}
    )
    evt = bridge.posted[-1]
    assert evt.percent == 50.0, f"usage_ratio=0.5 must normalise to 50.0, got {evt.percent}"
    assert evt.warning is False


def test_the_warning_comes_once_until_there_is_room_again():
    """The event comes after every tool call."""
    from tui.tui_src.ui._app_status_handlers_mixin import AppStatusHandlersMixin

    class App:
        def __init__(self):
            self.notes = []

        def query_one(self, *_):
            raise LookupError

        def notify(self, text, **_):
            self.notes.append(text)

        def _update_status_bar(self):
            pass

    app = App()
    for percent in (50, 81, 85, 90, 30, 82):
        event = SimpleNamespace(used=percent, limit=100, percent=float(percent), warning=percent >= 80)
        AppStatusHandlersMixin.handle_token_budget(app, event)
    assert [note.split(" \u2014")[0] for note in app.notes] == ["Token budget at 81%", "Token budget at 82%"]
