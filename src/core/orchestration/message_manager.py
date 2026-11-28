from src.core.messaging.event_types import MessageTruncation
from typing import List, Dict, Any, Callable, Optional
import re
import logging

logger = logging.getLogger(__name__)


class MessageManager:
    """Message manager that stores messages and enforces a token window.

    By default the manager stores messages in a list. When `max_tokens` is
    provided, the manager keeps the total estimated token count of stored
    messages below that threshold.

    When `compact_callback` is supplied, messages that would be dropped are
    first summarised by the callback and the summary is injected inline into
    the conversation (mimicking Claude Code / OpenCode compaction).  Without a
    callback the old silent-drop behaviour is preserved.

    CRITICAL LOCAL LLM FIX: When truncating, messages are dropped in
    User/Assistant pairs to prevent breaking the strict alternating role
    sequences required by local chat templates (like Llama 3 or Qwen).
    """

    # Reserve this many tokens for the inline compaction summary so it fits
    # after insertion without immediately triggering another truncation round.
    _COMPACT_BUDGET = 600

    # CP-14: schema version — increment when the persisted format changes so
    # from_dict() can apply migration logic for older sessions.
    SCHEMA_VERSION: int = 2

    def __init__(
        self,
        max_tokens: Optional[int] = None,
        event_bus: Optional[Any] = None,
        compact_callback: Optional[Callable[[List[Dict]], str]] = None,
    ):
        import threading

        self._lock = threading.RLock()
        self.messages: List[Dict[str, Any]] = []
        self.max_tokens = int(max_tokens) if max_tokens is not None else None
        self.event_bus = event_bus
        # compact_callback(messages) -> prose summary string
        self.compact_callback = compact_callback
        # CP-14: track schema version on each instance so serialised snapshots
        # carry it and from_dict() can migrate older formats.
        self.version: int = self.SCHEMA_VERSION

    def append(self, role: str, content: Any, **extra: Any):
        # Preserve structured tool fields (tool_calls, tool_call_id, name) when provided
        entry: Dict[str, Any] = {"role": role, "content": content}
        for k, v in extra.items():
            if v is not None:
                entry[k] = v
        with self._lock:
            self.messages.append(entry)
            if self.max_tokens is not None:
                try:
                    self._truncate_to_window()
                except Exception as e:
                    # Truncation must not raise to callers; log for telemetry
                    try:
                        logger.exception(f"MessageManager truncation failed: {e}")
                    except Exception:
                        pass

    def all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.messages)

    def clear(self):
        with self._lock:
            self.messages.clear()

    def set_system_prompt(self, content: str) -> None:
        """Ensure the first message is a system message with the given content."""
        with self._lock:
            try:
                if not self.messages:
                    self.messages.insert(0, {"role": "system", "content": content})
                    return
                first = self.messages[0]
                if isinstance(first, dict) and first.get("role") == "system":
                    if first.get("content") != content:
                        self.messages[0] = {"role": "system", "content": content}
                else:
                    self.messages.insert(0, {"role": "system", "content": content})
            except Exception:
                pass

    def _estimate_tokens(self, text: str) -> int:
        """Estimate tokens for a given text."""
        if not text:
            return 0
        try:
            import tiktoken  # type: ignore[import]

            try:
                enc = tiktoken.encoding_for_model("gpt-4")
            except Exception:
                try:
                    enc = tiktoken.get_encoding("cl100k_base")
                except Exception:
                    enc = None
            if enc:
                return len(enc.encode(text))
        except Exception:
            pass
        # fallback proxy: split on words and punctuation
        try:
            toks = re.findall(r"\w+|[^\s\w]", text)
            return max(1, len(toks))
        except Exception:
            return max(1, len(text) // 4)

    def _total_tokens(self) -> int:
        total = 0
        for m in self.messages:
            c = m.get("content")
            s = c if isinstance(c, str) else str(c)
            total += self._estimate_tokens(s)
        return total

    def _truncate_to_window(self) -> None:
        """
        Drop oldest non-system messages until the conversation fits within
        max_tokens.

        When a compact_callback is configured the dropped messages are first
        summarised and the prose summary is inserted inline right after the
        system message, so the agent always has access to prior context
        without needing a tool call.  This mirrors the compaction behaviour of
        Claude Code / OpenCode / Kilocode.
        """
        if self.max_tokens is None:
            return

        before_total = self._total_tokens()
        if before_total <= self.max_tokens:
            return

        # When compaction is enabled we drop a little extra to leave room for
        # the summary message that will be inserted afterwards.
        target = (
            self.max_tokens - self._COMPACT_BUDGET
            if self.compact_callback
            else self.max_tokens
        )

        kept = list(self.messages)
        dropped_messages: List[Dict] = []
        dropped_tokens = 0

        while kept and before_total > target:
            # Find the oldest droppable (non-system) message
            drop_idx = None
            for i, m in enumerate(kept):
                if m.get("role") != "system":
                    drop_idx = i
                    break

            if drop_idx is None:
                # Only system messages remain.
                # Drop them only if we're still above the hard max_tokens limit,
                # not just to create a compact buffer.
                if before_total > self.max_tokens:
                    drop_idx = 0
                else:
                    break

            dropped = kept.pop(drop_idx)
            dropped_messages.append(dropped)
            c = dropped.get("content")
            s = c if isinstance(c, str) else str(c)
            tcount = self._estimate_tokens(s)
            before_total -= tcount
            dropped_tokens += tcount

            # TurnGroup-aware truncation:
            # 1) Dropping a 'user' message followed by 'assistant'/'tool' drops that assistant turn + its tool outputs.
            # 2) Dropping an 'assistant' with tool_calls drops all immediately following 'tool' responses atomically.
            if dropped.get("role") == "assistant" and dropped.get("tool_calls"):
                while drop_idx < len(kept) and kept[drop_idx].get("role") == "tool":
                    dropped_assoc = kept.pop(drop_idx)
                    dropped_messages.append(dropped_assoc)
                    assoc_c = dropped_assoc.get("content")
                    assoc_s = assoc_c if isinstance(assoc_c, str) else str(assoc_c)
                    assoc_tcount = self._estimate_tokens(assoc_s)
                    before_total -= assoc_tcount
                    dropped_tokens += assoc_tcount
            elif dropped.get("role") == "user" and drop_idx < len(kept):
                next_msg = kept[drop_idx]
                if next_msg.get("role") in ("assistant", "tool"):
                    dropped_assoc = kept.pop(drop_idx)
                    dropped_messages.append(dropped_assoc)
                    assoc_c = dropped_assoc.get("content")
                    assoc_s = assoc_c if isinstance(assoc_c, str) else str(assoc_c)
                    assoc_tcount = self._estimate_tokens(assoc_s)
                    before_total -= assoc_tcount
                    dropped_tokens += assoc_tcount
                    while drop_idx < len(kept) and kept[drop_idx].get("role") == "tool":
                        tool_assoc = kept.pop(drop_idx)
                        dropped_messages.append(tool_assoc)
                        tc = tool_assoc.get("content")
                        ts = tc if isinstance(tc, str) else str(tc)
                        tt = self._estimate_tokens(ts)
                        before_total -= tt
                        dropped_tokens += tt

        # ── Inline compaction ─────────────────────────────────────────────
        # If we have a compaction callback, summarise what was dropped and
        # inject the summary as a synthetic message right after the system
        # message so the agent can always see what happened before.
        if dropped_messages and self.compact_callback:
            try:
                summary = self.compact_callback(dropped_messages)
                if summary:
                    from src.core.memory.compaction_marker import serialize_compaction_summary

                    compact_msg = serialize_compaction_summary(
                        summary, source="message_manager", preserved_count=len(dropped_messages)
                    )
                    # Insert directly after system message (index 0) so it is
                    # the oldest non-system message and persists as long as possible.
                    insert_idx = 1 if kept and kept[0].get("role") == "system" else 0
                    kept.insert(insert_idx, compact_msg)
                    logger.info(
                        f"MessageManager: inserted compacted_context "
                        f"({len(summary)} chars) replacing {len(dropped_messages)} msgs"
                    )
            except Exception as cb_err:
                logger.warning(
                    f"MessageManager: compact_callback failed (non-fatal): {cb_err}"
                )
        # ─────────────────────────────────────────────────────────────────

        self.messages = kept
        after_total = self._total_tokens()
        dropped_count = len(dropped_messages)

        try:
            logger.info(
                f"MessageManager.truncate: dropped_count={dropped_count} "
                f"dropped_tokens={dropped_tokens} tokens_after={after_total}"
            )
        except Exception:
            pass

        # F-78/F-85/F-86: removed dead timing block that captured elapsed as a bare
        # timestamp (not a duration) and hardcoded "elapsed": 0.0 into timings.json.
        # The entire block was unreachable in practice and produced misleading data.

        try:
            if self.event_bus and hasattr(self.event_bus, "publish"):
                payload = {
                    "dropped_count": dropped_count,
                    "dropped_tokens": dropped_tokens,
                    "tokens_after": after_total,
                }
                self.event_bus.publish_typed(MessageTruncation(**payload))  # type: ignore[arg-type]
        except Exception:
            pass

    # ------------------------------------------------------------------
    # CP-14: Serialisation helpers for session persistence + migration
    # ------------------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        """Serialise to a JSON-safe dict that includes the schema version."""
        return {
            "version": self.version,
            "messages": list(self.messages),
            "max_tokens": self.max_tokens,
        }

    @classmethod
    def from_dict(
        cls,
        data: Dict[str, Any],
        event_bus: Optional[Any] = None,
        compact_callback: Optional[Callable[[List[Dict]], str]] = None,
    ) -> "MessageManager":
        """Reconstruct a MessageManager from a serialised dict.

        Applies migration logic when *data["version"]* is older than
        ``SCHEMA_VERSION``. Legacy compaction markers are normalized to the
        single versioned marker format on read; stored data is not rewritten.
        """
        saved_version = int(data.get("version", 1))
        messages: List[Dict[str, Any]] = list(data.get("messages", []))

        if saved_version < 2:
            from src.core.memory.compaction_marker import migrate_history

            messages = migrate_history(messages)

        max_tokens: Optional[int] = data.get("max_tokens")

        if saved_version > cls.SCHEMA_VERSION:
            logger.warning(
                "MessageManager.from_dict: saved version %d > current %d — "
                "loading anyway; some fields may be ignored.",
                saved_version,
                cls.SCHEMA_VERSION,
            )

        mgr = cls(
            max_tokens=max_tokens,
            event_bus=event_bus,
            compact_callback=compact_callback,
        )
        mgr.messages = messages
        return mgr
