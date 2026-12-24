from src.core.messaging.event_types import MessageTruncation
from typing import List, Dict, Any, Callable, Optional
from functools import lru_cache
import re
import logging

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _resolve_tokenizer() -> Optional[Any]:
    """Resolve the tiktoken encoding once per process.

    §12.2 (Nov-28 audit): the previous code called
    ``tiktoken.encoding_for_model`` for *every* message, which is expensive
    (BPE file load / lookup) and dominated token accounting on large
    histories.  The resolved encoding (or None when tiktoken is unavailable)
    is cached; the regex fallback below is unchanged.
    """
    try:
        import tiktoken  # type: ignore[import]

        try:
            return tiktoken.encoding_for_model("gpt-4")
        except Exception:
            try:
                return tiktoken.get_encoding("cl100k_base")
            except Exception:
                return None
    except Exception:
        return None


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
        # Monotonic counter bumped by every mutator (append/clear/
        # set_system_prompt).  ``_plan_truncation`` plans under the lock,
        # ``_run_truncation`` releases it for the (potentially slow)
        # compaction callback, then ``_commit_truncation`` re-acquires and
        # commits only when no mutation raced ahead — this removes the
        # lock-vs-callback split-lock race the Nov-28 audit flagged while
        # never blocking the callback on ``_lock``.
        self._mutation_seq = 0
        # CP-14: track schema version on each instance so serialised snapshots
        # carry it and from_dict() can migrate older formats.
        self.version: int = self.SCHEMA_VERSION

    def append(self, role: str, content: Any, **extra: Any):
        # Preserve structured tool fields (tool_calls, tool_call_id, name) when provided
        entry: Dict[str, Any] = {"role": role, "content": content}
        for k, v in extra.items():
            if v is not None:
                entry[k] = v
        plan: Optional[Dict[str, Any]] = None
        with self._lock:
            self.messages.append(entry)
            self._mutation_seq += 1
            if self.max_tokens is not None:
                try:
                    plan = self._plan_truncation()
                except Exception as e:
                    # Truncation must not raise to callers; log for telemetry
                    try:
                        logger.exception(f"MessageManager truncation failed: {e}")
                    except Exception:
                        pass
        # The compaction callback (potentially a slow LLM call) runs OUTSIDE
        # the lock so concurrent appenders are never blocked; the result is
        # committed only if no mutation raced ahead (seq guard).
        if plan is not None:
            self._run_truncation(plan)

    def all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.messages)

    def clear(self):
        with self._lock:
            self.messages.clear()
            self._mutation_seq += 1

    def set_system_prompt(self, content: str) -> None:
        """Ensure the first message is a system message with the given content."""
        with self._lock:
            try:
                if not self.messages:
                    self.messages.insert(0, {"role": "system", "content": content})
                    self._mutation_seq += 1
                    return
                first = self.messages[0]
                if isinstance(first, dict) and first.get("role") == "system":
                    if first.get("content") != content:
                        self.messages[0] = {"role": "system", "content": content}
                        self._mutation_seq += 1
                else:
                    self.messages.insert(0, {"role": "system", "content": content})
                    self._mutation_seq += 1
            except Exception:
                pass

    def _estimate_tokens(self, text: str) -> int:
        """Estimate tokens for a given text."""
        if not text:
            return 0
        enc = _resolve_tokenizer()
        if enc is not None:
            try:
                return len(enc.encode(text))
            except Exception:
                pass
        # fallback proxy: split on words and punctuation
        try:
            toks = re.findall(r"\w+|[^\s\w]", text)
            return max(1, len(toks))
        except Exception:
            return max(1, len(text) // 4)

    def _message_tokens(self, m: Dict[str, Any]) -> int:
        """Estimate the token cost of one message, including tool_calls payloads.

        The raw ``tool_calls`` list carries JSON arguments (file diffs, shell
        commands) that can dwarf ``content``; excluding it made
        ``_total_tokens()`` under-count and truncation fire far too late.
        """
        parts = [m.get("content")]
        tool_calls = m.get("tool_calls")
        if tool_calls:
            parts.append(str(tool_calls))
        s = " ".join(p if isinstance(p, str) else str(p) for p in parts if p is not None)
        return self._estimate_tokens(s)

    def _total_tokens(self) -> int:
        return sum(self._message_tokens(m) for m in self.messages)

    def _plan_truncation(self) -> Optional[Dict[str, Any]]:
        """Compute a truncation plan under the lock (caller must hold it).

        Returns ``None`` when nothing needs to be dropped.  The plan is a
        pure description — kept list, dropped messages and token accounting
        — that does not touch ``self.messages``.  The compaction callback is
        run by ``_run_truncation`` *outside* the lock and the result is
        committed by ``_commit_truncation`` only if ``_mutation_seq`` (and
        the messages-list identity) is unchanged, so a concurrent append or
        clear during a slow callback can never silently revert the racer's
        work.
        """
        if self.max_tokens is None:
            # No limit configured — nothing to truncate.  The caller already
            # guards this; keep the check so the method is safe standalone.
            return None
        before_total = self._total_tokens()
        if before_total <= self.max_tokens:
            return None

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
                # Only system messages remain.  FU23-M3: the system message
                # is never droppable -- dropping it silently amputates the
                # agent's identity and instructions.  When still above the
                # hard limit, stop truncating and warn: the overflow reaches
                # the provider, which fails loudly with real context numbers,
                # instead of the agent running amnesiac.
                if before_total > self.max_tokens:
                    logger.warning(
                        "MessageManager: truncation stopped with only the "
                        "system message remaining (%d tokens, limit %d); the "
                        "system message is never dropped (FU23-M3)",
                        self._message_tokens(kept[0]) if kept else 0,
                        self.max_tokens,
                    )
                break

            dropped = kept.pop(drop_idx)
            dropped_messages.append(dropped)
            tcount = self._message_tokens(dropped)
            before_total -= tcount
            dropped_tokens += tcount

            # TurnGroup-aware truncation:
            # 1) Dropping a 'user' message followed by 'assistant'/'tool' drops that assistant turn + its tool outputs.
            # 2) Dropping an 'assistant' with tool_calls drops all immediately following 'tool' responses atomically.
            if dropped.get("role") == "assistant" and dropped.get("tool_calls"):
                while drop_idx < len(kept) and kept[drop_idx].get("role") == "tool":
                    dropped_assoc = kept.pop(drop_idx)
                    dropped_messages.append(dropped_assoc)
                    assoc_tcount = self._message_tokens(dropped_assoc)
                    before_total -= assoc_tcount
                    dropped_tokens += assoc_tcount
            elif dropped.get("role") == "user" and drop_idx < len(kept):
                next_msg = kept[drop_idx]
                if next_msg.get("role") in ("assistant", "tool"):
                    dropped_assoc = kept.pop(drop_idx)
                    dropped_messages.append(dropped_assoc)
                    assoc_tcount = self._message_tokens(dropped_assoc)
                    before_total -= assoc_tcount
                    dropped_tokens += assoc_tcount
                    while drop_idx < len(kept) and kept[drop_idx].get("role") == "tool":
                        tool_assoc = kept.pop(drop_idx)
                        dropped_messages.append(tool_assoc)
                        tt = self._message_tokens(tool_assoc)
                        before_total -= tt
                        dropped_tokens += tt

        return {
            "seq": self._mutation_seq,
            "messages_list": self.messages,
            "kept": kept,
            "dropped_messages": dropped_messages,
            "dropped_tokens": dropped_tokens,
        }

    def _run_truncation(self, plan: Dict[str, Any]) -> None:
        """Run the compaction callback outside the lock, then commit the plan.

        Callback failure stays non-fatal: the kept (truncated) messages are
        still committed.  A stale plan (a mutation raced ahead while the
        callback ran) is discarded instead of reverting the racer's work;
        any resulting overflow is handled by the racing caller's own plan.
        """
        kept = plan["kept"]
        dropped_messages: List[Dict] = plan["dropped_messages"]

        # -- Inline compaction --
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

        self._commit_truncation(plan)

    def _commit_truncation(self, plan: Dict[str, Any]) -> bool:
        """Commit *plan* under the lock unless a mutation raced ahead.

        Returns True when the plan was committed, False when it was stale.
        Logging and event publishing happen outside the lock.
        """
        with self._lock:
            if (
                plan["seq"] != self._mutation_seq
                or plan["messages_list"] is not self.messages
            ):
                logger.info(
                    "MessageManager.truncate: stale plan discarded "
                    "(mutation raced ahead of compaction callback)"
                )
                return False
            self.messages = plan["kept"]
            after_total = self._total_tokens()

        dropped_count = len(plan["dropped_messages"])
        try:
            logger.info(
                f"MessageManager.truncate: dropped_count={dropped_count} "
                f"dropped_tokens={plan['dropped_tokens']} tokens_after={after_total}"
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
                    "dropped_tokens": plan["dropped_tokens"],
                    "tokens_after": after_total,
                }
                self.event_bus.publish_typed(MessageTruncation(**payload))  # type: ignore[arg-type]
        except Exception:
            pass
        return True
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
