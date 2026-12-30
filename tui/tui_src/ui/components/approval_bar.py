"""ApprovalBar — docked, keyboard-first approval bar mounted above #user_input.

Keeps pending tool and bash permission prompts permanently visible (never
scrolled off-screen inside #chat_log) and supports both keyboard shortcuts
(Alt+Y Allow, Alt+A Always, Alt+N Deny; or y/a/n when focused) and mouse clicks.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Optional

from rich.markup import escape
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.message import Message
from textual.widgets import Button, Static


@dataclass(frozen=True)
class PendingApproval:
    kind: str  # "tool" | "bash"
    safe_tid: str
    raw_tid: str
    tool_name: str
    summary: str
    allow_always: bool = True
    covers: tuple[str, ...] = ()  # what a yes for the session covers; empty: "always" is a rule that is stored
    args: dict | None = None
    session_id: str = ""
    action_digest: str = ""


class ApprovalBar(Vertical):
    """Docked approval prompt bar shown above #user_input when approvals are pending."""

    can_focus = True

    DEFAULT_CSS = """
    ApprovalBar {
        display: none;
        height: auto;
        background: $panel;
        border: round $warning;
        padding: 0 1;
        margin: 0 0 1 0;
    }
    ApprovalBar.visible {
        display: block;
    }
    #approval_bar_title {
        height: auto;
        color: $text;
    }
    #approval_bar_covers {
        height: auto;
        max-height: 2;
        color: $text-muted;
    }
    #approval_bar_asked {
        height: auto;
        max-height: 7;
    }
    #approval_bar_actions {
        height: auto;
        margin-top: 0;
        align: left middle;
    }
    #approval_bar_actions Button {
        border: none;
        height: 1;
        padding: 0 2;
        margin: 0 1 0 0;
        min-width: 9;
    }
    #approval_bar_hint {
        width: 1fr;
        color: $text-muted;
        content-align: right middle;
    }
    """

    class Decision(Message):
        """Posted when the user decides on the active approval from ApprovalBar."""

        def __init__(self, item: PendingApproval, decision: str) -> None:
            self.item = item
            self.decision = decision  # "allow" | "always" | "deny"
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._queue: deque[PendingApproval] = deque()

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="approval_bar_asked", can_focus=False):
            yield Static("", id="approval_bar_title", markup=True)
        yield Static("", id="approval_bar_covers", markup=False)
        with Horizontal(id="approval_bar_actions"):
            yield Button("Allow (Alt+Y)", id="approval_bar_allow", variant="success")
            yield Button("Always (Alt+A)", id="approval_bar_always", variant="warning")
            yield Button("Deny (Alt+N)", id="approval_bar_deny", variant="error")
            yield Static("", id="approval_bar_hint", markup=True)

    @property
    def active_item(self) -> Optional[PendingApproval]:
        return self._queue[0] if self._queue else None

    @property
    def pending_count(self) -> int:
        return len(self._queue)

    def enqueue(self, item: PendingApproval) -> None:
        """Add *item* to the pending approval queue and show the bar."""
        # Deduplicate by safe_tid if re-emitted
        for existing in self._queue:
            if existing.safe_tid == item.safe_tid and existing.kind == item.kind:
                self._refresh_view()
                return
        self._queue.append(item)
        self._refresh_view()

    def remove_by_tid(self, safe_tid: str, kind: Optional[str] = None) -> Optional[PendingApproval]:
        """Remove a pending approval (e.g. when resolved via inline chat button)."""
        removed: Optional[PendingApproval] = None
        kept: deque[PendingApproval] = deque()
        for item in self._queue:
            if removed is None and item.safe_tid == safe_tid and (kind is None or item.kind == kind):
                removed = item
            else:
                kept.append(item)
        self._queue = kept
        self._refresh_view()
        return removed

    def clear_all(self) -> None:
        self._queue.clear()
        self._refresh_view()

    def find(self, kind: str, safe_tid: str) -> Optional[PendingApproval]:
        return next((p for p in self._queue if p.kind == kind and p.safe_tid == safe_tid), None)

    def decide_active(self, decision: str) -> bool:
        """Emit a Decision for the active approval if one is pending."""
        item = self.active_item
        if item is None:
            return False
        if decision == "always" and not item.allow_always:
            return False
        # Inline and docked decisions share one claim in the app handler.
        self.post_message(self.Decision(item=item, decision=decision))
        return True

    def _refresh_view(self) -> None:
        item = self.active_item
        if item is None:
            self.remove_class("visible")
            return
        self.add_class("visible")
        total = len(self._queue)
        queue_tag = f" [dim](1 of {total})[/]" if total > 1 else ""
        # Nobody may allow what he cannot read: the whole text is here, and long ones can be scrolled.
        lines = item.summary.count("\n") + 1
        try:
            self.query_one("#approval_bar_title", Static).update(
                f"[bold #facc15]⚠ Approval required{queue_tag}:[/] "
                f"[bold]{escape(item.tool_name)}[/]  {escape(item.summary)}"
            )
            self.query_one("#approval_bar_asked").scroll_home(animate=False)
            always_btn = self.query_one("#approval_bar_always", Button)
            always_btn.display = item.allow_always
            always_btn.label = "This session (Alt+A)" if item.covers else "Always (Alt+A)"
            hint = (
                "[dim]or Tab, then Y, A or N[/]"
                if item.allow_always
                else "[dim]or Tab, then Y or N[/]"
            )
            covers = self.query_one("#approval_bar_covers", Static)
            covers.update(f"This session: {', '.join(item.covers)}")
            covers.display = bool(item.covers)
            hint = "" if item.covers else hint
            if lines > 7 or len(item.summary) > 400:
                hint += "[dim], ↑↓ reads on[/]"
            self.query_one("#approval_bar_hint", Static).update(hint)
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "approval_bar_allow":
            event.stop()
            self.decide_active("allow")
        elif bid == "approval_bar_always":
            event.stop()
            self.decide_active("always")
        elif bid == "approval_bar_deny":
            event.stop()
            self.decide_active("deny")

    def on_key(self, event: Key) -> None:
        if self.active_item is None:
            return
        key = event.key.lower()
        if key in ("up", "down"):
            event.stop()
            asked = self.query_one("#approval_bar_asked")
            asked.scroll_relative(y=-1 if key == "up" else 1, animate=False)
        elif key == "y":
            event.stop()
            self.decide_active("allow")
        elif key == "a" and self.active_item.allow_always:
            event.stop()
            self.decide_active("always")
        elif key == "n":
            event.stop()
            self.decide_active("deny")
